"""Run from the project root with Python Playwright and Chromium installed."""
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def check(page, base):
    page.goto(base + "/#library")
    tile = page.locator(".collection a.tile").first
    tile.wait_for()
    assert tile.bounding_box()["y"] < 500
    assert "2 / 3 owned" in tile.inner_text()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    tile.click()
    page.locator(".strip.spines").wait_for()
    assert page.locator(".spineNumber").all_text_contents() == ["01", "02", "03"]
    assert "1 read" in page.locator(".shelfStats").inner_text()
    page.locator("[data-act=nextGap]").click()
    assert page.evaluate("document.activeElement.closest('.volume').querySelector('.caption').textContent") == "Vol. 3"
    page.keyboard.press("ArrowLeft")
    assert page.evaluate("document.activeElement.closest('.volume').classList.contains('unverified')")
    for view in ("gallery", "list", "spines"):
        page.locator(f"[data-view={view}]").click()
        page.locator(".strip." + view).wait_for()
        assert page.locator(".volume.done .tick").count() == 2
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator("[data-view=list]").click()
    page.reload()
    page.locator(".strip.list").wait_for()
    page.locator("[data-view=spines]").click()
    page.locator(".volume").first.wait_for()
    assert page.locator(".volume.done .tick").count() == 2
    assert "2 / 3 owned" in page.locator(".shelf .count").first.inner_text()
    if page.viewport_size["width"] <= 750:
        hero = page.locator(".backdrop").bounding_box()
        title = page.locator("h1").bounding_box()
        assert title["y"] >= hero["y"] + hero["height"] or title["x"] >= hero["x"] + hero["width"]
    page.locator(".unverified .poster").click()
    assert page.locator("dialog [data-act=feedOwn]").get_attribute("aria-pressed") == "true"
    page.keyboard.press("Escape")
    page.locator(".volume .poster").first.click()
    page.locator(".coverWash img").wait_for()
    assert page.locator(".coverWash img").evaluate("i => i.currentSrc.endsWith('/red')")
    assert page.locator("dialog").evaluate("d => d.scrollWidth <= d.clientWidth")
    assert page.locator("dialog [data-act=feedOwn]").bounding_box()["height"] >= 44
    page.locator("dialog [data-act=detail]").click()
    page.locator(".coverWash img[src$=blue]").wait_for()
    page.get_by_text("Confirm this edition", exact=True).click()
    page.locator("dialog").wait_for(state="hidden")
    assert app.STORE.load_personal()["owned"] == ["9780316342032", "slot:demo:manga:2"]
    page.reload()
    page.locator(".volume.done .tick").first.wait_for()
    assert page.locator(".volume.done .tick").count() == 2
    page.locator("[data-act=gaps]").click()
    assert page.locator(".volume .caption").all_text_contents() == ["Vol. 3"]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as pw:
        os.environ.update(DATA_DIR=folder, SHELFCHECK_PASSWORD="browser-test")
        import app
        from test_app import book

        app.providers.profile.update(revision=1, providers=[])
        books = [dict(book(n, "manga", isbn, "2020-01-01"), synopsis="A volume synopsis.",
                      image="https://example.test/" + colour)
                 for n, isbn, colour in [(1, "9780316315302", "red"), (1, "9780316342032", "blue"),
                                         (3, "9780316268691", "blue")]]
        app.catalog = {"demo": dict(title="A Certain Scientific Railgun and a very long title",
                                   volumeCounts={"manga": 3}, kind="manga", genres=[], books=books,
                                   seasons=[], metadataAt=time.time())}
        app.STORE.save_series("demo", app.catalog["demo"])
        app.household.edit(app.STORE, app.catalog, dict(reader="Household",
                           volume=["demo","manga","2"],status="Read",paid=None))
        app.personal.update(following=["demo"], owned=["slot:demo:manga:1", "slot:demo:manga:2"])
        app.sources.quotes = lambda isbn: dict(rows=[], at=time.time())
        server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        for width in (320, 375, 750, 1280):
            app.personal.update(owned=["slot:demo:manga:1", "slot:demo:manga:2"])
            page = browser.new_page(viewport=dict(width=width, height=800),
                                    http_credentials=dict(username="shelfcheck", password="browser-test"))
            page.set_default_timeout(3000)
            page.route("https://example.test/**", lambda route: route.fulfill(
                content_type="image/svg+xml", body='<svg xmlns="http://www.w3.org/2000/svg" width="200" height="300">'
                '<rect width="200" height="300" fill="' + route.request.url.split("/")[-1] + '"/></svg>'))
            check(page, f"http://127.0.0.1:{server.server_port}")
            print("Passed", width)
            page.close()
        app.catalog["long"] = dict(title="Mixed formats", volumeCounts={"manga": 105, "novel": 3},
                                   books=[], kind="manga", genres=[], seasons=[], metadataAt=time.time())
        app.STORE.save_series("long", app.catalog["long"])
        app.personal.update(following=["long"], owned=[f"slot:long:manga:{n}" for n in range(1, 104)])
        for width in (320, 768, 1280):
            page = browser.new_page(viewport=dict(width=width, height=800),
                                    http_credentials=dict(username="shelfcheck", password="browser-test"))
            page.set_default_timeout(3000)
            page.goto(f"http://127.0.0.1:{server.server_port}/#long")
            page.locator(".printShelf[data-format=manga] [data-act=nextGap]").click()
            assert page.evaluate("document.activeElement.closest('.volume').querySelector('.caption').textContent") == "Vol. 104"
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.locator(".formatBar [data-kind=manga]").click()
            page.locator("[data-act=gaps]").click()
            assert page.locator(".volume .caption").all_text_contents() == ["Vol. 104", "Vol. 105"]
            page.close()
            print("Passed mixed formats", width)
        browser.close()
        server.shutdown()
        server.server_close()
        app.STORE.close()
