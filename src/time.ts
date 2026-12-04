const MINUTE = 60_000;
const DAY = 86_400_000;

/** Whole calendar days from `date` to `today`, by local date. */
function dayGapBetween(date: Date, today: Date): number {
  return Math.round((new Date(today.getFullYear(), today.getMonth(), today.getDate()).getTime()
    - new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime()) / DAY);
}

// ICU의 ko 로케일은 하루를 유연한 구간(밤·정오)으로 나눠 "PM 1:54"나 "밤 11:07"을 돌려주므로 오전/오후는 직접 만든다.
function clockLabel(date: Date): string {
  const hours = date.getHours();
  return `${hours < 12 ? "오전" : "오후"} ${hours % 12 || 12}:${String(date.getMinutes()).padStart(2, "0")}`;
}

/** Relative, local time for lists: "방금 전", "N분 전", "오늘 오후 1:54", "어제 오후 1:54", "10월 30일 오후 3:12", "2025년 10월 30일". */
export function timeLabel(iso: string, now: number = Date.now()): string {
  const then = Date.parse(iso);
  if (Number.isNaN(then)) return "";
  const diff = now - then;
  if (diff > -MINUTE && diff < MINUTE) return "방금 전";
  if (diff > 0 && diff < 60 * MINUTE) return `${Math.floor(diff / MINUTE)}분 전`;
  const date = new Date(then);
  const today = new Date(now);
  const dayGap = dayGapBetween(date, today);
  const clock = clockLabel(date);
  if (dayGap <= 0) return `오늘 ${clock}`;
  if (dayGap === 1) return `어제 ${clock}`;
  if (date.getFullYear() === today.getFullYear()) return `${date.getMonth() + 1}월 ${date.getDate()}일 ${clock}`;
  return `${date.getFullYear()}년 ${date.getMonth() + 1}월 ${date.getDate()}일`;
}
