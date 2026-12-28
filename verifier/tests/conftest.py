"""Pytest fixtures and configuration for the black-box MendPaw verifier."""

import os
import sys
from pathlib import Path

import pytest

# Make the helper module importable as a plain top-level module.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import support as V  # noqa: E402


# The in-process Django query-bound test uses mendpaw.settings, which reads
# these variables.  Keep it pointed at exactly the same database as the HTTP
# tests.  setdefault preserves explicit container or local overrides.
os.environ.setdefault("DB_HOST", V.DB_HOST)
os.environ.setdefault("DB_PORT", V.DB_PORT)
os.environ.setdefault("DB_NAME", V.DB_NAME)
os.environ.setdefault("DB_USER", V.DB_USER)
os.environ.setdefault("DB_PASSWORD", V.DB_PASSWORD)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "mendpaw.settings")
os.environ.setdefault(
    "DJANGO_ALLOWED_HOSTS",
    "testserver,web,verifier",
)


@pytest.fixture(scope="session")
def dana():
    return V.ApiClient().login("dana")


@pytest.fixture(scope="session")
def rowan():
    return V.ApiClient().login("rowan")


@pytest.fixture(scope="session")
def mara():
    return V.ApiClient().login("mara")


@pytest.fixture
def make_batch():
    """Create an isolated batch and best-effort clean it up after the test.

    Cleanup is deliberately best-effort: deleting verifier-created rows is not
    part of the application contract and must never turn a passing test into
    an error.  The database intentionally keeps the global seed untouched.
    """
    created = []

    def _make(quota_cents=100000, is_active=True, name="Verifier temporary batch", code=None):
        if code is None:
            code = V.new_verify_code("VER")
        rows = V.db_query(
            "INSERT INTO claims_batch (code, name, quota_cents, is_active) "
            "VALUES (%s, %s, %s, %s) RETURNING id",
            (code, name, quota_cents, is_active),
        )
        batch_id = rows[0]["id"]
        created.append(batch_id)
        return batch_id

    yield _make

    if created:
        try:
            V.db_query(
                "DELETE FROM claims_ledgerentry WHERE batch_id = ANY(%s::bigint[])",
                (created,),
            )
            V.db_query(
                "DELETE FROM claims_claim WHERE batch_id = ANY(%s::bigint[])",
                (created,),
            )
            V.db_query(
                "DELETE FROM claims_batch WHERE id = ANY(%s::bigint[])",
                (created,),
            )
        except Exception:
            # Optional cleanup only; never fail the test because of it.
            pass
