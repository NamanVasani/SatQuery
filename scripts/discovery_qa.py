"""Fresh-session discovery checks for partial geography, duplicate names and offline API docs."""
import argparse
import json
from pathlib import Path
from playwright.sync_api import sync_playwright,expect

def run(output):
    output.mkdir(parents=True,exist_ok=True);checks=[];errors=[];external=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(chromium_sandbox=True)
        context=browser.new_context(viewport={'width':390,'height':844},reduced_motion='reduce',has_touch=True,is_mobile=True)
        page=context.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
        page.on('request',lambda r:external.append(r.url) if r.url.startswith('http') and not r.url.startswith(('http://localhost:3000','http://127.0.0.1:8004')) else None)
        page.route('**/data/states.geojson',lambda route:route.fulfill(status=503,body='unavailable'))
        page.goto('http://localhost:3000/query')
        expect(page.get_by_role('alert')).to_contain_text('Some location lists could not load',timeout=30000)
        location=page.get_by_label('Search worldwide locations')
        location.fill('Ahmedabad, India — city');location.press('Enter')
        expect(page.locator('.coordinate-box code')).to_contain_text('72.5131')
        options=page.locator('datalist option').evaluate_all("options=>options.map(o=>o.value).filter(v=>v.startsWith('Yulin, China'))")
        assert len(options)==2 and len(set(options))==2,options
        bounds=[]
        for label in options:
            location.fill(label);location.press('Enter');bounds.append(page.locator('.coordinate-box code').inner_text())
        assert bounds[0]!=bounds[1]
        checks.append({'check':'Partial geography usable, duplicate city names resolve distinctly','status':'passed','options':options,'bounds':bounds})
        page.unroute('**/data/states.geojson')
        page.get_by_role('button',name='Retry location data').click()
        expect(page.get_by_text('Some location lists could not load',exact=False)).to_have_count(0,timeout=30000)
        checks.append({'check':'Location-data failure recovers after retry','status':'passed'})
        assert not external,external
        page.screenshot(path=str(output/'recovered-locations.png'),full_page=True)
        docs=context.new_page();docs.on('pageerror',lambda e:errors.append(str(e)))
        docs.goto('http://127.0.0.1:8004/docs')
        docs.locator('#endpoint').select_option('GET /health')
        docs.get_by_role('button',name='Send local request').click()
        expect(docs.locator('#result')).to_contain_text('HTTP 200')
        expect(docs.locator('#result')).to_contain_text('credentials_configured')
        assert not docs.evaluate("performance.getEntriesByType('resource').some(r=>r.name.startsWith('https://'))")
        docs.screenshot(path=str(output/'local-api-docs.png'),full_page=True)
        assert docs.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),'API docs overflow mobile viewport'
        checks.append({'check':'CSP-enabled API explorer makes actual local health request without external resources','status':'passed'})
        touch=context.new_page();touch.on('dialog',lambda d:d.dismiss());touch.on('pageerror',lambda e:errors.append(str(e)))
        touch.goto('http://localhost:3000/')
        expect(touch.locator('.earth-sphere')).to_have_attribute('data-textured','true',timeout=60000)
        expect(touch.locator('.earth-country').first).to_be_attached()
        original=touch.locator('.earth-country').first.get_attribute('d')
        bounds=touch.locator('.earth-ocean').bounding_box();x=bounds['x']+bounds['width']/2;y=bounds['y']+bounds['height']/2
        cdp=context.new_cdp_session(touch)
        cdp.send('Input.dispatchTouchEvent',{'type':'touchStart','touchPoints':[{'x':x,'y':y}]})
        for step in range(1,6):cdp.send('Input.dispatchTouchEvent',{'type':'touchMove','touchPoints':[{'x':x+step*10,'y':y+step*2}]})
        cdp.send('Input.dispatchTouchEvent',{'type':'touchEnd','touchPoints':[]})
        assert touch.locator('.earth-country').first.get_attribute('d')!=original
        expect(touch.locator('.earth-sphere')).to_be_visible();expect(touch.locator('.leaflet-container')).to_have_count(0)
        touch.screenshot(path=str(output/'touch-globe.png'),full_page=True)
        checks.append({'check':'Real touch drag rotates globe without selecting a country, reduced motion mobile session','status':'passed'})
        assert not errors,errors
        browser.close()
    (output/'discovery.json').write_text(json.dumps({'checks':checks,'browser_errors':errors,'external_requests':external},indent=2)+'\n')
    print(json.dumps(checks,indent=2))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);run(parser.parse_args().output)
