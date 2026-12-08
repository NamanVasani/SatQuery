"""Headless walkthrough of sign-up, every question card, AI Query, Reports and the admin page.

Runs against a live frontend + API (real Sentinel data, so it needs Copernicus
keys and, for AI Query, Ollama). Example:

    SATQUERY_WEB=http://127.0.0.1:3000 SATQUERY_ADMIN_PASSWORD=... \\
        backend/.venv/bin/python scripts/auth_reports_walkthrough.py --shots qa-output/walkthrough

The admin account must already exist (python -m app.accounts create-admin ...).

When the fixed ports 3000/8004 are taken (for example by your own running copy),
pass --web-socket and --api-socket: the browser still uses the usual addresses,
but every request to 127.0.0.1:3000 / :8004 is answered through those Unix
sockets, so nothing touches the running copy and no other port is opened.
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
# (question card, words the answer must contain, pictures shown: natural colour + highlight map if any)
OPTICAL = [
    ("vegetation", "Vegetation", 2),
    ("dense_vegetation", "Dense vegetation", 2),  # NDVI map: all vegetation, brighter = denser
    ("leaf_moisture", "low leaf moisture", 1),
    ("surface_water", "Surface-water", 2),
    ("open_water", "Open water", 1),
    ("built_up", "Built-up", 2),
    ("bare_soil", "Bare soil", 1),
]
RADAR = [
    ("surface_water", "surface water"),
    ("open_water", "Calm open water"),
    ("vegetation", "vegetation-like radar signal"),
    ("rough_surface", "Rough surfaces"),
]


def install_socket_routes(context, web_socket: str, api_socket: str) -> None:
    import httpx

    clients = {
        "http://127.0.0.1:3000": httpx.Client(transport=httpx.HTTPTransport(uds=web_socket), timeout=300),
        "http://127.0.0.1:8004": httpx.Client(transport=httpx.HTTPTransport(uds=api_socket), timeout=300),
    }

    def handle(route):
        request = route.request
        origin = next((o for o in clients if request.url.startswith(o + "/") or request.url == o), None)
        if origin is None:
            if re.match(r"https?://(127\.0\.0\.1|localhost)", request.url):
                return route.abort()  # never reach a real local server
            return route.continue_()
        headers = {k: v for k, v in request.headers.items() if k.lower() not in ("host", "content-length")}
        headers["host"] = "127.0.0.1"
        response = clients[origin].request(
            request.method, request.url, headers=headers, content=request.post_data_buffer
        )
        out = {k: v for k, v in response.headers.items() if k.lower() not in ("content-encoding", "content-length", "transfer-encoding")}
        route.fulfill(status=response.status_code, headers=out, body=response.content)

    context.route("**/*", handle)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--shots", type=Path, default=Path("qa-output/walkthrough"))
    parser.add_argument("--web-socket", help="Unix socket serving the built frontend")
    parser.add_argument("--api-socket", help="Unix socket serving the API")
    args = parser.parse_args()
    args.shots.mkdir(parents=True, exist_ok=True)
    email = f"walk-{secrets.token_hex(4)}@example.com"
    password = "walkthrough-" + secrets.token_hex(4)
    steps: list[str] = []
    answers: dict[str, str] = {}
    seen_text: dict[str, str] = {}

    def shot(page, name):
        page.screenshot(path=str(args.shots / f"{len(steps) + 1:02d}-{name}.png"), full_page=True)
        seen_text[name] = page.locator("body").inner_text()
        steps.append(name)
        print("ok:", name, flush=True)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
        if args.web_socket and args.api_socket:
            install_socket_routes(context, args.web_socket, args.api_socket)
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
        cards = page.get_by_role("radiogroup", name="Optical question").get_by_role("radio")
        expect(cards).to_have_count(len(OPTICAL))
        for value, expected, pictures in OPTICAL:
            page.locator(f'.question-card:has(input[value="{value}"])').first.click()
            expect(page.locator(f'input[name="Optical question"][value="{value}"]')).to_be_checked()
            page.get_by_role("button", name="Answer with satellite image").click()
            expect(page.locator(".answer-card h2")).to_contain_text(expected, timeout=ANALYSIS_TIMEOUT)
            expect(page.locator(".result-image img")).to_have_count(pictures, timeout=ANALYSIS_TIMEOUT)
            answers[f"optical {value}"] = page.locator(".answer-card h2").inner_text()
            shot(page, f"optical-{value}")

        page.locator(".module-nav").get_by_role("link", name="SAR Radar", exact=True).click()
        cards = page.get_by_role("radiogroup", name="Radar question").get_by_role("radio")
        expect(cards).to_have_count(len(RADAR))
        for value, expected in RADAR:
            page.locator(f'.question-card:has(input[value="{value}"])').first.click()
            page.get_by_role("button", name="Answer with radar").click()
            expect(page.locator(".answer-card h2")).to_contain_text(expected, timeout=ANALYSIS_TIMEOUT)
            expect(page.locator(".result-image img")).to_have_count(1, timeout=ANALYSIS_TIMEOUT)
            answers[f"radar {value}"] = page.locator(".answer-card h2").inner_text()
            shot(page, f"sar-{value}")

        page.locator(".module-nav").get_by_role("link", name="AI Query", exact=True).click()
        page.get_by_label("Satellite image question").fill("How much water is in this area right now?")
        page.get_by_role("button", name="Send query").click()
        expect(page).to_have_url(re.compile(r"/analysis$"), timeout=ANALYSIS_TIMEOUT)
        expect(page.locator(".answer-card h2")).to_contain_text("Surface-water", timeout=ANALYSIS_TIMEOUT)
        expect(page.locator(".result-image img")).to_have_count(2, timeout=ANALYSIS_TIMEOUT)
        page.wait_for_timeout(1500)
        shot(page, "ai-query-routed")

        # Free wording for a newer question: routed to the bare-soil card, unsupported wording refused.
        page.locator(".module-nav").get_by_role("link", name="AI Query", exact=True).click()
        page.get_by_label("Satellite image question").fill("How much bare soil is in this area?")
        page.get_by_role("button", name="Send query").click()
        expect(page).to_have_url(re.compile(r"/analysis$"), timeout=ANALYSIS_TIMEOUT)
        expect(page.locator(".answer-card h2")).to_contain_text("Bare soil", timeout=ANALYSIS_TIMEOUT)
        expect(page.locator('input[name="Optical question"][value="bare_soil"]')).to_be_checked()
        answers["ai query bare soil"] = page.locator(".answer-card h2").inner_text()
        shot(page, "ai-query-bare-soil")
        page.locator(".module-nav").get_by_role("link", name="AI Query", exact=True).click()
        page.get_by_label("Satellite image question").fill("How much snow is in this area?")
        page.get_by_role("button", name="Send query").click()
        expect(page.locator("[role=alert]").first).to_be_visible(timeout=ANALYSIS_TIMEOUT)
        shot(page, "ai-query-refused")

        page.locator(".module-nav").get_by_role("link", name="Reports", exact=True).click()
        items = page.locator(".report-history li")
        saved = len(OPTICAL) + len(RADAR) + 2
        expect(items).to_have_count(saved, timeout=30_000)
        thumbs = page.locator(".report-thumbs img")
        pictures = sum(count for _, _, count in OPTICAL) + len(RADAR) + 2 + 1  # AI Query: water 2, bare soil 1
        expect(thumbs).to_have_count(pictures, timeout=30_000)
        page.wait_for_function(
            "() => [...document.querySelectorAll('.report-thumbs img')].every(i => i.complete && i.naturalWidth > 0)",
            timeout=30_000,
        )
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
        expect(items).to_have_count(saved - 1, timeout=15_000)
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
    for name, answer in answers.items():
        print(f"answer · {name}: {answer}")
    print("walkthrough passed:", ", ".join(steps))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
