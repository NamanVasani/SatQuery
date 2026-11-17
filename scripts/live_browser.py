"""Real-provider browser journeys and downloaded reports; no intercepted requests."""
import argparse
import base64
import hashlib
import json
import subprocess
import time
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

ROOT=Path(__file__).resolve().parents[1]

def run(args):
    args.output.mkdir(parents=True,exist_ok=True);rows=[];errors=[];network=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(chromium_sandbox=True,timeout=30000)
        context=browser.new_context(viewport={'width':1440,'height':1000},accept_downloads=True)
        page=context.new_page();page.on('pageerror',lambda error:errors.append(str(error)))
        page.on('dialog',lambda dialog:dialog.accept())
        page.on('response',lambda response:network.append({'url':response.url,'status':response.status}) if '/api/' in response.url or 'openstreetmap.org' in response.url else None)
        def nav(path):
            page.get_by_role('navigation',name='Project modules').locator(f'a[href="{path}"]').click()
            page.wait_for_url('http://localhost:3000'+path)
            page.locator('.module-main .module-page h1').first.wait_for(state='visible',timeout=15000)
        def result(mode,started):
            expect(page.locator('.result-status')).to_be_visible(timeout=180000)
            expect(page.locator('.evidence-view .result-image img')).to_have_count(1 if mode == 'sar' else 2, timeout=120000)
            page.wait_for_function("Array.from(document.querySelectorAll('.evidence-view .result-image img')).length > 0 && Array.from(document.querySelectorAll('.evidence-view .result-image img')).every(i=>i.complete && i.naturalWidth>0)",timeout=60000)
            assert not page.locator('.api-error').count(),page.locator('.api-error').all_text_contents()
            page.screenshot(path=str(args.output/f'{mode}-result.png'),full_page=True,animations='disabled')
            nav('/reports')
            expect(page.get_by_role('button',name='Download JSON report')).to_be_enabled(timeout=120000)
            with page.expect_download() as event:page.get_by_role('button',name='Download JSON report').click()
            path=args.output/(mode+'-report.json');event.value.save_as(path);report=json.loads(path.read_text())
            assert report['query']['analysis_mode']==('landcover' if mode=='uploads' else mode)
            assert report['started_at']<=report['completed_at']<=report['generated_at']
            if mode=='uploads':
                assert report['scene'] is None and report['question_plan'] is None and report['rendered_image_sources']=={}
                assert report['model_landcover_analysis']['source_sha256']==hashlib.sha256((args.output/'source.tif').read_bytes()).hexdigest()
            else:
                assert report['query']['bbox'] and report['rendered_image_sources']
                for source in report['rendered_image_sources'].values():assert source['sources'] and len(source['raster_sha256'])==64
            rows.append({'mode':mode,'seconds':round(time.monotonic()-started,3),'metrics_seconds':round((__import__('datetime').datetime.fromisoformat(report['completed_at'].replace('Z','+00:00'))-__import__('datetime').datetime.fromisoformat(report['started_at'].replace('Z','+00:00'))).total_seconds(),3),'report':str(path),'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'plan':report['question_plan'],'status':'passed'})
            (args.output/'journeys.json').write_text(json.dumps({'checks':rows,'browser_errors':errors,'requests':network},indent=2))
            return report
        try:
            page.goto('http://localhost:3000/query')
            location=page.get_by_label('Search worldwide locations');expect(page.locator('datalist option').first).to_be_attached(timeout=60000)
            location.fill('Ahmedabad, India — city');location.press('Enter')
            question=page.get_by_role('textbox',name='Satellite image question')
            question.fill('Measure vegetation coverage');started=time.monotonic()
            page.get_by_role('button',name='Send query').click();page.wait_for_url('**/analysis',timeout=60000)
            optical=result('current',started);assert optical['question_plan']['mode']=='current'
            # Save public source RGBA pixels as a local georeferenced upload.
            source=optical['rendered_images']['image']
            assert source.startswith('data:image/png;base64,')
            (args.output/'source.png').write_bytes(base64.b64decode(source.split(',',1)[1]))
            subprocess.run([str(ROOT/'backend/.venv/bin/python'),'-c',
                'from rasterio.io import MemoryFile;from rasterio.transform import from_bounds;import rasterio,sys,json;from pathlib import Path\np=Path(sys.argv[1]); b=json.loads(sys.argv[2]);\nwith MemoryFile((p/"source.png").read_bytes()) as m,m.open() as d: a=d.read()\nwith rasterio.open(p/"source.tif","w",driver="GTiff",width=a.shape[2],height=a.shape[1],count=4,dtype="uint8",crs="EPSG:4326",transform=from_bounds(*b,a.shape[2],a.shape[1])) as d:d.write(a)',str(args.output),json.dumps(optical['query']['bbox'])],check=True)
            for mode,path,button in [('change','/change','Compare 2017 → 2026'),('sar','/radar','Analyze Sentinel-1 SAR'),('landcover','/landcover','Estimate land cover with DL')]:
                nav(path)
                if mode=='change':
                    page.locator('.history-controls select').nth(0).select_option('2019')
                    page.locator('.history-controls select').nth(1).select_option('2025')
                    button='Compare 2019 → 2025'
                if mode=='sar':page.get_by_label('Radar question').fill('Analyze infrastructure radar backscatter')
                started=time.monotonic();page.get_by_role('button',name=button,exact=True).click()
                report=result(mode,started);assert report['question_plan'] is None
            nav('/uploads');started=time.monotonic();page.locator('#geotiff-file').set_input_files(args.output/'source.tif');result('uploads',started)
            # Fresh session verifies persistence claims and consent rejection.
            fresh=context.new_page();fresh.goto('http://localhost:3000/reports');expect(fresh.get_by_text('No report is ready yet.')).to_be_visible()
            fresh.close()
            if args.maps:
                nav('/')
                # Prior query-based location selection does not imply map consent.
                if page.get_by_role('button',name='Enable street maps & details').count():page.get_by_role('button',name='Enable street maps & details').click()
                page.wait_for_function("Array.from(document.querySelectorAll('.leaflet-tile-pane img')).some(i=>i.complete && i.naturalWidth>0)",timeout=60000)
                for _ in range(12):
                    if 'mapped features' in page.locator('.infrastructure-status').inner_text():break
                    if 'Zoom in' not in page.locator('.infrastructure-status').inner_text():break
                    if page.locator('.leaflet-control-zoom-in').get_attribute('aria-disabled')=='true':break
                    page.locator('.leaflet-control-zoom-in').click();page.wait_for_timeout(650)
                expect(page.locator('.infrastructure-status')).to_contain_text('mapped features',timeout=70000)
                page.screenshot(path=str(args.output/'live-map.png'),full_page=True,animations='disabled')
                rows.append({'mode':'live_map','status':'passed','details':page.locator('.infrastructure-status').inner_text()})
        except Exception as exc:
            rows.append({'status':'failed','url':page.url,'error':str(exc)})
            page.screenshot(path=str(args.output/'failure.png'),full_page=True,animations='disabled')
            raise
        finally:
            (args.output/'journeys.json').write_text(json.dumps({'checks':rows,'browser_errors':errors,'requests':network},indent=2))
            browser.close()
    assert not errors,errors
    print(json.dumps(rows,indent=2))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--maps',action='store_true');run(parser.parse_args())
