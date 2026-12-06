"""Real provider result/error followed by local upload and a clean report in one tab."""
import hashlib
import json
from pathlib import Path

from playwright.sync_api import sync_playwright, expect

out = Path('qa-output/resume-20261107T191259Z/provider-recovery')
out.mkdir(parents=True, exist_ok=True)
source = Path('qa-output/verification-20261106T100000Z/live-browser/source.tif')
with sync_playwright() as p:
    browser = p.chromium.launch(chromium_sandbox=True)
    page = browser.new_page(viewport={'width': 1440, 'height': 1000}, accept_downloads=True)
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.goto('http://localhost:3000/analysis')
    expect(page.locator('datalist option').first).to_be_attached(timeout=60000)
    location = page.get_by_label('Search worldwide locations')
    location.fill('Ahmedabad, India — city'); location.press('Enter')
    with page.expect_response(lambda r: '/api/analysis/question' in r.url, timeout=180000) as pending:
        page.get_by_role('button', name='Analyze real satellite scene').click()
    response = pending.value
    if response.ok:
        expect(page.locator('.result-status')).to_be_visible(timeout=60000)
    else:
        expect(page.locator('.api-error').first).to_be_visible(timeout=15000)
    expect(page.get_by_role('button', name='Analyze real satellite scene')).to_be_enabled()
    page.screenshot(path=str(out/'provider-outcome.png'), full_page=True)
    page.get_by_role('navigation', name='Project modules').locator('a[href="/uploads"]').click()
    page.locator('input[type="file"]').set_input_files(source)
    expect(page.locator('.result-status')).to_be_visible(timeout=30000)
    page.get_by_role('navigation', name='Project modules').locator('a[href="/reports"]').click()
    with page.expect_download() as pending:
        page.get_by_role('button', name='Download JSON report').click()
    report_path = out/'upload-after-provider-report.json'
    pending.value.save_as(report_path)
    report = json.loads(report_path.read_text())
    assert report['question_plan'] is None
    assert report['verified_analysis'] is None and report['optional_history_error'] is None
    assert report['model_landcover_analysis']['source_sha256'] == hashlib.sha256(source.read_bytes()).hexdigest()
    assert not errors, errors
    page.screenshot(path=str(out/'upload-report.png'), full_page=True)
    browser.close()
(out/'result.json').write_text(json.dumps({'status': 'passed', 'satellite_http_status': response.status,
    'upload_recovery': 'passed', 'clean_report': 'passed', 'browser_errors': errors}, indent=2))
