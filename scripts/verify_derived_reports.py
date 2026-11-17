"""Real model/upload UI exports preserve distinct raw-input and derived-artifact hashes."""
import argparse
import base64
import hashlib
import json
import time
from pathlib import Path
from playwright.sync_api import sync_playwright,expect

def run(output,source,only_uploads=False):
    output.mkdir(parents=True,exist_ok=True);rows=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(chromium_sandbox=True);context=browser.new_context(viewport={'width':1440,'height':1000},accept_downloads=True);page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto('http://localhost:3000/landcover');expect(page.locator('datalist option').first).to_be_attached(timeout=60000)
        location=page.get_by_label('Search worldwide locations');location.fill('Ahmedabad, India — city');location.press('Enter')
        for mode in (('uploads',) if only_uploads else ('landcover','uploads')):
            started=time.monotonic()
            if mode=='landcover':page.get_by_role('button',name='Estimate land cover with DL').click()
            else:
                page.get_by_role('navigation',name='Project modules').locator('a[href="/uploads"]').click()
                page.locator('#geotiff-file').set_input_files(source)
            expect(page.locator('.result-status')).to_be_visible(timeout=180000)
            page.get_by_role('navigation',name='Project modules').locator('a[href="/reports"]').click()
            with page.expect_download() as event:page.get_by_role('button',name='Download JSON report').click()
            file=output/(mode+'-derived-report.json');event.value.save_as(file);report=json.loads(file.read_text());model=report['model_landcover_analysis']
            for field,name in [('preview','image'),('mask','evidence')]:
                raw=base64.b64decode(model[field+'_png'].split(',',1)[1]);assert hashlib.sha256(raw).hexdigest()==model[field+'_sha256']
                assert report['rendered_images'][name]==model[field+'_png']
            assert report['question_plan'] is None
            if mode=='landcover':assert 'raw RGB input' in report['rendered_image_sources']['Image']['description']
            else:assert model['source_sha256']==hashlib.sha256(source.read_bytes()).hexdigest()
            page.screenshot(path=str(output/(mode+'-derived-report.png')),full_page=True)
            rows.append({'mode':mode,'status':'passed','seconds':time.monotonic()-started,'source_sha256':model['source_sha256'],'preview_sha256':model['preview_sha256'],'mask_sha256':model['mask_sha256'],'report':str(file)})
        assert not errors,errors;browser.close()
    (output/'derived-reports.json').write_text(json.dumps({'checks':rows,'browser_errors':errors},indent=2)+'\n');print(json.dumps(rows,indent=2))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--source',type=Path,required=True);parser.add_argument('--only-uploads',action='store_true');args=parser.parse_args();run(args.output,args.source,args.only_uploads)
