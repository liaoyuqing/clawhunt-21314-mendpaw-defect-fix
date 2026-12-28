"""Concurrency and batch quota tests.

The first test is a deterministic row-lock interleaving rather than a race:
an independent PostgreSQL transaction holds claim A's row lock, so A's submit
is guaranteed to be in flight (blocked) before B's submit is issued.
"""

import threading
import time
from collections import Counter

import support as V


def _wait_for_blocked_by(lock_pid, timeout=15.0):
    observer = V.db_connect(autocommit=True)
    try:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with observer.cursor() as cur:
                cur.execute(
                    """
                    SELECT pid, state, wait_event_type, wait_event, left(query, 300) AS query
                    FROM pg_stat_activity
                    WHERE datname = %s
                      AND pid <> pg_backend_pid()
                      AND %s::int = ANY(pg_blocking_pids(pid))
                    """,
                    (V.DB_NAME, lock_pid),
                )
                rows = cur.fetchall()
            if rows:
                return rows
            time.sleep(0.05)
        return []
    finally:
        observer.close()


def test_row_lock_interleaving_prevents_quota_overrun(dana, mara, make_batch):
    batch_id = make_batch(quota_cents=1000)
    claim_a = V.create_claim_ok(dana, batch_id, animal_name="Lock A", unit_price="6.000")
    claim_b = V.create_claim_ok(dana, batch_id, animal_name="Lock B", unit_price="6.000")

    # One independent requests.Session per thread (separate login + CSRF).
    session_a = V.ApiClient().login("dana")
    session_b = V.ApiClient().login("dana")

    lock_conn = V.db_connect(autocommit=False, row_factory=None)
    results = {}
    errors = {}
    threads = []
    try:
        with lock_conn.cursor() as cur:
            cur.execute("SELECT id FROM claims_claim WHERE id = %s FOR UPDATE", (claim_a["id"],))
            row = cur.fetchone()
            assert row is not None and row[0] == claim_a["id"], "failed to lock claim A"
            cur.execute("SELECT pg_backend_pid()")
            lock_pid = cur.fetchone()[0]

        def run_submit(key, client, claim_id):
            try:
                response = V.submit_claim(client, claim_id)
                try:
                    body = response.json()
                except ValueError:
                    body = {"_raw": response.text[:500]}
                results[key] = {"status": response.status_code, "body": body}
            except Exception as exc:  # noqa: BLE001 - recorded and asserted below
                errors[key] = repr(exc)

        t1 = threading.Thread(
            target=run_submit, args=("A", session_a, claim_a["id"]), daemon=True
        )
        t2 = threading.Thread(
            target=run_submit, args=("B", session_b, claim_b["id"]), daemon=True
        )
        threads = [t1, t2]

        t1.start()
        blocked = _wait_for_blocked_by(lock_pid, timeout=15)
        if not blocked:
            t1.join(timeout=10)
            raise AssertionError(
                "claim A submit never blocked on the held claims_claim row lock; "
                f"results={results!r}, errors={errors!r}"
            )

        # A is now inside submit, waiting for claim A's row.  Start B while A's
        # transaction is still in flight, then release A after 0.8 seconds.
        t2.start()
        time.sleep(0.8)
        lock_conn.commit()
        t1.join(timeout=45)
        t2.join(timeout=45)
        assert not t1.is_alive() and not t2.is_alive(), (
            f"submit threads did not finish: results={results!r}, errors={errors!r}"
        )
    finally:
        if lock_conn is not None:
            try:
                lock_conn.rollback()
            except Exception:  # noqa: BLE001
                pass
            try:
                lock_conn.close()
            except Exception:  # noqa: BLE001
                pass
        for thread in threads:
            if thread.is_alive():
                thread.join(timeout=10)

    assert not errors, f"HTTP errors during concurrent submits: {errors!r}"
    assert set(results) == {"A", "B"}, f"missing submit results: {results!r}"
    statuses = {key: result["status"] for key, result in results.items()}
    assert Counter(statuses.values()) == Counter({200: 1, 409: 1}), (
        "expected exactly one 200 and one 409 quota_exceeded; "
        f"statuses={statuses!r}, results={results!r}"
    )
    failed_key = next(key for key, status in statuses.items() if status == 409)
    winner_key = next(key for key, status in statuses.items() if status == 200)
    failed_body = results[failed_key]["body"]
    winner_body = results[winner_key]["body"]
    assert failed_body.get("error") == "quota_exceeded", (
        f"409 body must have error=quota_exceeded: {failed_body!r}"
    )
    assert winner_body.get("status") == "submitted", (
        f"200 body must have status=submitted: {winner_body!r}"
    )

    ids = {"A": claim_a["id"], "B": claim_b["id"]}
    winner_id, loser_id = ids[winner_key], ids[failed_key]
    db_winner = V.db_claim(winner_id)
    db_loser = V.db_claim(loser_id)
    assert db_winner["status"] == "submitted"
    assert db_loser["status"] == "draft"
    assert db_winner.get("version") == 2, (
        f"successful submit must bump version 1 -> 2: {db_winner!r}"
    )
    assert db_loser.get("version") == 1, (
        f"failed submit must leave version at 1: {db_loser!r}"
    )

    occupied = V.cents_of(
        V.db_scalar(
            "SELECT COALESCE(SUM(amount), 0) FROM claims_claim "
            "WHERE batch_id = %s AND status IN ('submitted', 'approved', 'paid')",
            (batch_id,),
        )
    )
    assert occupied == 600, f"occupied total is {occupied} cents, expected one winner (600)"
    assert occupied <= 1000

    win_entries = V.db_ledger(winner_id)
    lose_entries = V.db_ledger(loser_id)
    assert len(win_entries) == 1 and win_entries[0]["kind"] == "reserve", win_entries
    assert V.cents_of(win_entries[0]["amount"]) == -600
    assert lose_entries == [], f"failed submit left ledger rows behind: {lose_entries!r}"

    entry = V.batch_entry(dana, batch_id)
    assert entry["used_cents"] == 600
    assert entry["remaining_cents"] == 400
    assert entry["used_cents"] == occupied


def test_parallel_pressure_six_threads_exactly_fill_three_thousand(dana, mara, make_batch):
    batch_id = make_batch(quota_cents=3000)
    claims = [
        V.create_claim_ok(dana, batch_id, animal_name=f"Race {i}", unit_price="10.000")
        for i in range(6)
    ]
    clients = []
    for _ in range(6):
        client = V.ApiClient().login("dana")
        client.timeout = 60
        clients.append(client)

    barrier = threading.Barrier(6)
    results = [None] * 6
    errors = {}

    def worker(index):
        try:
            barrier.wait(timeout=20)
            response = V.submit_claim(clients[index], claims[index]["id"])
            try:
                body = response.json()
            except ValueError:
                body = {"_raw": response.text[:500]}
            results[index] = {"status": response.status_code, "body": body}
        except Exception as exc:  # noqa: BLE001 - recorded and asserted below
            errors[index] = repr(exc)

    threads = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=80)
    assert all(not thread.is_alive() for thread in threads), (
        f"pressure submit threads did not finish: results={results!r}, errors={errors!r}"
    )
    assert not errors, f"HTTP errors during pressure submits: {errors!r}"
    assert all(result is not None for result in results), f"missing results: {results!r}"

    statuses = [result["status"] for result in results]
    assert Counter(statuses) == Counter({200: 3, 409: 3}), (
        f"expected exactly 3x200 and 3x409, got statuses={statuses!r}, results={results!r}"
    )
    for result in results:
        if result["status"] == 409:
            assert result["body"].get("error") == "quota_exceeded", result
        else:
            assert result["body"].get("status") == "submitted", result

    rows = V.db_query(
        "SELECT * FROM claims_claim WHERE batch_id = %s ORDER BY id", (batch_id,)
    )
    by_id = {row["id"]: row for row in rows}
    submitted_ids = [row["id"] for row in rows if row["status"] == "submitted"]
    draft_ids = [row["id"] for row in rows if row["status"] == "draft"]
    assert len(submitted_ids) == 3 and len(draft_ids) == 3, (
        f"unexpected statuses: {[(row['id'], row['status']) for row in rows]}"
    )
    for claim_id in submitted_ids:
        assert by_id[claim_id].get("version") == 2
        entries = V.db_ledger(claim_id)
        assert len(entries) == 1 and entries[0]["kind"] == "reserve", entries
        assert V.cents_of(entries[0]["amount"]) == -1000
    for claim_id in draft_ids:
        assert by_id[claim_id].get("version") == 1
        assert V.db_ledger(claim_id) == []

    occupied = V.cents_of(
        V.db_scalar(
            "SELECT COALESCE(SUM(amount), 0) FROM claims_claim "
            "WHERE batch_id = %s AND status IN ('submitted', 'approved', 'paid')",
            (batch_id,),
        )
    )
    assert occupied == 3000, f"occupied total {occupied} cents != 3000"
    ledger_sum = V.cents_of(
        V.db_scalar(
            "SELECT COALESCE(SUM(amount), 0) FROM claims_ledgerentry WHERE batch_id = %s",
            (batch_id,),
        )
    )
    assert ledger_sum == -3000, f"ledger sum {ledger_sum} cents != -3000"
    assert V.db_scalar(
        "SELECT count(*) FROM claims_ledgerentry WHERE batch_id = %s", (batch_id,)
    ) == 3

    entry = V.batch_entry(dana, batch_id)
    assert entry["used_cents"] == 3000
    assert entry["remaining_cents"] == 0
    assert entry["used_cents"] == occupied
