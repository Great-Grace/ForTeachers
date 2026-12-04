import { execSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { defineConfig } from "vite";
import type { Plugin } from "vite";
import react from "@vitejs/plugin-react";

// The bundled font subset is OFL-licensed; the licence travels next to the hashed font files.
const fontLicence: Plugin = {
  name: "font-licence",
  generateBundle() {
    this.emitFile({ type: "asset", fileName: "assets/OFL.txt", source: readFileSync("src/fonts/OFL.txt", "utf8") });
  },
};

/** One id per build, computed offline: the short git commit, with a timestamp appended when the tree has
 * uncommitted changes (two dirty builds of one commit must still differ), or the timestamp alone outside git. The
 * app carries it as `__BUILD_ID__` and the same id is written to `dist/version.json`, which the server serves
 * `no-cache` like index.html; an open tab compares the two to learn of a new deploy (src/version.ts). */
function buildId(): string {
  const stamp = new Date().toISOString().replace(/[-:]/g, "").replace(/\.\d+Z$/, "Z");
  const git = (args: string) => execSync(`git ${args}`, { stdio: ["ignore", "pipe", "ignore"] }).toString().trim();
  try {
    const commit = git("rev-parse --short HEAD");
    return git("status --porcelain --untracked-files=no") ? `${commit}-${stamp}` : commit;
  } catch {
    return stamp;
  }
}
const BUILD_ID = buildId();

const versionFile: Plugin = {
  name: "version-file",
  generateBundle() {
    this.emitFile({ type: "asset", fileName: "version.json", source: `${JSON.stringify({ buildId: BUILD_ID, builtAt: new Date().toISOString() })}\n` });
  },
};

export default defineConfig({
  plugins: [react(), fontLicence, versionFile],
  define: { __BUILD_ID__: JSON.stringify(BUILD_ID) },
  build: {
    rollupOptions: {
      output: {
        /** Two libraries dominate the bundle and change only when they are upgraded, so they ride in their own files:
         * a deploy that touches app code leaves them in the browser cache. Plain chunks, not React.lazy, because a
         * late KaTeX would show `$…$` source for a moment and the teacher reads that as a defect. */
        manualChunks: (id: string) => {
          if (id.includes("/node_modules/katex/")) return "katex";
          if (/\/node_modules\/(react|react-dom|scheduler)\//.test(id)) return "react";
          return undefined;
        },
      },
    },
  },
  server: {
    port: 1420,
    strictPort: true,
    host: "127.0.0.1",
    proxy: {
      "/api": {
        target: process.env.FORTEACHERS_API_URL ?? "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
});
