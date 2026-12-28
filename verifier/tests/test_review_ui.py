"""Browser page interaction tests (Playwright + real Chromium HTTP browser)."""

import os
import re
import time
import uuid
from urllib.parse import urlparse

import pytest

import support as V


VIEWPORTS = [
    pytest.param((1280, 800), id="desktop-1280x800"),
    pytest.param((390, 844), id="mobile-390x844"),
]


def _wait_visible(locator, page, timeout_ms=10000):
    deadline = time.monotonic() + timeout_ms / 1000.0
    while time.monotonic() < deadline:
        count = locator.count()
        for index in range(count):
            candidate = locator.nth(index)
            try:
                if candidate.is_visible():
                    return candidate
            except Exception:  # DOM changed while iterating; retry
                break
        page.wait_for_timeout(100)
    return None


@pytest.mark.parametrize("viewport", VIEWPORTS)
def test_stale_review_page_shows_conflict_and_preserves_note_focus(
    mara, dana, make_batch, viewport
):
    from playwright.sync_api import sync_playwright

    width, height = viewport
    batch_id = make_batch(quota_cents=10000)
    claim = V.create_claim_ok(
        dana, batch_id, unit_price="10.000", quantity=1,
        animal_name="UI Conflict " + uuid.uuid4().hex[:8],
    )
    claim_id = claim["id"]
    submit = V.submit_claim(dana, claim_id)
    assert submit.status_code == 200, submit.text[:500]

    current = V.get_claim_ok(mara, claim_id)
    assert current["status"] == "submitted"
    old_version = current["version"]
    old_note = "需补充免疫记录-" + uuid.uuid4().hex[:12]
    concurrent_note = "另一位审核员已驳回"

    launch_kwargs = {"headless": True}
    executable = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
    if executable:
        launch_kwargs["executable_path"] = executable

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(**launch_kwargs)
        except Exception as exc:  # noqa: BLE001
            pytest.fail(f"Playwright Chromium could not be launched: {exc}")
        context = None
        try:
            context = browser.new_context(viewport={"width": width, "height": height})
            page = context.new_page()
            page.set_default_timeout(15000)

            # Real browser login as reviewer mara.
            page.goto(V.BASE_URL + "/accounts/login/", wait_until="domcontentloaded")
            page.fill('input[name="username"]', "mara")
            page.fill('input[name="password"]', "mendpaw-demo")
            page.locator('button[type="submit"], input[type="submit"]').first.click()
            page.wait_for_load_state("load")
            page.goto(V.BASE_URL + "/review/", wait_until="domcontentloaded")
            assert "/accounts/login/" not in page.url, "browser login did not succeed"

            note_locator = page.locator(f"#review-note-{claim_id}")
            note_locator.wait_for(state="visible", timeout=15000)
            form = note_locator.locator("xpath=ancestor::form[1]")
            version_input = form.locator('input[name="version"]')
            initial_version_value = (
                version_input.input_value() if version_input.count() == 1 else None
            )
            approve_button = form.locator('[name="decision"][value="approved"]')
            reject_button = form.locator('[name="decision"][value="rejected"]')
            assert approve_button.count() == 1, "review form needs exactly one approve button"
            assert reject_button.count() == 1, "review form needs exactly one reject button"
            assert note_locator.get_attribute("name") == "note"

            # Type into the old page, then let an independent reviewer session
            # reject the claim while this page is still open.
            note_locator.fill(old_note)
            api_response = V.review_claim(
                mara, claim_id, "rejected", old_version, note=concurrent_note
            )
            assert api_response.status_code == 200, api_response.text[:500]
            rejected = api_response.json()
            assert rejected["status"] == "rejected"
            assert rejected["review_note"] == concurrent_note
            concurrent_version = rejected["version"]

            # Submit the now-stale old page with the approve decision.
            with page.expect_response(
                lambda response: (
                    response.request.method == "POST"
                    and urlparse(response.url).path == f"/review/{claim_id}/"
                ),
                timeout=20000,
            ) as response_info:
                approve_button.first.click()
            response = response_info.value
            assert response.status == 409, (
                f"stale review form POST must return HTTP 409, got {response.status}"
            )
            page.wait_for_load_state("load")

            # The original form must have carried the then-current version.
            assert initial_version_value == str(old_version), (
                "review form must carry the current claim version in hidden input "
                f'name="version"; expected {old_version}, got {initial_version_value!r}'
            )

            notice = _wait_visible(page.locator("[data-conflict-notice]"), page, timeout_ms=10000)
            assert notice is not None, "[data-conflict-notice] is missing or not visible"
            assert (notice.get_attribute("role") or "").strip() == "alert", (
                "conflict notice must have role=alert"
            )
            notice_text = "".join(notice.inner_text().split())
            assert "审核冲突" in notice_text, f"conflict notice text missing 审核冲突: {notice_text!r}"
            assert "已被其他人更新" in notice_text, (
                f"conflict notice text missing 已被其他人更新: {notice_text!r}"
            )

            status_element = _wait_visible(
                page.locator(f'[data-claim-status="{claim_id}"]'), page, timeout_ms=10000
            )
            assert status_element is not None, "conflict page does not show the claim status"
            assert status_element.inner_text().strip() == "rejected", (
                f"conflict page status must be rejected, got "
                f"{status_element.inner_text().strip()!r}"
            )

            note_after = page.locator(f"#review-note-{claim_id}")
            assert note_after.count() == 1, "conflict page must contain the review note once"
            assert note_after.input_value() == old_note, (
                "conflict page did not preserve the user's submitted note verbatim"
            )

            # Keyboard focus must return to the note in the freshly rendered page.
            try:
                page.wait_for_function(
                    "(id) => document.activeElement && document.activeElement.id === id",
                    arg=f"review-note-{claim_id}",
                    timeout=5000,
                )
            except Exception:  # noqa: BLE001 - asserted explicitly below
                pass
            active_id = page.evaluate(
                "() => document.activeElement ? document.activeElement.id : null"
            )
            assert active_id == f"review-note-{claim_id}", (
                f"document.activeElement.id should be review-note-{claim_id}, got {active_id!r}"
            )

            # Both elements must be usable/visible at this viewport size.
            for locator, label in ((notice, "conflict notice"), (note_after, "review note")):
                locator.scroll_into_view_if_needed()
                box = locator.bounding_box()
                assert box is not None, f"{label} has no layout box"
                assert box["width"] > 0 and box["height"] > 0, f"{label} has zero size: {box}"
                assert box["x"] >= -0.5 and box["x"] + box["width"] <= width + 0.5, (
                    f"{label} overflows viewport horizontally at width {width}: {box}"
                )
                assert box["y"] >= -0.5 and box["y"] + box["height"] <= height + 0.5, (
                    f"{label} is not visible inside viewport {width}x{height} after scrolling: {box}"
                )

            active_id = page.evaluate(
                "() => document.activeElement ? document.activeElement.id : null"
            )
            assert active_id == f"review-note-{claim_id}", (
                "scrolling must not steal keyboard focus from the review note"
            )

            # Give any prohibited client-side auto-replay a chance to happen.
            page.wait_for_timeout(700)
        finally:
            if context is not None:
                try:
                    context.close()
                except Exception:  # noqa: BLE001
                    pass
            try:
                browser.close()
            except Exception:  # noqa: BLE001
                pass

    # No automatic replay/overwrite: API and database still show the other
    # reviewer's rejection and its version.
    after = V.get_claim_ok(mara, claim_id)
    assert after["status"] == "rejected", after
    assert after["version"] == concurrent_version, after
    assert after["review_note"] == concurrent_note, after
    db_row = V.db_claim(claim_id)
    assert db_row["status"] == "rejected", db_row
    assert db_row.get("version") == concurrent_version, db_row
    assert db_row["review_note"] == concurrent_note, db_row
    entries = V.db_ledger(claim_id)
    assert [e["kind"] for e in entries].count("reserve") == 1, entries
    assert [e["kind"] for e in entries].count("release") == 1, entries
    assert sum(V.cents_of(e["amount"]) for e in entries) == 0
