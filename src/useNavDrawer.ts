import { useEffect, useRef, useState } from "react";

const DRAWER_QUERY = "(max-width: 1023px)";

// The navigation becomes a drawer below 1024px. While open it is a modal dialog: the main column is inert,
// Escape closes it, and focus returns to the control that opened it. On wide screens it stays a plain aside.
export function useNavDrawer() {
  const [open, setOpen] = useState(false);
  const panel = useRef<HTMLElement>(null);
  const main = useRef<HTMLElement>(null);

  useEffect(() => {
    if (!open) return;
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const drawer = window.matchMedia(DRAWER_QUERY);
    const close = () => setOpen(false);
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") close(); };
    const mainElement = main.current;
    const panelElement = panel.current;
    if (mainElement) mainElement.inert = true;
    panelElement?.setAttribute("role", "dialog");
    panelElement?.setAttribute("aria-modal", "true");
    panelElement?.querySelector<HTMLElement>("button")?.focus();
    document.addEventListener("keydown", onKey);
    drawer.addEventListener("change", close);
    return () => {
      if (mainElement) mainElement.inert = false;
      panelElement?.removeAttribute("role");
      panelElement?.removeAttribute("aria-modal");
      document.removeEventListener("keydown", onKey);
      drawer.removeEventListener("change", close);
      opener?.focus();
    };
  }, [open]);

  return { open, setOpen, panel, main };
}
