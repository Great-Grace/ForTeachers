import { describe, expect, it } from "vitest";
import { timeLabel } from "./time";

/** Local wall-clock time as ISO, so the day boundaries below mean the same thing in any time zone. */
const at = (year: number, month: number, day: number, hour: number, minute: number, second = 0) =>
  new Date(year, month - 1, day, hour, minute, second).toISOString();

describe("timeLabel", () => {
  const now = new Date(2026, 10, 1, 13, 54).getTime();

  it("returns an empty string for an unparsable value", () => {
    expect(timeLabel("not a date", now)).toBe("");
  });

  it("says 방금 전 for the last minute, including slight clock skew", () => {
    expect(timeLabel(at(2026, 11, 1, 13, 54, 0), now)).toBe("방금 전");
    expect(timeLabel(at(2026, 11, 1, 13, 53, 1), now)).toBe("방금 전");
    expect(timeLabel(at(2026, 11, 1, 13, 54, 30), now)).toBe("방금 전");
  });

  it("counts minutes up to the hour", () => {
    expect(timeLabel(at(2026, 11, 1, 13, 53, 0), now)).toBe("1분 전");
    expect(timeLabel(at(2026, 11, 1, 12, 55, 0), now)).toBe("59분 전");
  });

  it("uses the local clock once an hour has passed today", () => {
    expect(timeLabel(at(2026, 11, 1, 12, 54, 0), now)).toBe("오늘 오후 12:54");
    expect(timeLabel(at(2026, 11, 1, 0, 5, 0), now)).toBe("오늘 오전 12:05");
  });

  it("says 어제 for the previous local day, across the year boundary too", () => {
    expect(timeLabel(at(2026, 10, 31, 13, 54), now)).toBe("어제 오후 1:54");
    expect(timeLabel(at(2025, 12, 31, 23, 0), new Date(2026, 0, 1, 0, 30).getTime())).toBe("어제 오후 11:00");
  });

  it("shows month and day with the clock within the same year", () => {
    expect(timeLabel(at(2026, 3, 5, 15, 12), now)).toBe("3월 5일 오후 3:12");
    expect(timeLabel(at(2026, 1, 9, 9, 7), now)).toBe("1월 9일 오전 9:07");
  });

  it("shows the year for older versions", () => {
    expect(timeLabel(at(2025, 10, 30, 15, 12), now)).toBe("2025년 10월 30일");
  });

  it("stays relative inside the last hour even when the calendar day changed", () => {
    expect(timeLabel(at(2025, 12, 31, 23, 50), new Date(2026, 0, 1, 0, 10).getTime())).toBe("20분 전");
  });
});
