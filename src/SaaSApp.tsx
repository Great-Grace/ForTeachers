import { useEffect, useRef, useState } from "react";
import { Check, LoaderCircle, Save, Trash2 } from "lucide-react";
import { allApproved, canExport, problemLabel } from "./worksheet-rules";
import type { Edition } from "./doc-blocks";
import type { Worksheet } from "./harness-contracts";
import { AlertDialog, Toast } from "./controls";
import { Button, JobProgress, Notice, Showcase, WorkspaceHeader, WorkspaceNavigation } from "./ui";
import { PrintDocument } from "./document";
import { WorksheetView } from "./WorksheetView";
import { UploadWell } from "./UploadWell";
import { GettingStarted } from "./GettingStarted";
import { StageGuide, stageGuide, useStageGuide } from "./StageGuide";
import { ConflictRecovery } from "./ConflictRecovery";
import { AccountPage } from "./AccountPage";
import { StylePage } from "./StylePage";
import { NotFoundPage, ServerErrorPage } from "./MessagePage";
import { reopenStage, useWorkspace } from "./useWorkspace";
import { SAVE_PROMPT, SAVE_PROMPTS } from "./workspace-messages";
import { UPLOAD_LABEL } from "./worksheet-stage";
import type { Stage } from "./worksheet-stage";
import { useNavDrawer } from "./useNavDrawer";
import { useSaveShortcut } from "./useSaveShortcut";
import { useWorksheetAddress } from "./useWorksheetAddress";
import { useWorkspaceScroll } from "./useWorkspaceScroll";
import { ACCOUNT, leave, navigate, STYLE, usePath, WORKSPACE } from "./router";
import { SAMPLE_WORKSHEET, sampleFile } from "./sample";
import { NewVersionNotice } from "./NewVersionNotice";
import { AgentStatusContext } from "./AgentStatus";
import { useAgentStatus } from "./useAgentStatus";
import "./styles/shell.css";
import "./styles/saas.css";
import "./styles/workspace.css";

const stages = [
  { id: "problems", name: "문항 확인", short: "확인" },
  { id: "frame", name: "해설지 양식", short: "양식" },
  { id: "document", name: "해설 편집", short: "편집" },
] as const;

/** What stands in for the workspace while the server is being reached. */
function BootShell() {
  return <div className="boot-shell" role="status">
    <div className="boot-nav" aria-hidden="true"><div className="boot-block" /><div className="boot-block" /></div>
    <div className="boot-main"><div className="boot-block" aria-hidden="true" /><p className="boot-text">작업공간을 확인하고 있어요…</p></div></div>;
}

/** Per step, in order: whether its exit condition holds (every problem confirmed, the audience plus frame chosen,
 * every problem approved) and whether the step can be opened yet. */
function stageProgress(worksheet: Worksheet) {
  const confirmedAll = worksheet.problems.length > 0 && worksheet.problems.every((item) => item.confirmed && item.text.trim());
  const frameChosen = worksheet.audience !== "auto";
  const approvedAll = allApproved(worksheet);
  return { exits: [confirmedAll, frameChosen, approvedAll], reachable: [true, Boolean(worksheet.problems.length), frameChosen] };
}

/** The three steps of a worksheet as the header shows them: which is open, which are done, which cannot be reached yet. */
function StageNav({ worksheet, stage, onStage }: { readonly worksheet: Worksheet; readonly stage: Stage; readonly onStage: (stage: Stage) => void }) {
  const { exits, reachable } = stageProgress(worksheet);
  const blockedReason = ["", "문항을 먼저 확인해 주세요.", "해설지 양식과 대상을 먼저 골라 주세요."];
  return <nav className="stage-nav" aria-label="해설지 제작 단계">{stages.map((item, index) =>
    <button type="button" key={item.id} aria-current={stage === item.id ? "step" : undefined}
      className={`${stage === item.id ? "selected" : ""} ${exits[index] ? "done" : ""} ${reachable[index] ? "" : "upcoming"}`}
      aria-disabled={reachable[index] ? undefined : true}
      title={reachable[index] ? undefined : blockedReason[index]}
      onClick={() => { if (!reachable[index]) return; onStage(item.id); }}>
      {/* The check replaces the number only visually: the name keeps "1 문항 확인" and adds 완료. */}
      <span>{exits[index] ? <><Check size={14} strokeWidth={2.25} aria-hidden /><span className="sr-only">{index + 1}</span></> : index + 1}</span>
      <span className="stage-nav-name">{item.name}</span>
      <span className="stage-nav-short" aria-hidden="true">{item.short}</span>
      {exits[index] ? <span className="sr-only">완료</span> : null}
    </button>)}
  </nav>;
}

/** The browser's own print takes what a file takes: approved explanations, the rest as 해설 없음. `ready` is false
 * while edits are unsaved or a conflict is open. */
function PrintOnly({ worksheet, edition, ready }: { readonly worksheet: Worksheet; readonly edition: Edition; readonly ready: boolean }) {
  return <div className="print-only">{ready && canExport(worksheet) ? <PrintDocument worksheet={worksheet} edition={edition} /> :
    <p>승인한 문항이 있어야 내보낼 수 있어요. 해설을 승인하고 변경 내용을 저장한 뒤 PDF로 내보내 주세요.</p>}</div>;
}

export function SaaSApp() {
  const path = usePath();
  const enteredAt = useRef(path).current;
  const [edition, setEdition] = useState<Edition>("teacher");
  const [confirmDelete, setConfirmDelete] = useState(false);
  /** Counts 새 해설지 만들기 presses; each one moves the keyboard to the start view's heading. */
  const [startView, setStartView] = useState(0);
  const w = useWorkspace();
  const guide = useStageGuide();
  const drawer = useNavDrawer();
  const closeDrawer = () => drawer.setOpen(false);
  const save = () => void w.run("저장 중", async () => { if (w.worksheet) await w.persist(w.worksheet); });
  /** The new-version notice saves through the same path and learns whether the save went through. */
  const saveForReload = () => w.run("저장 중", async () => { if (w.worksheet) await w.persist(w.worksheet); });
  const {
    session, initializing, worksheets, worksheet, savedWorksheet, selected, stage, grid, preview, busy, dirty, error,
    job, jobId, fileInput, conflict, locked, editLocked, generating, missed,
  } = w;
  // The teacher's agent connection, asked more often while a job runs; every screen below reads it from the context.
  const agent = useAgentStatus(Boolean(jobId) || job?.state === "queued" || job?.state === "running");
  const selectedId = selected?.id ?? null;
  const worksheetId = worksheet?.id ?? null;

  useWorkspaceScroll(drawer.main, { path, worksheetId, stage, preview, grid, selectedId });
  // A notice answers a click made in the drawer or the sidebar, where the body may be scrolled past its top: the
  // body comes back to the notice and the keyboard lands on it, so the click never looks ignored.
  const noticeOpener = useRef<HTMLElement | null>(null);
  useEffect(() => {
    if (!error) return;
    const column = drawer.main.current;
    const notice = column?.querySelector<HTMLElement>(".workspace-body > .notice.error");
    if (!column || !notice) return;
    const active = document.activeElement;
    noticeOpener.current = active instanceof HTMLElement && active !== notice && active !== document.body ? active : null;
    column.scrollTo({ top: 0 });
    notice.focus({ preventScroll: true });
  }, [error, drawer.main]);
  // 닫기 on the notice removes the element that holds focus: the keyboard goes back to the control that raised it
  // (a closed drawer's button cannot take it), otherwise to the page heading.
  const dismissError = () => {
    const opener = noticeOpener.current;
    noticeOpener.current = null;
    w.setError(null);
    if (opener?.isConnected) {
      opener.focus();
      if (document.activeElement === opener) return;
    }
    const column = drawer.main.current;
    (column?.querySelector<HTMLElement>("h1 .title-button") ?? column?.querySelector<HTMLElement>("#workspace-content"))?.focus();
  };
  // 새 해설지 만들기 swaps the open worksheet for the start choices; the keyboard follows to their heading instead of
  // staying on the sidebar (or a closed drawer) with nothing said about the new view.
  useEffect(() => {
    if (startView) drawer.main.current?.querySelector<HTMLElement>(".workspace-empty h2, .getting-started h2")?.focus({ preventScroll: true });
  }, [startView, drawer.main]);
  useSaveShortcut(() => { if (worksheet && dirty && !editLocked) save(); });
  const restoring = useWorksheetAddress({
    path, initializing, listed: w.listed, worksheets, error, worksheetId,
    step: worksheet && w.stage !== reopenStage(worksheet) ? w.stage : null,
    worksheetTitle: worksheet?.title ?? null, open: w.open,
    // A link to a worksheet that is gone says so instead of vanishing (UC-I07).
    onMissing: () => w.setError("링크한 해설지를 찾을 수 없어요. 이미 지운 해설지일 수 있어요."),
  });

  if (import.meta.env.DEV && new URLSearchParams(window.location.search).has("showcase")) return <Showcase />;
  // Only three addresses belong to the app; the server hands every dotless path to it (DESIGN 6.11).
  if (path !== WORKSPACE && path !== ACCOUNT && path !== STYLE) return <NotFoundPage />;
  if (initializing) return <BootShell />;
  // Without the first answer the app cannot show anything of its own; 다시 연결 asks again.
  if (!session) return <ServerErrorPage message={error ?? "서버가 응답하지 않아요."} onRetry={() => w.setBoot((value) => value + 1)} />;

  // A page with unsaved changes of its own (내 해설 스타일) asks before any of these moves away from it (UC-J05).
  const startWorksheet = () => { closeDrawer(); leave(() => { navigate(WORKSPACE); if (w.start()) setStartView((count) => count + 1); }); };
  const openWorksheet = (id: string) => { closeDrawer(); leave(() => { navigate(WORKSPACE); w.open(id); }); };
  // Leaving the open worksheet for a page of its own drops unsaved edits just like switching worksheets does.
  const openPage = (target: typeof ACCOUNT | typeof STYLE) => {
    closeDrawer();
    if (dirty) { w.setError(SAVE_PROMPT.beforeLeaving); return; }
    leave(() => navigate(target));
  };
  const openAccount = () => openPage(ACCOUNT);
  const openStyle = () => openPage(STYLE);

  // 내 데이터 and 내 해설 스타일 share the shell with no worksheet open; the nav still moves between the two.
  if (path === ACCOUNT || path === STYLE) return <AgentStatusContext.Provider value={agent}><div className="saas-shell">
    <a className="skip-link" href="#workspace-content">본문으로 건너뛰기</a>
    <WorkspaceNavigation worksheetId={null} worksheets={worksheets}
      accountActive={path === ACCOUNT} styleActive={path === STYLE}
      locked={false} open={drawer.open} panelRef={drawer.panel} onClose={closeDrawer}
      onStart={startWorksheet} onOpen={openWorksheet} onAccount={openAccount} onStyle={openStyle} />
    {drawer.open ? <button type="button" className="nav-scrim" aria-label="메뉴 닫기" tabIndex={-1} onClick={closeDrawer} /> : null}
    <main ref={drawer.main} className="workspace-main">
      <WorkspaceHeader title={path === ACCOUNT ? "내 데이터" : "내 해설 스타일"} worksheetOpen={false} menuOpen={drawer.open} onMenu={() => drawer.setOpen(true)} />
      <div className="workspace-body" id="workspace-content" tabIndex={-1}>
        {/* 내 해설 스타일 keeps its own unsaved edits behind the browser's own question on reload (UC-J05). */}
        <NewVersionNotice dirty={false} save={async () => true} />
        {path === ACCOUNT ? <AccountPage focusPage={path !== enteredAt} /> : <StylePage focusPage={path !== enteredAt} />}
      </div>
    </main>
  </div></AgentStatusContext.Provider>;


  return <AgentStatusContext.Provider value={agent}>
    <div className="saas-shell">
      <a className="skip-link" href="#workspace-content">본문으로 건너뛰기</a>
      <WorkspaceNavigation worksheetId={worksheet?.id ?? null} worksheets={worksheets}
        locked={locked} open={drawer.open} panelRef={drawer.panel} onClose={closeDrawer}
        onStart={startWorksheet} onOpen={openWorksheet}
        onAccount={openAccount} accountActive={false} onStyle={openStyle}
        worksheetActions={worksheet ? <>
          <Button variant="quiet" disabled={editLocked || !dirty} onClick={() => { closeDrawer(); save(); }}><Save size={20} strokeWidth={1.75} aria-hidden />저장</Button>
          <Button variant="quiet" className="danger" disabled={locked} onClick={() => { closeDrawer(); setConfirmDelete(true); }}><Trash2 size={20} strokeWidth={1.75} aria-hidden />이 해설지 삭제</Button>
        </> : undefined} />
      {drawer.open ? <button type="button" className="nav-scrim" aria-label="메뉴 닫기" tabIndex={-1} onClick={closeDrawer} /> : null}
      <main ref={drawer.main} className="workspace-main">
        {worksheet ? <WorkspaceHeader title={worksheet.title} worksheetOpen
          busy={busy} dirty={dirty} locked={editLocked} menuOpen={drawer.open} deleteDisabled={locked}
          onMenu={() => drawer.setOpen(true)} onDelete={() => setConfirmDelete(true)} onRename={w.rename} onSave={save}>
          <StageNav worksheet={worksheet} stage={stage} onStage={(next) => { w.setStage(next); w.setPreview(false); }} />
        </WorkspaceHeader> : <WorkspaceHeader title="내 해설지" menuOpen={drawer.open} onMenu={() => drawer.setOpen(true)} />}
        <div className="workspace-body" id="workspace-content" tabIndex={-1}>
          <NewVersionNotice dirty={worksheet !== null && dirty} locked={editLocked} save={saveForReload} />
          {/* While the conflict dialog is open the page behind it is inert, so its errors show inside the dialog. */}
          {error && !conflict ? <Notice kind="error" tabIndex={-1}><span>{error}</span>
            {worksheet && dirty && SAVE_PROMPTS.has(error) ? <Button disabled={editLocked} onClick={() => { w.setError(null); save(); }}>지금 저장</Button> : null}
            <Button variant="quiet" onClick={dismissError}>닫기</Button></Notice> : null}
          {conflict ? <ConflictRecovery conflict={conflict} busy={busy !== null} error={error}
            onCompare={w.compareConflict} onResolve={w.resolveConflict} onDismiss={w.dismissConflict}
            onDismissError={() => w.setError(null)} /> : null}
          {worksheet ? <>
            {guide.on && !conflict ? <StageGuide text={stageGuide(stage, worksheet, { generating, dirty })} onOff={guide.off} /> : null}
            <JobProgress job={job} connected={Boolean(jobId)} reconnecting={w.reconnecting} onReopen={() => w.open(worksheet.id)}
              onCancel={() => void w.cancelJob()}
              labelOf={(problemId) => {
                const problem = worksheet.problems.find((item) => item.id === problemId);
                return problem ? problemLabel(problem) : undefined;
              }}
              onShowMissed={(problemId) => {
                w.setSelectedId(problemId); w.setStage("document"); w.setPreview(false);
                // The opened problem, not the card, takes the keyboard, and its reason and actions come into view
                // (UC-E03: at 200% zoom the job card alone fills the screen).
                window.setTimeout(() => {
                  const statement = document.querySelector<HTMLElement>(".editor-problem");
                  statement?.focus({ preventScroll: true });
                  (document.querySelector<HTMLElement>(".solution-empty") ?? statement)?.scrollIntoView?.({ block: "nearest" });
                }, 50);
              }} />
            <WorksheetView stage={stage} worksheet={worksheet} savedWorksheet={savedWorksheet} selected={selected} locked={locked} busy={busy} editLocked={editLocked} generating={generating} missed={missed} dirty={dirty}
              grid={grid} preview={preview} edition={edition} onEditionChange={setEdition} capabilities={session.capabilities} fileInput={fileInput}
              onSelect={(id) => { w.setSelectedId(id); if (id) w.setGrid(false); }} onGrid={w.setGrid} onPreview={w.setPreview} onChange={w.apply}
              onProblemChange={w.updateProblem} onMove={w.moveProblem} onUpload={w.upload} onGenerate={w.generate}
              onTranscribe={w.transcribe}
              onStage={(next) => { w.setStage(next); w.setPreview(false); }}
              history={w.history} onHistory={w.setHistory} onRestore={w.restore}
              // A file taken home is the end of the first loop: the step guide has done its job (6.0).
              onExport={(format) => void w.run("파일 만드는 중", async () => { await w.exportFile(format, edition); guide.off(); })}
              onRequestRevision={w.requestRevision} onToast={w.setToast} />
          </> : restoring ? <div className="workspace-opening" role="status">
            <LoaderCircle size={24} strokeWidth={1.75} aria-hidden className="spin" />
            <p>해설지를 여는 중…</p>
          </div> : worksheets.length ? <UploadWell className="workspace-empty" busy={busy === UPLOAD_LABEL} disabled={locked}
            title="새 문제지를 올려 주세요" hint="만들던 해설지는 내 해설지 목록에서 열 수 있어요."
            onFile={w.startWithFile} onManual={w.startManual}
            onSample={() => w.startWithFile(sampleFile(), SAMPLE_WORKSHEET.title)} />
            : <GettingStarted busy={busy === UPLOAD_LABEL} disabled={locked} onFile={w.startWithFile} onManual={w.startManual}
              onSample={() => w.startWithFile(sampleFile(), SAMPLE_WORKSHEET.title)} onStyle={openStyle} />}
        </div>
      </main>
    </div>
    {worksheet ? <PrintOnly worksheet={worksheet} edition={edition} ready={!dirty && !conflict} /> : null}
    {worksheet ? <AlertDialog open={confirmDelete} tone="danger"
      title="이 해설지를 삭제할까요?"
      description={`‘${worksheet.title}’의 판본 기록과 원문 파일도 함께 지워지고 되돌릴 수 없어요.${dirty ? " 저장하지 않은 수정 내용도 함께 사라져요." : ""}`}
      confirmLabel="삭제" onCancel={() => setConfirmDelete(false)}
      onConfirm={() => { setConfirmDelete(false); w.removeWorksheet(); }} /> : null}
    <Toast message={w.toast} onDismiss={() => w.setToast(null)} />
  </AgentStatusContext.Provider>;
}
