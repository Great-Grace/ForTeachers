/** iOS Safari (iPhone, iPod and iPad, which calls itself a Mac with touch) draws only the first page of a PDF
 * inside a frame, so the preview there is a link that opens the whole file in a new tab. */
export function isIOS(nav: Pick<Navigator, "userAgent" | "platform" | "maxTouchPoints"> = navigator): boolean {
  return /iPhone|iPad|iPod/.test(nav.userAgent) || (nav.platform === "MacIntel" && nav.maxTouchPoints > 1);
}
