"""Fixture-based regression: image failures must never hide verified metrics."""
import json
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import expect, sync_playwright
from browser_qa import RESULTS, LANDCOVER, PNG


def main():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(chromium_sandbox=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
        errors, requests, held = [], [], []
        state = {"fail": True, "empty": 0, "one": False, "hold": False}
        page.on("pageerror", lambda error: errors.append(str(error)))
        def api(route):
            req = route.request
            headers = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "content-type", "Access-Control-Expose-Headers": "X-SatQuery-Provenance", "X-SatQuery-Provenance": json.dumps(RESULTS["optical"]["provenance"])}
            if req.method == "OPTIONS":
                route.fulfill(status=204, headers=headers)
                return
            path = urlparse(req.url).path
            body = req.post_data_json if "json" in req.headers.get("content-type", "") else {}
            requests.append((path, body))
            if path.endswith("/search"):
                payload = [] if state["empty"] else [RESULTS["optical"]["scene"]]
                state["empty"] = max(0, state["empty"] - 1)
            elif path.endswith("/image") or path.endswith("/sar-image"):
                if state["hold"]:
                    held.append((route, headers))
                    return
                fail = state["fail"] and (not state["one"] or body["scene_id"] == RESULTS["change"]["before_scene"]["id"])
                route.fulfill(status=502 if fail else 200, content_type="image/png", body=PNG, headers=headers)
                return
            elif path.endswith("/plan"):
                payload = {"mode": "current", "index": "ndvi", "before_year": None, "after_year": None, "model": "fixture", "privacy": {"processed_locally": True, "redacted_categories": []}}
            elif path.endswith("/question"):
                payload = RESULTS["optical"]
            elif path.endswith("/change"):
                payload = RESULTS["change"]
            elif path.endswith("/sar"):
                payload = RESULTS["sar"]
            elif path.endswith("/landcover") or "/uploads/" in path:
                payload = LANDCOVER
            elif path.endswith("/history"):
                route.fulfill(status=503, json={"detail": "Optional history unavailable"}, headers=headers)
                return
            else:
                raise AssertionError(path)
            route.fulfill(json=payload, headers=headers)
        page.route("**/api/**", api)
        routes = [("/analysis", "Analyze real satellite scene", 2), ("/change", "", 1), ("/radar", "", 1), ("/landcover", "", 0), ("/uploads", "", 0), ("/query", "Send query", 2)]
        for path, action, failure_count in routes:
            page.goto("http://localhost:3000" + path)
            page.wait_for_timeout(750)  # Allow client hydration before selecting a file.
            state.update(fail=True, one=path == "/change", empty=2 if path == "/analysis" else 0, hold=path == "/analysis")
            if path == "/uploads":
                page.locator('#geotiff-file').set_input_files({"name": "fixture.tif", "mimeType": "image/tiff", "buffer": b"fixture"})
            else:
                location = page.get_by_label("Search worldwide locations")
                page.locator("datalist option").first.wait_for(state="attached")
                location.fill("Paris, France — city")
                location.press("Enter")
                if action:
                    page.get_by_role("button", name=action, exact=True).click()
                else:
                    page.locator('.run-button').click()
            expect(page.locator(".answer-card h2")).to_be_visible(timeout=15000)
            page.get_by_role('button', name='Graphs', exact=True).click()
            expect(page.locator('.recharts-wrapper').first).to_be_visible()
            expect(page.locator('.result-image')).to_have_count(0)
            page.get_by_role('button', name='Images', exact=True).click()
            expect(page.locator('.recharts-wrapper')).to_have_count(0)
            page.get_by_role('button', name='Images and graphs', exact=True).click()
            expect(page.locator(".recharts-wrapper").first).to_be_visible()
            if path == "/analysis":
                expect(page.locator(".chart-section")).to_contain_text("Observed Index Quantiles")
                expect(page.locator(".chart-section")).to_contain_text("Measured Index Values (dimensionless)")
            if path == "/change":
                expect(page.locator(".chart-section")).to_contain_text("Before vs. After Index Mean")
                expect(page.locator(".chart-section")).to_contain_text("Changed Surface Area (km²)")
            if path == "/uploads":
                expect(page.locator(".chart-section")).to_contain_text("Upload area unavailable")
                assert "25.0 km²" not in page.locator(".chart-section").inner_text()
            if state["hold"]:
                # Verified charts must appear while raster requests remain unresolved.
                expect(page.locator(".image-failure").first).to_contain_text("Loading raster")
                page.wait_for_timeout(200)
                assert len(held) == 2
                page.get_by_role('navigation', name='Project modules').locator('a[href="/reports"]').click()
                expect(page.get_by_role('heading', name='Reports & Evidence')).to_be_visible()
                expect(page.get_by_role('button', name='Waiting for image results…')).to_be_disabled()
                state["hold"] = False
                for route, headers in held:
                    route.fulfill(status=502, content_type="image/png", body=PNG, headers=headers)
                held.clear()
            expect(page.locator(".api-error")).to_have_count(0)
            expect(page.locator(".image-failure")).to_have_count(failure_count)
            if path == "/analysis":
                searches = [body for endpoint, body in requests if endpoint.endswith("/search")]
                assert len(searches) == 3 and searches[1]["max_cloud_cover"] == 50
                assert searches[2]["date_from"] < searches[0]["date_from"]
            if path == "/change":
                expect(page.locator(".result-image img")).to_have_count(1)
            state["fail"] = False
            for _ in range(failure_count):
                page.get_by_role("button", name="Retry Image", exact=True).first.click()
            expect(page.locator(".result-image img")).to_have_count(1 if path == "/radar" else 2)
            page.wait_for_function("Array.from(document.querySelectorAll('.result-image img')).every(i => i.complete && i.naturalWidth > 0)")
            assert page.locator(".result-image").first.evaluate("e => getComputedStyle(e).backgroundColor") == "rgb(9, 13, 22)"
            assert page.locator(".result-image img").first.evaluate("e => getComputedStyle(e).objectFit") == "contain"
            assert page.locator(".result-image").first.evaluate("e => getComputedStyle(e).aspectRatio") == "1 / 1"
            page.locator(".evidence-image-trigger").first.click()
            expect(page.get_by_role("dialog")).to_be_visible()
            page.get_by_role("button", name="Zoom in", exact=True).click()
            expect(page.get_by_role("dialog")).to_contain_text("150%")
            viewport = page.locator(".lightbox-viewport")
            viewport.press("ArrowRight")
            assert "-30px" in viewport.locator("img").get_attribute("style")
            page.get_by_role("button", name="Reset", exact=True).click()
            expect(page.get_by_role("dialog")).to_contain_text("100%")
            with page.expect_download() as download:
                page.get_by_role("link", name="Download original PNG").click()
            assert Path(download.value.path()).read_bytes() == PNG
            page.keyboard.press("Escape")
            expect(page.get_by_role("dialog")).to_have_count(0)
            if path == "/query":
                page.goto("http://localhost:3000/query")
                page.locator("datalist option").first.wait_for(state="attached")
                page.get_by_label("Search worldwide locations").fill("Paris, France — city")
                page.get_by_label("Search worldwide locations").press("Enter")
                page.get_by_role("textbox", name="Satellite image question").fill("How green is Ahmedabad?")
                count = len(requests)
                page.get_by_role("button", name="Send query").click()
                expect(page.locator(".api-error")).to_contain_text("Select that location")
                assert len(requests) == count
                page.get_by_role("textbox", name="Satellite image question").fill("How green is Paris?")
                page.get_by_role("button", name="Send query").click()
                expect(page.locator(".answer-card h2")).to_be_visible(timeout=15000)
                assert len(requests) > count
            print(path + " passed", flush=True)
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    main()
