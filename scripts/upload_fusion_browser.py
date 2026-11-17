"""Real calibrated upload journey plus explicit browser fault injection; no private accuracy claim."""
import base64
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from playwright.sync_api import expect, sync_playwright
from rasterio.io import MemoryFile

ROOT=Path(__file__).resolve().parents[1]


def main():
    output=ROOT/"qa-output/live-upload-fusion"
    metadata=json.loads((output/"metadata.json").read_text())
    source_hashes={f"{role}_sha256":hashlib.sha256((output/f"{role}.tif").read_bytes()).hexdigest() for role in ("optical","sar")}
    with MemoryFile((output/"optical.tif").read_bytes()) as memory,memory.open() as source:green,nir=source.read()
    with MemoryFile((output/"sar.tif").read_bytes()) as memory,memory.open() as source:radar=source.read(1)
    valid=np.isfinite(green)&np.isfinite(nir)&np.isfinite(radar)&(green+nir>1e-8)
    ndwi=(green[valid]-nir[valid])/(green[valid]+nir[valid])
    expected_joint=float(((ndwi>.2)&(radar[valid]<-17)).sum()/valid.sum())
    checks=[];errors=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(chromium_sandbox=True)
        page=browser.new_page(accept_downloads=True,viewport={"width":1440,"height":1000})
        page.on("pageerror",lambda error:errors.append(str(error)))
        try:
            page.goto("http://localhost:3000/query")
            expect(page.locator("datalist option").first).to_be_attached(timeout=60000)
            page.get_by_role("navigation",name="Project modules").locator('a[href="/uploads"]').click()
            panel=page.locator(".upload-fusion")
            panel.get_by_label("Optical reflectance GeoTIFF").set_input_files(output/"optical.tif")
            panel.get_by_label("Calibrated SAR GeoTIFF").set_input_files(output/"sar.tif")
            for name in ("green_band","nir_band","sar_band","optical_sensor","sar_sensor","calibration_reference"):
                panel.locator(f'input[name="{name}"]').fill(str(metadata[name]))
            for name in ("sar_units","polarization","backscatter_quantity"):panel.locator(f'select[name="{name}"]').select_option(metadata[name])
            for name in ("optical_acquired_at","sar_acquired_at"):
                value=datetime.fromisoformat(metadata[name]).astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00","")
                panel.locator(f'input[name="{name}"]').fill(value)
            invalid=panel.locator("form").evaluate("form=>Array.from(form.elements).filter(e=>e.validity&&!e.validity.valid).map(e=>({name:e.name,value:e.value,message:e.validationMessage}))")
            assert not invalid,invalid
            with page.expect_response("**/api/uploads/geotiff/optical-sar",timeout=150000) as event:
                panel.get_by_role("button",name="Compare uploaded sensors",exact=True).click()
            response=event.value;assert response.status==200,response.text();result=response.json()
            assert result["sources"]==source_hashes
            assert result["statistics"]["joint_valid_pixels"]==int(valid.sum())
            assert abs(result["statistics"]["joint_signal_fraction"]-expected_joint)<1e-7
            assert abs(result["statistics"]["mean_ndwi"]-float(ndwi.mean()))<1e-6
            assert abs(result["statistics"]["mean_backscatter_db"]-float(radar[valid].mean()))<1e-5
            expect(panel.get_by_text(result["answer"],exact=True)).to_be_visible()
            page.wait_for_function("Array.from(document.querySelectorAll('.upload-fusion img')).length===3 && Array.from(document.querySelectorAll('.upload-fusion img')).every(i=>i.complete&&i.naturalWidth>0)")
            checks.append({"case":"real_calibrated_upload","status":"passed","independent_ndwi_and_joint_values":True,"sources":source_hashes})
            controls=panel.get_by_role("group",name="Uploaded sensor result view")
            controls.get_by_role("button",name="Graphs",exact=True).click()
            expect(panel.locator("img")).to_have_count(0);expect(panel.locator(".recharts-wrapper")).to_be_visible()
            controls.get_by_role("button",name="Images",exact=True).click()
            expect(panel.locator(".recharts-wrapper")).to_have_count(0)
            controls.get_by_role("button",name="Images and graphs",exact=True).click()
            panel.locator(".result-image img").first.evaluate("image=>image.dispatchEvent(new Event('error'))")
            expect(panel.get_by_role("button",name="Retry Image",exact=True)).to_be_visible()
            expect(panel.get_by_text(result["answer"],exact=True)).to_be_visible()
            panel.get_by_role("button",name="Retry Image",exact=True).click()
            expect(panel.locator(".result-image img")).to_have_count(3)
            checks.append({"case":"view_choice_and_local_image_failure_retry","status":"passed","scope":"Injected browser image error, not provider failure"})
            panel.get_by_role("button",name="Inspect NDWI evidence",exact=False).click()
            page.get_by_role("button",name="Zoom in",exact=True).click();page.keyboard.press("ArrowRight");page.keyboard.press("Escape")
            for label,name in (("Download uploaded sensor report","browser-report.json"),("Download sampled georeferenced signal","browser-signal.tif")):
                with page.expect_download() as download:panel.get_by_role("link",name=label,exact=True).click()
                download.value.save_as(output/name)
            assert json.loads((output/"browser-report.json").read_text())["sources"]==source_hashes
            assert hashlib.sha256((output/"browser-signal.tif").read_bytes()).hexdigest()==result["joint_signal_tiff_sha256"]
            checks.append({"case":"lightbox_and_verified_json_geotiff_downloads","status":"passed"})
            for width in (1440,390):
                page.set_viewport_size({"width":width,"height":1000 if width==1440 else 844})
                page.wait_for_function("document.querySelector('.module-main').scrollWidth<=document.querySelector('.module-main').clientWidth+1",timeout=5000)
                assert panel.evaluate("e=>e.scrollWidth<=e.clientWidth+1")
                page.screenshot(path=str(output/f"uploaded-sensors-{width}.png"),full_page=True)
            checks.append({"case":"desktop_mobile_layout","status":"passed"})
            # A held local request checks cancellation/unmount independently of source data.
            pending=[];page.route("**/api/uploads/geotiff/optical-sar",lambda route:pending.append(route))
            with page.expect_request("**/api/uploads/geotiff/optical-sar"):
                panel.get_by_role("button",name="Compare uploaded sensors",exact=True).click()
            panel.get_by_role("button",name="Cancel uploaded sensor comparison",exact=True).click()
            expect(panel.get_by_role("alert")).to_contain_text("cancelled")
            with page.expect_request("**/api/uploads/geotiff/optical-sar"):
                panel.get_by_role("button",name="Compare uploaded sensors",exact=True).click()
            page.get_by_role("navigation",name="Project modules").locator('a[href="/reports"]').click()
            expect(page.get_by_text("No report is ready yet.",exact=True)).to_be_visible()
            assert len(pending)==2
            checks.append({"case":"cancel_and_module_switch","status":"passed","scope":"Held requests, no synthetic accuracy claim"})
            docs=browser.new_page();docs.goto("http://127.0.0.1:8004/docs")
            docs.locator("#endpoint").select_option("POST /api/uploads/geotiff/optical-sar")
            docs.locator("#file").set_input_files(output/"optical.tif");docs.locator("#paired-file").set_input_files(output/"sar.tif")
            docs.locator("#body").fill(json.dumps({"metadata":metadata}))
            docs.get_by_role("button",name="Send local request",exact=True).click()
            expect(docs.locator("#result")).to_contain_text("HTTP 200",timeout=150000)
            checks.append({"case":"api_explorer_paired_upload","status":"passed"});docs.close()
            assert not errors,errors
        except Exception as exc:
            overflow=page.locator(".module-main").evaluate("root=>Array.from(root.querySelectorAll('*')).filter(e=>e.getBoundingClientRect().right>root.getBoundingClientRect().right+1).slice(0,12).map(e=>({tag:e.tagName,class:e.className,width:e.getBoundingClientRect().width}))")
            checks.append({"status":"failed","error":str(exc),"overflow":overflow})
            page.screenshot(path=str(output/"browser-failure.png"),full_page=True)
            raise
        finally:
            (output/"browser-checks.json").write_text(json.dumps({"scope":"Real public CDSE inputs plus explicitly labelled injected UI faults; not private ISRO accuracy","checks":checks,"browser_errors":errors},indent=2))
            browser.close()
    print(json.dumps(checks))


if __name__=="__main__":main()
