import { useEffect, useRef } from "react";
import { focusedControl, restoreFocus } from "./focus";

/** Cmd/Ctrl+S runs `save` instead of opening the browser's "save page" dialog; `save` decides whether there is
 * anything to do. The fields lock while the save runs, which drops the cursor; it goes back to the field being
 * typed in once the save is done (UC-C11). */
export function useSaveShortcut(save: () => void) {
  const latest = useRef(save);
  latest.current = save;
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && !event.altKey && event.key.toLowerCase() === "s") {
        event.preventDefault();
        const typing = focusedControl();
        latest.current();
        restoreFocus(typing);
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);
}
