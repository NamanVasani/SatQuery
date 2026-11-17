"""Offline browser regression checks. Fixtures test UI behavior, not model accuracy."""
import argparse
import base64
import json
import struct
import zlib
import traceback
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = json.loads((ROOT / "scripts/fixtures/satellite.json").read_text())
RESULTS = {item["mode"]: item["result"] for item in FIXTURES["satellite"]}


def test_png():
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", 32, 32, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress((b"\0" + b"\x60\xaa\x60" * 32) * 32)) + chunk(b"IEND", b"")


PNG = test_png()
URI = "data:image/png;base64," + base64.b64encode(PNG).decode()
LANDCOVER = {"answer": "UI fixture: woodland 100%.", "model": "DeepLabV3+ · LandCover.ai", "model_sha256": "fixture",
             "model_source": "fixture", "source_sha256": "fixture-source", "valid_fraction": 1,
             "classes": [{"id": 2, "label": "woodland", "fraction": 1, "color": "#57ab61"}],
             "preview_png": URI, "mask_png": URI, "scene": RESULTS["optical"]["scene"], "raster": None,
             "provenance": RESULTS["optical"]["provenance"],
             "limitations": ["Experimental model estimate; the Sentinel-2 validation pilot failed."]}
HOSPITAL_NAME = 'Hospital <img src=x onerror="window.__injected=true">'


def verify(page, output, engine):
    requests, errors, tiles = [], [], []
    state = {"plan_error": None, "image_error": False, "upload_error": False, "infrastructure_error": False, "invalid_plan": False, "consent": True}
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("dialog", lambda dialog: dialog.accept() if state["consent"] else dialog.dismiss())
    page.add_init_script("""window.__urls = {created: [], revoked: []};
        const create = URL.createObjectURL.bind(URL), revoke = URL.revokeObjectURL.bind(URL);
        URL.createObjectURL = blob => { const url = create(blob); window.__urls.created.push(url); return url; };
        URL.revokeObjectURL = url => { window.__urls.revoked.push(url); return revoke(url); };""")

    def api(route):
        request = route.request
        headers = {"Access-Control-Allow-Origin": request.headers.get("origin", "*"),
                   "Access-Control-Allow-Headers": "content-type", "Access-Control-Expose-Headers": "X-SatQuery-Provenance",
                   "X-SatQuery-Provenance": json.dumps(RESULTS["optical"]["provenance"]), "Access-Control-Allow-Methods": "POST, OPTIONS"}
        if request.method == "OPTIONS":
            route.fulfill(status=204, headers=headers)
            return
        path = urlparse(request.url).path
        body = request.post_data_json if "json" in request.headers.get("content-type", "") else {}
        requests.append((path, body))
        status = 200
        if path == "/api/analysis/plan":
            # Hold the response briefly so disabled controls can be observed deterministically.
            page.wait_for_timeout(250)
            question = body["question"].lower()
            mode = "change" if "compare" in question else "sar" if "radar" in question else "landcover" if "deep learning" in question else "current"
            payload = {"mode": mode, "index": "ndwi" if mode == "change" else "ndvi", "before_year": 2019 if mode == "change" else None,
                       "after_year": 2025 if mode == "change" else None, "model": "local-ui-fixture", "privacy": {"processed_locally": True, "redacted_categories": []}}
            if state["plan_error"]:
                status, payload = 422, {"detail": state["plan_error"]}
            elif state["invalid_plan"]:
                payload["mode"] = "unsupported"
        elif path == "/api/satellite/search":
            payload = [RESULTS["optical"]["scene"]]
        elif path in ("/api/satellite/image", "/api/satellite/sar-image"):
            route.fulfill(status=502 if state["image_error"] else 200, content_type="image/png", body=PNG, headers=headers)
            return
        elif path in ("/api/analysis/question", "/api/analysis/change", "/api/analysis/sar"):
            payload = RESULTS[{"question": "optical", "change": "change", "sar": "sar"}[path.rsplit("/", 1)[1]]]
        elif path in ("/api/analysis/landcover", "/api/uploads/geotiff/analyze"):
            payload = dict(LANDCOVER)
            if "uploads" in path:
                payload.update(scene=None, provenance=None, raster={"filename": "upload.tif", "width": 32, "height": 32, "band_count": 3, "crs": "EPSG:4326"})
                if state["upload_error"]:
                    status, payload = 422, {"detail": "TIFF is corrupt or unsupported"}
        elif path == "/api/infrastructure/history":
            status, payload = 503, {"detail": "Optional history unavailable"}
        elif path == "/api/infrastructure/features":
            if state["infrastructure_error"]:
                route.fulfill(status=502,content_type="application/json",body=json.dumps({"detail":"Provider unavailable"}),headers=headers)
                return
            lng, lat = (body["west"] + body["east"]) / 2, (body["south"] + body["north"]) / 2
            if sum(path == "/api/infrastructure/features" for path, _ in requests) == 2:
                assert abs(lng - 72.578058) < 0.001 and abs(lat - 23.031999) < 0.001, "Street zoom interrupted the selected location"
            assert body["east"] - body["west"] <= .04 and body["north"] - body["south"] <= .04
            payload = {"type": "FeatureCollection", "feature_count": 2, "truncated": False,
                       "features": [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [lng, lat]},
                                     "properties": {"name": HOSPITAL_NAME, "category": "hospital", "amenity": "hospital", "osm_id": "node/1", "addr:street": "Hospital Road", "opening_hours": "24/7", "wheelchair": "yes"}},
                                    {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [[[lng - .002, lat - .002], [lng + .002, lat - .002], [lng + .002, lat + .002], [lng - .002, lat + .002], [lng - .002, lat - .002]]]},
                                     "properties": {"name": "Mapped building", "category": "building", "building": "yes", "building:levels": "3", "osm_id": "way/2"}}]}
        else:
            raise AssertionError(f"Unexpected API request: {path}")
        route.fulfill(status=status, content_type="application/json", body=json.dumps(payload), headers=headers)

    page.route("**/api/**", api)
    # Network-independent layout tests still use the bundled, real geographic boundaries.
    def tile(route):
        tiles.append(route.request.url)
        route.fulfill(content_type="image/png", body=PNG)
    page.route("**/tile.openstreetmap.org/**", tile)
    page.goto(args.url)
    expect(page.get_by_role("heading", name="Explore our Earth.")).to_be_visible()
    assert not page.get_by_role("navigation", name="Project modules").locator('a[href="/explore"]').count(), "Earth is still a separate module"
    expect(page.locator('.earth-sphere')).to_have_attribute('data-textured','true',timeout=60000)
    assert page.locator('canvas.earth-texture').evaluate("c => c.getContext('2d').getImageData(256,256,1,1).data[3]") == 255, "Real Earth imagery did not render"
    page.screenshot(path=str(output / f"{engine}-overview.png"), full_page=True, animations="disabled")
    def active():
        return page.locator(".module-main .module-page:visible").first
    def navigate(path):
        # Safari limits history writes; pace fixture navigation like a user reading a page.
        if engine == "webkit":
            page.wait_for_timeout(750)
        page.get_by_role("navigation", name="Project modules").locator(f'a[href="{path}"]').click()
        page.wait_for_url(args.url.rstrip("/") + path, timeout=15000)
        heading = {"/": "Explore our Earth.", "/query": "AI Query", "/analysis": "Optical Analysis", "/change": "Historical Change", "/radar": "SAR Radar", "/landcover": "DL Land Cover", "/uploads": "GeoTIFF Uploads", "/reports": "Reports & Evidence"}[path]
        expect(active().get_by_role("heading", name=heading)).to_be_visible(timeout=15000)
    navigate("/query")
    expect(active().get_by_role("button", name="Send query")).to_be_disabled()
    navigate("/reports")
    expect(active()).to_contain_text("No report is ready yet")
    assert not active().locator("img").count(), "Empty report contains invented imagery"
    navigate("/")
    page.locator("#country-options option").first.wait_for(state="attached", timeout=60000)
    earth = page.get_by_role("group", name="Round Earth country explorer")
    expect(earth).to_be_visible()
    expect(page.locator("#country-options option")).to_have_count(242)
    original = page.locator(".earth-country").first.get_attribute("d")
    page.get_by_role("button", name="Rotate Earth east").press("Enter")
    assert page.locator(".earth-country").first.get_attribute("d") != original, "Earth did not rotate"
    assert not requests and not tiles, "Globe sent external map or satellite queries"
    page.screenshot(path=str(output / f"{engine}-globe.png"), full_page=True, animations="disabled")
    for width in (390, 320):
        page.set_viewport_size({"width": width, "height": 844})
        globe = page.locator(".earth-ocean").bounding_box()
        assert abs(globe["width"] - globe["height"]) < 1, "Earth is not round"
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), "Globe causes horizontal overflow"
        page.screenshot(path=str(output / f"{engine}-globe-{width}.png"), full_page=True, animations="disabled")
    page.set_viewport_size({"width": 1440, "height": 1000})
    globe = page.locator(".earth-ocean").bounding_box()
    page.mouse.move(globe["x"] + globe["width"] / 2, globe["y"] + globe["height"] / 2)
    page.mouse.down()
    page.mouse.move(globe["x"] + globe["width"] / 2 + 50, globe["y"] + globe["height"] / 2 + 10, steps=5)
    page.mouse.up()
    expect(earth).to_be_visible()
    assert not requests and not tiles, "Dragging Earth selected a country"
    # Rejecting map consent must keep tile and detail providers untouched.
    state["consent"] = False
    page.get_by_label("Country to explore").fill("India")
    page.get_by_role("button", name="Open country").click()
    expect(page.get_by_role("button", name="Enable street maps & details")).to_be_visible()
    assert not tiles and not requests, "Rejected consent sent external map requests"
    page.get_by_role("button", name="Earth globe").click()
    state["consent"] = True
    gate = page.get_by_label("Country to explore")
    gate.fill("Invalid country")
    page.get_by_role("button", name="Open country").click()
    expect(page.get_by_role("alert")).to_contain_text("Location not found")
    page.get_by_role("button", name="Explore India", exact=True).press("Enter")
    expect(gate).not_to_be_visible()
    expect(page.locator(".leaflet-tile-pane img").first).to_be_visible()
    expect(page.locator(".infrastructure-status")).to_contain_text("Zoom in")
    assert not requests, "Country view requested street details too early"
    page.get_by_role("button", name="Hide building & hospital details").click()
    page.get_by_role("button", name="Earth globe").click()
    gate.fill("Fiji")
    page.get_by_role("button", name="Open country").click()
    # Fiji crosses the date line; country fitting must stay local.
    expect(page.locator(".map-title strong")).to_have_text("Fiji")
    page.get_by_role("button", name="Earth globe").click()
    gate.fill("India")
    page.get_by_role("button", name="Open country").click()
    location = page.get_by_label("Search worldwide locations")
    location.fill("Ahmedabad, India — city")
    location.press("Enter")
    expect(page.locator(".leaflet-container")).to_be_visible()
    page.locator(".leaflet-container").click(position={"x": 180, "y": 190})
    expect(location).to_have_value("Custom AOI")

    def query(question):
        navigate("/query")
        active().get_by_role("textbox", name="Satellite image question").fill(question)
        active().get_by_role("button", name="Send query").click()

    def complete():
        expect(active().locator(".result-status")).to_be_visible(timeout=15000)
        expect(page.locator(".evidence-view .result-image img")).to_have_count(2 if not page.locator(".answer-card p").inner_text().startswith("VERIFIED SAR") else 1)
        page.wait_for_function("Array.from(document.querySelectorAll('.evidence-view .result-image img')).every(i => i.complete && i.naturalWidth > 0)")

    def layout():
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), "Horizontal overflow"
        title = page.locator(".map-title").bounding_box()
        zoom = page.locator(".leaflet-control-zoom").bounding_box()
        assert title["y"] >= zoom["y"] + zoom["height"], "Zoom controls cover the map title"

    def screen_fit(target, path):
        assert target.evaluate("document.documentElement.scrollWidth <= innerWidth + 1 && document.documentElement.scrollHeight <= innerHeight + 1"), path + " exceeds the screen"
        assert target.locator(".module-main").evaluate("element => { const r = element.getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight + 1 && element.scrollWidth <= element.clientWidth + 1; }"), path + " workspace overflows"
        assert target.locator(".module-card").evaluate_all("cards => cards.every(c => c.scrollWidth <= c.clientWidth + 1)"), path + " card clips content horizontally"
        if target.viewport_size["width"] > 760 and target.viewport_size["height"] > 600:
            assert target.locator(".module-page").evaluate("element => element.getBoundingClientRect().bottom <= innerHeight + 1"), path + " page exceeds available height"

    def report():
        previous = urlparse(page.url).path
        navigate("/reports")
        expect(active().get_by_role("button", name="Download JSON report")).to_be_enabled()
        screen_fit(page, "/reports")
        page.screenshot(path=str(output / f"{engine}-report.png"), full_page=True, animations="disabled")
        with page.expect_download() as event:
            page.get_by_role("button", name="Download JSON report").click()
        download = event.value
        saved = output / f"{engine}-{len(requests)}-{download.suggested_filename}"
        download.save_as(saved)
        result = json.loads(saved.read_text())
        navigate(previous)
        return result

    query("Measure vegetation coverage")
    expect(active().get_by_role("button", name="Send query")).to_be_disabled()
    expect(active().get_by_label("Search worldwide locations")).to_be_disabled()
    page.get_by_role("navigation", name="Project modules").locator('a[href="/uploads"]').click(force=True)
    assert urlparse(page.url).path == "/query", "Navigation ignored a busy analysis"
    complete()
    expect(active().get_by_label("Spectral index")).to_have_value("ndvi")
    page.screenshot(path=str(output / f"{engine}-optical.png"), full_page=True, animations="disabled")
    # The dedicated optical action skips the LLM and retains a null plan in its export.
    plan_count = sum(path == "/api/analysis/plan" for path, _ in requests)
    active().get_by_label("Spectral index").select_option("ndvi")
    active().get_by_role("button", name="Analyze real satellite scene").click()
    complete()
    assert sum(path == "/api/analysis/plan" for path, _ in requests) == plan_count
    direct_report = report()
    assert direct_report["question_plan"] is None
    assert direct_report["started_at"] <= direct_report["completed_at"] <= direct_report["generated_at"]
    optical_request = next(body for path, body in requests if path == "/api/analysis/question")
    assert optical_request["analysis_index"] == "ndvi"
    dates = active().locator('input[type="date"]')
    dates.nth(0).fill("2024-01-01")
    dates.nth(1).fill("2024-03-31")
    page.get_by_role("button", name="1024 × 1024").click()
    active().get_by_label("Search worldwide locations").fill("Paris, France — city")
    active().get_by_label("Search worldwide locations").press("Enter")
    exported = report()
    assert exported["query"]["date_from"] == optical_request["date_from"] == "2025-01-01"
    assert all(value.startswith("data:image/png;base64,") for value in exported["rendered_images"].values())
    assert set(exported["rendered_images"]) == {"image", "evidence"}
    assert exported["query"]["bbox"] == [optical_request[key] for key in ("west", "south", "east", "north")]
    assert exported["query"]["resolution"] == 512

    query("Compare water in 2019 and 2025")
    complete()
    expect(page.locator(".result-status")).to_contain_text("2019 → 2025")
    active().locator(".history-controls select").nth(0).select_option("2017")
    exported = report()
    assert exported["query"]["before_from"] == "2019-01-01"
    expect(page.locator(".result-status")).to_contain_text("2019 → 2025")
    assert exported["mapped_infrastructure_history"] is None
    assert "unavailable" in exported["optional_history_error"]

    query("Analyze infrastructure with SAR radar")
    complete()
    exported = report()
    assert exported["query"]["analysis_mode"] == "sar"
    assert exported["query"]["date_from"] == "2024-01-01"
    assert "before_year" not in exported["query"]

    query("Segment land cover with deep learning")
    complete()
    expect(page.locator(".answer-card")).to_contain_text("EXPERIMENTAL MODEL ESTIMATE")
    exported = report()
    assert exported["model_landcover_analysis"]["mask_png"].startswith("data:image/png")
    assert exported["rendered_image_sources"]["Image"]["sources"][0]["data_path"].startswith("fixture:")
    assert "confidence" not in exported["model_landcover_analysis"]
    navigate('/uploads')
    page.locator('#geotiff-file').set_input_files({"name": "upload.tif", "mimeType": "image/tiff", "buffer": b"UI-fixture"})
    expect(page.locator(".upload-result")).to_contain_text("analyzed locally")
    complete()
    exported = report()
    assert exported["scene"] is None and exported["query"]["source"] == "uploaded_geotiff"
    assert exported["query"]["sha256"] == "fixture-source" and exported["question_plan"] is None
    assert exported["rendered_image_sources"] == {}, "Upload inherited satellite provenance"

    state["upload_error"] = True
    page.locator('#geotiff-file').set_input_files({"name": "upload.tif", "mimeType": "image/tiff", "buffer": b"corrupt"})
    expect(page.locator(".upload-result")).to_contain_text("Rejected: TIFF is corrupt or unsupported")
    navigate("/reports")
    expect(active()).to_contain_text("No report is ready yet")
    expect(active().get_by_role("button", name="Download JSON report")).to_have_count(0)
    state["upload_error"] = False

    state["plan_error"] = [{"msg": "Question is too short"}]
    query("Unsupported test question")
    expect(page.locator(".api-error")).to_contain_text("Question is too short")
    state["plan_error"] = None
    state["invalid_plan"] = True
    query("Test invalid planner mode")
    expect(active().locator(".api-error")).to_contain_text("Unsupported analysis plan")
    assert urlparse(page.url).path == "/query"
    state["invalid_plan"] = False
    navigate("/reports")
    expect(active()).to_contain_text("No report is ready yet")
    expect(active().locator(".evidence-view img")).to_have_count(0)
    state["plan_error"] = None
    state["image_error"] = True
    query("Measure vegetation coverage")
    expect(page.locator(".result-status")).to_be_visible()
    expect(page.locator(".answer-card h2")).to_be_visible()
    expect(page.locator(".image-failure")).to_have_count(2)
    expect(page.locator(".api-error")).to_have_count(0)
    state["image_error"] = False
    query("Measure vegetation coverage")
    complete()
    expect(page.locator(".upload-result")).to_have_count(0)
    urls = page.evaluate("window.__urls")
    displayed = page.locator(".evidence-view img").evaluate_all("images => images.map(i => i.src)")
    assert set(urls["created"]) - set(urls["revoked"]) == set(displayed), "An old image URL leaked or a displayed image was revoked"

    # Cancel during planning/early analysis; recover on the active tool route.
    query("Measure vegetation coverage")
    page.get_by_role("button", name="Cancel analysis").click()
    expect(active().locator(".api-error")).to_contain_text("cancelled", timeout=15000)
    # On slower engines, the fixture planner may complete and navigate to the
    # optical tool before the cancel click lands. Cancellation is valid in both
    # states, so verify recovery using the control for the route actually shown.
    if urlparse(page.url).path == "/query":
        expect(active().get_by_role("button", name="Send query")).to_be_enabled()
        query("Measure vegetation coverage")
    elif urlparse(page.url).path == "/analysis":
        retry = active().get_by_role("button", name="Analyze real satellite scene")
        expect(retry).to_be_enabled()
        retry.click()
    else:
        raise AssertionError(f"Cancellation left the user on unexpected route {urlparse(page.url).path}")
    complete()

    navigate("/")
    location = active().get_by_label("Search worldwide locations")
    location.fill("Ahmedabad, India — city")
    location.press("Enter")
    state["infrastructure_error"] = True
    page.get_by_role("button", name="Show building & hospital details").click()
    for _ in range(8):
        if any(path == "/api/infrastructure/features" for path, _ in requests): break
        page.locator(".leaflet-control-zoom-in").click()
        page.wait_for_timeout(700)
    expect(page.locator(".infrastructure-status")).to_contain_text("Could not load infrastructure",timeout=15000)
    expect(page.locator(".infrastructure-status")).not_to_contain_text("keeping loaded")
    state["infrastructure_error"] = False
    page.get_by_role("button", name="Retry map details").click()
    expect(page.locator(".infrastructure-status")).to_contain_text("2 mapped features", timeout=15000)
    state["infrastructure_error"] = True
    page.get_by_role("button", name="Hide building & hospital details").click()
    page.get_by_role("button", name="Show building & hospital details").click()
    expect(page.locator(".infrastructure-status")).to_contain_text("keeping loaded features", timeout=15000)
    state["infrastructure_error"] = False
    page.get_by_role("button", name="Retry map details").click()
    expect(page.locator(".infrastructure-status")).to_contain_text("2 mapped features", timeout=15000)
    page.wait_for_timeout(1000)

    def feature_details():
        # The single fixture point is at the requested map centre, including after a resize.
        page.locator(".leaflet-container").scroll_into_view_if_needed()
        page.wait_for_timeout(1000)
        bounds = page.locator(".leaflet-container").bounding_box()
        page.mouse.click(bounds["x"] + bounds["width"] / 2, bounds["y"] + bounds["height"] / 2)
        details = page.locator(".feature-details")
        expect(details).to_be_visible()
        expect(details.locator("h3")).to_have_text(HOSPITAL_NAME)
        expect(details).to_contain_text("Hospital Road")
        expect(details).to_contain_text("24/7")
        expect(details.get_by_role("link", name="OpenStreetMap source")).to_have_attribute("href", "https://www.openstreetmap.org/node/1")
        assert details.locator("img").count() == 0 and not page.evaluate("Boolean(window.__injected)"), "Mapped text became HTML"
        expect(location).to_have_value("Ahmedabad, India")
        before = sum(path == "/api/infrastructure/features" for path, _ in requests)
        page.wait_for_timeout(1000)
        expect(details).to_be_visible()
        assert sum(path == "/api/infrastructure/features" for path, _ in requests) == before, "Popup positioning reloaded its source"

    feature_details()
    page.locator(".leaflet-popup-close-button").click()
    expect(page.locator(".leaflet-popup")).to_have_count(0)
    bounds = page.locator(".leaflet-container").bounding_box()
    page.mouse.click(bounds["x"] + bounds["width"] / 2 + 18, bounds["y"] + bounds["height"] / 2)
    expect(page.locator(".feature-details h3")).to_have_text("Mapped building")
    expect(page.locator(".feature-details")).to_contain_text("building levels")
    expect(location).to_have_value("Ahmedabad, India")
    page.locator(".leaflet-popup-close-button").click()
    feature_details()
    layout()
    page.screenshot(path=str(output / f"{engine}-desktop.png"), full_page=True, animations="disabled")

    for width in (390, 320):
        page.locator(".leaflet-popup-close-button").click()
        page.set_viewport_size({"width": width, "height": 844})
        expect(page.get_by_role("button", name="Hide building & hospital details")).to_be_visible()
        feature_details()
        assert page.locator(".feature-details").evaluate("""popup => Array.from(popup.querySelectorAll('h3, dt, dd, a')).every(element => {
            const rect = element.getBoundingClientRect();
            return popup.contains(document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2));
        })"""), "A map control covers the feature details"
        layout()
        assert not active().get_by_role("button", name="Download JSON report").count(), "Map contains report controls"
        page.screenshot(path=str(output / f"{engine}-{width}.png"), full_page=True, animations="disabled")
    # Returning from another module restores the street viewport and the selected area.
    count = sum(path == "/api/infrastructure/features" for path, _ in requests)
    navigate("/reports")
    expect(active().get_by_role("button", name="Download JSON report")).to_be_enabled()
    page.wait_for_timeout(800)
    assert sum(path == "/api/infrastructure/features" for path, _ in requests) == count, "Inactive map made a detail request"
    navigate("/")
    expect(active().locator(".infrastructure-status")).to_contain_text("2 mapped features", timeout=15000)
    expect(active().get_by_label("Search worldwide locations")).to_have_value("Ahmedabad, India")
    navigate("/radar")
    expect(active().get_by_role("heading", name="SAR Radar")).to_be_visible()
    page.go_back()
    expect(active().get_by_role("heading", name="Explore our Earth.")).to_be_visible()
    page.go_forward()
    expect(active().get_by_role("heading", name="SAR Radar")).to_be_visible()
    routes = {"/": "Explore our Earth.", "/query": "AI Query", "/analysis": "Optical Analysis", "/change": "Historical Change", "/radar": "SAR Radar", "/landcover": "DL Land Cover", "/uploads": "GeoTIFF Uploads", "/reports": "Reports & Evidence"}
    direct = page.context.new_page()
    response = direct.goto(args.url.rstrip('/') + '/explore')
    assert response.status == 200 and urlparse(direct.url).path == '/', 'Legacy map URL must redirect home' 
    try:
        for path, heading in routes.items():
            response = direct.goto(args.url.rstrip("/") + path)
            assert response.status == 200, (path, response.status)
            expect(direct.get_by_role("heading", name=heading, exact=True)).to_be_visible()
            for width, height in ((1440, 1000), (1366, 768), (1280, 720), (1024, 768), (820, 1180), (390, 844), (320, 568), (844, 390)):
                direct.set_viewport_size({"width": width, "height": height})
                screen_fit(direct, path + f" at {width}×{height}")
                if path == "/":
                    expect(direct.locator(".earth-sphere")).to_have_attribute("data-textured", "true", timeout=60000)
                    sphere = direct.locator(".earth-ocean").bounding_box()
                    assert abs(sphere["width"] - sphere["height"]) < 1 and sphere["width"] > 100, f"Earth resized incorrectly in {engine} at {width}×{height}: {sphere}"
                    assert direct.locator(".location-gate").evaluate("element => { const r=element.getBoundingClientRect(), m=element.closest('.map-stage').getBoundingClientRect(); return r.bottom <= m.bottom + 1; }"), "Country controls exceed the map"
                if engine == "chromium":
                    direct.screenshot(path=str(output / f"route-{path.strip('/') or 'home'}-{width}x{height}.png"), animations="disabled")
    finally: direct.close()
    assert not errors, errors
    return {"engine": engine, "api_requests": len(requests), "viewports": ["1440×1000", "1366×768", "1280×720", "1024×768", "820×1180", "390×844", "320×568", "844×390"], "routes": list(routes), "status": "passed"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://localhost:3000")
    parser.add_argument("--output", type=Path, default=ROOT / "qa-output")
    parser.add_argument("--headed", action="store_true", help="Use normal windowed browsers without changing sandbox protections")
    parser.add_argument("--engines", nargs="+", choices=("chromium", "firefox", "webkit"), default=["chromium", "firefox", "webkit"])
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    report = []
    with sync_playwright() as playwright:
        for engine in args.engines:
            browser = None
            page = None
            try:
                launch_options = {"chromium_sandbox": True} if engine == "chromium" else {}
                if engine == "firefox" and sys.platform == "darwin":
                    # Mozilla bug2060476 documents these isolated data paths for
                    # automation on macOS27. Do not touch personal browser data or
                    # disable sandbox/TCC protections to launch a test profile.
                    runtime = args.output.resolve() / "firefox-runtime"
                    app_data = runtime / "app-data"
                    local_data = runtime / "local-data"
                    app_data.mkdir(parents=True, exist_ok=True)
                    local_data.mkdir(parents=True, exist_ok=True)
                    launch_options["env"] = {**os.environ, "MOZ_APP_DATA": str(app_data), "MOZ_LOCAL_APP_DATA": str(local_data)}
                browser = getattr(playwright, engine).launch(timeout=30000, headless=not args.headed, **launch_options)
                context = browser.new_context(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
                page = context.new_page()
                report.append(verify(page, args.output, engine))
            except Exception as exc:
                failure = {"engine": engine, "status": "failed" if page else "launch_error", "error": str(exc)}
                report.append(failure)
                (args.output / f"{engine}-error.txt").write_text(traceback.format_exc())
                if page and not page.is_closed():
                    try:
                        page.screenshot(path=str(args.output / f"{engine}-failure.png"), full_page=True, animations="disabled", timeout=5000)
                        (args.output / f"{engine}-failure.html").write_text(page.content())
                    except Exception:
                        pass
            finally:
                if browser:
                    browser.close()
                (args.output / "browser-qa.json").write_text(json.dumps({"scope": "Offline UI fixtures, not satellite or model accuracy", "checks": report}, indent=2) + "\n")
    (args.output / "browser-qa.json").write_text(json.dumps({"scope": "Offline UI fixtures, not satellite or model accuracy", "checks": report}, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if all(item["status"] == "passed" for item in report) else 1)
