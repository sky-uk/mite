import asyncio
import re
from playwright.async_api import Playwright, async_playwright, expect


async def run(playwright: Playwright) -> None:
    browser = await playwright.chromium.launch(headless=False)
    context = await browser.new_context()
    page = await context.new_page()
    await page.goto("https://www.shop.example/")
    await page.get_by_role("link", name="Sign in").click()
    await page.get_by_label("Email").fill("jane.doe@example.com")
    await page.get_by_label("Password").fill("hunter2-secret")
    await page.get_by_role("button", name="Log in").click()
    await expect(page.get_by_role("heading")).to_contain_text("Welcome")
    await page.pause()
    await page.goto("https://www.shop.example/basket?ref=nav")
    async with page.expect_popup() as page1_info:
        await page.get_by_role("link", name="Help").click()
    page1 = await page1_info.value
    await expect(page1).to_have_title(re.compile("Help"))
    await page1.close()

    # ---------------------
    await context.close()
    await browser.close()


async def main() -> None:
    async with async_playwright() as playwright:
        await run(playwright)


asyncio.run(main())
