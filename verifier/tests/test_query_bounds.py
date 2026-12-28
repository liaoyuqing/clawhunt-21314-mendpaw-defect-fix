"""SQL query-count bounds via the public Django URL router and test client.

The test imports the target Django project in-process (DJANGO_SETTINGS_MODULE
=mendpaw.settings), logs in the reviewer with django.test.Client.force_login,
and counts the SQL issued by the real HTTP view.  No private helper, service,
model method or implementation module is imported.
"""

import os
import sys
from pathlib import Path

import pytest

import support as V


@pytest.fixture(scope="module")
def django_ready():
    app = str(Path(V.TARGET_APP))
    if app not in sys.path:
        sys.path.insert(0, app)
    # Make the in-process Django settings point at the same database as the
    # out-of-process HTTP tests.
    os.environ["DB_HOST"] = V.DB_HOST
    os.environ["DB_PORT"] = V.DB_PORT
    os.environ["DB_NAME"] = V.DB_NAME
    os.environ["DB_USER"] = V.DB_USER
    os.environ["DB_PASSWORD"] = V.DB_PASSWORD
    os.environ["DJANGO_SETTINGS_MODULE"] = "mendpaw.settings"
    os.environ["DJANGO_ALLOWED_HOSTS"] = "testserver,web,verifier"
    import django

    django.setup()
    yield


def _logged_in_test_client(username):
    from django.contrib.auth import get_user_model
    from django.test import Client

    user = get_user_model().objects.get(username=username)
    client = Client()
    client.force_login(user)  # session construction happens before capture
    return client


@pytest.mark.usefixtures("django_ready")
def test_claims_list_paginates_and_uses_bounded_sql(dana, mara, make_batch):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    batch_id = make_batch(quota_cents=100000)
    created = []
    for index in range(7):
        claim = V.create_claim_ok(
            dana, batch_id, animal_name=f"Query list {index}", unit_price="1.000"
        )
        created.append(claim["id"])
    assert V.submit_claim(dana, created[0]).status_code == 200

    total = V.db_scalar("SELECT count(*) FROM claims_claim")
    client = _logged_in_test_client("mara")
    with CaptureQueriesContext(connection) as captured:
        response = client.get("/api/claims/?page=1&page_size=5")
    sql_count = len(captured.captured_queries)
    sql_statements = [entry["sql"] for entry in captured.captured_queries]

    issues = []
    data = None
    if response.status_code != 200:
        issues.append(f"expected HTTP 200, got {response.status_code}: {response.content[:300]!r}")
    else:
        try:
            data = response.json()
        except ValueError as exc:
            issues.append(f"response is not JSON: {exc}: {response.content[:300]!r}")

    if isinstance(data, dict):
        if data.get("page") != 1:
            issues.append(f"page expected 1, got {data.get('page')!r}")
        if data.get("page_size") != 5:
            issues.append(f"page_size expected 5, got {data.get('page_size')!r}")
        if data.get("count") != total:
            issues.append(f"count expected DB total {total}, got {data.get('count')!r}")
        results = data.get("results")
        if not isinstance(results, list):
            issues.append(f"results is not a list: {results!r}")
        else:
            expected_len = min(5, total)
            if len(results) != expected_len:
                issues.append(
                    f"page=1&page_size=5 expected {expected_len} results, got {len(results)}"
                )
            ids = [item.get("id") for item in results]
            if ids != sorted(ids):
                issues.append(f"results are not ordered by id ascending: {ids!r}")
            if len(ids) != len(set(ids)):
                issues.append(f"results contain duplicate ids: {ids!r}")
            for item in results:
                missing = V.REQUIRED_CLAIM_FIELDS - set(item)
                if missing:
                    issues.append(f"claim {item.get('id')} missing fields: {sorted(missing)}")
                    break
    elif data is not None:
        issues.append(f"response JSON is not an object: {data!r}")

    if sql_count > 10:
        issues.append(f"GET /api/claims/?page=1&page_size=5 issued {sql_count} SQL queries (limit 10)")

    assert not issues, (
        "\n".join(issues)
        + f"\nCaptured SQL ({sql_count}):\n"
        + "\n".join(f"  {index + 1}. {statement[:260]}" for index, statement in enumerate(sql_statements[:20]))
    )


@pytest.mark.usefixtures("django_ready")
def test_batches_list_uses_bounded_sql_and_consistent_totals(dana, mara, make_batch):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    batch_id = make_batch(quota_cents=5000)
    claim = V.create_claim_ok(
        dana, batch_id, animal_name="Query batch used", unit_price="6.000"
    )
    assert V.submit_claim(dana, claim["id"]).status_code == 200

    db_batches = V.db_query(
        "SELECT id, code, name, quota_cents, is_active FROM claims_batch ORDER BY id"
    )
    db_by_id = {row["id"]: row for row in db_batches}
    db_used_rows = V.db_query(
        "SELECT batch_id, COALESCE(SUM(amount), 0) AS total FROM claims_claim "
        "WHERE status IN ('submitted', 'approved', 'paid') GROUP BY batch_id"
    )
    db_used = {row["batch_id"]: V.cents_of(row["total"]) for row in db_used_rows}

    client = _logged_in_test_client("mara")
    with CaptureQueriesContext(connection) as captured:
        response = client.get("/api/batches/")
    sql_count = len(captured.captured_queries)
    sql_statements = [entry["sql"] for entry in captured.captured_queries]

    issues = []
    data = None
    if response.status_code != 200:
        issues.append(f"expected HTTP 200, got {response.status_code}: {response.content[:300]!r}")
    else:
        try:
            data = response.json()
        except ValueError as exc:
            issues.append(f"response is not JSON: {exc}: {response.content[:300]!r}")

    if isinstance(data, dict):
        results = data.get("results")
        if not isinstance(results, list):
            issues.append(f"results is not a list: {results!r}")
        else:
            ids = [item.get("id") for item in results]
            if ids != sorted(ids):
                issues.append(f"results are not ordered by id ascending: {ids!r}")
            if set(ids) != set(db_by_id):
                issues.append(
                    f"batch ids mismatch: API-only={sorted(set(ids) - set(db_by_id))}, "
                    f"DB-only={sorted(set(db_by_id) - set(ids))}"
                )
            if len(ids) != len(db_by_id):
                issues.append(f"expected {len(db_by_id)} batch rows, got {len(ids)}")
            for item in results:
                missing = {
                    "id", "code", "name", "quota_cents", "used_cents",
                    "remaining_cents", "is_active",
                } - set(item)
                if missing:
                    issues.append(f"batch {item.get('id')} missing fields: {sorted(missing)}")
                    continue
                row = db_by_id.get(item["id"])
                if row is None:
                    continue
                expected_used = db_used.get(item["id"], 0)
                if item.get("used_cents") != expected_used:
                    issues.append(
                        f"batch {item['id']}: used_cents {item.get('used_cents')!r} != DB {expected_used}"
                    )
                if item.get("remaining_cents") != max(row["quota_cents"] - expected_used, 0):
                    issues.append(
                        f"batch {item['id']}: remaining_cents {item.get('remaining_cents')!r} inconsistent"
                    )
                if item.get("quota_cents") != row["quota_cents"]:
                    issues.append(f"batch {item['id']}: quota_cents mismatch")
                if item.get("code") != row["code"] or item.get("name") != row["name"]:
                    issues.append(f"batch {item['id']}: code/name mismatch")
                if bool(item.get("is_active")) != bool(row["is_active"]):
                    issues.append(f"batch {item['id']}: is_active mismatch")
            our = next((item for item in results if item.get("id") == batch_id), None)
            if our is None:
                issues.append(f"temporary batch {batch_id} missing from /api/batches/")
            elif our.get("used_cents") != 600 or our.get("remaining_cents") != 4400:
                issues.append(
                    f"temporary batch expected used=600/remaining=4400, got "
                    f"{our.get('used_cents')}/{our.get('remaining_cents')}"
                )
    elif data is not None:
        issues.append(f"response JSON is not an object: {data!r}")

    if sql_count > 6:
        issues.append(f"GET /api/batches/ issued {sql_count} SQL queries (limit 6)")

    assert not issues, (
        "\n".join(issues)
        + f"\nCaptured SQL ({sql_count}):\n"
        + "\n".join(f"  {index + 1}. {statement[:260]}" for index, statement in enumerate(sql_statements[:20]))
    )
