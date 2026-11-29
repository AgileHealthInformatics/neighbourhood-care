"""Browser checks for the tour's analytics consent, with every external request intercepted.

Serves docs/ at the production address https://agilehealthinformatics.github.io/neighbourhood-care/
and a localhost preview, mocks googletagmanager.com, and records whether Google's tag was requested.
No request reaches Google. Needs: pip install playwright && playwright install chromium
(or set CHROMIUM_PATH to an existing Chrome or Chromium). Run: python docs/tour-tools/check_consent.py
"""
import mimetypes, os, sys, tempfile
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.join(HERE, "..")
SHOTS = sys.argv[1] if len(sys.argv) > 1 else os.path.join(tempfile.gettempdir(), "nc-consent-screenshots")
os.makedirs(SHOTS, exist_ok=True)
PROD = "https://agilehealthinformatics.github.io/neighbourhood-care/"
PREVIEW = "http://localhost:8765/neighbourhood-care/"
results = []


def check(name, ok, detail=""):
    results.append((name, ok))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def make_router(gtm_hits):
    def handle(route):
        url = route.request.url
        if "googletagmanager.com" in url:
            gtm_hits.append(url)
            return route.fulfill(status=200, content_type="application/javascript", body="/* mocked gtag */")
        for base in (PROD, PREVIEW):
            if url.startswith(base):
                rel = url[len(base):].split("#")[0].split("?")[0] or "index.html"
                path = os.path.join(DOCS, rel)
                if os.path.isfile(path):
                    ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
                    return route.fulfill(status=200, content_type=ctype, body=open(path, "rb").read())
                return route.fulfill(status=404, body="not found")
        return route.abort()
    return handle


def datalayer(page):
    return page.evaluate("JSON.parse(JSON.stringify((window.dataLayer||[]).map(a => Array.from(a))))")


with sync_playwright() as p:
    path = os.environ.get("CHROMIUM_PATH")
    browser = p.chromium.launch(executable_path=path) if path else p.chromium.launch()

    # 1. Production address: banner shown, nothing requested before a choice.
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    gtm = []
    ctx.route("**/*", make_router(gtm))
    page = ctx.new_page()
    page.goto(PROD)
    page.wait_for_selector("#ahi-analytics-consent")
    check("banner visible on first visit", page.is_visible("#ahi-analytics-consent"))
    check("no Google request before a choice", len(gtm) == 0)
    check("tracking disabled flag set before a choice", page.evaluate("window['ga-disable-G-EF8ZF37K5H'] === true"))
    status = page.inner_text(".ahi-consent-status")
    check("no preview warning on the production address", "preview" not in status, status)
    page.screenshot(path=f"{SHOTS}/banner-light.png")

    # 2. Accept: tag requested, configuration as intended.
    page.click("[data-ahi-choice=accepted]")
    page.wait_for_timeout(300)
    check("Google tag requested after acceptance", len(gtm) == 1 and "id=G-EF8ZF37K5H" in gtm[0], str(gtm))
    check("banner hidden after acceptance", not page.is_visible("#ahi-analytics-consent"))
    dl = datalayer(page)
    config = next((a[2] for a in dl if a[0] == "config"), {})
    check("cookies limited to the tour path", config.get("cookie_path") == "/neighbourhood-care/", str(config.get("cookie_path")))
    check("content group set", config.get("content_group") == "neighbourhood-care-tour")
    check("initial page location has no fragment or query", config.get("page_location") == PROD, config.get("page_location"))
    check("Google signals and ad personalisation off",
          config.get("allow_google_signals") is False and config.get("allow_ad_personalization_signals") is False)
    consent = [a for a in dl if a[0] == "consent"]
    check("consent defaults denied, then analytics granted",
          len(consent) == 2 and consent[0][1] == "default" and consent[0][2]["analytics_storage"] == "denied"
          and consent[1][1] == "update" and consent[1][2] == {"analytics_storage": "granted"})

    # 3. Chapter navigation records a chapter event with the chapter title.
    page.evaluate("location.hash = 'getting-started'")
    page.wait_for_timeout(300)
    events = [a for a in datalayer(page) if a[0] == "event" and a[1] == "tour_chapter_view"]
    ev = events[-1][2] if events else {}
    check("chapter view recorded", len(events) == 1, str(events))
    check("chapter event carries the chapter title", ev.get("page_title") == "Getting started · Neighbourhood Care Tour", ev.get("page_title"))
    check("chapter event location has no fragment", ev.get("page_location") == PROD)
    check("chapter event names the chapter", ev.get("tour_chapter") == "getting-started")
    check("document title follows the chapter", page.title() == "Getting started · Neighbourhood Care Tour", page.title())

    # 4. A later visit remembers acceptance.
    gtm.clear()
    page.reload()
    page.wait_for_timeout(400)
    check("acceptance remembered on reload", len(gtm) == 1 and not page.is_visible("#ahi-analytics-consent"))

    # 5. Privacy settings link reopens the panel; rejecting withdraws and reloads without the tag.
    page.click("footer [data-ahi-privacy-settings]")
    check("privacy settings link opens the panel", page.is_visible("#ahi-analytics-consent"))
    page.screenshot(path=f"{SHOTS}/settings-reopened.png")
    gtm.clear()
    with page.expect_navigation():
        page.click("[data-ahi-choice=rejected]")
    page.wait_for_timeout(400)
    check("no Google request after rejection", len(gtm) == 0, str(gtm))
    saved = page.evaluate("JSON.parse(localStorage.getItem('ahi-analytics-consent')).value")
    check("rejection saved", saved == "rejected")
    check("tracking disabled after rejection", page.evaluate("window['ga-disable-G-EF8ZF37K5H'] === true"))
    page.locator("footer").scroll_into_view_if_needed()
    page.screenshot(path=f"{SHOTS}/footer.png")
    ctx.close()

    # 6. Deep link to a chapter: title set before the tag starts.
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    gtm = []
    ctx.route("**/*", make_router(gtm))
    page = ctx.new_page()
    page.goto(PROD + "#glossary")
    page.wait_for_selector("#ahi-analytics-consent")
    page.click("[data-ahi-choice=accepted]")
    page.wait_for_timeout(300)
    config = next((a[2] for a in datalayer(page) if a[0] == "config"), {})
    check("deep link: initial location has no fragment", config.get("page_location") == PROD)
    check("deep link: title is the chapter's", page.title().startswith("Glossary"), page.title())
    ctx.close()

    # 7. Any other address is a preview: banner works, Google never requested.
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, color_scheme="dark")
    gtm = []
    ctx.route("**/*", make_router(gtm))
    page = ctx.new_page()
    page.goto(PREVIEW)
    page.wait_for_selector("#ahi-analytics-consent")
    check("preview warning shown off production", "preview" in page.inner_text(".ahi-consent-status"))
    page.screenshot(path=f"{SHOTS}/banner-mobile-dark.png")
    page.click("[data-ahi-choice=accepted]")
    page.wait_for_timeout(300)
    check("no Google request on a preview even after acceptance", len(gtm) == 0, str(gtm))
    ctx.close()
    browser.close()

failed = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(failed)} of {len(results)} checks passed")
sys.exit(1 if failed else 0)
