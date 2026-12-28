"""Money, numeric column and ledger invariants (contract failures on starter)."""

from collections import Counter
from decimal import Decimal

import pytest

import support as V


ROUNDING_SAMPLES = [
    ("1.005", 1, 101),
    ("2.675", 1, 268),
    ("6.665", 3, 2000),
    ("12.35", 3, 3705),
    ("0.01", 1, 1),
]


@pytest.mark.parametrize(
    "price,quantity,expected_cents",
    ROUNDING_SAMPLES,
    ids=["1.005x1", "2.675x1", "6.665x3", "12.35x3", "0.01x1"],
)
def test_round_half_up_samples_api_and_db(dana, make_batch, price, quantity, expected_cents):
    batch_id = make_batch(quota_cents=100000)
    response = V.create_claim(
        dana, batch_id, unit_price=price, quantity=quantity,
        animal_name=f"Rounding {price}x{quantity}",
    )
    assert response.status_code == 201, response.text[:500]
    body = response.json()
    db_row = V.db_claim(body["id"])
    assert db_row is not None
    assert body["amount_cents"] == expected_cents, (
        f"{price}x{quantity}: API amount_cents {body['amount_cents']} != {expected_cents}"
    )
    assert V.cents_of(db_row["amount"]) == expected_cents, (
        f"{price}x{quantity}: DB amount {db_row['amount']!r} != {expected_cents} cents"
    )
    assert Decimal(str(db_row["unit_price"])) == Decimal(price)
    assert body["unit_price"] == f"{Decimal(price):.3f}"


def test_numeric_column_types_and_version_column():
    rows = V.db_query(
        """
        SELECT c.relname AS table_name, a.attname AS column_name,
               format_type(a.atttypid, a.atttypmod) AS formatted,
               t.typname AS type_name
        FROM pg_attribute a
        JOIN pg_class c ON c.oid = a.attrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        JOIN pg_type t ON t.oid = a.atttypid
        WHERE n.nspname = 'public'
          AND c.relname = ANY(%s::text[])
          AND a.attnum > 0
          AND NOT a.attisdropped
        """,
        (["claims_claim", "claims_ledgerentry"],),
    )
    actual = {(r["table_name"], r["column_name"]): r for r in rows}
    issues = []
    for table_name, column_name, expected in [
        ("claims_claim", "unit_price", "numeric(10,3)"),
        ("claims_claim", "amount", "numeric(12,2)"),
        ("claims_ledgerentry", "amount", "numeric(12,2)"),
    ]:
        row = actual.get((table_name, column_name))
        if row is None:
            issues.append(f"{table_name}.{column_name}: column is missing")
        elif row["formatted"] != expected:
            issues.append(
                f"{table_name}.{column_name}: expected {expected}, got {row['formatted']}"
            )
    version_row = actual.get(("claims_claim", "version"))
    if version_row is None:
        issues.append("claims_claim.version: column is missing")
    elif version_row["type_name"] not in ("int2", "int4", "int8"):
        issues.append(
            f"claims_claim.version: expected an integer type, got {version_row['formatted']}"
        )
    assert not issues, "\n".join(issues)


def test_submit_writes_exactly_one_negative_reserve(dana, mara, make_batch):
    batch_id = make_batch(quota_cents=10000)
    claim = V.create_claim_ok(dana, batch_id, unit_price="1.005", quantity=1, animal_name="Reserve 1.005")

    response = V.submit_claim(dana, claim["id"])
    assert response.status_code == 200, response.text[:500]
    assert response.json()["amount_cents"] == 101
    db_row = V.db_claim(claim["id"])
    assert db_row["status"] == "submitted"
    assert V.cents_of(db_row["amount"]) == 101

    entries = V.db_ledger(claim["id"])
    assert len(entries) == 1, f"expected exactly one reserve row, got {entries!r}"
    assert entries[0]["kind"] == "reserve"
    assert V.cents_of(entries[0]["amount"]) == -101

    api_entries = V.ledger_entries(mara, batch_id)
    assert len(api_entries) == 1, api_entries
    assert api_entries[0]["claim_id"] == claim["id"]
    assert api_entries[0]["batch_id"] == batch_id
    assert api_entries[0]["kind"] == "reserve"
    assert api_entries[0]["amount_cents"] == -101
    assert api_entries[0]["created_at"]


def test_reject_writes_one_positive_release_and_balances_batch(dana, mara, make_batch):
    batch_id = make_batch(quota_cents=10000)
    claim = V.create_claim_ok(dana, batch_id, unit_price="2.675", quantity=1, animal_name="Reject 2.675")
    assert V.submit_claim(dana, claim["id"]).status_code == 200

    body = V.review_ok(mara, claim["id"], "rejected", note="missing record")
    assert body["status"] == "rejected"
    assert body["review_note"] == "missing record"
    assert V.db_claim(claim["id"])["review_note"] == "missing record"

    entries = V.db_ledger(claim["id"])
    assert len(entries) == 2, f"expected reserve + release, got {entries!r}"
    assert Counter(e["kind"] for e in entries) == {"reserve": 1, "release": 1}
    by_kind = {e["kind"]: V.cents_of(e["amount"]) for e in entries}
    assert by_kind == {"reserve": -268, "release": 268}
    assert sum(by_kind.values()) == 0

    api_entries = V.ledger_entries(mara, batch_id)
    assert len(api_entries) == 2
    assert {e["kind"]: e["amount_cents"] for e in api_entries} == {
        "reserve": -268,
        "release": 268,
    }
    assert sum(e["amount_cents"] for e in api_entries) == 0


def test_approved_and_paid_do_not_release_reserve(dana, mara, make_batch):
    batch_id = make_batch(quota_cents=100000)
    claim = V.create_claim_ok(dana, batch_id, unit_price="1.005", quantity=1, animal_name="Paid no release")
    assert V.submit_claim(dana, claim["id"]).status_code == 200
    assert V.review_ok(mara, claim["id"], "approved", note="approved").get("status") == "approved"
    paid = V.pay_ok(mara, claim["id"])
    assert paid["status"] == "paid"

    entries = V.db_ledger(claim["id"])
    assert len(entries) == 1, f"approved/paid must not add a release: {entries!r}"
    assert entries[0]["kind"] == "reserve"
    assert V.cents_of(entries[0]["amount"]) == -101
    api_entries = V.ledger_entries(mara, batch_id)
    assert len(api_entries) == 1
    assert api_entries[0]["amount_cents"] == -101


def test_cancel_occupied_claim_writes_release_once_and_repeat_is_idempotent(dana, mara, make_batch):
    batch_id = make_batch(quota_cents=5000)
    claim = V.create_claim_ok(dana, batch_id, unit_price="12.35", quantity=3, animal_name="Cancel 12.35x3")
    assert V.submit_claim(dana, claim["id"]).status_code == 200

    first = V.cancel_ok(dana, claim["id"])
    assert first["status"] == "cancelled"
    version_after_cancel = first["version"]

    entries = V.db_ledger(claim["id"])
    assert len(entries) == 2, entries
    assert Counter(e["kind"] for e in entries) == {"reserve": 1, "release": 1}
    by_kind = {e["kind"]: V.cents_of(e["amount"]) for e in entries}
    assert by_kind == {"reserve": -3705, "release": 3705}
    second = V.cancel_ok(dana, claim["id"])
    assert second["id"] == claim["id"]
    assert second["status"] == "cancelled"
    assert second["version"] == version_after_cancel, "idempotent cancel must not bump version"

    entries_after = V.db_ledger(claim["id"])
    assert len(entries_after) == 2, f"repeat cancel duplicated ledger rows: {entries_after!r}"
    assert Counter(e["kind"] for e in entries_after) == {"reserve": 1, "release": 1}
    assert sum(V.cents_of(e["amount"]) for e in entries_after) == 0
    assert V.db_claim(claim["id"]).get("version") == version_after_cancel

    api_entries = V.ledger_entries(mara, batch_id)
    assert len(api_entries) == 2
    assert sum(e["amount_cents"] for e in api_entries) == 0


def test_draft_cancel_writes_no_ledger(dana, mara, make_batch):
    batch_id = make_batch(quota_cents=10000)
    claim = V.create_claim_ok(dana, batch_id, unit_price="10.000", animal_name="Draft cancel")
    body = V.cancel_ok(dana, claim["id"])
    assert body["status"] == "cancelled"
    assert V.db_claim(claim["id"])["status"] == "cancelled"
    assert V.db_ledger(claim["id"]) == []
    assert V.ledger_entries(mara, batch_id) == []


def test_paid_cancel_conflict_changes_nothing(dana, mara, make_batch):
    batch_id = make_batch(quota_cents=100000)
    claim = V.create_claim_ok(dana, batch_id, unit_price="0.010", quantity=1, animal_name="Paid cancel")
    assert V.submit_claim(dana, claim["id"]).status_code == 200
    V.review_ok(mara, claim["id"], "approved", note="paid path")
    V.pay_ok(mara, claim["id"])

    paid = V.get_claim_ok(mara, claim["id"])
    assert paid["status"] == "paid"
    paid_version = paid["version"]
    entries_before = [
        (e["id"], e["kind"], V.cents_of(e["amount"])) for e in V.db_ledger(claim["id"])
    ]
    assert [kind for _, kind, _ in entries_before] == ["reserve"]

    response = V.cancel_claim(dana, claim["id"])
    assert response.status_code == 409, (
        f"paid cancel expected HTTP 409, got {response.status_code}: {response.text[:500]}"
    )
    body = response.json()
    assert body.get("error") == "invalid_transition", body
    current = body.get("current")
    assert isinstance(current, dict), f"409 response must include current claim: {body!r}"
    assert current.get("id") == claim["id"]
    assert current.get("status") == "paid"
    assert current.get("version") == paid_version

    db_row = V.db_claim(claim["id"])
    assert db_row["status"] == "paid"
    assert db_row.get("version") == paid_version
    entries_after = [
        (e["id"], e["kind"], V.cents_of(e["amount"])) for e in V.db_ledger(claim["id"])
    ]
    assert entries_after == entries_before


def test_batch_usage_counts_only_occupied_statuses_and_matches_db(dana, mara, make_batch):
    batch_id = make_batch(quota_cents=20000)

    def make(name, price):
        return V.create_claim_ok(dana, batch_id, unit_price=price, quantity=1, animal_name=name)

    submitted = make("Usage Submitted", "6.000")
    assert V.submit_claim(dana, submitted["id"]).status_code == 200

    approved = make("Usage Approved", "1.005")
    assert V.submit_claim(dana, approved["id"]).status_code == 200
    V.review_ok(mara, approved["id"], "approved", note="ok")

    paid = make("Usage Paid", "20.000")
    assert V.submit_claim(dana, paid["id"]).status_code == 200
    V.review_ok(mara, paid["id"], "approved", note="ok")
    V.pay_ok(mara, paid["id"])

    rejected = make("Usage Rejected", "30.000")
    assert V.submit_claim(dana, rejected["id"]).status_code == 200
    V.review_ok(mara, rejected["id"], "rejected", note="no")

    cancelled = make("Usage Cancelled", "40.000")
    assert V.submit_claim(dana, cancelled["id"]).status_code == 200
    V.cancel_ok(dana, cancelled["id"])

    draft = make("Usage Draft", "50.000")

    expected_used = 600 + 101 + 2000
    entry = V.batch_entry(dana, batch_id)
    current_statuses = {
        claim["animal_name"]: V.db_claim(claim["id"])["status"]
        for claim in (submitted, approved, paid, rejected, cancelled, draft)
    }
    assert entry["quota_cents"] == 20000
    assert entry["used_cents"] == expected_used, (
        f"used_cents {entry['used_cents']} != {expected_used}; statuses={current_statuses}"
    )
    assert entry["remaining_cents"] == 20000 - expected_used

    db_total = V.db_scalar(
        "SELECT COALESCE(SUM(amount), 0) FROM claims_claim "
        "WHERE batch_id = %s AND status IN ('submitted', 'approved', 'paid')",
        (batch_id,),
    )
    assert V.cents_of(db_total) == expected_used
    assert entry["used_cents"] == V.cents_of(db_total)

    ledger = V.ledger_entries(mara, batch_id)
    assert sum(e["amount_cents"] for e in ledger) == -expected_used, (
        "batch ledger sum must equal the negative of used amount"
    )
    assert {c["id"]: V.db_claim(c["id"])["status"] for c in (submitted, approved, paid)} == {
        submitted["id"]: "submitted",
        approved["id"]: "approved",
        paid["id"]: "paid",
    }


def test_quota_allows_exact_exhaustion_and_rejects_one_cent_over(dana, mara, make_batch):
    batch_id = make_batch(quota_cents=500)
    first = V.create_claim_ok(dana, batch_id, unit_price="5.000", quantity=1, animal_name="Exact quota")
    assert V.submit_claim(dana, first["id"]).status_code == 200
    entry = V.batch_entry(dana, batch_id)
    assert entry["used_cents"] == 500
    assert entry["remaining_cents"] == 0

    second = V.create_claim_ok(dana, batch_id, unit_price="0.010", quantity=1, animal_name="One cent over")
    response = V.submit_claim(dana, second["id"])
    assert response.status_code == 409, (
        f"one cent over quota expected HTTP 409, got {response.status_code}: {response.text[:500]}"
    )
    assert response.json().get("error") == "quota_exceeded"

    db_second = V.db_claim(second["id"])
    assert db_second["status"] == "draft"
    assert db_second.get("version", 1) == 1, "failed submit must not change version"
    assert V.db_ledger(second["id"]) == [], "failed submit must not create ledger rows"
    assert V.batch_entry(dana, batch_id)["used_cents"] == 500
    assert sum(e["amount_cents"] for e in V.ledger_entries(mara, batch_id)) == -500
