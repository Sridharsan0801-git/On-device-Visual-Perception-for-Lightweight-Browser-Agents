"""Local Playwright lifecycle and system Chromium-family browser detection."""

from __future__ import annotations

import os
from pathlib import Path

from playwright.async_api import Browser, Page, Playwright, async_playwright


def system_browser_path() -> str | None:
    configured = os.getenv("BROWSER_EXECUTABLE")
    candidates = [configured] if configured else []
    candidates.extend([
        os.path.expandvars(r"%PROGRAMFILES%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%PROGRAMFILES(X86)%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%PROGRAMFILES%\Microsoft\Edge\Application\msedge.exe"),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/microsoft-edge",
    ])
    return next((str(Path(candidate)) for candidate in candidates if candidate and Path(candidate).is_file()), None)


class LocalBrowser:
    def __init__(self) -> None:
        self._playwright: Playwright | None = None
        self.browser: Browser | None = None
        self.page: Page | None = None
        self.browser_source = "bundled_chromium"

    async def start(self, target_url: str, visible: bool = True) -> Page:
        self._playwright = await async_playwright().start()
        executable = system_browser_path()
        options: dict[str, object] = {"headless": not visible, "args": ["--disable-infobars"]}
        if executable:
            options["executable_path"] = executable
            self.browser_source = "system_chrome_or_edge"
        self.browser = await self._playwright.chromium.launch(**options)
        context = await self.browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
        self.page = await context.new_page()
        await self.page.goto(target_url, wait_until="domcontentloaded", timeout=30_000)
        return self.page

    async def close(self) -> None:
        if self.browser:
            await self.browser.close()
            self.browser = None
        if self._playwright:
            await self._playwright.stop()
            self._playwright = None
        self.page = None
