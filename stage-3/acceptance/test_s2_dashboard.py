"""Stage 2 dashboard in a real browser (Playwright Chromium): L290-L305, D26."""
from __future__ import annotations

import time
from urllib.parse import urlsplit

import httpx
import pytest

import helpers as h
from helpers import ok

sync_api = pytest.importorskip("playwright.sync_api")

ECOS = ["plain", "wren", "heron", "crane"]
FIRST = {"plain": "1.0.0", "wren": "1.0.0+b1", "heron": "1.0.0", "crane": "0:1.0"}
RELEASED = {"plain": "1.0.0", "wren": "1.0.0", "heron": "1.0", "crane": "1.0"}
WAIT = 8.0


def build_fleet(w):
    """64 exposures over four deployments and four ecosystems; some exploited, some overdue,
    one both. Versions are scanned in a spelling other than the release's (L302)."""
    for eco in ECOS:
        ok(w.release("libz", RELEASED[eco], 0, eco=eco), 201)
    n = 0
    for eco, count in (("heron", 6), ("wren", 5), ("crane", 3), ("plain", 2)):
        for _ in range(count):
            n += 1
            sev = 95 if n % 3 == 0 else 50
            ok(w.advise(f"A{n:02d}", ranges=[{"introduced": None, "fixed": None}], severity=sev,
                        eco=eco, day=0), 201)
    for dep in ("d1", "d2", "d3", "d10"):
        ok(w.scan(dep, 0, {(e, "libz"): FIRST[e] for e in ECOS}))
    ok(w.flag("A01", 1))
    ok(w.flag("A03", 1))                 # A03 has severity 95: exploited and overdue
    ok(w.release("other", "1.0.0", 10), 201)   # day 10: severity-95 exposures overdue


def api_rows(w, eco=""):
    params = {"limit": 50}
    if eco:
        params["ecosystem"] = eco
    return ok(w.ops.get("/exposures", params=params))["exposures"]


def state(e):
    return "exploited" if e["exploited"] else "overdue" if e["overdue"] else "open"


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser):
    ctx = browser.new_context()
    pg = ctx.new_page()
    pg.requests_seen = []
    pg.on("request", lambda r: pg.requests_seen.append(r.url))
    yield pg
    ctx.close()


def visible(page, selector):
    return [el.get_attribute("data-testid") for el in page.query_selector_all(selector)
            if el.is_visible()]


def fleet_visible(page):
    return visible(page, '[data-testid^="summary-"]') + visible(page, '[data-testid^="exposure-"]')


def row_ids(page):
    return page.evaluate("""() => {
        const c = document.querySelector('[data-testid="exposures"]');
        return c ? Array.from(c.children).map(x => x.getAttribute('data-testid')) : null;
    }""")


def wait_for(fn, what):
    deadline = time.monotonic() + WAIT
    last = None
    while time.monotonic() < deadline:
        try:
            last = fn()
            if last is True:
                return
        except Exception as exc:  # noqa: BLE001 - keep polling while the page renders
            last = repr(exc)
        time.sleep(0.1)
    raise AssertionError(f"timed out waiting for {what}; last: {last}")


def open_with(page, token):
    page.fill('[data-testid="dashboard-token"]', token)
    page.click('[data-testid="dashboard-open"]')


def expect_fleet(page, w, eco=""):
    want = api_rows(w, eco)
    ids = [f"exposure-{e['deployment_id']}/{e['advisory_id']}" for e in want]
    wait_for(lambda: row_ids(page) == ids, f"rows {ids[:3]}... ({len(ids)})")
    s = w.summary()
    for field, tid in (("day", "summary-day"), ("open_exposures", "summary-open-exposures"),
                       ("overdue", "summary-overdue"), ("exploited_open", "summary-exploited-open"),
                       ("risk", "summary-risk")):
        loc = page.locator(f'[data-testid="{tid}"]')
        wait_for(lambda: loc.is_visible() and loc.inner_text().strip() == str(s[field]),
                 f"{tid} == {s[field]}")
    for e in want:
        base = f"exposure-{e['deployment_id']}/{e['advisory_id']}"
        cells = {suffix: page.locator(f'[data-testid="{base}-{suffix}"]').inner_text().strip()
                 for suffix in ("package", "version", "due", "state")}
        assert cells == {"package": f"{e['ecosystem']} {e['package']}", "version": e["version"],
                         "due": str(e["fix_by"]), "state": state(e)}, (base, cells)
        assert page.locator(f'[data-testid="{base}"]').is_visible()
    err = page.query_selector('[data-testid="dashboard-error"]')
    assert err is None or not err.is_visible(), "L296: error shown with the ops token"
    return want


def expect_error(page):
    loc = page.locator('[data-testid="dashboard-error"]')
    wait_for(lambda: loc.is_visible() and bool(loc.inner_text().strip()), "dashboard-error")
    wait_for(lambda: fleet_visible(page) == [], "no fleet shown with the error")


def test_dashboard_served_without_token(w):                          # L290, D26
    r = httpx.get(f"{h.BASE_URL}/dashboard", timeout=h.TIMEOUT)
    assert r.status_code == 200
    assert r.headers["content-type"].lower().replace(" ", "") == "text/html;charset=utf-8"
    r = httpx.get(f"{h.BASE_URL}/dashboard", headers={"Authorization": "Bearer nope"},
                  timeout=h.TIMEOUT)
    assert r.status_code == 200


def test_dashboard_flow_in_browser(w, page):                          # L291-L305
    build_fleet(w)
    page.goto(f"{h.BASE_URL}/dashboard")
    origin = urlsplit(h.BASE_URL)
    # L305: nothing of the fleet before a successful open
    page.wait_for_selector('[data-testid="dashboard-open"]')
    assert fleet_visible(page) == []
    err0 = page.query_selector('[data-testid="dashboard-error"]')
    assert err0 is None or not err0.is_visible()
    for tid in ("dashboard-token", "dashboard-open", "dashboard-refresh", "exposures-ecosystem"):
        assert page.query_selector(f'[data-testid="{tid}"]') is not None, tid
    tag = page.evaluate("""() => {
        const s = document.querySelector('[data-testid="exposures-ecosystem"]');
        return [s.tagName, Array.from(s.options).map(o => o.value)];
    }""")
    assert tag[0] == "SELECT" and sorted(tag[1]) == sorted(["", *ECOS]), tag     # L298
    inp = page.evaluate("""() => {
        const i = document.querySelector('[data-testid="dashboard-token"]');
        return [i.tagName, (i.getAttribute('type') || 'text').toLowerCase()];
    }""")
    assert inp[0] == "INPUT" and inp[1] in ("text", "password"), inp            # L293

    # wrong tokens: team, feed, scanner, unknown, empty -> error, no fleet (L296)
    for bad in (h.T1, h.FEED, h.SCANNER, "nope", ""):
        open_with(page, bad)
        expect_error(page)

    # the ops token: summary and the first 50 rows of GET /exposures (L294, L297, L299-L304)
    open_with(page, h.OPS)
    rows = expect_fleet(page, w)
    assert len(rows) == 50 and len(api_rows(w)) == 50
    assert ok(w.ops.get("/exposures", params={"limit": 50}))["has_more"] is True
    assert {state(e) for e in rows} == {"exploited", "overdue", "open"}
    both = [e for e in rows if e["exploited"] and e["overdue"]]
    assert both, "fleet must contain an exposure both exploited and overdue"

    # the ecosystem filter (L298, L299)
    for eco in ["heron", "crane", "wren", "plain", ""]:
        page.select_option('[data-testid="exposures-ecosystem"]', eco)
        expect_fleet(page, w, eco)

    # refresh keeps the token and the filter, reads the fleet again (L295)
    page.select_option('[data-testid="exposures-ecosystem"]', "crane")
    expect_fleet(page, w, "crane")
    ok(w.advise("NEW", package="libz", ranges=[{"introduced": None, "fixed": "9.0"}],
                severity=99, eco="crane", day=11), 201)
    page.click('[data-testid="dashboard-refresh"]')
    rows = expect_fleet(page, w, "crane")
    assert any(e["advisory_id"] == "NEW" for e in rows)
    assert page.input_value('[data-testid="dashboard-token"]') == h.OPS
    assert page.input_value('[data-testid="exposures-ecosystem"]') == "crane"

    # a wrong token after a success hides the fleet (L296); the ops token shows it again
    open_with(page, h.T2)
    expect_error(page)
    open_with(page, h.OPS)
    expect_fleet(page, w, page.input_value('[data-testid="exposures-ecosystem"]'))

    # L291: nothing loaded from any other host
    foreign = [u for u in page.requests_seen
               if not u.startswith(("data:", "blob:", "about:"))
               and urlsplit(u).netloc != origin.netloc]
    assert foreign == [], foreign


def test_dashboard_empty_fleet_and_after_reset(w, page):            # L299, L297
    page.goto(f"{h.BASE_URL}/dashboard")
    open_with(page, h.OPS)
    wait_for(lambda: row_ids(page) == [], "an empty exposures container")
    loc = page.locator('[data-testid="summary-risk"]')
    wait_for(lambda: loc.is_visible() and loc.inner_text().strip() == "0", "risk 0")
    assert page.locator('[data-testid="summary-day"]').inner_text().strip() == "0"


def test_dashboard_rotated_ops_token(w, page):                        # L296, L082
    ok(w.ops.post("/tokens", {"role": "feed", "token": "feed-2", "day": 0}))
    page.goto(f"{h.BASE_URL}/dashboard")
    open_with(page, h.FEED)                    # the feed's old token is unknown now
    expect_error(page)
    open_with(page, "feed-2")                  # a known token that is not ops
    expect_error(page)
    open_with(page, h.OPS)
    expect_fleet(page, w)


def test_dashboard_integers_beyond_double_precision(w, page):       # L297, L303, L011, L030
    """Days have no maximum (L030) and arithmetic is exact (L011): the page must show the
    API's digits, not a JavaScript Number's rounding. 2**53 + 1 is the first integer a
    double cannot hold; fix_by adds 30 days for severity 75."""
    day = 2**53 + 1
    ok(w.release("libz", "1.0.0", 0), 201)
    ok(w.scan("d1", 0, {"libz": "1.0.0"}))
    ok(w.advise("A1", severity=75, day=day), 201)
    page.goto(f"{h.BASE_URL}/dashboard")
    open_with(page, h.OPS)
    want = expect_fleet(page, w)
    assert [(e["advisory_id"], e["fix_by"]) for e in want] == [("A1", day + 30)]
    later = 10**30 + 7                       # the refreshed view must be exact too (L295)
    ok(w.advise("A2", severity=75, day=later), 201)
    page.click('[data-testid="dashboard-refresh"]')
    want = expect_fleet(page, w)
    assert {e["advisory_id"]: e["fix_by"] for e in want} == {"A1": day + 30, "A2": later + 30}


def test_dashboard_ops_token_with_trailing_space_is_denied(w, page):  # L296, D29
    """A browser strips trailing whitespace from header values, so sending '<ops> ' as typed
    would authenticate as ops. The page must treat it as a token that is not ops."""
    page.goto(f"{h.BASE_URL}/dashboard")
    open_with(page, h.OPS + " ")
    expect_error(page)
    open_with(page, h.OPS + "\t")
    expect_error(page)
    open_with(page, h.OPS)
    expect_fleet(page, w)
