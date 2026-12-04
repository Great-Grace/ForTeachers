import { useEffect, useRef, useState } from "react";
import { Button, Notice } from "./ui";
import { reloadPage, watchVersion } from "./version";

/* One calm line when the server has a newer build than this tab (DESIGN.md 6.0 "새 버전 알림"): not a modal, so a
   teacher mid-lesson keeps working; one button that reloads, saving first when there is unsaved work, and that
   says so and stays when the save fails. */

export const NEW_VERSION = "새 버전이 나왔어요.";
export const RELOAD = "새로고침";
export const SAVE_AND_RELOAD = "저장하고 새로고침";
export const RELOAD_HINT = "새로고침하면 새 화면으로 이어서 쓸 수 있어요.";
export const SAVE_FIRST_HINT = "저장하지 않은 수정 내용은 먼저 저장하고 새로고침해요.";
export const SAVE_FAILED = "저장하지 못해 새로고침하지 않았어요. 수정 내용은 그대로 있어요.";

/** What the notice says and what its button reads, by where the save and the reload stand. */
function wording(state: "idle" | "saving" | "failed", dirty: boolean, reloadWhenClean: boolean) {
  return {
    hint: state === "failed" && dirty ? SAVE_FAILED : dirty ? SAVE_FIRST_HINT : RELOAD_HINT,
    label: state === "saving" ? "저장 중…" : reloadWhenClean ? "새로고침 중…" : dirty ? SAVE_AND_RELOAD : RELOAD,
  };
}

export function NewVersionNotice({ dirty, locked = false, save, reload = reloadPage }: {
  /** Unsaved edits on screen: the button saves them before the reload. */
  readonly dirty: boolean;
  /** A save is impossible right now (another request, a conflict): the button waits. */
  readonly locked?: boolean;
  /** Saves the open work; resolves false when the save did not happen (the caller has shown why). */
  readonly save: () => Promise<boolean>;
  readonly reload?: () => void;
}) {
  const [stale, setStale] = useState(false);
  const [state, setState] = useState<"idle" | "saving" | "failed">("idle");
  const [reloadWhenClean, setReloadWhenClean] = useState(false);
  useEffect(() => watchVersion(() => setStale(true)), []);
  // The reload waits for the clean state to be on screen: the unsaved-edits guard (beforeunload) leaves in the same
  // commit, so the browser does not ask about edits that were just saved.
  const reloadRef = useRef(reload);
  reloadRef.current = reload;
  useEffect(() => {
    if (reloadWhenClean && !dirty) reloadRef.current();
  }, [reloadWhenClean, dirty]);
  if (!stale) return null;
  const act = async () => {
    if (!dirty) { setReloadWhenClean(true); return; }
    setState("saving");
    const saved = await save();
    if (!saved) { setState("failed"); return; }
    setReloadWhenClean(true);
  };
  const busy = state === "saving" || reloadWhenClean;
  const { hint, label } = wording(state, dirty, reloadWhenClean);
  return <Notice kind="info" title={NEW_VERSION}>
    <div className="notice-row">
      <span>{hint}</span>
      <Button disabled={busy || (dirty && locked)} aria-busy={busy || undefined} onClick={() => void act()}>{label}</Button>
    </div>
  </Notice>;
}
