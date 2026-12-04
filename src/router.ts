import { useEffect, useState } from "react";

/* Three client routes and the not-found page (DESIGN.md 6.10, 6.11; ADR-012). The server already answers any HTML
   path without a dot with the app, so routing stays here; no server contract is involved and no router dependency
   is added. */

export const WORKSPACE = "/";
export const ACCOUNT = "/account";
export const STYLE = "/style";

/** Trailing slashes are the same page; an empty path is the workspace. */
export function normalizePath(pathname: string): string {
  const trimmed = pathname.replace(/\/+$/, "");
  return trimmed === "" ? WORKSPACE : trimmed;
}

export function navigate(path: string) {
  if (normalizePath(window.location.pathname) === normalizePath(path)) return;
  window.history.pushState(null, "", path);
  window.dispatchEvent(new PopStateEvent("popstate"));
}

/* A page holding unsaved changes (내 해설 스타일's draft) can stop a move to another page inside the app: its guard
   receives the move and runs it once the teacher agrees to drop the changes. One page is open at a time, so one
   guard is enough. */
type LeaveGuard = (move: () => void) => boolean;
let leaveGuard: LeaveGuard | null = null;

/** Registers the open page's guard; the returned function removes it again. */
export function guardLeave(guard: LeaveGuard): () => void {
  leaveGuard = guard;
  return () => { if (leaveGuard === guard) leaveGuard = null; };
}

/** Runs a move off the current page (a nav item), unless the page's guard takes it over to ask first. */
export function leave(move: () => void) {
  if (leaveGuard?.(move)) return;
  move();
}

/** The current path, re-read on back/forward and on `navigate`. */
export function usePath(): string {
  const [path, setPath] = useState(() => normalizePath(window.location.pathname));
  useEffect(() => {
    const update = () => setPath(normalizePath(window.location.pathname));
    window.addEventListener("popstate", update);
    return () => window.removeEventListener("popstate", update);
  }, []);
  return path;
}
