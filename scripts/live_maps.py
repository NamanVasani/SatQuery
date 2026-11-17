"""Real tiles + installed OSM source browser journey. No request interception."""
import argparse
import hashlib
import json
import math
import time
from pathlib import Path
from playwright.sync_api import sync_playwright,expect,Error as PlaywrightError

def run(output,outside_coverage=False):
    output.mkdir(parents=True,exist_ok=True);checks=[];errors=[];requests=[];features=[];dialogs=[];body_errors=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(chromium_sandbox=True,timeout=30000)
        context=browser.new_context(viewport={'width':1440,'height':1000})
        page=context.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
        consent=[False]
        def dialog(d):
            dialogs.append(d.message)
            d.accept() if consent[0] else d.dismiss()
        page.on('dialog',dialog)
        page.on('request',lambda r:requests.append({'url':r.url,'body':r.post_data,'at':time.monotonic()}))
        def response(request):
            r=request.response()
            if r is None:return
            if '/api/infrastructure/features' in r.url:
                try:data=r.json()
                except (PlaywrightError,ValueError) as exc:
                    body_errors.append(dict(url=r.url,status=r.status,error=str(exc)));return
                row=dict(status=r.status,request=r.request.post_data_json,data=data)
                features.append(row);(output/f'features-{len(features)}.json').write_text(json.dumps(row,indent=2))
        page.on('requestfinished',response)
        try:
            page.goto('http://localhost:3000/')
            expect(page.locator('.earth-sphere')).to_have_attribute('data-textured','true',timeout=60000)
            assert not [r for r in requests if 'tile.openstreetmap.org' in r['url'] or '/api/infrastructure/features' in r['url']]
            location=page.get_by_label('Search worldwide locations')
            expect(page.locator('datalist option').first).to_be_attached(timeout=60000)
            location.fill('Ahmedabad, India — city');location.press('Enter')
            expect(page.locator('.leaflet-container')).to_be_visible(timeout=30000)
            assert not [r for r in requests if 'tile.openstreetmap.org' in r['url'] or '/api/infrastructure/features' in r['url']]
            checks.append(dict(check='Fresh globe and rejected consent send no tile/detail requests',status='passed'))
            consent[0]=True;page.get_by_role('button',name='Enable street maps & details').click()
            page.wait_for_function("Array.from(document.querySelectorAll('.leaflet-tile-pane img')).some(i=>i.complete && i.naturalWidth>0)",timeout=60000)
            for _ in range(12):
                if 'Zoom in' not in page.locator('.infrastructure-status').inner_text():break
                if page.locator('.leaflet-control-zoom-in').get_attribute('aria-disabled')=='true':break
                page.locator('.leaflet-control-zoom-in').click();page.wait_for_timeout(650)
            expect(page.locator('.infrastructure-status')).to_contain_text('mapped features',timeout=40000)
            # A previous zoom's successful status can still be visible while
            # Leaflet finishes animating and the 400ms viewport debounce runs.
            page.wait_for_timeout(1200)
            expect(page.locator('.infrastructure-status')).to_contain_text('mapped features',timeout=40000)
            status=page.locator('.infrastructure-status').inner_text();assert 'Local snapshot:' in status and '2026-11-03' in status,status
            actual=features[-1];assert actual['status']==200 and actual['data']['feature_count']>0
            assert actual['data']['source_kind']=='local_extract' and len(actual['data']['source_sha256'])==64
            checks.append(dict(check='Real public OSM tiles and dated local map features',status='passed',details=status,categories=sorted({f['properties']['category'] for f in actual['data']['features']})))
            before=page.locator('.coordinate-box code').inner_text();box=page.locator('.leaflet-container').bounding_box();bounds=actual['request']
            def merc(lat):return math.log(math.tan(math.pi/4+math.radians(lat)/2))
            candidates=[]
            for f in actual['data']['features']:
                g=f['geometry']
                if g['type']=='Point':lon,lat=g['coordinates']
                elif g['type']=='Polygon':
                    ring=g['coordinates'][0][:-1];lon=sum(c[0] for c in ring)/len(ring);lat=sum(c[1] for c in ring)/len(ring)
                else:continue
                x=(lon-bounds['west'])/(bounds['east']-bounds['west']);y=(merc(bounds['north'])-merc(lat))/(merc(bounds['north'])-merc(bounds['south']))
                if .15<x<.85 and .15<y<.75:candidates.append((f,g['type'],x,y))
            candidates.sort(key=lambda v:(v[0]['properties']['category'] not in ('hospital','healthcare'),v[1]!='Point'))
            popup=None
            for f,kind,x,y in candidates[:8]:
                page.mouse.click(box['x']+box['width']*x,box['y']+box['height']*y);page.wait_for_timeout(150)
                if page.locator('.feature-details').count():
                    popup=page.locator('.feature-details').inner_text();href=page.locator('.feature-details a').get_attribute('href');break
            assert popup,'No real mapped-feature popup opened'
            assert href.startswith('https://www.openstreetmap.org/') and href.rsplit('.org/',1)[1] in {f['properties']['osm_id'] for f in actual['data']['features']}
            assert page.locator('.coordinate-box code').inner_text()==before,'Feature click changed analysis AOI'
            for element in page.locator('.feature-details h3, .feature-details dt, .feature-details dd, .feature-details a').all():
                element.scroll_into_view_if_needed()
                assert element.evaluate("e=>{const r=e.getBoundingClientRect();return e.closest('.feature-details').contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2));}"),'A map control or clipped viewport obscures a mapped detail'
            page.locator('.feature-details h3').scroll_into_view_if_needed()
            page.screenshot(path=str(output/'real-popup.png'),full_page=True,animations='disabled')
            checks.append(dict(check='Actual mapped feature popup, public source link, AOI preserved',status='passed',popup=popup,source=href))
            page.locator('.leaflet-popup-close-button').click()
            previous=len(features)
            with page.expect_response(lambda r:'/api/infrastructure/features' in r.url and r.request.post_data_json!=actual['request'],timeout=40000) as moved:
                page.mouse.move(box['x']+box['width']*.6,box['y']+box['height']*.55);page.mouse.down();page.mouse.move(box['x']+box['width']*.35,box['y']+box['height']*.55,steps=12);page.mouse.up()
            moved.value.finished()
            expect(page.locator('.infrastructure-status')).to_contain_text('mapped features',timeout=30000)
            assert len(features)>previous and features[-1]['request']!=actual['request']
            assert page.locator('.coordinate-box code').inner_text()==before,'Map pan changed analysis AOI'
            page.screenshot(path=str(output/'real-moved-map.png'),full_page=True,animations='disabled')
            checks.append(dict(check='Moved viewport reloads its own real data without changing AOI',status='passed',details=page.locator('.infrastructure-status').inner_text()))
            page.get_by_role('button',name='← Earth globe').click();expect(page.locator('.earth-sphere')).to_be_visible()
            checks.append(dict(check='Return to historical globe after live street journey',status='passed'))
            if outside_coverage:
                location=page.get_by_label('Search worldwide locations')
                location.fill('London, United Kingdom — city');location.press('Enter')
                expect(page.locator('.map-title strong')).to_have_text('London, United Kingdom')
                for _ in range(12):
                    if 'Zoom in' not in page.locator('.infrastructure-status').inner_text():break
                    if page.locator('.leaflet-control-zoom-in').get_attribute('aria-disabled')=='true':break
                    page.locator('.leaflet-control-zoom-in').click();page.wait_for_timeout(650)
                page.wait_for_timeout(1200)
                expect(page.locator('.infrastructure-status')).to_contain_text(__import__('re').compile('mapped features|Could not load'),timeout=40000)
                status=page.locator('.infrastructure-status').inner_text()
                assert 'Local snapshot:' not in status and 'keeping loaded' not in status
                assert not page.locator('.feature-details').count()
                if 'mapped features' in status:
                    assert features[-1]['data']['source_kind']=='overpass'
                    checks.append(dict(check='Outside installed coverage uses real Overpass response',status='passed',details=status))
                else:
                    checks.append(dict(check='Outside installed coverage shows actual provider failure without stale India features',status='passed',details=status))
                    started=time.monotonic()
                    with page.expect_response(lambda r:'/api/infrastructure/features' in r.url,timeout=40000):page.get_by_role('button',name='Retry map details').click()
                    expect(page.locator('.infrastructure-status')).to_contain_text('Could not load',timeout=40000)
                    checks.append(dict(check='Explicit retry remains usable during provider cooldown',status='passed',seconds=time.monotonic()-started))
                page.screenshot(path=str(output/'outside-coverage.png'),full_page=True,animations='disabled')
                location.fill('Ahmedabad, India — city');location.press('Enter')
                for _ in range(12):
                    if 'Zoom in' not in page.locator('.infrastructure-status').inner_text():break
                    if page.locator('.leaflet-control-zoom-in').get_attribute('aria-disabled')=='true':break
                    page.locator('.leaflet-control-zoom-in').click();page.wait_for_timeout(650)
                page.wait_for_timeout(1200)
                expect(page.locator('.infrastructure-status')).to_contain_text('Local snapshot:',timeout=40000)
                checks.append(dict(check='Recover to installed region after external failure without refresh',status='passed',details=page.locator('.infrastructure-status').inner_text()))
                page.screenshot(path=str(output/'recovered-local.png'),full_page=True,animations='disabled')
            assert not errors,errors
        except Exception as exc:
            checks.append(dict(status='failed',error=str(exc),url=page.url));page.screenshot(path=str(output/'failure.png'),full_page=True);raise
        finally:
            (output/'journeys.json').write_text(json.dumps(dict(checks=checks,browser_errors=errors,response_body_errors=body_errors,dialogs=dialogs,requests=requests,feature_responses=len(features)),indent=2)+'\n');browser.close()
    print(json.dumps(checks,indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);p.add_argument('--outside-coverage',action='store_true');args=p.parse_args();run(args.output,args.outside_coverage)
