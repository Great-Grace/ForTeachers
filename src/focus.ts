/** Keyboard focus after an action. A click that disables its own control while it works (a save, a toggle), or a
 * result that removes the control (a proposal taken, a card dismissed), drops the focus to the page body, and the
 * keyboard user is sent back to the top of the document (DESIGN.md 8). This waits for the screen to settle, then
 * puts the focus back on the control that started the action once it is usable again, or on `fallback` when that
 * control is gone. It stops as soon as the focus is somewhere on purpose (the teacher clicked or tabbed on, or the
 * screen moved it), and gives up after `wait` ms. */
export function restoreFocus(opener: Element | null, fallback?: () => HTMLElement | null | undefined, wait = 15_000) {
  const started = Date.now();
  const tick = () => {
    // A test's page can be torn down before this timer fires; in a browser the document is always there
    if (typeof document === "undefined") return;
    const active = document.activeElement;
    if (active && active !== document.body) return;
    const present = opener instanceof HTMLElement && opener.isConnected;
    if (present && !opener.matches(":disabled")) {
      opener.focus({ preventScroll: true });
      if (document.activeElement === opener) return;
    }
    // A control that is still there but busy (disabled while it saves) is waited for; a gone one is not.
    if (!present || !opener.matches(":disabled") || Date.now() - started > wait) {
      fallback?.()?.focus({ preventScroll: true });
      return;
    }
    window.setTimeout(tick, 50);
  };
  // After React has committed the state the action set (busy cleared, list replaced).
  window.setTimeout(tick, 30);
}

/** The control that has the keyboard focus right now, read before an action changes the screen. */
export function focusedControl(): Element | null {
  const active = document.activeElement;
  return active && active !== document.body ? active : null;
}

const TABBABLE = "a[href], button:not(:disabled), input:not(:disabled):not([type=hidden]), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex='-1'])";

/** The first control a Tab press would reach after `node`, outside it: where the keyboard goes when `node` (a card
 * being dismissed) leaves the screen. Read it before `node` is removed. */
export function nextFocusable(node: Element): HTMLElement | null {
  for (const candidate of document.querySelectorAll<HTMLElement>(TABBABLE)) {
    if (node.contains(candidate)) continue;
    if (!(node.compareDocumentPosition(candidate) & Node.DOCUMENT_POSITION_FOLLOWING)) continue;
    if (candidate.getClientRects().length === 0) continue;  // hidden (display: none, a closed drawer)
    return candidate;
  }
  return null;
}
