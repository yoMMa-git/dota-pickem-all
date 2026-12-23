"""Запуск на локальном сервере с установленным Playwright."""

import sys

from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path="/usr/bin/chromium")
    for width in (390, 1440):
        page = browser.new_page(viewport={"width": width, "height": 920})
        page.set_default_timeout(4000)
        page.goto(sys.argv[1])
        page.click("[data-team=enemies][data-role=carry]")
        page.click("[data-hero=axe]")
        page.click('[aria-label="Убрать Axe"]')
        page.click("[data-hero=lion]")
        page.click(".ban-row button")
        page.click("[data-hero=axe]")
        page.select_option("#role", "mid")
        page.select_option("#mode", "rules")
        page.click("#analyze")
        page.wait_for_selector("#cards article")
        page.click("#decision summary")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.route("**/analysis", lambda route: route.fulfill(status=500))
        page.click("#analyze")
        page.wait_for_selector('#status:text("Повторите")')
        page.unroute("**/analysis")
        page.click("#analyze")
        page.wait_for_selector("#cards article")
        page.click("#clear")
        assert not page.is_visible("#results")
        held = []
        page.route("**/analysis", lambda route: held.append(route))
        with page.expect_request("**/analysis"):
            page.click("#analyze")
        page.select_option("#role", "offlane")
        held[0].continue_()
        page.wait_for_selector("#analyze:enabled")
        assert not page.is_visible("#results")
        print(width, "OK")
        page.close()
    browser.close()
