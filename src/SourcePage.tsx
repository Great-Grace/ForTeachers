import { useState } from "react";
import type { Problem, Worksheet } from "./client";
import { Button } from "./ui";

/** How much larger than the whole page at pane width a band may be shown: a short, tight band is readable at this
 * scale and would only blur past it; the pane then centres the band instead of stretching it (DESIGN.md 6.3). */
export const BAND_ZOOM_CAP = 2.5;

/** The band's width as a share of the pane (1 = the full pane): the page is scaled so the band fills the pane,
 * except that the page is never scaled past `BAND_ZOOM_CAP` times its pane-width size. */
export function bandWidthShare(crop: readonly [number, number, number, number]): number {
  const width = Math.max(crop[2] - crop[0], 1e-6);
  return Math.min(1, width * BAND_ZOOM_CAP);
}

/** The problem's band of its page when the upload located it (text PDFs); otherwise, or on request, the whole page. */
export function SourcePage({ worksheet, problem }: { readonly worksheet: Worksheet; readonly problem: Problem }) {
  const [whole, setWhole] = useState(false);
  const [ratio, setRatio] = useState<number | null>(null);
  const src = `/api/worksheets/${encodeURIComponent(worksheet.id)}/pages/${problem.page}`;
  const alt = `${worksheet.source?.name ?? "문제지"} ${problem.page}페이지 원문`;
  const crop = problem.crop;
  if (!crop || whole) return <>
    <img className="source-image" src={src} alt={alt} />
    {crop ? <Button variant="quiet" onClick={() => setWhole(false)}>이 문항 부분만 보기</Button> : null}
  </>;
  const [left, top, right, bottom] = crop;
  const width = right - left;
  // The crop box takes the band's share of the pane and sits in the middle; the page image is sized against the
  // box, so a box narrower than the pane shows the page smaller than the full-width band would (the zoom cap).
  const share = bandWidthShare(crop);
  return <>
    <div className="source-crop" style={{ inlineSize: `${(share * 100).toFixed(2)}%`, ...(ratio ? { aspectRatio: `${width} / ${(bottom - top) * ratio}` } : {}) }}>
      <img src={src} alt={alt} onLoad={(event) => setRatio(event.currentTarget.naturalHeight / event.currentTarget.naturalWidth)}
        style={{ width: `${100 / width}%`, marginInlineStart: `${(-left / width) * 100}%`, marginBlockStart: `${(-top * (ratio ?? 0) / width) * 100}%` }} />
    </div>
    <Button variant="quiet" onClick={() => setWhole(true)}>쪽 전체 보기</Button>
  </>;
}
