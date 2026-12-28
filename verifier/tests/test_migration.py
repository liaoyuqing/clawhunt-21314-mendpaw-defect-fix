"""Upgrade-from-legacy-data migration test using an independent temporary database.

The test never touches the shared test database.  It creates a throw-away
PostgreSQL database, applies only claims\u2019 0001_initial migration, inserts
legacy floating-point rows, then applies all later migrations (whatever their
names are) and verifies the data upgrade.
"""

import uuid
from collections import Counter
from decimal import Decimal, ROUND_HALF_UP

import psycopg
import pytest
from psycopg import sql

import support as V


LEGACY_CLAIMS = [
    # id, animal_name, quantity, unit_price, legacy stored amount, status, review_note
    (9001, "Legacy 1.005", 1, "1.005", 1.00, "submitted", ""),
    (9002, "Legacy 2.675", 1, "2.675", 2.67, "approved", ""),
    (9003, "Legacy 6.665x3", 3, "6.665", 19.99, "submitted", ""),
    (9004, "Legacy 12.35x3", 3, "12.35", 37.05, "rejected", "missing document"),
    (9005, "Legacy 0.01", 1, "0.01", 0.01, "paid", ""),
    (9006, "Legacy 2.675 cancelled", 1, "2.675", 2.67, "cancelled", "withdrawn"),
    (9007, "Legacy draft", 2, "10.000", 20.00, "draft", ""),
]

EXPECTED_AMOUNTS = {
    9001: (101, "1.005"),
    9002: (268, "2.675"),
    9003: (2000, "6.665"),
    9004: (3705, "12.35"),
    9005: (1, "0.01"),
    9006: (268, "2.675"),
    9007: (2000, "10.000"),
}


def _expected_cents(price_text, quantity):
    amount = (Decimal(price_text) * quantity).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return int(amount * 100)


def _admin_connect():
    kwargs = {
        "host": V.DB_HOST,
        "port": V.DB_PORT,
        "user": V.DB_USER,
        "dbname": V.DB_ADMIN_NAME,
        "connect_timeout": 10,
        "autocommit": True,
    }
    if V.DB_PASSWORD:
        kwargs["password"] = V.DB_PASSWORD
    return psycopg.connect(**kwargs)


def test_legacy_float_rows_and_ledger_are_migrated_and_constrained():
    try:
        admin = _admin_connect()
    except Exception as exc:  # pragma: no cover - environment failure
        pytest.fail(
            f"Cannot connect to admin database {V.DB_ADMIN_NAME!r} as {V.DB_USER!r} "
            f"at {V.DB_HOST}:{V.DB_PORT}: {exc}"
        )

    temp_db = "mendpaw_verify_mig_" + uuid.uuid4().hex[:12]
    created = False
    try:
        try:
            with admin.cursor() as cur:
                cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(temp_db)))
            created = True
        except Exception as exc:  # pragma: no cover - environment failure
            pytest.fail(
                f"Cannot create temporary database {temp_db!r} (a superuser/CREATEDB role "
                f"is required by the verifier): {exc}"
            )

        first = V.run_manage(["migrate", "claims", "0001", "--noinput"], temp_db)
        assert first.returncode == 0, (
            "migrate claims 0001 failed in temporary database\n"
            f"stdout: {first.stdout[-2000:]}\nstderr: {first.stderr[-2000:]}"
        )

        # Insert rows exactly as the legacy FloatField schema would have stored them.
        conn = V.db_connect(dbname=temp_db)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO claims_organization (id, name, slug, kind) VALUES "
                    "(%s, %s, %s, %s), (%s, %s, %s, %s)",
                    (
                        1, "Willow Creek Veterinary Clinic", "willow-creek", "clinic",
                        2, "MendPaw Foundation", "mendpaw", "foundation",
                    ),
                )
                cur.execute(
                    "INSERT INTO claims_batch (id, code, name, quota_cents, is_active) "
                    "VALUES (%s, %s, %s, %s, %s)",
                    (1, "LEGACY-ROW", "Legacy float batch", 100000, True),
                )
                for claim_id, animal, quantity, price, stored, status, review_note in LEGACY_CLAIMS:
                    cur.execute(
                        "INSERT INTO claims_claim "
                        "(id, animal_name, note, quantity, unit_price, amount, status, review_note, "
                        " created_at, updated_at, batch_id, clinic_id) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                        (
                            claim_id, animal, "legacy row", quantity, float(price), float(stored),
                            status, review_note,
                            "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00",
                            1, 1,
                        ),
                    )
                ledger_rows = []
                for claim_id, animal, quantity, price, stored, status, review_note in LEGACY_CLAIMS:
                    if status in ("submitted", "approved", "paid", "rejected", "cancelled"):
                        ledger_rows.append((claim_id, "reserve", -float(stored)))
                    if status in ("rejected", "cancelled"):
                        ledger_rows.append((claim_id, "release", float(stored)))
                for index, (claim_id, kind, amount) in enumerate(ledger_rows, start=9101):
                    cur.execute(
                        "INSERT INTO claims_ledgerentry "
                        "(id, kind, amount, created_at, batch_id, claim_id) "
                        "VALUES (%s, %s, %s, %s, %s, %s)",
                        (
                            index, kind, amount, "2026-01-02T00:00:00+00:00", 1, claim_id,
                        ),
                    )
            conn.commit()
        finally:
            conn.close()

        second = V.run_manage(["migrate", "--noinput"], temp_db)
        assert second.returncode == 0, (
            "migrate (latest) failed in temporary database\n"
            f"stdout: {second.stdout[-3000:]}\nstderr: {second.stderr[-3000:]}"
        )

        issues = []
        conn = V.db_connect(dbname=temp_db)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT c.relname AS table_name, a.attname AS column_name,
                           format_type(a.atttypid, a.atttypmod) AS formatted
                    FROM pg_attribute a
                    JOIN pg_class c ON c.oid = a.attrelid
                    JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE n.nspname = 'public'
                      AND c.relname = ANY(%s::text[])
                      AND a.attnum > 0 AND NOT a.attisdropped
                    """,
                    (["claims_claim", "claims_ledgerentry"],),
                )
                cols = {(r["table_name"], r["column_name"]): r["formatted"] for r in cur.fetchall()}
                for table_name, column_name, expected in [
                    ("claims_claim", "unit_price", "numeric(10,3)"),
                    ("claims_claim", "amount", "numeric(12,2)"),
                    ("claims_ledgerentry", "amount", "numeric(12,2)"),
                ]:
                    actual = cols.get((table_name, column_name))
                    if actual != expected:
                        issues.append(
                            f"{table_name}.{column_name}: expected {expected}, got {actual}"
                        )

                cur.execute("SELECT * FROM claims_claim ORDER BY id")
                claim_rows = {r["id"]: r for r in cur.fetchall()}
                for claim_id, animal, quantity, price, stored, status, review_note in LEGACY_CLAIMS:
                    row = claim_rows.get(claim_id)
                    if row is None:
                        issues.append(f"claim {claim_id}: row disappeared during migration")
                        continue
                    expected_cents, expected_price = EXPECTED_AMOUNTS[claim_id]
                    actual_cents = V.cents_of(row["amount"])
                    if actual_cents != expected_cents:
                        issues.append(
                            f"claim {claim_id} ({animal}): amount {row['amount']!r} = "
                            f"{actual_cents} cents, expected {expected_cents} cents"
                        )
                    if Decimal(str(row["unit_price"])) != Decimal(expected_price):
                        issues.append(
                            f"claim {claim_id}: unit_price {row['unit_price']!r}, expected {expected_price}"
                        )
                    if row["status"] != status:
                        issues.append(
                            f"claim {claim_id}: status changed from {status} to {row['status']}"
                        )
                    if row["quantity"] != quantity:
                        issues.append(f"claim {claim_id}: quantity changed to {row['quantity']}")
                    if "version" not in row:
                        issues.append(f"claim {claim_id}: version column is missing")
                    elif row["version"] != 1:
                        issues.append(f"claim {claim_id}: version {row['version']!r}, expected 1")

                cur.execute("SELECT * FROM claims_ledgerentry ORDER BY id")
                ledger_rows = cur.fetchall()
                ledger_by_claim = {}
                for entry in ledger_rows:
                    ledger_by_claim.setdefault(entry["claim_id"], []).append(entry)
                expected_ledger_claims = set()
                for claim_id, animal, quantity, price, stored, status, review_note in LEGACY_CLAIMS:
                    expected_cents, _ = EXPECTED_AMOUNTS[claim_id]
                    expected = Counter()
                    if status in ("submitted", "approved", "paid", "rejected", "cancelled"):
                        expected[("reserve", -expected_cents)] += 1
                        expected_ledger_claims.add(claim_id)
                    if status in ("rejected", "cancelled"):
                        expected[("release", expected_cents)] += 1
                        expected_ledger_claims.add(claim_id)
                    actual_entries = ledger_by_claim.get(claim_id, [])
                    actual = Counter(
                        (entry["kind"], V.cents_of(entry["amount"])) for entry in actual_entries
                    )
                    if actual != expected:
                        issues.append(
                            f"claim {claim_id} ledger: expected {dict(expected)}, got {dict(actual)}"
                        )
                unexpected_ledger = set(ledger_by_claim) - expected_ledger_claims
                if unexpected_ledger:
                    issues.append(f"unexpected ledger rows for claims: {sorted(unexpected_ledger)}")

                total_ledger_cents = sum(V.cents_of(entry["amount"]) for entry in ledger_rows)
                expected_total = -(101 + 268 + 2000 + 1)
                if total_ledger_cents != expected_total:
                    issues.append(
                        f"ledger sum {total_ledger_cents} cents, expected {expected_total} cents"
                    )
            conn.rollback()
        finally:
            conn.close()

        # The per-claim/per-kind uniqueness must now be enforced by the database.
        conn = V.db_connect(dbname=temp_db)
        try:
            duplicate_rejected = False
            try:
                with conn.transaction():
                    with conn.cursor() as cur:
                        cur.execute(
                            "INSERT INTO claims_ledgerentry "
                            "(claim_id, batch_id, kind, amount, created_at) "
                            "VALUES (%s, %s, %s, %s, now())",
                            (9001, 1, "reserve", Decimal("-1.01")),
                        )
            except psycopg.IntegrityError:
                duplicate_rejected = True
            finally:
                conn.rollback()
            if not duplicate_rejected:
                issues.append(
                    "database accepted a duplicate (claim_id=9001, kind=reserve) ledger row; "
                    "per-claim per-kind uniqueness is not enforced"
                )
        finally:
            conn.close()

        assert not issues, "Legacy migration issues:\n" + "\n".join(issues)
    finally:
        try:
            if created:
                with admin.cursor() as cur:
                    cur.execute(
                        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                        "WHERE datname = %s AND pid <> pg_backend_pid()",
                        (temp_db,),
                    )
                    cur.execute(
                        sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                            sql.Identifier(temp_db)
                        )
                    )
        except Exception:
            # Temporary database cleanup must not hide the real result.
            pass
        finally:
            admin.close()
