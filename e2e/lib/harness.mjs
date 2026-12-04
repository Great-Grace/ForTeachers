// The context a use case runs in: one page on one screen and theme, actions that work the way a teacher does
// (visible names, labels, keys), and steps that check the whole screen after every action.
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { inspect } from "./invariants.mjs";

export class Failure extends Error {}

const slug = (text) => text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "-").replace(/^-|-$/g, "").slice(0, 48);
const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

/** Finds the first visible control or element whose accessible name matches. Runs in the page. */
function findByName({ name, partial, roles }) {
  const visible = (el) => {
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return false;
    for (let node = el; node; node = node.parentElement) {
      const style = getComputedStyle(node);
      if (style.display === "none" || style.visibility === "hidden" || node.hasAttribute("hidden")) return false;
    }
    return true;
  };
  const accessibleName = (el) => {
    const labelled = el.getAttribute("aria-labelledby");
    if (labelled) return labelled.split(/\s+/).map((id) => document.getElementById(id)?.textContent ?? "").join(" ");
    if (el.getAttribute("aria-label")) return el.getAttribute("aria-label");
    if (el.labels?.length) return [...el.labels].map((label) => label.textContent).join(" ");
    return el.textContent || el.getAttribute("title") || el.value || "";
  };
  const norm = (text) => text.replace(/\s+/g, " ").trim();
  const want = norm(name);
  const selector = roles ?? "button, a[href], [role=button], [role=tab], [role=radio], [role=menuitem], [role=menuitemradio], [role=checkbox], [role=switch], summary, input, select, textarea";
  const candidates = [...document.querySelectorAll(selector)].filter(visible);
  const match = (el) => { const got = norm(accessibleName(el)); return partial ? got.includes(want) : got === want; };
  // Prefer the topmost layer: an open dialog's controls win over the page behind it.
  const dialog = [...document.querySelectorAll("[role=dialog], [role=alertdialog], dialog[open]")].filter(visible).pop();
  const pool = dialog ? candidates.filter((el) => dialog.contains(el)) : candidates;
  return pool.find(match) ?? candidates.find(match) ?? null;
}

export class TestContext {
  constructor({ page, server, screen, out, touch, log }) {
    this.page = page;
    this.server = server;
    this.screen = screen;
    this.touch = touch;
    this.out = out;
    this.log = log;
    this.steps = [];
    this.inflight = new Map();
    this.httpErrors = [];
    this.pageErrors = [];
    this.downloads = [];
    page.on("request", (request) => {
      if (request.resourceType() === "eventsource" || /\/events(\?|$)/.test(request.url())) return;
      this.inflight.set(request, Date.now());
    });
    const done = (request) => this.inflight.delete(request);
    page.on("requestfinished", done);
    page.on("requestfailed", done);
    page.on("response", (response) => {
      if (response.status() >= 400) this.httpErrors.push({ status: response.status(), method: response.request().method(), url: response.url().replace(server.origin, "") });
    });
    page.on("pageerror", (error) => this.pageErrors.push(`pageerror: ${error.message}`));
    page.on("console", (message) => {
      if (message.type() !== "error") return;
      const text = message.text();
      if (/Failed to load resource/.test(text)) return;  // the response itself is checked by status
      this.pageErrors.push(`console.error: ${text.slice(0, 200)}`);
    });
  }

  // ---- steps -------------------------------------------------------------------------------------------------

  /** Runs one user action, then checks the whole screen and keeps a screenshot. */
  async step(title, action, { allowHttp = [], skipInvariants = [] } = {}) {
    const index = this.steps.length + 1;
    const record = { index, title, findings: [], screenshot: null, ms: 0 };
    this.steps.push(record);
    const httpBefore = this.httpErrors.length;
    const errorsBefore = this.pageErrors.length;
    const started = Date.now();
    let thrown = null;
    try {
      await action();
      await this.settle();
    } catch (error) {
      thrown = error;
    }
    record.ms = Date.now() - started;
    const file = `${String(index).padStart(2, "0")}-${slug(title)}.png`;
    try {
      await this.page.screenshot({ path: join(this.out, file) });
      record.screenshot = file;
    } catch {
      // a closed page cannot be captured
    }
    if (thrown) {
      record.findings.push({ rule: "STEP", severity: "error", detail: thrown instanceof Failure ? thrown.message : `${thrown.message}`.split("\n")[0], where: "" });
      throw new Failure(`step ${index} "${title}": ${thrown.message.split("\n")[0]}`);
    }
    for (const error of this.httpErrors.slice(httpBefore)) {
      const allowed = allowHttp.includes(error.status);
      if (!allowed) record.findings.push({ rule: "R13-http", severity: error.status >= 500 ? "error" : "error", detail: `${error.status} ${error.method} ${error.url}`, where: "" });
    }
    for (const error of this.pageErrors.slice(errorsBefore)) record.findings.push({ rule: "R14-script-error", severity: "error", detail: error, where: "" });
    try {
      const found = await inspect(this.page, { touch: this.touch });
      record.findings.push(...found.filter((finding) => !skipInvariants.some((rule) => finding.rule.startsWith(rule))));
    } catch (error) {
      record.findings.push({ rule: "INSPECT", severity: "warn", detail: error.message.split("\n")[0], where: "" });
    }
  }

  /** Waits for requests (not the job event stream) to finish and the screen to paint. */
  async settle(quiet = 250, timeout = 15_000) {
    const deadline = Date.now() + timeout;
    let calmSince = Date.now();
    while (Date.now() < deadline) {
      if (this.inflight.size > 0) calmSince = Date.now();
      else if (Date.now() - calmSince >= quiet) break;
      await sleep(50);
    }
    await this.page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
  }

  // ---- actions -----------------------------------------------------------------------------------------------

  async goto(path = "/") {
    await this.page.goto(`${this.server.origin}${path}`, { waitUntil: "domcontentloaded" });
    await this.settle();
  }

  async find(name, { partial = false, roles, timeout = 5000 } = {}) {
    const deadline = Date.now() + timeout;
    while (true) {
      const handle = await this.page.evaluateHandle(findByName, { name, partial, roles });
      const element = handle.asElement();
      if (element) return element;
      await handle.dispose();
      if (Date.now() > deadline) throw new Failure(`no visible control named ${JSON.stringify(name)}${partial ? " (partial)" : ""}`);
      await sleep(100);
    }
  }

  async has(name, options = {}) {
    const handle = await this.page.evaluateHandle(findByName, { name, partial: false, ...options });
    const found = Boolean(handle.asElement());
    await handle.dispose();
    return found;
  }

  /** Clicks a control by its visible name; refuses disabled controls, since a teacher could not press them.
      On a phone the workspace menu lives in a drawer: a control that is not on screen is looked for there. */
  async click(name, options = {}) {
    let element;
    try {
      element = await this.find(name, { ...options, timeout: options.timeout ?? (this.touch ? 1500 : 5000) });
    } catch (error) {
      if (!(await this.has("메뉴 열기"))) throw error;
      const menu = await this.find("메뉴 열기");
      await (this.touch ? menu.tap() : menu.click());
      await this.settle();
      element = await this.find(name, options);
    }
    const state = await element.evaluate((el) => ({ disabled: el.disabled === true, aria: el.getAttribute("aria-disabled") === "true" }));
    if (state.disabled && !options.force) throw new Failure(`control ${JSON.stringify(name)} is disabled`);
    // Puppeteer scrolls only a control that is wholly off screen; one half-tucked behind the sticky top bar is pressed
    // at its centre, which lands on the bar (UC-C06 pressed the title instead of 전체, 2026-11-19). A teacher scrolls
    // such a control into view first, so do that when the point the click would hit belongs to sticky or fixed chrome
    // that does not hold the control. Any other cover (a label over a styled radio) is left as before.
    await element.evaluate((el) => {
      const box = el.getBoundingClientRect();
      let node = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
      if (!node || el === node || el.contains(node)) return;
      for (; node && node !== document.body; node = node.parentElement) {
        const position = getComputedStyle(node).position;
        if ((position === "sticky" || position === "fixed") && !node.contains(el)) {
          el.scrollIntoView({ block: "center", inline: "nearest" });
          return;
        }
      }
    });
    if (this.touch) await element.tap();
    else await element.click();
    await this.settle();
    return state;
  }

  /** Replaces a field's value the way a teacher does (select all, type), then confirms the field holds it. */
  async fill(label, value, options = {}) {
    const element = await this.find(label, { roles: "input, textarea, select, [contenteditable=true]", ...options });
    await element.evaluate((el) => { el.focus(); if (typeof el.select === "function") el.select(); });
    await this.page.keyboard.press("Backspace");
    if (value) await element.type(value, { delay: 0 });
    const got = await element.evaluate((el) => el.value ?? el.textContent);
    if (got !== value) throw new Failure(`field ${JSON.stringify(label)} holds ${JSON.stringify(got)} after typing ${JSON.stringify(value)}`);
    return element;
  }

  async press(key, times = 1) {
    for (let n = 0; n < times; n += 1) await this.page.keyboard.press(key);
    await this.settle(120);
  }

  async upload(path) {
    const input = await this.page.waitForSelector("input[type=file]", { visible: false });
    await input.uploadFile(path);
    await this.settle(400, 30_000);
  }

  /** Runs `action` (a click that should start a download) and returns the downloaded file's path and first bytes. */
  async download(action, { timeout = 20_000 } = {}) {
    const { mkdirSync, readdirSync, readFileSync, statSync } = await import("node:fs");
    const folder = join(this.out, "downloads");
    mkdirSync(folder, { recursive: true });
    if (!this.downloadsReady) {
      const session = await this.browser.target().createCDPSession();
      await session.send("Browser.setDownloadBehavior", { behavior: "allow", downloadPath: folder, browserContextId: this.context.id, eventsEnabled: true });
      this.downloadsReady = true;
    }
    const before = new Set(readdirSync(folder));
    await action();
    const deadline = Date.now() + timeout;
    while (Date.now() < deadline) {
      const fresh = readdirSync(folder).filter((name) => !before.has(name) && !name.endsWith(".crdownload"));
      if (fresh.length) {
        const path = join(folder, fresh[0]);
        await sleep(200);
        const bytes = readFileSync(path);
        return { name: fresh[0], path, size: statSync(path).size, head: bytes.subarray(0, 8) };
      }
      await sleep(150);
    }
    throw new Failure("no file was downloaded");
  }

  /** Writes a file for upload into this use case's output folder. */
  file(name, content) {
    const path = join(this.out, name);
    writeFileSync(path, content);
    return path;
  }

  async api(method, path, body) {
    return this.page.evaluate(async ({ method, path, body }) => {
      const response = await fetch(path, { method, credentials: "same-origin", headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
      let json = null;
      try { json = await response.json(); } catch { /* not json */ }
      return { status: response.status, json };
    }, { method, path, body });
  }

  // ---- expectations ------------------------------------------------------------------------------------------

  async text() {
    return this.page.evaluate(() => document.body.innerText.replace(/\s+/g, " "));
  }

  async see(text, { timeout = 8000 } = {}) {
    const deadline = Date.now() + timeout;
    while (true) {
      const body = await this.text();
      if (typeof text === "string" ? body.includes(text) : text.test(body)) return;
      if (Date.now() > deadline) throw new Failure(`expected to see ${JSON.stringify(String(text))}`);
      await sleep(100);
    }
  }

  async notSee(text) {
    const body = await this.text();
    if (typeof text === "string" ? body.includes(text) : text.test(body)) throw new Failure(`did not expect to see ${JSON.stringify(String(text))}`);
  }

  /** The keyboard focus is on a control whose name (or text) contains `name`. */
  async focusIs(name) {
    const got = await this.page.evaluate(() => {
      const el = document.activeElement;
      if (!el || el === document.body) return "<body>";
      return (el.getAttribute("aria-label") || el.labels?.[0]?.textContent || el.textContent || el.getAttribute("title") || el.tagName).replace(/\s+/g, " ").trim().slice(0, 80);
    });
    if (typeof name === "string" ? !got.includes(name) : !name.test(got)) throw new Failure(`expected focus on ${JSON.stringify(String(name))}, focus is on ${JSON.stringify(got)}`);
  }

  async focusNotLost() {
    const lost = await this.page.evaluate(() => document.activeElement === document.body || document.activeElement === null);
    if (lost) throw new Failure("keyboard focus fell back to the page body");
  }

  async expect(condition, message) {
    const value = typeof condition === "function" ? await condition() : condition;
    if (!value) throw new Failure(message);
  }

  async url() {
    return this.page.url().replace(this.server.origin, "");
  }

  /** The header's save state (저장됨 / 저장하지 않은 변경 / …), trimmed; "" when the header is not there. */
  async saveState() {
    return this.page.evaluate(() => document.querySelector(".save-state")?.textContent.trim() ?? "");
  }

  // ---- common journeys ---------------------------------------------------------------------------------------

  /** Opens the app. There is no sign-in: the workspace is the first screen. */
  async openApp() {
    if (!this.page.url().startsWith(this.server.origin)) await this.goto("/");
    await this.see("내 해설지", { timeout: 10_000 });
  }

  /** Uploads a text worksheet and waits for its problems. */
  async uploadText(name, content) {
    await this.upload(this.file(name, content));
    await this.see("문항 확인", { timeout: 15_000 });
  }

  async waitFor(predicate, { timeout = 15_000, message = "condition" } = {}) {
    const deadline = Date.now() + timeout;
    while (true) {
      if (await predicate()) return;
      if (Date.now() > deadline) throw new Failure(`timed out waiting for ${message}`);
      await sleep(150);
    }
  }
}

export function ensureDir(path) {
  mkdirSync(path, { recursive: true });
  return path;
}
