"""Cancel/unmount an uploaded-image question while its response is pending."""
from playwright.sync_api import sync_playwright, expect


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(chromium_sandbox=True)
        page = browser.new_page()
        pending = []
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("**/api/uploads/geotiff/question", lambda route: pending.append(route))
        page.goto("http://localhost:3000/query")
        expect(page.locator("datalist option").first).to_be_attached(timeout=60000)
        page.get_by_role("navigation", name="Project modules").locator('a[href="/uploads"]').click()
        page.get_by_label("Scene GeoTIFF").set_input_files({"name":"fixture.tif", "mimeType":"image/tiff", "buffer":b"fixture"})
        for leave in (False, True):
            with page.expect_request("**/api/uploads/geotiff/question"):
                page.get_by_role("button", name="Answer scene question", exact=True).click()
            if leave:
                page.get_by_role("navigation", name="Project modules").locator('a[href="/reports"]').click()
                expect(page.get_by_text("No report is ready yet.", exact=True)).to_be_visible()
            else:
                page.get_by_role("button", name="Cancel scene analysis").click()
                expect(page.get_by_role("alert")).to_contain_text("cancelled")
                expect(page.get_by_role("button", name="Answer scene question", exact=True)).to_be_enabled()
        assert len(pending) == 2 and not errors, errors
        browser.close()
    print("Specialist cancellation and module-switch checks passed")


if __name__ == "__main__":
    main()
