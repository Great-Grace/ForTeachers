import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, POLL_INTERVAL_MS, STREAM_ERRORS_BEFORE_POLLING, watchJob } from "./client";
import type { Job } from "./client";

/** A stand-in EventSource the test drives by hand. */
class FakeSource {
  static instances: FakeSource[] = [];
  closed = false;
  onerror: (() => void) | null = null;
  private listeners: ((event: MessageEvent<string>) => void)[] = [];
  constructor(readonly url: string) { FakeSource.instances.push(this); }
  addEventListener(_name: string, listener: (event: MessageEvent<string>) => void) { this.listeners.push(listener); }
  close() { this.closed = true; }
  emit(job: Job) { for (const listener of this.listeners) listener({ data: JSON.stringify(job) } as MessageEvent<string>); }
  fail() { this.onerror?.(); }
}

const job = (state: Job["state"], completed = 0): Job => ({
  id: "job-1", worksheetId: "worksheet-1", kind: "generate", state, total: 3, completed, missed: [], message: "",
});

describe("작업 진행 스트림", () => {
  beforeEach(() => {
    FakeSource.instances = [];
    vi.useFakeTimers();
    vi.stubGlobal("EventSource", FakeSource);
  });
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

  it("끊김이 거듭되면 스트림을 닫고 작업 조회로 바꿔 끝까지 따라간다", async () => {
    const updates: Job[] = [];
    const errors: string[] = [];
    const fetched = vi.fn(async () => job("completed", 3));
    const stop = watchJob("job-1", (update) => updates.push(update), (error) => errors.push(error.code), fetched);
    const source = FakeSource.instances[0];
    source.emit(job("running", 1));
    for (let n = 0; n < STREAM_ERRORS_BEFORE_POLLING; n += 1) source.fail();
    // Every drop is reported as the reconnecting status, never as anything else.
    expect(errors).toEqual(Array(STREAM_ERRORS_BEFORE_POLLING).fill("event_connection"));
    expect(source.closed).toBe(true);
    await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS + 10);
    expect(fetched).toHaveBeenCalledTimes(1);
    expect(updates.map((update) => update.state)).toEqual(["running", "completed"]);
    // A finished job ends the watch: no further poll.
    await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS * 2);
    expect(fetched).toHaveBeenCalledTimes(1);
    stop();
  });

  it("조회가 실패하면(사라진 작업) 그 오류로 감시를 끝낸다", async () => {
    const errors: string[] = [];
    const fetched = vi.fn(async (): Promise<Job> => { throw new ApiError("not_found", "작업을 찾을 수 없어요.", 404); });
    watchJob("job-1", () => undefined, (error) => errors.push(error.code), fetched);
    const source = FakeSource.instances[0];
    for (let n = 0; n < STREAM_ERRORS_BEFORE_POLLING; n += 1) source.fail();
    await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS + 10);
    expect(errors.at(-1)).toBe("not_found");
  });
});
