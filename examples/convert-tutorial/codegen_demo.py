import asyncio
import re
from playwright.async_api import Playwright, async_playwright, expect


async def run(playwright: Playwright) -> None:
    browser = await playwright.chromium.launch(headless=True)
    context = await browser.new_context(record_har_path="shop.har")
    page = await context.new_page()
    await page.goto("http://127.0.0.1:8000/")
    await page.get_by_role("link", name="Sign in").click()
    await page.get_by_label("Email").click()
    await page.get_by_label("Email").fill("jane@example.com")
    await page.get_by_label("Password").fill("s3cret-pass")
    await page.get_by_role("button", name="Log in").click()
    await expect(page.locator("#items")).to_have_text("2 items")
    await page.goto("http://127.0.0.1:8000/")
    await expect(page).to_have_title(re.compile("Shop"))

    # ---------------------
    await context.close()
    await browser.close()


async def main() -> None:
    async with async_playwright() as playwright:
        await run(playwright)


asyncio.run(main())
