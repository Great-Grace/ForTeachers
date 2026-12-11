// One offline server per use case: the real app (DB, jobs, exports, built UI) with the deterministic generator of
// scripts/offline_server.py. No model calls, no cost. Each server gets its own data folder and port, so use cases
// never share worksheets or style: browser sessions that shared one server once saw each other's data and reported it
// as defects.
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

export const ROOT = resolve(import.meta.dirname, "../..");
const PYTHON = existsSync(join(ROOT, "server/.venv/bin/python")) ? join(ROOT, "server/.venv/bin/python") : "python3";

export function freePort() {
  return new Promise((done, fail) => {
    const probe = createServer();
    probe.unref();
    probe.on("error", fail);
    probe.listen(0, "127.0.0.1", () => {
      const { port } = probe.address();
      probe.close(() => done(port));
    });
  });
}

async function waitHealthy(origin, child, log) {
  const deadline = Date.now() + 60_000;
  while (Date.now() < deadline) {
    if (child.exitCode !== null) throw new Error(`offline server exited (${child.exitCode}):\n${log.join("")}`);
    try {
      const response = await fetch(`${origin}/api/health`);
      if (response.ok) return;
    } catch {
      // not listening yet
    }
    await new Promise((done) => setTimeout(done, 150));
  }
  throw new Error(`offline server did not answer /api/health within 60 s:\n${log.join("")}`);
}

/** Starts a fresh offline server; `stop()` kills it and removes its data folder unless `keep` is set. `dist` pins the
    built frontend it serves (the runner passes a copy taken at the start of the run). `agent: false` starts it with
    no agent connected (a use case's `agent: false`); otherwise one Claude worker counts as connected. */
export async function startServer({ keep = false, dist = process.env.FORTEACHERS_OFFLINE_DIST, agent = true } = {}) {
  const port = await freePort();
  const data = mkdtempSync(join(process.env.TMPDIR ?? tmpdir(), "ft-e2e-"));
  const log = [];
  const spawnChild = () => {
    const proc = spawn(PYTHON, [join(ROOT, "scripts/offline_server.py"), data, String(port)], {
      cwd: ROOT,
      env: { ...process.env, ...(dist ? { FORTEACHERS_OFFLINE_DIST: dist } : {}), FORTEACHERS_OFFLINE_AGENT: agent ? "on" : "off" },
      stdio: ["ignore", "pipe", "pipe"],
    });
    proc.stdout.on("data", (chunk) => log.push(String(chunk)));
    proc.stderr.on("data", (chunk) => log.push(String(chunk)));
    return proc;
  };
  let child = spawnChild();
  const origin = `http://127.0.0.1:${port}`;
  await waitHealthy(origin, child, log);
  const exited = () => new Promise((done) => {
    if (child.exitCode !== null || child.signalCode !== null) { done(); return; }
    const timer = setTimeout(() => { child.kill("SIGKILL"); done(); }, 3000);
    child.once("exit", () => { clearTimeout(timer); done(); });
  });
  return {
    origin,
    port,
    data,
    log,
    /** Requests the server logged, newest last (`"GET /api/... 200"`). */
    accessLines: () => log.join("").split("\n").filter((line) => /"(GET|POST|PUT|DELETE|PATCH) /.test(line)),
    async stop() {
      if (child.exitCode === null && child.signalCode === null) {
        child.kill("SIGTERM");
        await exited();
      }
      if (!keep) rmSync(data, { recursive: true, force: true });
    },
    /** Kills the server without cleaning up, to exercise the app's offline handling. */
    async kill() {
      child.kill("SIGKILL");
      await exited();
    },
    /** Starts the server again on the same port and data folder (after `kill`). */
    async restart() {
      child = spawnChild();
      await waitHealthy(origin, child, log);
    },
  };
}
