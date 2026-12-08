"""Headless walkthrough of sign-up, dropdown analyses, AI Query, Reports and the admin page.

Runs against a live frontend + API (real Sentinel data, so it needs Copernicus
keys and, for AI Query, Ollama). Example:

    SATQUERY_WEB=http://127.0.0.1:3000 SATQUERY_ADMIN_PASSWORD=... \\
        backend/.venv/bin/python scripts/auth_reports_walkthrough.py --shots qa-output/walkthrough

The admin account must already exist (python -m app.accounts create-admin ...).
"""
import argparse
import os
import re
import secrets
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

WEB = os.environ.get("SATQUERY_WEB", "http://127.0.0.1:3000").rstrip("/")
ADMIN_EMAIL = os.environ.get("SATQUERY_ADMIN_EMAIL", "admin@satquery.local")
ADMIN_PASSWORD = os.environ.get("SATQUERY_ADMIN_PASSWORD", "")
PLACE = os.environ.get("SATQUERY_PLACE", "Ahmedabad, India — city")
# Internal wording that must not appear anywhere in the app's pages.
FORBIDDEN = re.compile(
    r"\b(LLM|ONNX|U-?Net|DeepLab\w*|benchmark|provenance|SHA-256|JSON|DLP|RSVQA|VRSBench|IoU|holdout|checkpoint)\b"
)
ANALYSIS_TIMEOUT = 240_000


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--shots", type=Path, default=Path("qa-output/walkthrough"))
    args = parser.parse_args()
    args.shots.mkdir(parents=True, exist_ok=True)
    email = f"walk-{secrets.token_hex(4)}@example.com"
    password = "walkthrough-" + secrets.token_hex(4)
    steps: list[str] = []
    seen_text: dict[str, str] = {}

    def shot(page, name):
        page.screenshot(path=str(args.shots / f"{len(steps) + 1:02d}-{name}.png"), full_page=True)
        seen_text[name] = page.locator("body").inner_text()
        steps.append(name)
        print("ok:", name, flush=True)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
        page = context.new_page()
        page.on("dialog", lambda dialog: dialog.accept())

        page.goto(f"{WEB}/analysis")
        expect(page).to_have_url(re.compile(r"/login$"), timeout=30_000)
        expect(page.get_by_role("heading", name="Sign in")).to_be_visible()
        shot(page, "login-required")

        page.get_by_role("link", name="Create an account").click()
        page.get_by_label("Email").fill(email)
        page.get_by_label("Password").fill(password)
        page.get_by_role("button", name="Create account").click()
        expect(page.get_by_role("heading", name="Explore our Earth.")).to_be_visible(timeout=30_000)
        expect(page.get_by_text(email)).to_be_visible()
        shot(page, "signed-up-home")

        page.locator(".module-nav").get_by_role("link", name="Optical Analysis", exact=True).click()
        page.get_by_label("Search worldwide locations").first.fill(PLACE)
        expect(page.locator(".selected-location strong")).to_contain_text("Ahmedabad", timeout=30_000)
        select = page.get_by_label("Optical question")
        expect(select.locator("option")).to_have_count(3)
        select.select_option("ndvi")
        page.get_by_role("button", name="Answer with satellite image").click()
        expect(page.locator(".answer-card h2")).to_contain_text("Vegetation", timeout=ANALYSIS_TIMEOUT)
        expect(page.locator(".result-image img")).to_have_count(2, timeout=ANALYSIS_TIMEOUT)
        shot(page, "optical-vegetation")

        page.locator(".module-nav").get_by_role("link", name="SAR Radar", exact=True).click()
        select = page.get_by_label("Radar question")
        expect(select.locator("option")).to_have_count(2)
        select.select_option("ndwi")
        page.get_by_role("button", name="Answer with radar").click()
        expect(page.locator(".answer-card h2")).to_contain_text("surface water", timeout=ANALYSIS_TIMEOUT)
        expect(page.locator(".result-image img")).to_have_count(1, timeout=ANALYSIS_TIMEOUT)
        shot(page, "sar-water")

        page.locator(".module-nav").get_by_role("link", name="AI Query", exact=True).click()
        page.get_by_label("Satellite image question").fill("How much water is in this area right now?")
        page.get_by_role("button", name="Send query").click()
        expect(page).to_have_url(re.compile(r"/analysis$"), timeout=ANALYSIS_TIMEOUT)
        expect(page.locator(".answer-card h2")).to_contain_text("Surface-water", timeout=ANALYSIS_TIMEOUT)
        expect(page.locator(".result-image img")).to_have_count(2, timeout=ANALYSIS_TIMEOUT)
        page.wait_for_timeout(1500)
        shot(page, "ai-query-routed")

        page.locator(".module-nav").get_by_role("link", name="Reports", exact=True).click()
        items = page.locator(".report-history li")
        expect(items).to_have_count(3, timeout=30_000)
        expect(items.first.locator("img").first).to_be_visible()
        shot(page, "reports-list")
        items.first.get_by_role("button", name="Open").click()
        expect(page.locator(".report-view .answer-card h2")).to_be_visible()
        expect(page.locator(".report-view .result-image").first).to_be_visible()
        shot(page, "report-opened")
        with page.expect_download() as download_info:
            items.first.get_by_role("button", name="Download PDF").click()
        pdf = Path(download_info.value.path()).read_bytes()
        assert pdf.startswith(b"%PDF") and download_info.value.suggested_filename.endswith(".pdf")
        (args.shots / "report.pdf").write_bytes(pdf)
        steps.append("pdf-downloaded")
        items.first.get_by_role("button", name="Delete").click()
        expect(items).to_have_count(2, timeout=15_000)
        shot(page, "report-deleted")

        page.get_by_role("button", name="Sign out").click()
        expect(page).to_have_url(re.compile(r"/login$"), timeout=15_000)
        steps.append("signed-out")

        if ADMIN_PASSWORD:
            page.get_by_label("Email").fill(ADMIN_EMAIL)
            page.get_by_label("Password").fill(ADMIN_PASSWORD)
            page.get_by_role("button", name="Sign in").click()
            page.locator(".module-nav").get_by_role("link", name="Admin", exact=True).click()
            row = page.locator(".admin-table tr", has_text=email)
            expect(row).to_contain_text("2")
            shot(page, "admin-users")
        browser.close()

    bad = {name: FORBIDDEN.findall(text) for name, text in seen_text.items() if FORBIDDEN.search(text)}
    if bad:
        print("internal wording found:", bad, file=sys.stderr)
        return 1
    print("walkthrough passed:", ", ".join(steps))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
