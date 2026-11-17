"""Fresh real-browser unsupported-question recovery; no API interception."""
import argparse
import json
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def run(output):
    output.mkdir(parents=True, exist_ok=True)
    rows, errors = [], []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(chromium_sandbox=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
        page.on("pageerror", lambda error: errors.append(str(error)))
        try:
            page.goto("http://localhost:3000/query")
            expect(page.locator("datalist option").first).to_be_attached(timeout=60000)
            location = page.get_by_label("Search worldwide locations")
            location.fill("Ahmedabad, India — city")
            location.press("Enter")
            question = page.get_by_role("textbox", name="Satellite image question")
            question.fill("Is this water safe to drink?")
            with page.expect_response("**/api/analysis/plan") as response:
                page.get_by_role("button", name="Send query").click()
            assert response.value.status == 422
            expect(page.locator(".api-error")).to_contain_text("water safety")
            expect(page.get_by_role("button", name="Send query")).to_be_enabled()
            assert page.url.endswith("/query")
            page.screenshot(path=str(output / "unsupported.png"), full_page=True)
            rows.append({"check": "Unsupported measurement rejected; controls recover", "status": "passed"})
            question.fill("Measure vegetation coverage")
            page.get_by_role("button", name="Send query").click()
            page.wait_for_url("**/analysis", timeout=60000)
            expect(page.locator(".result-status")).to_be_visible(timeout=180000)
            expect(page.locator(".api-error")).to_have_count(0)
            page.get_by_role("navigation", name="Project modules").locator('a[href="/reports"]').click()
            with page.expect_download() as download:
                page.get_by_role("button", name="Download JSON report").click()
            destination = output / "recovered-report.json"
            download.value.save_as(destination)
            report = json.loads(destination.read_text())
            assert report["question_plan"]["mode"] == "current"
            assert report["query"]["question"] == "Measure vegetation coverage"
            assert report["query"]["analysis_mode"] == "current"
            rows.append({"check": "Supported retry executes actual optical tool and exports its own plan", "status": "passed"})
            page.screenshot(path=str(output / "recovered-report.png"), full_page=True)
            assert not errors, errors
        except Exception as error:
            rows.append({"status": "failed", "error": str(error), "url": page.url})
            page.screenshot(path=str(output / "failure.png"), full_page=True)
            raise
        finally:
            (output / "journeys.json").write_text(json.dumps({"checks": rows, "browser_errors": errors}, indent=2))
            browser.close()
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    run(parser.parse_args().output)
