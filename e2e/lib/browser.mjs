// Chrome and the screen matrix. puppeteer-core drives an installed Chrome (no browser download): CHROME_PATH wins,
// then the usual macOS and Linux locations.
import { existsSync } from "node:fs";
import puppeteer from "puppeteer-core";

const CANDIDATES = [
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/Applications/Chromium.app/Contents/MacOS/Chromium",
  "/usr/bin/google-chrome",
  "/usr/bin/google-chrome-stable",
  "/usr/bin/chromium",
  "/usr/bin/chromium-browser",
];

export function chromePath() {
  const path = process.env.CHROME_PATH ?? CANDIDATES.find((candidate) => existsSync(candidate));
  if (!path) throw new Error("Chrome not found: install Google Chrome or set CHROME_PATH.");
  return path;
}

export async function launch({ headed = false } = {}) {
  return puppeteer.launch({
    executablePath: chromePath(),
    headless: !headed,
    args: [
      "--no-first-run",
      "--no-default-browser-check",
      "--disable-features=Translate,MediaRouter",
      "--font-render-hinting=none",
      ...(process.platform === "linux" ? ["--no-sandbox"] : []),
    ],
  });
}

/** Screens a teacher actually uses. `zoom200` is a 1440x900 laptop at 200% browser zoom (DESIGN.md 8). */
export const VIEWPORTS = {
  desktop: { width: 1440, height: 900, deviceScaleFactor: 1 },
  laptop: { width: 1280, height: 720, deviceScaleFactor: 1 },
  tablet: { width: 768, height: 1024, deviceScaleFactor: 1, isMobile: true, hasTouch: true },
  phone: { width: 390, height: 844, deviceScaleFactor: 2, isMobile: true, hasTouch: true },
  zoom200: { width: 720, height: 450, deviceScaleFactor: 2 },
};

export const THEMES = ["light", "dark"];

/** A fresh, cookie-less browser context per use case, pinned to one screen and theme before the first paint. */
export async function openPage(browser, { viewport, theme }) {
  const context = await browser.createBrowserContext();
  const page = await context.newPage();
  await page.setViewport(VIEWPORTS[viewport]);
  await page.emulateMediaFeatures([{ name: "prefers-color-scheme", value: theme }, { name: "prefers-reduced-motion", value: "reduce" }]);
  // public/theme-init.js reads this key before first paint. Only a page without a stored choice gets the screen's
  // theme, so a choice the teacher makes in the app survives a reload (UC-L08).
  await page.evaluateOnNewDocument((value) => {
    try { if (!window.localStorage.getItem("forteachers.theme")) window.localStorage.setItem("forteachers.theme", value); } catch { /* storage off */ }
  }, theme);
  page.setDefaultTimeout(10_000);
  return { context, page };
}
