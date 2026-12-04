#!/usr/bin/env node
// Use-case E2E runner. Every use case in e2e/uc/*.mjs runs in a fresh browser context against its own offline server
// with an empty data folder (the program has one teacher and no sign-in, so a shared server would share worksheets;
// the real app with a deterministic generator, no model calls) on the screens it declares, and every step is
// checked against the always-true rules in e2e/lib/invariants.mjs. Catalog: docs/product/USE_CASES.md.
//
//   node e2e/run.mjs                    every use case on its declared screens
//   node e2e/run.mjs --only UC-EDIT     ids starting with (or containing) the filter; repeatable, comma-separated
//   node e2e/run.mjs --all-screens      every use case on desktop/phone x light/dark plus tablet and 200% zoom
//   node e2e/run.mjs --workers 4 --headed --keep
//
// Writes e2e/.out/latest/{report.md,report.json} and a screenshot per step. Exit 1 when any use case fails.
import { cpSync, existsSync, readdirSync, rmSync, statSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { launch, openPage, VIEWPORTS } from "./lib/browser.mjs";
import { ensureDir, Failure, TestContext } from "./lib/harness.mjs";
import { ROOT, startServer } from "./lib/server.mjs";

const args = process.argv.slice(2);
const flag = (name) => args.includes(name);
const option = (name, fallback) => { const at = args.indexOf(name); return at >= 0 ? args[at + 1] : fallback; };
const filters = args.flatMap((arg, at) => (args[at - 1] === "--only" ? arg.split(",") : [])).filter(Boolean);
const workers = Number(option("--workers", 3));
const ALL = ["desktop-light", "desktop-dark", "phone-light", "phone-dark", "tablet-light", "zoom200-light"];

const outRoot = ensureDir(join(ROOT, option("--out", "e2e/.out/latest")));
rmSync(outRoot, { recursive: true, force: true });
ensureDir(outRoot);

// The servers serve a copy of dist/ taken now, so a rebuild during the run cannot pull assets from under them.
// `--dist <dir>` serves another build instead (a build made elsewhere while other runs use dist/).
const distSource = option("--dist", join(ROOT, "dist"));
if (!existsSync(join(distSource, "index.html"))) { console.error(`${distSource} has no index.html: run \`bash scripts/e2e.sh\` (it builds first).`); process.exit(2); }
const newestSource = Math.max(...readdirSync(join(ROOT, "src"), { recursive: true }).map((name) => statSync(join(ROOT, "src", name)).mtimeMs));
if (newestSource > statSync(join(distSource, "index.html")).mtimeMs) console.warn("warning: src/ is newer than the build; run `bash scripts/e2e.sh` to rebuild first.");
const distCopy = join(outRoot, ".dist");
cpSync(distSource, distCopy, { recursive: true });
process.env.FORTEACHERS_OFFLINE_DIST = distCopy;

const cases = [];
for (const file of readdirSync(join(ROOT, "e2e/uc")).filter((name) => name.endsWith(".mjs")).sort()) {
  const module = await import(pathToFileURL(join(ROOT, "e2e/uc", file)).href);
  for (const uc of module.default) cases.push({ ...uc, file });
}
const ids = new Set();
for (const uc of cases) {
  if (ids.has(uc.id)) throw new Error(`duplicate use case id ${uc.id}`);
  ids.add(uc.id);
}
const selected = cases.filter((uc) => !filters.length || filters.some((f) => uc.id === f || uc.id.startsWith(f) || uc.id.includes(f)));
// `--all-screens` widens every use case to ALL, except one marked `allScreens: false` (it is about one kind of screen,
// such as the phone menu that wide screens do not have); that one keeps its own list.
const jobs = selected.flatMap((uc) => (flag("--all-screens") && uc.allScreens !== false ? ALL : uc.screens ?? ["desktop-light"]).map((screen) => ({ uc, screen })));
if (!jobs.length) { console.error("no use case matches"); process.exit(2); }

const browser = await launch({ headed: flag("--headed") });
const results = [];
let next = 0;

async function runJob(job) {
  const [viewport, theme] = job.screen.split("-");
  const out = ensureDir(join(outRoot, job.uc.id, job.screen));
  const server = await startServer({ keep: flag("--keep"), agent: job.uc.agent !== false });
  const { context, page } = await openPage(browser, { viewport, theme });
  const t = new TestContext({ page, server, screen: job.screen, out, touch: Boolean(VIEWPORTS[viewport].hasTouch), log: [] });
  t.context = context;
  t.browser = browser;
  t.viewport = viewport;
  t.theme = theme;
  const started = Date.now();
  let failure = null;
  try {
    await job.uc.run(t);
  } catch (error) {
    failure = error instanceof Failure ? error.message : `${error.stack ?? error}`.split("\n").slice(0, 4).join(" | ");
  }
  await context.close().catch(() => {});
  await server.stop();
  const errors = t.steps.flatMap((step) => step.findings.filter((f) => f.severity === "error").map((f) => ({ step: step.index, ...f })));
  const warns = t.steps.flatMap((step) => step.findings.filter((f) => f.severity === "warn").map((f) => ({ step: step.index, ...f })));
  const result = { id: job.uc.id, title: job.uc.title, screen: job.screen, ok: !failure && errors.length === 0, failure, errors, warns, steps: t.steps.map(({ index, title, ms, screenshot, findings }) => ({ index, title, ms, screenshot, findings })), seconds: (Date.now() - started) / 1000 };
  results.push(result);
  const mark = result.ok ? "PASS" : "FAIL";
  console.log(`${mark} ${job.uc.id} [${job.screen}] ${result.seconds.toFixed(1)}s${failure ? `\n     ${failure}` : ""}${errors.slice(0, 6).map((e) => `\n     step ${e.step} ${e.rule}: ${e.detail} ${e.where}`).join("")}${errors.length > 6 ? `\n     … ${errors.length - 6} more` : ""}`);
}

async function worker() {
  while (next < jobs.length) {
    const job = jobs[next++];
    await runJob(job);
  }
}

const begun = Date.now();
await Promise.all(Array.from({ length: Math.min(workers, jobs.length) }, worker));
await browser.close();

results.sort((a, b) => a.id.localeCompare(b.id) || a.screen.localeCompare(b.screen));
const failed = results.filter((result) => !result.ok);
const warnKeys = new Map();
for (const result of results) for (const warn of result.warns) {
  const key = `${warn.rule} ${warn.detail}`;
  if (!warnKeys.has(key)) warnKeys.set(key, `${result.id} [${result.screen}] step ${warn.step}: ${warn.rule} ${warn.detail} ${warn.where}`);
}
writeFileSync(join(outRoot, "report.json"), JSON.stringify({ when: new Date().toISOString(), seconds: (Date.now() - begun) / 1000, results }, null, 1));
const md = [
  `# E2E use-case report`,
  ``,
  `${results.length - failed.length}/${results.length} passed in ${((Date.now() - begun) / 1000).toFixed(0)} s.`,
  ``,
  `| Use case | Screen | Result | Steps | Seconds |`,
  `|---|---|---|---|---|`,
  ...results.map((r) => `| ${r.id} ${r.title} | ${r.screen} | ${r.ok ? "PASS" : "FAIL"} | ${r.steps.length} | ${r.seconds.toFixed(1)} |`),
  ``,
  failed.length ? `## Failures` : ``,
  ...failed.flatMap((r) => [`### ${r.id} [${r.screen}]`, r.failure ? `- ${r.failure}` : "", ...r.errors.map((e) => `- step ${e.step} ${e.rule}: ${e.detail} ${e.where}`)]),
  ``,
  warnKeys.size ? `## Warnings (deduplicated)` : ``,
  ...[...warnKeys.values()].map((line) => `- ${line}`),
].join("\n");
writeFileSync(join(outRoot, "report.md"), md);
console.log(`\n${results.length - failed.length}/${results.length} passed, ${warnKeys.size} distinct warnings. Report: ${join(outRoot, "report.md").replace(`${ROOT}/`, "")}`);
process.exit(failed.length ? 1 : 0);
