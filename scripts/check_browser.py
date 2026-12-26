"""Loopback Chromium acceptance using a temporary identity store and synthetic assertions."""

import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from urllib.request import urlopen

from playwright.sync_api import sync_playwright

from backend.app.auth.site import mac


def exercise(browser, origin, secret, mobile, signed):
    width = 360 if mobile else 1280
    page = browser.new_page(
        viewport={"width": width, "height": 800}, is_mobile=mobile, has_touch=mobile
    )
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    authenticated = False
    subject, session = uuid.uuid4(), uuid.uuid4()

    def local(route):
        if not route.request.url.startswith(origin + "/"):
            return route.abort()
        headers = route.request.headers
        if authenticated:
            payload = f"{subject}:{session}:{int(time.time()) + 20}"
            headers["x-cookwhat-site-identity"] = (
                payload + "." + mac(secret, "cookwhat:v1:" + payload)
            )
        route.continue_(headers=headers)

    page.route("**/*", local)
    page.set_default_timeout(12000)
    page.goto(origin + "/cook/")
    page.wait_for_selector("#equipment input", state="attached")
    page.wait_for_selector("#signin-link")
    page.check("#fewer")
    page.reload()
    page.wait_for_selector("#signin-link")
    assert page.is_checked("#fewer")
    if signed:
        authenticated = True
        page.reload()
        page.wait_for_selector("#kitchen-link")
        page.click("#merge-guest-kitchen")
        page.wait_for_selector("#merge-guest-kitchen", state="hidden")
        assert (
            page.evaluate("localStorage.getItem('cookwhat-guest-kitchen-v1')") is None
        )
    for language, theme in [("zh-CN", "light"), ("en", "dark")]:
        page.select_option("#locale", language)
        if not page.locator("html." + theme).count():
            page.click("#theme")
        page.wait_for_selector("html." + theme)
        assert page.locator("#locale").input_value() == language
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    page.fill("#food", "egg")
    page.press("#food", "Enter")
    page.wait_for_selector("#chips button")
    page.select_option("#sort-by", "total_minutes")
    page.click("#recommend")
    page.wait_for_selector("#status button")
    page.wait_for_function("document.querySelector('.card img')?.naturalWidth > 0")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    page.locator(".card button").first.click()
    page.wait_for_selector("#recipe[open] #detail p")
    if signed:
        page.click("#detail button[aria-pressed=false]")
        page.wait_for_selector("#detail button[aria-pressed=true]")
    page.keyboard.press("Escape")
    with page.expect_response("**/recommendations?*") as request:
        page.check("#filter-ready")
    total = request.value.json()["totals"]["can_cook_now"]
    page.wait_for_selector("#status button")
    assert not page.is_visible("#near-group") and not page.is_visible("#related-group")
    assert page.locator("#status button").last.is_enabled() == (total > 24)
    assert not errors, errors
    print(width, signed, "PASS", flush=True)
    page.close()


def main():
    key = secrets.token_hex(32)
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"
        env = dict(
            COOKWHAT_RECIPE_DB=str(Path(sys.argv[1]).resolve()),
            COOKWHAT_USER_DB=tmp + "/test.sqlite",
            COOKWHAT_BASE_PATH="/cook",
            COOKWHAT_SITE_KEY=key,
            COOKWHAT_ACCOUNT_ORIGIN=origin,
            COOKWHAT_PUBLIC="1",
            PATH=os.environ["PATH"],
            PYTHONPATH=os.environ.get("PYTHONPATH", "."),
        )
        with subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "backend.app.web.app:app",
                "--fd",
                str(sock.fileno()),
                "--no-access-log",
            ],
            env=env,
            pass_fds=(sock.fileno(),),
        ) as server:
            try:
                for _ in range(120):
                    if server.poll() is not None:
                        raise RuntimeError("startup failed")
                    try:
                        with urlopen(
                            origin + "/cook/api/v1/health", timeout=1
                        ) as response:
                            assert response.status == 200
                        break
                    except OSError:
                        time.sleep(0.25)
                else:
                    raise RuntimeError("startup timeout")
                with sync_playwright() as pw:
                    browser = pw.chromium.launch(executable_path="/usr/bin/chromium")
                    for mobile in (False, True):
                        for signed in (False, True):
                            exercise(browser, origin, key, mobile, signed)
                    browser.close()
            finally:
                server.terminate()


if __name__ == "__main__":
    main()
