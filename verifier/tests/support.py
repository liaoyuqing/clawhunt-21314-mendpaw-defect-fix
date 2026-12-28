"""Shared black-box helpers for the MendPaw verifier.

Only public HTTP endpoints, PostgreSQL state and public Django entry points
(manage.py, URL router, django.test.Client) are used.  Private implementation
modules such as claims.money or claims.services are never imported here.
"""

import csv
import io
import json
import os
import subprocess
import sys
import uuid
from decimal import Decimal, ROUND_HALF_UP

import psycopg
import requests
from psycopg.rows import dict_row


BASE_URL = os.environ.get("BASE_URL", "http://web:8000").rstrip("/")
DB_HOST = os.environ.get("DB_HOST", "db")
DB_PORT = os.environ.get("DB_PORT", "5432")
DB_NAME = os.environ.get("DB_NAME", "mendpaw")
DB_USER = os.environ.get("DB_USER", "mendpaw")
DB_PASSWORD = os.environ.get("DB_PASSWORD", "")
DB_ADMIN_NAME = os.environ.get("DB_ADMIN_NAME", "postgres")
TARGET_APP = os.environ.get("TARGET_APP", "/app")
TARGET_PYTHON = os.environ.get("TARGET_PYTHON", sys.executable)
DEMO_PASSWORD = "mendpaw-demo"

REQUIRED_CLAIM_FIELDS = {
    "id", "clinic", "batch_id", "batch_code", "animal_name", "note",
    "quantity", "unit_price", "amount_cents", "status", "version",
    "review_note", "created_at", "updated_at",
}
CSV_HEADER = [
    "id", "clinic_slug", "batch_code", "animal_name", "quantity",
    "unit_price", "amount_cents", "status",
]


# ---------------------------------------------------------------------------
# PostgreSQL helpers
# ---------------------------------------------------------------------------

def db_connect(dbname=None, autocommit=False, row_factory=dict_row, connect_timeout=10):
    kwargs = {
        "host": DB_HOST,
        "port": DB_PORT,
        "dbname": dbname or DB_NAME,
        "user": DB_USER,
        "connect_timeout": connect_timeout,
        "autocommit": autocommit,
    }
    if DB_PASSWORD:
        kwargs["password"] = DB_PASSWORD
    return psycopg.connect(row_factory=row_factory, **kwargs)


def db_query(sql, params=(), dbname=None, row_factory=dict_row):
    conn = db_connect(dbname=dbname, row_factory=row_factory)
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall() if cur.description is not None else []
        conn.commit()
        return rows
    finally:
        conn.close()


def db_one(sql, params=(), dbname=None):
    rows = db_query(sql, params, dbname=dbname)
    return rows[0] if rows else None


def db_scalar(sql, params=(), dbname=None):
    rows = db_query(sql, params, dbname=dbname, row_factory=None)
    if not rows:
        return None
    return rows[0][0]


def db_claim(claim_id):
    return db_one("SELECT * FROM claims_claim WHERE id = %s", (claim_id,))


def db_ledger(claim_id):
    return db_query(
        "SELECT * FROM claims_ledgerentry WHERE claim_id = %s ORDER BY id",
        (claim_id,),
    )


def db_batch(batch_id):
    return db_one("SELECT * FROM claims_batch WHERE id = %s", (batch_id,))


def cents_of(value):
    """Convert an API/DB amount (Decimal, float or numeric string) to integer cents."""
    if value is None:
        return 0
    decimal_value = value if isinstance(value, Decimal) else Decimal(str(value))
    return int((decimal_value * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def new_verify_code(prefix="VER"):
    return f"{prefix}-{uuid.uuid4().hex[:20].upper()}"


# ---------------------------------------------------------------------------
# HTTP helpers (real Django sessions + CSRF)
# ---------------------------------------------------------------------------

class ApiClient:
    """One independent requests.Session logged in through /accounts/login/."""

    def __init__(self, base_url=None, timeout=30):
        self.base_url = (base_url or BASE_URL).rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()
        self.csrf = None
        self.me = None

    def url(self, path):
        return self.base_url + path

    def login(self, username, credential=DEMO_PASSWORD):
        login_url = self.url("/accounts/login/")
        response = self.session.get(login_url, timeout=self.timeout)
        if response.status_code != 200:
            raise AssertionError(
                f"GET /accounts/login/ returned HTTP {response.status_code}: {response.text[:300]}"
            )
        token = self.session.cookies.get("csrftoken")
        if not token:
            import re
            match = re.search(r'name=["\']csrfmiddlewaretoken["\'] value=["\']([^"\']+)["\']', response.text)
            token = match.group(1) if match else None
        if not token:
            raise AssertionError("No CSRF token available on the login page")
        response = self.session.post(
            login_url,
            data={
                "username": username,
                "password": credential,
                "csrfmiddlewaretoken": token,
            },
            headers={"Referer": login_url, "Origin": self.base_url},
            allow_redirects=False,
            timeout=self.timeout,
        )
        if response.status_code not in (301, 302, 303):
            raise AssertionError(
                f"Login failed for {username}: HTTP {response.status_code} {response.text[:300]}"
            )
        response = self.session.get(self.url("/api/me/"), timeout=self.timeout)
        if response.status_code != 200:
            raise AssertionError(
                f"Login did not establish a session for {username}: "
                f"/api/me/ -> HTTP {response.status_code} {response.text[:300]}"
            )
        self.me = response.json()
        self.csrf = self.me.get("csrf_token") or self.session.cookies.get("csrftoken")
        if not self.csrf:
            raise AssertionError(f"/api/me/ did not expose a CSRF token for {username}")
        return self

    def get(self, path, **kwargs):
        kwargs.setdefault("timeout", self.timeout)
        return self.session.get(self.url(path), **kwargs)

    def post_json(self, path, payload=None, **kwargs):
        headers = dict(kwargs.pop("headers", {}))
        headers.setdefault("X-CSRFToken", self.csrf or "")
        headers.setdefault("Content-Type", "application/json")
        headers.setdefault("Referer", self.url(path))
        kwargs.setdefault("timeout", self.timeout)
        body = json.dumps({} if payload is None else payload, ensure_ascii=False)
        return self.session.post(
            self.url(path), data=body.encode("utf-8"), headers=headers, **kwargs
        )

    def post_empty(self, path, **kwargs):
        headers = dict(kwargs.pop("headers", {}))
        headers.setdefault("X-CSRFToken", self.csrf or "")
        headers.setdefault("Referer", self.url(path))
        kwargs.setdefault("timeout", self.timeout)
        return self.session.post(self.url(path), headers=headers, **kwargs)


def new_client(username=None):
    client = ApiClient()
    if username is not None:
        client.login(username)
    return client


def create_claim(client, batch_id, animal_name=None, quantity=1, unit_price="10.000", note=""):
    if animal_name is None:
        animal_name = "Verify " + uuid.uuid4().hex[:10]
    return client.post_json(
        "/api/claims/",
        {
            "batch_id": batch_id,
            "animal_name": animal_name,
            "note": note,
            "quantity": quantity,
            "unit_price": unit_price,
        },
    )


def create_claim_ok(client, batch_id, **kwargs):
    response = create_claim(client, batch_id, **kwargs)
    assert response.status_code == 201, (
        f"POST /api/claims/ expected 201, got HTTP {response.status_code}: {response.text[:500]}"
    )
    return response.json()


def get_claim(client, claim_id):
    return client.get(f"/api/claims/{claim_id}/")


def get_claim_ok(client, claim_id):
    response = get_claim(client, claim_id)
    assert response.status_code == 200, (
        f"GET /api/claims/{claim_id}/ expected 200, got HTTP {response.status_code}: {response.text[:500]}"
    )
    return response.json()


def submit_claim(client, claim_id):
    return client.post_empty(f"/api/claims/{claim_id}/submit/")


def cancel_claim(client, claim_id):
    return client.post_empty(f"/api/claims/{claim_id}/cancel/")


def review_claim(client, claim_id, decision, version, note=""):
    return client.post_json(
        f"/api/claims/{claim_id}/review/",
        {"decision": decision, "version": version, "note": note},
    )


def pay_claim(client, claim_id, version):
    return client.post_json(f"/api/claims/{claim_id}/pay/", {"version": version})


def submit_ok(client, claim_id):
    response = submit_claim(client, claim_id)
    assert response.status_code == 200, (
        f"POST /api/claims/{claim_id}/submit/ expected 200, got HTTP "
        f"{response.status_code}: {response.text[:500]}"
    )
    return response.json()


def review_ok(client, claim_id, decision, version=None, note=""):
    if version is None:
        version = get_claim_ok(client, claim_id)["version"]
    response = review_claim(client, claim_id, decision, version, note=note)
    assert response.status_code == 200, (
        f"POST /api/claims/{claim_id}/review/ expected 200, got HTTP "
        f"{response.status_code}: {response.text[:500]}"
    )
    return response.json()


def pay_ok(client, claim_id, version=None):
    if version is None:
        version = get_claim_ok(client, claim_id)["version"]
    response = pay_claim(client, claim_id, version)
    assert response.status_code == 200, (
        f"POST /api/claims/{claim_id}/pay/ expected 200, got HTTP "
        f"{response.status_code}: {response.text[:500]}"
    )
    return response.json()


def cancel_ok(client, claim_id):
    response = cancel_claim(client, claim_id)
    assert response.status_code == 200, (
        f"POST /api/claims/{claim_id}/cancel/ expected 200, got HTTP "
        f"{response.status_code}: {response.text[:500]}"
    )
    return response.json()


def collect_claims(client, page_size=50):
    """Collect all visible claims, tolerating both paginated and legacy responses."""
    out = []
    seen = set()
    page = 1
    while page <= 100:
        response = client.get(f"/api/claims/?page={page}&page_size={page_size}")
        if response.status_code != 200:
            raise AssertionError(
                f"GET /api/claims/ page={page} expected 200, got HTTP "
                f"{response.status_code}: {response.text[:500]}"
            )
        data = response.json()
        results = data.get("results")
        if not isinstance(results, list):
            raise AssertionError(f"GET /api/claims/ has no results list: {data!r}"[:500])
        new_ids = 0
        for item in results:
            claim_id = item.get("id")
            if claim_id not in seen:
                seen.add(claim_id)
                out.append(item)
                new_ids += 1
        if not results or new_ids == 0:
            break
        count = data.get("count")
        if isinstance(count, int) and len(out) >= count:
            break
        if len(results) < page_size:
            break
        page += 1
    return out


def batch_entry(client, batch_id):
    response = client.get("/api/batches/")
    assert response.status_code == 200, (
        f"GET /api/batches/ expected 200, got HTTP {response.status_code}: {response.text[:500]}"
    )
    data = response.json()
    for row in data.get("results", []):
        if row.get("id") == batch_id:
            return row
    raise AssertionError(f"Batch {batch_id} is missing from GET /api/batches/: {data!r}"[:1000])


def parse_csv_response(response):
    text = response.content.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    assert rows, "CSV response is empty"
    return rows[0], rows[1:]


def ledger_entries(client, batch_id=None):
    path = "/api/ledger/"
    if batch_id is not None:
        path += f"?batch_id={batch_id}"
    response = client.get(path)
    assert response.status_code == 200, (
        f"GET {path} expected 200, got HTTP {response.status_code}: {response.text[:500]}"
    )
    return response.json().get("results", [])


# ---------------------------------------------------------------------------
# manage.py subprocess helper (used by the migration test)
# ---------------------------------------------------------------------------

def run_manage(args, dbname, timeout=180):
    env = os.environ.copy()
    env.update({
        "DB_HOST": DB_HOST,
        "DB_PORT": DB_PORT,
        "DB_USER": DB_USER,
        "DB_PASSWORD": DB_PASSWORD,
        "DB_NAME": dbname,
        "DJANGO_SETTINGS_MODULE": "mendpaw.settings",
        "PYTHONDONTWRITEBYTECODE": "1",
    })
    app = str(TARGET_APP)
    env["PYTHONPATH"] = app + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return subprocess.run(
        [TARGET_PYTHON, "manage.py", *args],
        cwd=app,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
