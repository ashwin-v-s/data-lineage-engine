"""Capture the 8 openHAB IoT case-study screenshots from the live demo.

Fully automatic: signs in with the public demo account (demo / demo), then
visits each view at 1440x900, waits ~4 s for it to load, and saves
screenshots/screenshot_1.png ... screenshot_8.png.

Setup (once):
    pip install playwright
    playwright install chromium      (or set CHROMIUM_PATH to an existing chrome.exe)

Run:
    python capture_screenshots.py
"""
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "https://demo.openhab.org"
OUT = Path("screenshots")
OUT.mkdir(exist_ok=True)

VIEWPORT = {"width": 1440, "height": 900}
LOAD_WAIT_MS = 4000

EXE = os.environ.get("CHROMIUM_PATH") or None
HEADLESS = os.environ.get("HEADLESS", "1") != "0"


def sign_in(page):
    """Open Things (admin-only) and complete the openHAB login form."""
    page.goto(BASE + "/settings/things/", wait_until="domcontentloaded")
    page.wait_for_timeout(2500)
    if page.locator("input[name=username]").count():
        page.fill("input[name=username]", "demo")
        page.fill("input[name=password]", "demo")
        page.click("input[type=submit]")
        page.wait_for_selector("input[name=username]", state="detached", timeout=20000)
    page.wait_for_timeout(LOAD_WAIT_MS)


def open_view(page, path, wait_ms=LOAD_WAIT_MS):
    page.goto(BASE + path, wait_until="domcontentloaded")
    page.wait_for_timeout(wait_ms)


def set_ceiling_light_dim(page, percent):
    """Click the first dimmer track of the open room panel at `percent`."""
    slider = page.locator(".oh-slider").first
    box = slider.bounding_box()
    if not box:
        return False
    x = box["x"] + box["width"] * (percent / 100.0)
    y = box["y"] + box["height"] / 2
    page.mouse.click(x, y)
    return True


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=HEADLESS, executable_path=EXE)
        context = browser.new_context(viewport=VIEWPORT, device_scale_factor=1)
        page = context.new_page()

        sign_in(page)

        # 1. Overview
        open_view(page, "/overview/")
        page.screenshot(path=str(OUT / "screenshot_1.png"))
        print("saved screenshot_1.png (Overview)")

        # 2. Locations tab, grouped by floor
        open_view(page, "/locations/")
        page.screenshot(path=str(OUT / "screenshot_2.png"))
        print("saved screenshot_2.png (Locations)")

        # 3. Interactive control: Living Room panel, dimmer + setpoint changed
        open_view(page, "/locations/")
        room = page.locator(".model-card").filter(has_text="Living Room").first
        room.click()
        page.wait_for_timeout(2500)
        set_ceiling_light_dim(page, 60)
        page.wait_for_timeout(1200)
        plus = page.locator(
            '.stepper[item="LivingRoom_HVAC_TemperatureSet"] .stepper-button-plus'
        ).first
        for _ in range(2):  # 21 -> 23 degC
            plus.click()
            page.wait_for_timeout(900)
        page.wait_for_timeout(1500)
        page.screenshot(path=str(OUT / "screenshot_3.png"))
        print("saved screenshot_3.png (control changed)")

        # 4. Sensor chart (Living Room temperature)
        open_view(page, "/page/LivingRoom_Temperature", wait_ms=6000)
        page.screenshot(path=str(OUT / "screenshot_4.png"))
        print("saved screenshot_4.png (sensor chart)")

        # 5. Settings > Things
        open_view(page, "/settings/things/")
        page.screenshot(path=str(OUT / "screenshot_5.png"))
        print("saved screenshot_5.png (Things)")

        # 6. Settings > Items
        open_view(page, "/settings/items/")
        if page.locator("text=Loading...").count():
            page.get_by_text("REFRESH").first.click()
            page.wait_for_timeout(3000)
        page.screenshot(path=str(OUT / "screenshot_6.png"))
        print("saved screenshot_6.png (Items)")

        # 7. Settings > Rules
        open_view(page, "/settings/rules/")
        page.screenshot(path=str(OUT / "screenshot_7.png"))
        print("saved screenshot_7.png (Rules)")

        # 8. Basic UI, home sitemap
        open_view(page, "/basicui/app?sitemap=home", wait_ms=5000)
        page.screenshot(path=str(OUT / "screenshot_8.png"))
        print("saved screenshot_8.png (Basic UI)")

        browser.close()

    print(f"Done - 8 screenshots in {OUT.resolve()}")


if __name__ == "__main__":
    main()
