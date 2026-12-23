"""Capture key pages from the really-running service (not mockups)."""
import os
from playwright.sync_api import sync_playwright

BASE = os.environ.get("OCTOP_SPACES_BASE", "http://127.0.0.1:8765")
OUT = os.path.join(os.path.dirname(__file__), "..", "docs", "screenshots")
os.makedirs(OUT, exist_ok=True)

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(BASE + "/#/login"); page.wait_for_timeout(600)
    page.screenshot(path=os.path.join(OUT, "01-登录页.png"))
    page.fill("#pw", os.environ["OCTOP_SPACES_ADMIN_PASSWORD"])  # required, no default
    page.click("#go"); page.wait_for_timeout(900)
    page.screenshot(path=os.path.join(OUT, "02-空间列表.png"))
    page.goto(BASE + "/#/space/ai-official-weekly"); page.wait_for_timeout(900)
    page.screenshot(path=os.path.join(OUT, "03-周报空间阅读页.png"), full_page=True)
    # filter: only must-read
    page.click("button[data-f='prio:must']"); page.wait_for_timeout(500)
    page.screenshot(path=os.path.join(OUT, "04-周报必读筛选.png"))
    page.goto(BASE + "/#/space/ai-figures"); page.wait_for_timeout(900)
    page.screenshot(path=os.path.join(OUT, "05-人物卡片视图.png"))
    page.click(".card.person"); page.wait_for_timeout(500)
    page.screenshot(path=os.path.join(OUT, "06-人物卡片详情弹窗.png"))
    page.click("#close"); page.wait_for_timeout(300)
    page.goto(BASE + "/#/dash/dash"); page.wait_for_timeout(900)
    page.screenshot(path=os.path.join(OUT, "07-看板Dash页.png"), full_page=True)
    page.goto(BASE + "/#/settings"); page.wait_for_timeout(900)
    page.screenshot(path=os.path.join(OUT, "08-权限与分享设置.png"), full_page=True)
    browser.close()
print("screenshots done:", sorted(os.listdir(OUT)))
