"""Optional browser smoke test: pip install playwright; playwright install chromium.

Set ROWECHO_CHROMIUM to an existing Chromium executable if desired.
Run: python tests/browser_smoke.py
"""
import json
import os
from pathlib import Path
import sys
import threading

# Allow direct execution from a source checkout without a package install.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from rowecho.ui import LocalServer


def main():
    with LocalServer() as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                options = {}
                if os.environ.get("ROWECHO_CHROMIUM"):
                    options["executable_path"] = os.environ["ROWECHO_CHROMIUM"]
                browser = playwright.chromium.launch(**options)
                try:
                    page = browser.new_page(viewport={"width": 1280, "height": 800},
                                            reduced_motion="reduce", accept_downloads=True)
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.goto(server.origin)
                    assert page.locator("#capture").is_disabled()
                    page.locator("#connect").click()
                    page.locator("#error").wait_for(state="visible")
                    assert "isolated local development database" in page.locator("#error").inner_text()
                    page.locator("#demo").click()
                    page.locator("#result").wait_for(state="visible")
                    frame = page.frame_locator("#report-frame")
                    frame.locator("h1").wait_for()
                    assert frame.locator("h1").inner_text() == "Checkout retry"
                    assert "FIXTURE CHECK FAILED" in frame.locator(".check").inner_text()
                    assert frame.locator(".event:visible").count() == 2
                    frame.locator("[data-filter=inserted]").click()
                    assert frame.locator(".event:visible").count() == 1
                    frame.locator("[data-filter=deleted]").click()
                    assert frame.locator("#filter-empty").is_visible()
                    frame.locator(".reset").click()
                    assert frame.locator(".event:visible").count() == 2
                    with page.expect_download() as pending:
                        page.locator("#json-download").click()
                    report = json.loads(pending.value.path().read_text())
                    assert report["demo"] and len(report["events"]) == 2
                    page.set_viewport_size({"width": 390, "height": 844})
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    assert not errors, errors
                    print("Browser demo, errors, disabled state, filtering, JSON download, and mobile width verified.")
                finally:
                    browser.close()
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
