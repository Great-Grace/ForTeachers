import { jobSchema } from "./harness-contracts";
import type { Job } from "./harness-contracts";
import { getJob } from "./api";
import { ApiError } from "./api-transport";

/** Stream errors in a row before the watcher stops relying on EventSource and asks for the job directly. */
export const STREAM_ERRORS_BEFORE_POLLING = 3;
export const POLL_INTERVAL_MS = 3000;

/** Follows a job: its event stream first, and when that keeps failing (a proxy that drops long requests, a server
 * that came back without the job), a plain poll of the job every few seconds. The last update of a finished job
 * ends the watch either way; a job that cannot be read ends it with the error. */
export function watchJob(id: string, onUpdate: (job: Job) => void, onError: (error: ApiError) => void,
  fetchJob: (id: string) => Promise<Job> = getJob): () => void {
  const stream = new EventSource(`/api/jobs/${encodeURIComponent(id)}/events`);
  let errors = 0;
  let poll: ReturnType<typeof setTimeout> | null = null;
  let stopped = false;
  const stop = () => { stopped = true; stream.close(); if (poll !== null) clearTimeout(poll); };
  const deliver = (job: Job) => {
    onUpdate(job);
    if (job.state === "completed" || job.state === "failed") stop();
  };
  const pollOnce = () => {
    if (stopped) return;
    fetchJob(id).then((job) => { if (!stopped) { deliver(job); if (!stopped) poll = setTimeout(pollOnce, POLL_INTERVAL_MS); } })
      .catch((cause: unknown) => {
        if (stopped) return;
        stop();
        onError(cause instanceof ApiError ? cause : new ApiError("invalid_event", "작업 상태를 읽지 못했어요. 작업을 다시 열어 확인해 주세요."));
      });
  };
  stream.addEventListener("job", (event: MessageEvent<string>) => {
    try {
      const data: unknown = JSON.parse(event.data);
      errors = 0;
      deliver(jobSchema.parse(data));
    } catch (error) {
      stop();
      if (error instanceof Error) onError(new ApiError("invalid_event", "작업 상태를 읽지 못했어요. 작업을 다시 열어 확인해 주세요."));
      else throw error;
    }
  });
  stream.onerror = () => {
    if (stopped) return;
    errors += 1;
    onError(new ApiError("event_connection", "진행 상태를 다시 연결하고 있어요. 서버의 작업은 계속돼요."));
    if (errors >= STREAM_ERRORS_BEFORE_POLLING && poll === null) {
      stream.close();
      poll = setTimeout(pollOnce, POLL_INTERVAL_MS);
    }
  };
  return stop;
}
