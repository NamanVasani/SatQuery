"""Deterministic late optional-history response after failed change and optical retry."""
import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import Error, expect, sync_playwright
from browser_qa import PNG, RESULTS


def run(output):
    output.mkdir(parents=True, exist_ok=True)
    held, failures, errors, requests, route_calls = [], [], [], [], []
    state = {"fail_images": True}
    with sync_playwright() as p:
        browser = p.chromium.launch(chromium_sandbox=True)
        page = browser.new_page(accept_downloads=True)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("requestfailed", lambda r: failures.append(r.url))
        page.on("request", lambda r: requests.append({"url": r.url, "method": r.method, "body": r.post_data}))
        def api(route):
            req = route.request
            headers = {"Access-Control-Allow-Origin": req.headers.get("origin", "*"),
                       "Access-Control-Allow-Headers": "content-type", "Access-Control-Allow-Methods": "POST, OPTIONS",
                       "Access-Control-Expose-Headers": "X-SatQuery-Provenance",
                       "X-SatQuery-Provenance": json.dumps(RESULTS["optical"]["provenance"])}
            if req.method == "OPTIONS":
                route.fulfill(status=204, headers=headers); return
            path = urlparse(req.url).path
            route_calls.append({"path": path, "method": req.method})
            if path.endswith("/infrastructure/history"):
                held.append((route, headers)); return
            if path.endswith("/satellite/image"):
                route.fulfill(status=502 if state["fail_images"] else 200, content_type="image/png", body=PNG, headers=headers); return
            if path.endswith("/satellite/search"):
                body = [RESULTS["optical"]["scene"]]
            elif path.endswith("/analysis/change"):
                body = RESULTS["change"]
            elif path.endswith("/analysis/question"):
                body = RESULTS["optical"]
            else:
                raise AssertionError(path)
            route.fulfill(content_type="application/json", body=json.dumps(body), headers=headers)
        page.route("**/api/**", api)
        try:
            page.goto("http://localhost:3000/change")
            expect(page.locator("datalist option").first).to_be_attached(timeout=60000)
            location = page.get_by_label("Search worldwide locations")
            location.fill("Ahmedabad, India — city"); location.press("Enter")
            page.get_by_role("button", name=re.compile("^Compare ")).click()
            expect(page.locator(".api-error")).to_contain_text("One or both comparison images", timeout=15000)
            assert held, "History request was not in flight when images failed"
            state["fail_images"] = False
            page.get_by_role("navigation", name="Project modules").locator('a[href="/analysis"]').click()
            page.get_by_role("button", name="Analyze real satellite scene", exact=True).click()
            expect(page.locator(".result-status")).to_be_visible(timeout=15000)
            for route, headers in held:
                try:
                    route.fulfill(status=503, content_type="application/json", body=json.dumps({"detail": "OLD RUN HISTORY FAILURE"}), headers=headers)
                except Error:
                    pass  # Browser already cancelled the obsolete request.
            page.wait_for_timeout(300)
            page.get_by_role("navigation", name="Project modules").locator('a[href="/reports"]').click()
            with page.expect_download() as event:
                page.get_by_role("button", name="Download JSON report").click()
            path = output / "optical-after-failed-change.json"; event.value.save_as(path)
            report = json.loads(path.read_text())
            assert report["query"]["analysis_mode"] == "current"
            assert report["optional_history_error"] is None
            assert report["mapped_infrastructure_history"] is None
            assert any("infrastructure/history" in url for url in failures), "Unfinished history request was not cancelled"
            assert not errors, errors
            page.screenshot(path=str(output / "recovered.png"), full_page=True)
            (output / "result.json").write_text(json.dumps({"status": "passed", "scope": "UI fixtures; late optional-history state isolation", "cancelled": failures, "browser_errors": errors}, indent=2))
        except Exception:
            page.screenshot(path=str(output / "failure.png"), full_page=True)
            (output / "diagnostics.json").write_text(json.dumps({"requests": requests, "route_calls": route_calls, "failed": failures, "errors": errors, "status": page.locator(".run-button").inner_text() if page.locator(".run-button").count() else None}, indent=2))
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    run(parser.parse_args().output)
