import { useEffect, useRef, useState } from "react";
import { getAgentStatus } from "./client";
import type { AgentStatus } from "./client";

/** How often the connection is asked about: `watching` while a job runs, nothing has answered yet or no agent is
 * connected (the teacher is about to start one, or waiting for one), `resting` otherwise. */
export const AGENT_POLL_MS = { watching: 5_000, resting: 20_000 } as const;

/** Whether an agent that answers on this program's behalf is missing: only then does the screen say anything. */
export function agentMissing(status: AgentStatus | null): boolean {
  return status !== null && status.provider === "agent" && !status.connected;
}

/** The teacher's agent connection, asked again on a timer. `working` is true while a generation or reading job
 * runs. A failed request keeps the last answer (the server's own outage has its own screen), a hidden tab asks
 * nothing and asks at once when it is shown again, and an install on an API key is asked once: its provider only
 * changes with a restart. Null until the first answer. */
export function useAgentStatus(working: boolean): AgentStatus | null {
  const [status, setStatus] = useState<AgentStatus | null>(null);
  const alive = useRef(true);
  const read = useRef(() => {
    getAgentStatus().then((next) => { if (alive.current) setStatus(next); }).catch(() => undefined);
  }).current;
  const settled = status !== null && status.provider !== "agent";
  const delay = working || status === null || agentMissing(status) ? AGENT_POLL_MS.watching : AGENT_POLL_MS.resting;

  useEffect(() => {
    alive.current = true;
    return () => { alive.current = false; };
  }, []);
  // The first answer, and a fresh one the moment a job starts: its card should not wait five seconds to say that
  // no agent is there.
  // biome-ignore lint/correctness/useExhaustiveDependencies: working은 작업이 시작될 때 바로 다시 묻기 위한 트리거다.
  useEffect(() => { if (!settled) read(); }, [working, settled, read]);
  useEffect(() => {
    if (settled) return;
    const timer = window.setInterval(() => { if (!document.hidden) read(); }, delay);
    const onVisible = () => { if (!document.hidden) read(); };
    document.addEventListener("visibilitychange", onVisible);
    return () => { window.clearInterval(timer); document.removeEventListener("visibilitychange", onVisible); };
  }, [delay, settled, read]);

  return status;
}
