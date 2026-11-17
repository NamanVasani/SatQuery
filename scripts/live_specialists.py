"""Real local browser journeys for scene questions, aligned pairs and joint sensors."""
import json
import hashlib
import base64
import zipfile
from pathlib import Path
from time import perf_counter
import rasterio
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]


def main():
    output = ROOT / "qa-output/live-specialists-vrs-vqa"
    output.mkdir(parents=True, exist_ok=True)
    # Reuse genuine dated CDSE pixels and their recorded grid, not invented geography.
    source_report = ROOT / "qa-output/live-all-after-integration/change-report.json"
    report = json.loads(source_report.read_text())
    pair_sources = {}
    for role in ("before", "after"):
        raw = base64.b64decode(report["rendered_images"][role].split(",", 1)[1])
        with MemoryFile(raw) as memory, memory.open() as source:
            pixels = source.read()
        path = output / f"{role}.tif"
        with rasterio.open(path, "w", driver="GTiff", count=len(pixels), width=pixels.shape[2], height=pixels.shape[1], dtype="uint8", crs="EPSG:4326",
            transform=from_bounds(*report["query"]["bbox"], pixels.shape[2], pixels.shape[1])) as target:
            target.write(pixels)
        pair_sources[role] = {"downloaded_report_sha256": hashlib.sha256(source_report.read_bytes()).hexdigest(),
            "preview_sha256": hashlib.sha256(raw).hexdigest(), "derived_geotiff_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "source_provenance": report["rendered_image_sources"][role.title()]}
    (output / "pair-input-sources.json").write_text(json.dumps(pair_sources, indent=2))
    rows = []
    with sync_playwright() as p:
        browser = p.chromium.launch(chromium_sandbox=True)
        page = browser.new_page(accept_downloads=True)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        try:
            page.goto("http://localhost:3000/landcover")
            expect(page.locator("datalist option").first).to_be_attached(timeout=60000)
            place = page.get_by_label("Search worldwide locations")
            place.fill("Ahmedabad, India — city"); place.press("Enter")
            page.locator('input[type="date"]').nth(0).fill("2025-01-01")
            page.locator('input[type="date"]').nth(1).fill("2025-03-31")
            started = perf_counter()
            with page.expect_response("**/api/analysis/scene-question", timeout=180000) as event:
                page.get_by_role("button", name="Answer scene question", exact=True).click()
            response = event.value
            assert response.status == 200, response.text()
            result = response.json()
            assert result.get("caption_hypothesis") and not result.get("caption_error"), result
            expect(page.get_by_text("Experimental caption hypothesis:", exact=False)).to_be_visible()
            expect(page.get_by_text(result["answer"], exact=True)).to_be_visible()
            page.get_by_role("button", name="Inspect Source optical scene", exact=True).click()
            expect(page.get_by_role("button", name="Zoom in", exact=True)).to_be_visible()
            page.get_by_role("button", name="Zoom in", exact=True).click()
            page.keyboard.press("Escape")
            rows.append({"workflow":"scene_question", "status":"passed", "seconds":round(perf_counter()-started,3), "model":result["model_sha256"]})
            (output / "scene-answer.json").write_text(json.dumps(result))
            for question, workflow in [("Is there a water area?","trained_scene_vqa"),("Highlight water","class_grounding")]:
                page.get_by_label("Scene question", exact=True).fill(question)
                with page.expect_response("**/api/analysis/scene-question", timeout=180000) as event:
                    page.get_by_role("button", name="Answer scene question", exact=True).click()
                response = event.value
                assert response.status == 200, response.text()
                result = response.json()
                if workflow == "trained_scene_vqa":
                    assert result.get("predicted_answer") is not None, result
                else:
                    assert result["grounding_target"] == "water"
                    assert result["mask_sha256"] == result["grounding_mask_sha256"]
                expect(page.get_by_text(result["answer"], exact=True)).to_be_visible()
                (output / f"{workflow}.json").write_text(json.dumps(result))
                rows.append({"workflow":workflow,"status":"passed"})
            page.get_by_role("navigation", name="Project modules").locator('a[href="/radar"]').click()
            started = perf_counter()
            with page.expect_response("**/api/analysis/optical-sar", timeout=180000) as event:
                page.get_by_role("button", name="Compare optical and SAR", exact=True).click()
            response = event.value
            assert response.status == 200, response.text()
            result = response.json()
            expect(page.get_by_text(result["answer"], exact=True)).to_be_visible()
            rows.append({"workflow":"optical_sar", "status":"passed", "seconds":round(perf_counter()-started,3), "gap_hours":result["acquisition_gap_hours"]})
            (output / "joint-sensors.json").write_text(json.dumps(result))
            page.get_by_role("navigation", name="Project modules").locator('a[href="/uploads"]').click()
            source = ROOT / "qa-output/live-audit-final-20261115/source.tif"
            page.locator('input[name="before"]').set_input_files(source)
            page.locator('input[name="after"]').set_input_files(source)
            with page.expect_response("**/api/uploads/geotiff/change", timeout=180000) as event:
                page.get_by_role("button", name="Compare pair", exact=True).click()
            response = event.value
            assert response.status == 200, response.text()
            result = response.json(); assert result["changed_fraction"] == 0
            expect(page.get_by_text(result["answer"], exact=True)).to_be_visible()
            with page.expect_download() as event:
                page.get_by_role("link", name="Download comparison report").click()
            event.value.save_as(output / "uploaded-pair.json")
            assert json.loads((output / "uploaded-pair.json").read_text())["before_sha256"] == result["before_sha256"]
            rows.append({"workflow":"uploaded_pair", "status":"passed", "case":"identical real source; zero change"})
            page.locator('input[name="before"]').set_input_files(output / "before.tif")
            page.locator('input[name="after"]').set_input_files(output / "after.tif")
            page.get_by_label("Optional change question").fill("Have the regions of buildings changed?")
            with page.expect_response("**/api/uploads/geotiff/change", timeout=180000) as event:
                page.get_by_role("button", name="Compare pair", exact=True).click()
            response = event.value
            assert response.status == 200, response.text()
            result = response.json()
            assert result.get("change_predicted_label") is not None and not result.get("change_vqa_error"), result
            assert result["before_sha256"] == pair_sources["before"]["derived_geotiff_sha256"]
            assert result["after_sha256"] == pair_sources["after"]["derived_geotiff_sha256"]
            expect(page.get_by_text(result["change_answer"], exact=True)).to_be_visible()
            with page.expect_download() as event:
                page.get_by_role("link", name="Download comparison report").click()
            event.value.save_as(output / "change-vqa-report.json")
            assert json.loads((output / "change-vqa-report.json").read_text())["change_vqa_model_sha256"] == result["change_vqa_model_sha256"]
            rows.append({"workflow":"uploaded_change_vqa", "status":"passed", "source":"real CDSE dated display rasters; not raw reflectance", "accuracy":"unverified on this live pair"})
            page.get_by_label("Scene GeoTIFF").set_input_files(source)
            page.get_by_label("Scene question", exact=True).fill("Is there a water area?")
            with page.expect_response("**/api/uploads/geotiff/question", timeout=180000) as event:
                page.get_by_role("button", name="Answer scene question", exact=True).click()
            response = event.value
            assert response.status == 200, response.text()
            result = response.json()
            assert result["source_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
            assert result["vqa_image_sha256"] == result["source_sha256"] and result["predicted_answer"] is not None
            expect(page.get_by_text(result["answer"], exact=True)).to_be_visible()
            with page.expect_download() as event:
                page.get_by_role("link", name="Download scene answer and sources").click()
            event.value.save_as(output / "uploaded-scene-answer.json")
            rows.append({"workflow":"uploaded_scene_question", "status":"passed", "source_hash_verified":True})
            page.get_by_label("Scene question", exact=True).fill("Describe this scene")
            with page.expect_response("**/api/uploads/geotiff/question", timeout=180000) as event:
                page.get_by_role("button", name="Answer scene question", exact=True).click()
            response = event.value
            assert response.status == 200, response.text()
            result = response.json()
            assert result.get("caption_hypothesis") and not result.get("caption_error"), result
            assert result["caption_image_sha256"] == result["source_sha256"]
            expect(page.get_by_text("Experimental caption hypothesis:", exact=False)).to_be_visible()
            (output / "uploaded-caption.json").write_text(json.dumps(result))
            rows.append({"workflow":"uploaded_caption", "status":"passed", "accuracy":"hypothesis only; live cross-sensor accuracy unverified"})
            dataset=ROOT/"backend/validation/public-benchmarks/vrsbench"
            image=json.loads((dataset/"features-val.json").read_text())["images"][0]
            with zipfile.ZipFile(dataset/"Images_val.zip") as archive:
                matches=[name for name in archive.namelist() if Path(name).name==image["image"]]
                assert len(matches)==1
                raw=archive.read(matches[0])
            assert hashlib.sha256(raw).hexdigest()==image["source_sha256"]
            with MemoryFile(raw) as memory,memory.open() as source_image:
                pixels=source_image.read()
            aerial=output/"vrs-aerial.tif"
            with rasterio.open(aerial,"w",driver="GTiff",width=pixels.shape[2],height=pixels.shape[1],count=len(pixels),dtype="uint8") as target:
                target.write(pixels)
            page.get_by_label("Scene GeoTIFF").set_input_files(aerial)
            page.get_by_label("VQA specialist",exact=True).select_option("vrsbench")
            page.get_by_label("Scene question",exact=True).fill("What color are the buildings?")
            with page.expect_response("**/api/uploads/geotiff/question",timeout=180000) as event:
                page.get_by_role("button",name="Answer scene question",exact=True).click()
            response=event.value
            assert response.status==200,response.text()
            result=response.json()
            assert result["vqa_profile"]=="vrsbench" and result["vqa_image_sha256"]==hashlib.sha256(aerial.read_bytes()).hexdigest()
            assert result["vqa_model_sha256"]=="a079dff8de8732a5ad0a5ac79ae312b6c8ab5dfc11b39e199d9f734f5e6a6f5d"
            expect(page.get_by_text(result["answer"],exact=True)).to_be_visible()
            with page.expect_download() as event:
                page.get_by_role("link",name="Download scene answer and sources").click()
            event.value.save_as(output/"aerial-vqa-report.json")
            assert json.loads((output/"aerial-vqa-report.json").read_text())["vqa_profile"]=="vrsbench"
            rows.append({"workflow":"uploaded_aerial_vqa","status":"passed","source":"Real public VRSBench RGB pixels converted losslessly to non-georeferenced GeoTIFF; no geographic/date claim","original_image_sha256":image["source_sha256"]})
            page.screenshot(path=str(output / "uploaded-pair.png"), full_page=True)
            assert not errors, errors
        except Exception as exc:
            rows.append({"status":"failed", "error":str(exc), "url":page.url})
            page.screenshot(path=str(output / "failure.png"), full_page=True)
            raise
        finally:
            (output / "journeys.json").write_text(json.dumps({"checks":rows, "browser_errors":errors}, indent=2))
            browser.close()
    print(json.dumps(rows))


if __name__ == "__main__":
    main()
