/* A tab that stays open across a deploy keeps running the old app: index.html is served `no-cache`, so only a load
   fetches the new build. The build carries its id (vite.config.ts `define`) and writes the same id to
   `dist/version.json`; the app compares the two when the tab comes back into view and every ten minutes while it is
   in view, never while hidden, and says so once when they differ (NewVersionNotice). A dev server or a test has no
   version.json (or no build id at all) and never shows anything. */

declare const __BUILD_ID__: string | undefined;

/** The id this bundle was built with; empty in tests and anywhere the build did not define it. */
export const BUILD_ID: string = typeof __BUILD_ID__ === "string" ? __BUILD_ID__ : "";
export const VERSION_URL = "/version.json";
/** How often a visible tab asks; never more often than this. */
export const CHECK_INTERVAL_MS = 10 * 60_000;

/** The id the server serves now, or null when there is no file, no JSON or no network: all of those are silent. */
export async function servedBuildId(fetcher: typeof fetch = fetch): Promise<string | null> {
  try {
    const response = await fetcher(VERSION_URL, { cache: "no-store", credentials: "same-origin" });
    if (!response.ok) return null;
    const body: unknown = await response.json();
    const id = typeof body === "object" && body !== null ? (body as { buildId?: unknown }).buildId : undefined;
    return typeof id === "string" && id ? id : null;
  } catch {
    return null;
  }
}

export type WatchOptions = {
  readonly buildId?: string;
  readonly fetcher?: typeof fetch;
  readonly doc?: Document;
  readonly intervalMs?: number;
};

/** Whether the served build id names a build other than `buildId`; an unreadable answer (null) names none. */
function isOtherBuild(served: string | null, buildId: string): served is string {
  return served !== null && served !== buildId;
}

/** Watches for a build other than this one and calls `onNew` once with its id. Checks when the document becomes
 * visible and on an interval while it stays visible; nothing while hidden, nothing without a build id, nothing
 * after the first new id. Returns the function that stops watching. */
export function watchVersion(onNew: (id: string) => void, options: WatchOptions = {}): () => void {
  const { buildId = BUILD_ID, fetcher = fetch, doc = document, intervalMs = CHECK_INTERVAL_MS } = options;
  if (!buildId) return () => undefined;
  let timer: ReturnType<typeof setInterval> | null = null;
  let stopped = false;
  let checking = false;
  const check = async () => {
    if (stopped || checking) return;
    checking = true;
    const served = await servedBuildId(fetcher);
    checking = false;
    if (stopped || !isOtherBuild(served, buildId)) return;
    stop();
    onNew(served);
  };
  const stopTimer = () => { if (timer !== null) { clearInterval(timer); timer = null; } };
  const startTimer = () => { if (timer === null) timer = setInterval(() => void check(), intervalMs); };
  const onVisibility = () => {
    if (doc.visibilityState === "visible") { startTimer(); void check(); }
    else stopTimer();
  };
  const stop = () => {
    stopped = true;
    stopTimer();
    doc.removeEventListener("visibilitychange", onVisibility);
  };
  doc.addEventListener("visibilitychange", onVisibility);
  // The tab just loaded this build, so there is nothing to compare yet: only the interval runs until it hides.
  if (doc.visibilityState === "visible") startTimer();
  return stop;
}

/** Loads the page again; kept apart so a test can stand in for it. */
export function reloadPage(): void {
  window.location.reload();
}
