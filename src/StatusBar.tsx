import { version } from "../package.json";
import type { Job } from "./client";
import { AgentHelp, connectedLabel, useAgent } from "./AgentStatus";
import "./styles/statusbar.css";

const JOB_NAMES = { generate: "해설", transcribe: "쪽 읽기", figures: "그림 찾기" } as const;

/** The workbench's bottom line, like an editor's status bar: which server this page talks to, who answers the model
 * work and how many requests stand in line, and the job that is running. It repeats what the top bar and the job
 * card say in one quiet place, so a teacher glancing over from the terminal sees the whole state at once. */
export function StatusBar({ job }: { readonly job: Job | null }) {
  const agent = useAgent();
  const running = job && (job.state === "queued" || job.state === "running") ? job : null;
  const unit = running?.kind === "generate" ? "문항" : "쪽";
  return <section className="statusbar" aria-label="작업장 상태">
    <span className="status-item" title="이 화면이 연결된 ForTeachers 서버">
      <span className="status-dot ok" aria-hidden="true" />서버 <span className="status-mono" translate="no">{window.location.host}</span>
    </span>
    {agent?.provider === "agent" ? agent.connected
      ? <span className="status-item">
        <span className={`status-dot ${agent.answering ? "busy" : "ok"}`} aria-hidden="true" />{connectedLabel(agent)}
        <span className="status-mono status-counts">답하는 중 {agent.answering} · 대기 {agent.waiting}</span>
      </span>
      : <AgentHelp className="status-item status-button warn">
        <span className="status-dot warn" aria-hidden="true" />에이전트 연결 안 됨
        {agent.waiting ? <span className="status-mono status-counts">대기 {agent.waiting}</span> : null}
      </AgentHelp>
      : agent ? <span className="status-item"><span className="status-dot ok" aria-hidden="true" />API 키로 작업</span> : null}
    <span className="status-spacer" />
    {running ? <span className="status-item status-job" role="status">
      <span className="status-dot busy" aria-hidden="true" />{JOB_NAMES[running.kind]}
      <span className="status-mono">{running.completed}/{running.total}{unit}</span>
      <span className="status-meter" aria-hidden="true"><span style={{ inlineSize: `${running.total ? Math.round((running.completed / running.total) * 100) : 0}%` }} /></span>
    </span> : null}
    <span className="status-item status-version status-mono" translate="no">v{version}</span>
  </section>;
}

const TERMINAL_COMMANDS = [
  ["./ft list", "해설지 목록"],
  ["./ft new 제목 파일", "문제지로 새 해설지"],
  ["./ft make ID", "해설 만들기"],
  ["./ft export ID pdf", "완성본 파일"],
] as const;

/** The same work from the terminal beside this pane: the commands a teacher (or their agent) types in the
 * ForTeachers folder. Shown under the start choices, like an editor's welcome view lists its shortcuts. */
export function TerminalHints() {
  return <section className="terminal-hints" aria-label="터미널에서 하기">
    <h2>터미널에서도 할 수 있어요</h2>
    <dl>{TERMINAL_COMMANDS.map(([command, what]) => <div key={command}>
      <dt><code translate="no">{command}</code></dt><dd>{what}</dd>
    </div>)}</dl>
    <p>ForTeachers 폴더에서 실행해요. 전체 목록은 <code translate="no">./ft help</code></p>
  </section>;
}
