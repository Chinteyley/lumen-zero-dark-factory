"""Chromium regression for exact day and deadline rendering (L297, L303, D29)."""
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from helpers import Client, OPS
from app.server import make_server

browser_api = pytest.importorskip("playwright.sync_api")


def test_exact_integers_on_open_and_refresh(tmp_path):
    client = Client(tmp_path)
    assert client.reset()[0] == 204
    assert client.release("1.0.0")[0] == 201
    assert client.scan("d1", libz="1.0.0")[0] == 200
    day = 9007199254740993
    assert client.advise("A1", day=day, severity=75)[0] == 201

    with make_server(client.service, 0) as server, browser_api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/dashboard")
            field = page.get_by_test_id
            field("dashboard-token").fill(OPS)
            field("dashboard-open").click()
            browser_api.expect(field("summary-day")).to_be_visible()
            assert field("summary-day").text_content() == str(day)
            assert field("exposure-d1/A1-due").text_content() == str(day + 30)
            assert field("exposure-d1/A1-version").text_content() == "1.0.0"

            later = 10**100 + 12345
            assert client.advise("A2", day=later, severity=75)[0] == 201
            field("dashboard-refresh").click()
            browser_api.expect(field("exposure-d1/A2-due")).to_be_visible()
            assert field("summary-day").text_content() == str(later)
            assert field("exposure-d1/A2-due").text_content() == str(later + 30)
            assert field("exposure-d1/A1-due").text_content() == str(day + 30)
        finally:
            browser.close()
            server.shutdown()
            thread.join()
