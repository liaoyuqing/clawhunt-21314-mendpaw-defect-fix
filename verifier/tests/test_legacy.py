"""Old-feature regression tests.

Every test in this module must pass on both the starter and a correct target.
They intentionally avoid checks that depend on the new version/ledger/rounding
contracts (except where the starter already behaves correctly, e.g. exact
two-decimal ledgers for 15.000 / 20.000 inputs).
"""

import re

import pytest

import support as V


def test_login_roles_and_me_endpoint():
    for username, role, organization in [
        ("dana", "clinic", "willow-creek"),
        ("rowan", "clinic", "juniper-lane"),
        ("mara", "reviewer", "mendpaw"),
    ]:
        client = V.ApiClient().login(username)
        response = client.get("/api/me/")
        assert response.status_code == 200, response.text[:500]
        data = response.json()
        assert data.get("username") == username
        assert data.get("role") == role
        assert data.get("organization") == organization
        assert data.get("csrf_token"), "/api/me/ must return a non-empty csrf_token"
        assert client.session.cookies.get("csrftoken"), "CSRF cookie must be set"


def test_clinic_creates_draft_and_sees_it_in_list(dana, rowan, make_batch):
    batch_id = make_batch(quota_cents=5000)
    batch_row = V.db_batch(batch_id)
    name = "Legacy Draft " + V.uuid.uuid4().hex[:8]
    payload = V.create_claim_ok(
        dana, batch_id, animal_name=name, quantity=2, unit_price="12.350", note="legacy smoke"
    )
    claim_id = payload["id"]

    missing = V.REQUIRED_CLAIM_FIELDS - set(payload)
    assert not missing, f"Claim JSON is missing required fields: {sorted(missing)}"
    assert payload["status"] == "draft"
    assert payload["clinic"] == "willow-creek"
    assert payload["batch_id"] == batch_id
    assert payload["batch_code"] == batch_row["code"]
    assert payload["animal_name"] == name
    assert payload["note"] == "legacy smoke"
    assert payload["quantity"] == 2
    assert payload["unit_price"] == "12.350"
    assert payload["amount_cents"] == 2470
    assert payload["version"] == 1
    assert payload["created_at"] and payload["updated_at"]

    own = V.collect_claims(dana)
    assert any(c["id"] == claim_id for c in own), "created draft is missing from the clinic list"
    assert all(c["clinic"] == "willow-creek" for c in own), "clinic list leaked another clinic"

    other = V.collect_claims(rowan)
    assert all(c["id"] != claim_id for c in other), "another clinic must not see this draft"


def test_single_submit_creates_one_reserve(dana, mara, make_batch):
    batch_id = make_batch(quota_cents=100000)
    claim = V.create_claim_ok(dana, batch_id, unit_price="15.000", quantity=1, animal_name="Legacy Submit")

    response = V.submit_claim(dana, claim["id"])
    assert response.status_code == 200, response.text[:500]
    body = response.json()
    assert body["status"] == "submitted"
    assert body["amount_cents"] == 1500
    assert V.db_claim(claim["id"])["status"] == "submitted"

    entries = V.db_ledger(claim["id"])
    assert len(entries) == 1, f"expected one reserve ledger row, got {entries!r}"
    assert entries[0]["kind"] == "reserve"
    assert V.cents_of(entries[0]["amount"]) == -1500

    api_entries = V.ledger_entries(mara, batch_id)
    assert len(api_entries) == 1, api_entries
    assert api_entries[0]["claim_id"] == claim["id"]
    assert api_entries[0]["batch_id"] == batch_id
    assert api_entries[0]["kind"] == "reserve"
    assert api_entries[0]["amount_cents"] == -1500


def test_reviewer_reads_approves_and_pays(dana, mara, make_batch):
    batch_id = make_batch(quota_cents=100000)
    claim = V.create_claim_ok(dana, batch_id, unit_price="20.000", animal_name="Legacy Approval")
    assert V.submit_claim(dana, claim["id"]).status_code == 200

    current = V.get_claim_ok(mara, claim["id"])
    assert current["status"] == "submitted"
    response = V.review_claim(
        mara, claim["id"], "approved", current["version"], note="legacy approval"
    )
    assert response.status_code == 200, response.text[:500]
    body = response.json()
    assert body["status"] == "approved"
    assert body["review_note"] == "legacy approval"
    assert V.db_claim(claim["id"])["status"] == "approved"
    assert [e["kind"] for e in V.db_ledger(claim["id"])] == ["reserve"]

    current = V.get_claim_ok(mara, claim["id"])
    response = V.pay_claim(mara, claim["id"], current["version"])
    assert response.status_code == 200, response.text[:500]
    assert response.json()["status"] == "paid"
    db_row = V.db_claim(claim["id"])
    assert db_row["status"] == "paid"
    assert db_row["review_note"] == "legacy approval"
    assert [e["kind"] for e in V.db_ledger(claim["id"])] == ["reserve"]


def test_clinic_cancels_draft(dana, make_batch):
    batch_id = make_batch(quota_cents=100000)
    claim = V.create_claim_ok(dana, batch_id, unit_price="10.000", animal_name="Legacy Cancel")
    response = V.cancel_claim(dana, claim["id"])
    assert response.status_code == 200, response.text[:500]
    assert response.json()["status"] == "cancelled"
    assert V.db_claim(claim["id"])["status"] == "cancelled"
    assert V.db_ledger(claim["id"]) == [], "cancelling a draft must not create ledger rows"


def test_csv_export_header_and_role_scope(dana, rowan, mara, make_batch):
    dana_batch = make_batch(quota_cents=100000)
    rowan_batch = make_batch(quota_cents=100000)
    dana_claim = V.create_claim_ok(dana, dana_batch, unit_price="10.000", animal_name="CSV Dana")
    rowan_claim = V.create_claim_ok(rowan, rowan_batch, unit_price="20.000", animal_name="CSV Rowan")

    for client, forbidden_id, required_id, expected_slug in [
        (dana, rowan_claim["id"], dana_claim["id"], "willow-creek"),
        (rowan, dana_claim["id"], rowan_claim["id"], "juniper-lane"),
        (mara, None, None, None),
    ]:
        response = client.get("/export/claims.csv")
        assert response.status_code == 200, response.text[:500]
        content_type = response.headers.get("Content-Type", "")
        assert content_type.split(";")[0].strip().lower() == "text/csv", content_type
        disposition = response.headers.get("Content-Disposition", "")
        assert "claims.csv" in disposition, disposition
        header, rows = V.parse_csv_response(response)
        assert header == V.CSV_HEADER, f"unexpected CSV header: {header!r}"
        assert all(len(row) == len(V.CSV_HEADER) for row in rows)
        ids = [int(row[0]) for row in rows]
        assert ids == sorted(ids), "CSV rows must be ordered by id ascending"
        slugs = {row[1] for row in rows}
        if client is mara:
            assert dana_claim["id"] in ids and rowan_claim["id"] in ids
            assert {"willow-creek", "juniper-lane"} <= slugs
        else:
            assert required_id in ids, f"own claim missing from CSV (ids={ids[:20]})"
            assert forbidden_id not in ids, "another clinic's claim leaked into the CSV"
            assert slugs <= {expected_slug}, f"unexpected clinic slugs in CSV: {slugs}"


def test_review_page_lists_only_submitted_and_approved(dana, mara, make_batch):
    batch_id = make_batch(quota_cents=100000)

    draft = V.create_claim_ok(dana, batch_id, unit_price="10.000", animal_name="Page Draft")

    submitted = V.create_claim_ok(dana, batch_id, unit_price="10.000", animal_name="Page Submitted")
    assert V.submit_claim(dana, submitted["id"]).status_code == 200

    approved = V.create_claim_ok(dana, batch_id, unit_price="10.000", animal_name="Page Approved")
    assert V.submit_claim(dana, approved["id"]).status_code == 200
    cur = V.get_claim_ok(mara, approved["id"])
    assert V.review_claim(mara, approved["id"], "approved", cur["version"], note="ok").status_code == 200

    rejected = V.create_claim_ok(dana, batch_id, unit_price="10.000", animal_name="Page Rejected")
    assert V.submit_claim(dana, rejected["id"]).status_code == 200
    cur = V.get_claim_ok(mara, rejected["id"])
    assert V.review_claim(mara, rejected["id"], "rejected", cur["version"], note="no").status_code == 200

    paid = V.create_claim_ok(dana, batch_id, unit_price="10.000", animal_name="Page Paid")
    assert V.submit_claim(dana, paid["id"]).status_code == 200
    cur = V.get_claim_ok(mara, paid["id"])
    assert V.review_claim(mara, paid["id"], "approved", cur["version"], note="ok").status_code == 200
    cur = V.get_claim_ok(mara, paid["id"])
    assert V.pay_claim(mara, paid["id"], cur["version"]).status_code == 200

    response = mara.get("/review/")
    assert response.status_code == 200, response.text[:500]
    html = response.text

    def note_field(claim_id):
        return re.search(r'id=["\']review-note-%d["\']' % claim_id, html)

    assert note_field(submitted["id"]), "submitted claim is missing from /review/"
    assert note_field(approved["id"]), "approved claim is missing from /review/"
    for hidden_claim in (draft, rejected, paid):
        assert not note_field(hidden_claim["id"]), (
            f"{hidden_claim['status']} claim {hidden_claim['id']} must not be listed on /review/"
        )


def test_reviewer_can_cancel_any_clinic(dana, rowan, mara, make_batch):
    dana_batch = make_batch(quota_cents=100000)
    rowan_batch = make_batch(quota_cents=100000)
    dana_claim = V.create_claim_ok(dana, dana_batch, unit_price="10.000", animal_name="Reviewer Cancel D")
    rowan_claim = V.create_claim_ok(rowan, rowan_batch, unit_price="10.000", animal_name="Reviewer Cancel R")

    for claim in (dana_claim, rowan_claim):
        response = V.cancel_claim(mara, claim["id"])
        assert response.status_code == 200, response.text[:500]
        assert response.json()["status"] == "cancelled"
        assert V.db_claim(claim["id"])["status"] == "cancelled"


def test_create_claim_validation(dana, make_batch):
    batch_id = make_batch(quota_cents=100000)
    inactive_batch = make_batch(quota_cents=100000, is_active=False)
    base = {
        "batch_id": batch_id,
        "animal_name": "Valid Animal",
        "note": "",
        "quantity": 1,
        "unit_price": "10.000",
    }
    cases = [
        ("inactive batch", {"batch_id": inactive_batch}),
        ("missing batch", {"batch_id": 987654321}),
        ("batch id string", {"batch_id": "not-an-int"}),
        ("empty animal", {"animal_name": ""}),
        ("blank animal", {"animal_name": "   "}),
        ("long animal", {"animal_name": "x" * 81}),
        ("long note", {"note": "x" * 2001}),
        ("quantity zero", {"quantity": 0}),
        ("quantity eleven", {"quantity": 11}),
        ("quantity string", {"quantity": "1"}),
        ("quantity float", {"quantity": 1.5}),
        ("quantity bool", {"quantity": True}),
        ("price zero", {"unit_price": "0.000"}),
        ("price too large", {"unit_price": "1000.001"}),
        ("price too precise", {"unit_price": "1.0001"}),
        ("price text", {"unit_price": "abc"}),
        ("price null", {"unit_price": None}),
    ]
    for label, override in cases:
        payload = dict(base)
        payload.update(override)
        response = dana.post_json("/api/claims/", payload)
        assert response.status_code == 400, (
            f"{label}: expected HTTP 400, got {response.status_code}: {response.text[:300]}"
        )
        try:
            body = response.json()
        except ValueError:
            pytest.fail(f"{label}: error response is not JSON: {response.text[:300]}")
        assert body.get("error") == "invalid_request", f"{label}: {body!r}"

    count = V.db_scalar("SELECT count(*) FROM claims_claim WHERE batch_id = %s", (batch_id,))
    assert count == 0, f"invalid requests created {count} claim rows in the batch"
