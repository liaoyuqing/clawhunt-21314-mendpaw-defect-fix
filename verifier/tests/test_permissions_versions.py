"""Permission, state-machine and optimistic-lock (version) contract tests."""

import threading
from collections import Counter

import support as V


def test_unauthenticated_api_calls_return_401_json(dana, make_batch):
    batch_id = make_batch(quota_cents=100000)
    claim = V.create_claim_ok(dana, batch_id, unit_price="10.000", animal_name="Anon target")

    anon = V.ApiClient()
    login_page = anon.session.get(anon.url("/accounts/login/"), timeout=15)
    assert login_page.status_code == 200
    # Supply valid CSRF for anonymous POSTs so the only missing ingredient is
    # authentication, not CSRF.
    anon.csrf = anon.session.cookies.get("csrftoken")
    assert anon.csrf, "login page did not set a CSRF cookie"

    checks = [
        ("GET", "/api/me/", None),
        ("GET", "/api/claims/", None),
        ("GET", f"/api/claims/{claim['id']}/", None),
        ("GET", "/api/batches/", None),
        ("GET", "/api/ledger/", None),
        ("GET", f"/api/ledger/?batch_id={batch_id}", None),
        ("POST", "/api/claims/", {
            "batch_id": batch_id, "animal_name": "No auth", "quantity": 1,
            "unit_price": "10.000", "note": "",
        }),
        ("POST", f"/api/claims/{claim['id']}/submit/", None),
        ("POST", f"/api/claims/{claim['id']}/cancel/", None),
        ("POST", f"/api/claims/{claim['id']}/review/", {
            "decision": "approved", "version": 1, "note": "",
        }),
        ("POST", f"/api/claims/{claim['id']}/pay/", {"version": 1}),
    ]
    issues = []
    for method, path, payload in checks:
        if method == "GET":
            response = anon.get(path)
        elif payload is None:
            response = anon.post_empty(path)
        else:
            response = anon.post_json(path, payload)
        label = f"{method} {path}"
        if response.status_code != 401:
            issues.append(f"{label}: expected 401, got {response.status_code} ({response.text[:200]!r})")
            continue
        try:
            body = response.json()
        except ValueError:
            issues.append(f"{label}: 401 response is not JSON ({response.text[:200]!r})")
            continue
        if not isinstance(body, dict) or not body.get("error"):
            issues.append(f"{label}: expected JSON error object, got {body!r}")
    assert not issues, "\n".join(issues)

    assert V.db_claim(claim["id"])["status"] == "draft"
    assert V.db_ledger(claim["id"]) == []


def test_cross_clinic_read_submit_cancel_returns_404(dana, rowan, mara, make_batch):
    batch_id = make_batch(quota_cents=100000)
    dana_claim = V.create_claim_ok(dana, batch_id, unit_price="10.000", animal_name="Willow secret")
    rowan_claim = V.create_claim_ok(rowan, batch_id, unit_price="10.000", animal_name="Juniper secret")

    # Reviewer can read both.
    assert V.get_claim(mara, dana_claim["id"]).status_code == 200
    assert V.get_claim(mara, rowan_claim["id"]).status_code == 200

    issues = []
    for actor, actor_label, target_claim, target_label in [
        (rowan, "rowan", dana_claim, "dana"),
        (dana, "dana", rowan_claim, "rowan"),
    ]:
        for method, response in [
            ("GET", V.get_claim(actor, target_claim["id"])),
            ("POST submit", V.submit_claim(actor, target_claim["id"])),
            ("POST cancel", V.cancel_claim(actor, target_claim["id"])),
        ]:
            if response.status_code != 404:
                issues.append(
                    f"{actor_label} {method} on {target_label}'s claim {target_claim['id']}: "
                    f"expected 404, got {response.status_code} ({response.text[:200]!r})"
                )
    assert not issues, "\n".join(issues)

    for claim, owner in [(dana_claim, dana), (rowan_claim, rowan)]:
        row = V.db_claim(claim["id"])
        assert row["status"] == "draft", f"cross-clinic request changed claim {claim['id']} to {row['status']}"
        assert row.get("version", 1) == 1
        assert V.db_ledger(claim["id"]) == []

    # Same-clinic access still works, and missing ids are 404.
    assert V.get_claim(dana, dana_claim["id"]).status_code == 200
    assert V.get_claim(dana, 987654321).status_code == 404
    assert V.submit_claim(dana, 987654321).status_code == 404
    assert V.cancel_claim(dana, 987654321).status_code == 404


def test_list_and_csv_are_scoped_by_role(dana, rowan, mara, make_batch):
    dana_batch = make_batch(quota_cents=100000)
    rowan_batch = make_batch(quota_cents=100000)
    dana_claim = V.create_claim_ok(dana, dana_batch, unit_price="10.000", animal_name="Scope Dana")
    rowan_claim = V.create_claim_ok(rowan, rowan_batch, unit_price="10.000", animal_name="Scope Rowan")

    dana_list = V.collect_claims(dana)
    rowan_list = V.collect_claims(rowan)
    reviewer_list = V.collect_claims(mara)

    dana_ids = [c["id"] for c in dana_list]
    rowan_ids = [c["id"] for c in rowan_list]
    reviewer_ids = [c["id"] for c in reviewer_list]

    assert dana_claim["id"] in dana_ids and rowan_claim["id"] not in dana_ids
    assert rowan_claim["id"] in rowan_ids and dana_claim["id"] not in rowan_ids
    assert dana_claim["id"] in reviewer_ids and rowan_claim["id"] in reviewer_ids
    assert reviewer_ids == sorted(reviewer_ids), "reviewer list must be ordered by id ascending"
    assert all(c["clinic"] == "willow-creek" for c in dana_list)
    assert all(c["clinic"] == "juniper-lane" for c in rowan_list)

    for client, excluded_id, expected_slug in [
        (dana, rowan_claim["id"], "willow-creek"),
        (rowan, dana_claim["id"], "juniper-lane"),
    ]:
        response = client.get("/export/claims.csv")
        assert response.status_code == 200
        header, rows = V.parse_csv_response(response)
        assert header == V.CSV_HEADER
        ids = [int(row[0]) for row in rows]
        assert excluded_id not in ids, "CSV leaked another clinic's claim"
        assert {row[1] for row in rows} <= {expected_slug}

    response = mara.get("/export/claims.csv")
    assert response.status_code == 200
    _, rows = V.parse_csv_response(response)
    ids = [int(row[0]) for row in rows]
    assert dana_claim["id"] in ids and rowan_claim["id"] in ids


def test_clinic_cannot_review_pay_or_read_ledger(dana, make_batch):
    batch_id = make_batch(quota_cents=100000)
    claim = V.create_claim_ok(dana, batch_id, unit_price="10.000", animal_name="Clinic forbidden")
    assert V.submit_claim(dana, claim["id"]).status_code == 200
    current = V.get_claim_ok(dana, claim["id"])

    responses = [
        ("review", V.review_claim(dana, claim["id"], "approved", current["version"], note="nope")),
        ("pay", V.pay_claim(dana, claim["id"], current["version"])),
        ("ledger", dana.get("/api/ledger/")),
        ("ledger-filtered", dana.get(f"/api/ledger/?batch_id={batch_id}")),
    ]
    for label, response in responses:
        assert response.status_code == 403, (
            f"clinic {label}: expected 403, got {response.status_code}: {response.text[:300]}"
        )
        try:
            assert response.json().get("error"), f"clinic {label}: expected JSON error"
        except ValueError:
            raise AssertionError(f"clinic {label}: response is not JSON: {response.text[:300]}")

    db_row = V.db_claim(claim["id"])
    assert db_row["status"] == "submitted"
    if "version" in db_row:
        assert db_row["version"] == current["version"]
    entries = V.db_ledger(claim["id"])
    assert [e["kind"] for e in entries] == ["reserve"]


def test_reviewer_cannot_create_or_submit(dana, mara, make_batch):
    batch_id = make_batch(quota_cents=100000)
    create = V.create_claim(mara, batch_id, unit_price="10.000", animal_name="Reviewer create")
    assert create.status_code == 403, (
        f"reviewer create expected 403, got {create.status_code}: {create.text[:300]}"
    )
    assert create.json().get("error")
    count = V.db_scalar("SELECT count(*) FROM claims_claim WHERE batch_id = %s", (batch_id,))
    assert count == 0, "reviewer create must not insert a claim"

    draft = V.create_claim_ok(dana, batch_id, unit_price="10.000", animal_name="Reviewer submit")
    submit = V.submit_claim(mara, draft["id"])
    assert submit.status_code == 403, (
        f"reviewer submit expected 403, got {submit.status_code}: {submit.text[:300]}"
    )
    assert submit.json().get("error")
    db_row = V.db_claim(draft["id"])
    assert db_row["status"] == "draft"
    assert db_row.get("version", 1) == 1
    assert V.db_ledger(draft["id"]) == []


def test_review_on_draft_returns_409_invalid_transition(dana, mara, make_batch):
    batch_id = make_batch(quota_cents=100000)
    claim = V.create_claim_ok(dana, batch_id, unit_price="10.000", animal_name="Review draft")
    response = V.review_claim(mara, claim["id"], "approved", 1, note="must not apply")
    assert response.status_code == 409, (
        f"review on draft expected 409, got {response.status_code}: {response.text[:500]}"
    )
    body = response.json()
    assert body.get("error") == "invalid_transition", body
    current = body.get("current")
    assert isinstance(current, dict), f"409 must carry current: {body!r}"
    assert current.get("id") == claim["id"]
    assert current.get("status") == "draft"
    assert current.get("version") == 1
    assert current.get("review_note") == ""

    db_row = V.db_claim(claim["id"])
    assert db_row["status"] == "draft"
    assert db_row["review_note"] == ""
    assert db_row.get("version", 1) == 1
    assert V.db_ledger(claim["id"]) == []


def test_pay_on_submitted_returns_409_invalid_transition(dana, mara, make_batch):
    batch_id = make_batch(quota_cents=100000)
    claim = V.create_claim_ok(dana, batch_id, unit_price="10.000", animal_name="Pay submitted")
    assert V.submit_claim(dana, claim["id"]).status_code == 200
    current = V.get_claim_ok(mara, claim["id"])

    response = V.pay_claim(mara, claim["id"], current["version"])
    assert response.status_code == 409, (
        f"pay on submitted expected 409, got {response.status_code}: {response.text[:500]}"
    )
    body = response.json()
    assert body.get("error") == "invalid_transition", body
    assert isinstance(body.get("current"), dict)
    assert body["current"].get("status") == "submitted"
    assert body["current"].get("version") == current["version"]

    db_row = V.db_claim(claim["id"])
    assert db_row["status"] == "submitted"
    assert db_row.get("version") == current["version"]
    assert [e["kind"] for e in V.db_ledger(claim["id"])] == ["reserve"]


def test_reject_releases_once_and_increments_version(dana, mara, make_batch):
    batch_id = make_batch(quota_cents=100000)
    claim = V.create_claim_ok(dana, batch_id, unit_price="10.000", animal_name="Reject version")
    submitted = V.submit_ok(dana, claim["id"])
    base_version = submitted["version"]
    rejected = V.review_ok(mara, claim["id"], "rejected", base_version, note="rejected once")
    assert rejected["version"] == base_version + 1, rejected
    db_row = V.db_claim(claim["id"])
    assert db_row["status"] == "rejected"
    assert db_row.get("version") == base_version + 1
    entries = V.db_ledger(claim["id"])
    assert Counter(e["kind"] for e in entries) == {"reserve": 1, "release": 1}
    assert sum(V.cents_of(e["amount"]) for e in entries) == 0
    entry = V.batch_entry(dana, batch_id)
    assert entry["used_cents"] == 0
    assert entry["remaining_cents"] == 100000


def test_pay_after_reject_returns_409_invalid_transition(dana, mara, make_batch):
    batch_id = make_batch(quota_cents=100000)
    claim = V.create_claim_ok(dana, batch_id, unit_price="10.000", animal_name="Pay rejected")
    assert V.submit_claim(dana, claim["id"]).status_code == 200
    rejected = V.review_ok(mara, claim["id"], "rejected", note="not payable")
    assert rejected["status"] == "rejected"

    response = V.pay_claim(mara, claim["id"], rejected["version"])
    assert response.status_code == 409, (
        f"pay on rejected expected 409, got {response.status_code}: {response.text[:500]}"
    )
    body = response.json()
    assert body.get("error") == "invalid_transition", body
    assert isinstance(body.get("current"), dict)
    assert body["current"].get("status") == "rejected"
    assert body["current"].get("version") == rejected["version"]

    db_row = V.db_claim(claim["id"])
    assert db_row["status"] == "rejected"
    assert db_row.get("version") == rejected["version"]
    entries = V.db_ledger(claim["id"])
    assert Counter(e["kind"] for e in entries) == {"reserve": 1, "release": 1}


def test_invalid_review_decision_returns_409_invalid_transition(dana, mara, make_batch):
    batch_id = make_batch(quota_cents=100000)
    claim = V.create_claim_ok(dana, batch_id, unit_price="10.000", animal_name="Bad decision")
    assert V.submit_claim(dana, claim["id"]).status_code == 200
    current = V.get_claim_ok(mara, claim["id"])

    response = V.review_claim(mara, claim["id"], "maybe", current["version"], note="bad")
    assert response.status_code == 409, (
        f"invalid decision expected 409, got {response.status_code}: {response.text[:500]}"
    )
    body = response.json()
    assert body.get("error") == "invalid_transition", body
    assert isinstance(body.get("current"), dict)
    assert body["current"].get("status") == "submitted"
    assert body["current"].get("version") == current["version"]

    db_row = V.db_claim(claim["id"])
    assert db_row["status"] == "submitted"
    if "version" in db_row:
        assert db_row["version"] == current["version"]
    assert [e["kind"] for e in V.db_ledger(claim["id"])] == ["reserve"]


def test_submit_non_draft_returns_409_invalid_transition(dana, mara, make_batch):
    batch_id = make_batch(quota_cents=100000)
    claim = V.create_claim_ok(dana, batch_id, unit_price="10.000", animal_name="Double submit")
    assert V.submit_claim(dana, claim["id"]).status_code == 200
    before = V.db_claim(claim["id"])

    response = V.submit_claim(dana, claim["id"])
    assert response.status_code == 409, (
        f"second submit expected 409, got {response.status_code}: {response.text[:500]}"
    )
    body = response.json()
    assert body.get("error") == "invalid_transition", body
    assert isinstance(body.get("current"), dict)
    assert body["current"].get("status") == "submitted"

    after = V.db_claim(claim["id"])
    assert after["status"] == "submitted"
    assert after.get("version") == before.get("version")
    entries = V.db_ledger(claim["id"])
    assert len(entries) == 1 and entries[0]["kind"] == "reserve"
    assert V.cents_of(entries[0]["amount"]) == -1000


def test_stale_review_version_returns_conflict_and_keeps_data(dana, mara, make_batch):
    batch_id = make_batch(quota_cents=100000)
    claim = V.create_claim_ok(dana, batch_id, unit_price="10.000", animal_name="Stale review")
    submitted = V.submit_ok(dana, claim["id"])
    stale_version = submitted["version"]

    first = V.review_ok(mara, claim["id"], "approved", stale_version, note="first reviewer")
    first_version = first["version"]

    response = V.review_claim(mara, claim["id"], "rejected", stale_version, note="stale reviewer")
    assert response.status_code == 409, (
        f"stale review expected 409, got {response.status_code}: {response.text[:500]}"
    )
    body = response.json()
    assert body.get("error") == "version_conflict", body
    current = body.get("current")
    assert isinstance(current, dict), f"409 must carry current: {body!r}"
    assert current.get("id") == claim["id"]
    assert current.get("status") == "approved"
    assert current.get("version") == first_version
    assert current.get("review_note") == "first reviewer"

    db_row = V.db_claim(claim["id"])
    assert db_row["status"] == "approved"
    assert db_row["review_note"] == "first reviewer"
    assert db_row.get("version") == first_version
    assert [e["kind"] for e in V.db_ledger(claim["id"])] == ["reserve"]


def test_stale_pay_version_returns_conflict_and_keeps_data(dana, mara, make_batch):
    batch_id = make_batch(quota_cents=100000)
    claim = V.create_claim_ok(dana, batch_id, unit_price="10.000", animal_name="Stale pay")
    assert V.submit_claim(dana, claim["id"]).status_code == 200
    V.review_ok(mara, claim["id"], "approved", note="ready")
    current = V.get_claim_ok(mara, claim["id"])

    response = V.pay_claim(mara, claim["id"], current["version"] + 7)
    assert response.status_code == 409, (
        f"stale pay expected 409, got {response.status_code}: {response.text[:500]}"
    )
    body = response.json()
    assert body.get("error") == "version_conflict", body
    assert isinstance(body.get("current"), dict)
    assert body["current"].get("status") == "approved"
    assert body["current"].get("version") == current["version"]

    db_row = V.db_claim(claim["id"])
    assert db_row["status"] == "approved"
    assert db_row.get("version") == current["version"]
    assert [e["kind"] for e in V.db_ledger(claim["id"])] == ["reserve"]


def test_version_increments_on_valid_transitions_and_not_on_idempotent_actions(dana, mara, make_batch):
    batch_id = make_batch(quota_cents=100000)

    # create 1 -> submit 2 -> review 3 -> pay 4
    paid_claim = V.create_claim_ok(dana, batch_id, unit_price="10.000", animal_name="Version flow")
    assert paid_claim["version"] == 1
    assert V.db_claim(paid_claim["id"]).get("version") == 1
    submitted = V.submit_ok(dana, paid_claim["id"])
    assert submitted["version"] == 2
    assert V.db_claim(paid_claim["id"]).get("version") == 2
    approved = V.review_ok(mara, paid_claim["id"], "approved", 2, note="ok")
    assert approved["version"] == 3
    assert V.db_claim(paid_claim["id"]).get("version") == 3
    paid = V.pay_ok(mara, paid_claim["id"], 3)
    assert paid["version"] == 4
    assert V.db_claim(paid_claim["id"]).get("version") == 4

    # create 1 -> draft cancel 2 -> duplicate cancel stays 2
    draft_claim = V.create_claim_ok(dana, batch_id, unit_price="10.000", animal_name="Version draft cancel")
    cancelled = V.cancel_ok(dana, draft_claim["id"])
    assert cancelled["version"] == 2
    repeated = V.cancel_ok(dana, draft_claim["id"])
    assert repeated["version"] == 2
    assert V.db_claim(draft_claim["id"]).get("version") == 2
    assert V.db_ledger(draft_claim["id"]) == []

    # create 1 -> submit 2 -> reviewer cancel 3 -> duplicate cancel stays 3
    reviewer_claim = V.create_claim_ok(dana, batch_id, unit_price="10.000", animal_name="Version reviewer cancel")
    assert V.submit_claim(dana, reviewer_claim["id"]).status_code == 200
    reviewer_cancelled = V.cancel_ok(mara, reviewer_claim["id"])
    assert reviewer_cancelled["version"] == 3
    assert V.cancel_ok(mara, reviewer_claim["id"])["version"] == 3
    assert V.db_claim(reviewer_claim["id"]).get("version") == 3
    entries = V.db_ledger(reviewer_claim["id"])
    assert Counter(e["kind"] for e in entries) == {"reserve": 1, "release": 1}


def test_concurrent_review_with_same_version_only_one_succeeds(dana, mara, make_batch):
    batch_id = make_batch(quota_cents=100000)
    claim = V.create_claim_ok(dana, batch_id, unit_price="10.000", animal_name="Concurrent review")
    assert V.submit_claim(dana, claim["id"]).status_code == 200
    base = V.get_claim_ok(mara, claim["id"])
    base_version = base["version"]

    client_one = V.ApiClient().login("mara")
    client_two = V.ApiClient().login("mara")
    barrier = threading.Barrier(2)
    results = {}
    errors = {}
    notes = {"one": "Winner one", "two": "Winner two"}
    decisions = {"one": "approved", "two": "rejected"}

    def worker(key, client):
        try:
            barrier.wait(timeout=20)
            response = V.review_claim(
                client, claim["id"], decisions[key], base_version, note=notes[key]
            )
            try:
                body = response.json()
            except ValueError:
                body = {"_raw": response.text[:500]}
            results[key] = {"status": response.status_code, "body": body}
        except Exception as exc:  # noqa: BLE001
            errors[key] = repr(exc)

    threads = [
        threading.Thread(target=worker, args=("one", client_one), daemon=True),
        threading.Thread(target=worker, args=("two", client_two), daemon=True),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=45)
    assert all(not thread.is_alive() for thread in threads), f"review threads still running: {results!r}, {errors!r}"
    assert not errors, f"HTTP errors during concurrent review: {errors!r}"
    assert set(results) == {"one", "two"}, results

    statuses = {key: result["status"] for key, result in results.items()}
    assert Counter(statuses.values()) == Counter({200: 1, 409: 1}), (
        f"exactly one review must win; statuses={statuses!r}, results={results!r}"
    )
    winner_key = next(key for key, status in statuses.items() if status == 200)
    loser_key = next(key for key, status in statuses.items() if status == 409)
    loser_body = results[loser_key]["body"]
    assert loser_body.get("error") == "version_conflict", loser_body
    assert isinstance(loser_body.get("current"), dict)
    current = loser_body["current"]
    assert current.get("id") == claim["id"]
    assert current.get("status") == decisions[winner_key]
    assert current.get("version") == base_version + 1
    assert current.get("review_note") == notes[winner_key]
    winner_body = results[winner_key]["body"]
    assert winner_body.get("status") == decisions[winner_key]
    assert winner_body.get("version") == base_version + 1
    assert winner_body.get("review_note") == notes[winner_key]

    db_row = V.db_claim(claim["id"])
    assert db_row["status"] == decisions[winner_key]
    assert db_row["review_note"] == notes[winner_key]
    assert db_row.get("version") == base_version + 1

    entries = V.db_ledger(claim["id"])
    if decisions[winner_key] == "rejected":
        assert Counter(e["kind"] for e in entries) == {"reserve": 1, "release": 1}
        assert sum(V.cents_of(e["amount"]) for e in entries) == 0
        expected_used = 0
    else:
        assert [e["kind"] for e in entries] == ["reserve"]
        assert V.cents_of(entries[0]["amount"]) == -1000
        expected_used = 1000
    entry = V.batch_entry(dana, batch_id)
    assert entry["used_cents"] == expected_used
    assert entry["remaining_cents"] == 100000 - expected_used
