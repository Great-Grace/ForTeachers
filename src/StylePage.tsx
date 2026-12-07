import { useEffect, useMemo, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { LoaderCircle, Search, X } from "lucide-react";
import { ApiError, approveStyleProposal, dismissStyleProposal, getStyle, rollbackStyle, saveStyle, STYLE_LIMITS } from "./client";
import type { Granularity, MethodPreference, Style, StyleVersionSource } from "./client";
import { AlertDialog, Segmented, Toast } from "./controls";
import { Button, IconButton, Notice } from "./ui";
import { timeLabel } from "./time";
import { focusedControl, restoreFocus } from "./focus";
import { guardLeave } from "./router";
import "./styles/account.css";
import "./styles/style-page.css";

/* The teacher's explanation style (ADR-012 §3): one page inside the workspace shell, laid out like 내 데이터. The
   four settings are one draft saved by one button; proposals and the version list act on the server at once. */

const GRANULARITY = [
  { value: "coarse", label: "간단히" }, { value: "normal", label: "보통" }, { value: "fine", label: "자세히" },
] as const satisfies readonly { value: Granularity; label: string }[];
type Choice = MethodPreference | "none";
const PREFERENCE = [
  { value: "none", label: "없음" }, { value: "prefer", label: "선호" }, { value: "avoid", label: "피함" },
] as const satisfies readonly { value: Choice; label: string }[];
const SOURCE_LABELS: Record<StyleVersionSource, string> = {
  initial: "처음", settings: "설정 저장", method: "풀이 방법 피드백", proposal: "제안 반영", rollback: "되돌리기",
};
const LOAD_FAILED = "스타일을 불러오지 못했어요. 새로 고친 뒤 다시 확인해 주세요.";
const CONFLICT = "다른 탭이나 기기에서 스타일이 먼저 바뀌었어요. 다시 불러온 뒤 고쳐 주세요.";

type Draft = { granularity: Granularity; emphasis: string[]; instructions: string; methods: Record<string, MethodPreference> };
const draftOf = (style: Style): Draft => ({
  granularity: style.policy.granularity, emphasis: [...style.policy.emphasis],
  instructions: style.policy.instructions, methods: { ...style.policy.methods },
});
/** One string per draft, so two drafts compare equal whatever order their methods were set in. */
const draftKey = (draft: Draft) => JSON.stringify([draft.granularity, draft.emphasis, draft.instructions,
  Object.entries(draft.methods).sort(([a], [b]) => a.localeCompare(b))]);

export function StylePage({ focusPage = true }: {
  /** A route change inside the app hands focus here; a fresh page load starts at the document top. */
  readonly focusPage?: boolean;
}) {
  const page = useRef<HTMLDivElement>(null);
  const [style, setStyle] = useState<Style | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [busy, setBusy] = useState<"save" | "reload" | "rollback" | "proposal" | null>(null);
  const [saveMessage, setSaveMessage] = useState<{ error: boolean; text: string } | null>(null);
  const [conflict, setConflict] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [emphasisDraft, setEmphasisDraft] = useState("");
  const [emphasisError, setEmphasisError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [showAll, setShowAll] = useState(false);
  const [confirmRollback, setConfirmRollback] = useState<number | null>(null);

  useEffect(() => { if (focusPage) page.current?.focus(); }, [focusPage]);
  // A conflict answers the save click, so the keyboard lands on the notice and its 다시 불러오기 (DESIGN.md 8).
  useEffect(() => { if (conflict) page.current?.querySelector<HTMLElement>(".notice.error")?.focus(); }, [conflict]);

  // Unsaved settings (the draft differs from the saved style) are not dropped without a word (UC-J05): a reload
  // or tab close gets the browser's question, and a move inside the app gets the dialog below.
  const unsaved = style !== null && draft !== null && draftKey(draft) !== draftKey(draftOf(style));
  const [pendingLeave, setPendingLeave] = useState<(() => void) | null>(null);
  useEffect(() => {
    if (!unsaved) return;
    const ask = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", ask);
    const release = guardLeave((move) => { setPendingLeave(() => move); return true; });
    return () => { window.removeEventListener("beforeunload", ask); release(); };
  }, [unsaved]);

  // Every style call answers with the whole style; the draft follows it so the page never shows a stale version.
  const replace = (next: Style) => { setStyle(next); setDraft(draftOf(next)); setConflict(false); };
  // biome-ignore lint/correctness/useExhaustiveDependencies: one load on mount; `replace` only sets state.
  useEffect(() => {
    getStyle().then(replace, () => setLoadError(LOAD_FAILED));
  }, []);

  const catalog = style?.methodCatalog ?? [];
  const chosen = draft?.methods ?? {};
  // Chosen methods first, so a teacher sees what is set without searching; the rest only on request or by search.
  const methodRows = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const matches = (item: Style["methodCatalog"][number]) =>
      !needle || item.name.toLowerCase().includes(needle) || item.hint.toLowerCase().includes(needle) || item.id.toLowerCase().includes(needle);
    const picked = catalog.filter((item) => chosen[item.id] && matches(item));
    const rest = catalog.filter((item) => !chosen[item.id] && matches(item));
    return { picked, rest, hidden: !needle && !showAll ? rest.length : 0, shown: needle || showAll ? rest : [] };
  }, [catalog, chosen, query, showAll]);

  const addEmphasis = () => {
    if (!draft) return;
    const value = emphasisDraft.trim();
    if (!value) return;
    if (value.length > STYLE_LIMITS.emphasisLength) { setEmphasisError(`${STYLE_LIMITS.emphasisLength}자 안으로 적어 주세요.`); return; }
    if (draft.emphasis.length >= STYLE_LIMITS.emphasisCount) { setEmphasisError(`강조할 점은 ${STYLE_LIMITS.emphasisCount}개까지 둘 수 있어요.`); return; }
    if (draft.emphasis.includes(value)) { setEmphasisError("이미 있는 항목이에요."); return; }
    setDraft({ ...draft, emphasis: [...draft.emphasis, value] });
    setEmphasisDraft("");
    setEmphasisError(null);
  };
  const onEmphasisKey = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter" && !event.nativeEvent.isComposing) { event.preventDefault(); addEmphasis(); }
  };
  const setMethod = (id: string, choice: Choice) => {
    if (!draft) return;
    const methods = { ...draft.methods };
    if (choice === "none") delete methods[id]; else methods[id] = choice;
    setDraft({ ...draft, methods });
  };

  const save = async () => {
    if (!style || !draft || busy) return;
    const opener = focusedControl();
    setBusy("save");
    setSaveMessage(null);
    try {
      replace(await saveStyle({ expectedVersion: style.policy.version, ...draft }));
      setSaveMessage({ error: false, text: "저장했어요. 다음에 만드는 해설부터 적용되고, 이미 만든 해설은 그대로예요." });
    } catch (cause) {
      if (cause instanceof ApiError && cause.code === "revision_conflict") setConflict(true);
      else setSaveMessage({ error: true, text: cause instanceof ApiError ? cause.message : "스타일을 저장하지 못했어요. 다시 시도해 주세요." });
    } finally {
      setBusy(null);
      restoreFocus(opener);
    }
  };
  const reload = async () => {
    setBusy("reload");
    try { replace(await getStyle()); } catch { setSaveMessage({ error: true, text: LOAD_FAILED }); } finally { setBusy(null); }
  };
  const act = async (kind: "rollback" | "proposal", call: () => Promise<Style>, done: string) => {
    if (busy) return;
    // A taken proposal leaves the list, and a rollback starts from its dialog: the section heading takes the focus.
    const opener = focusedControl();
    const heading = kind === "proposal" ? "style-proposals" : "style-versions";
    setBusy(kind);
    try {
      replace(await call());
      setToast(done);
    } catch (cause) {
      setToast(cause instanceof ApiError ? cause.message : "요청을 처리하지 못했어요. 다시 시도해 주세요.");
    } finally {
      setBusy(null);
      restoreFocus(opener, () => document.getElementById(heading));
    }
  };

  if (loadError) return <div ref={page} className="account-page style-page" tabIndex={-1}>
    <Notice kind="error">{loadError}</Notice></div>;
  if (!style || !draft) return <div ref={page} className="account-page style-page" tabIndex={-1}>
    <div className="style-loading" role="status"><LoaderCircle size={24} strokeWidth={1.75} aria-hidden className="spin" /><p>스타일을 불러오고 있어요…</p></div></div>;

  const current = style.policy.version;
  return <div ref={page} className="account-page style-page" tabIndex={-1}>
    <p className="account-hint style-intro">여기서 정한 스타일은 다음에 만드는 해설부터 적용돼요. 이미 만든 해설은 그대로예요.</p>

    {conflict ? <Notice kind="error" tabIndex={-1}><span>{CONFLICT}</span>
      <Button variant="quiet" disabled={busy !== null} onClick={() => void reload()}>다시 불러오기</Button></Notice> : null}

    <section className="account-section" aria-labelledby="style-granularity">
      <h2 id="style-granularity">설명 세밀도</h2>
      <Segmented label="설명 세밀도" value={draft.granularity} options={GRANULARITY}
        onChange={(value) => setDraft({ ...draft, granularity: value })} />
      <p className="account-hint">간단히는 핵심만, 자세히는 단계마다 이유까지 적어요.</p>
    </section>

    <section className="account-section" aria-labelledby="style-emphasis">
      <h2 id="style-emphasis">강조할 점</h2>
      <p className="account-hint">해설마다 꼭 짚을 것을 짧게 적어 주세요. 예: 단위 확인, 조건 다시 읽기</p>
      <div className="style-chip-form">
        <div className="field style-chip-field">
          <label htmlFor="style-emphasis-input">새 항목</label>
          <input id="style-emphasis-input" value={emphasisDraft} maxLength={STYLE_LIMITS.emphasisLength} autoComplete="off"
            aria-invalid={emphasisError ? true : undefined} aria-describedby="style-emphasis-count"
            disabled={draft.emphasis.length >= STYLE_LIMITS.emphasisCount}
            onChange={(event) => { setEmphasisDraft(event.target.value); setEmphasisError(null); }} onKeyDown={onEmphasisKey} />
        </div>
        <Button disabled={draft.emphasis.length >= STYLE_LIMITS.emphasisCount} onClick={addEmphasis}>추가</Button>
      </div>
      <span className="field-hint" id="style-emphasis-count">{draft.emphasis.length} / {STYLE_LIMITS.emphasisCount}개, 항목마다 {STYLE_LIMITS.emphasisLength}자까지</span>
      {emphasisError ? <p className="account-error" role="alert">{emphasisError}</p> : null}
      {draft.emphasis.length ? <ul className="style-chips" aria-label="강조할 점 목록">{draft.emphasis.map((item) => <li key={item} className="style-chip">
        <span>{item}</span>
        <IconButton label={`${item} 빼기`} onClick={() => setDraft({ ...draft, emphasis: draft.emphasis.filter((other) => other !== item) })}>
          <X size={16} strokeWidth={1.75} aria-hidden /></IconButton>
      </li>)}</ul> : <p className="muted">아직 없어요.</p>}
    </section>

    <section className="account-section" aria-labelledby="style-instructions">
      <h2 id="style-instructions">지시문</h2>
      <div className="field style-instructions">
        <label htmlFor="style-instructions-input">해설을 쓸 때 지킬 것</label>
        <textarea id="style-instructions-input" rows={4} value={draft.instructions} maxLength={STYLE_LIMITS.instructions}
          aria-describedby="style-instructions-count" placeholder="예: 식을 세우기 전에 왜 그 식인지 한 문장으로 설명해 주세요."
          onChange={(event) => setDraft({ ...draft, instructions: event.target.value })} />
        <span className="field-hint" id="style-instructions-count">{draft.instructions.length} / {STYLE_LIMITS.instructions}자</span>
      </div>
    </section>

    <section className="account-section" aria-labelledby="style-methods">
      <h2 id="style-methods">풀이 방법 선호</h2>
      <p className="account-hint">선호하는 방법은 더 자주, 피하는 방법은 덜 고르게 돼요. 반드시 쓰거나 쓰지 않게 하지는 않아요.</p>
      <div className="field style-search">
        <label htmlFor="style-method-search">방법 찾기</label>
        <div className="style-search-row"><Search size={20} strokeWidth={1.75} aria-hidden className="style-search-icon" />
          <input id="style-method-search" type="search" value={query} autoComplete="off" placeholder="예: 판별식"
            onChange={(event) => setQuery(event.target.value)} /></div>
      </div>
      <ul className="style-methods" aria-label="풀이 방법">
        {[...methodRows.picked, ...methodRows.shown].map((item) => <li key={item.id} className={`style-method ${chosen[item.id] ?? ""}`}>
          <div className="style-method-name"><strong>{item.name}</strong>{item.hint ? <span className="muted">{item.hint}</span> : null}</div>
          <Segmented label={`${item.name} 선호`} value={chosen[item.id] ?? "none"} options={PREFERENCE}
            onChange={(value) => setMethod(item.id, value)} />
        </li>)}
      </ul>
      {methodRows.picked.length === 0 && methodRows.shown.length === 0
        ? <p className="muted">{query.trim() ? "맞는 방법이 없어요. 다른 말로 찾아 주세요." : "아직 고른 방법이 없어요. 찾거나 모든 방법을 펼쳐 골라 주세요."}</p> : null}
      {methodRows.hidden > 0 ? <Button variant="quiet" aria-expanded={false} onClick={() => setShowAll(true)}>모든 방법 보기 ({methodRows.hidden}개)</Button>
        : showAll && !query.trim() ? <Button variant="quiet" aria-expanded onClick={() => setShowAll(false)}>고른 방법만 보기</Button> : null}
    </section>

    <section className="account-section" aria-labelledby="style-save">
      <h2 id="style-save" className="sr-only">저장</h2>
      <Button variant="primary" className="style-save" disabled={busy !== null || conflict} aria-busy={busy === "save" || undefined} onClick={() => void save()}>
        {busy === "save" ? <LoaderCircle size={16} strokeWidth={1.75} aria-hidden className="spin" /> : null}스타일 저장</Button>
      {saveMessage ? <p className={saveMessage.error ? "account-error" : "account-saved"}
        role={saveMessage.error ? "alert" : "status"}>{saveMessage.text}</p> : null}
    </section>

    <section className="account-section" aria-labelledby="style-proposals">
      <h2 id="style-proposals" tabIndex={-1}>제안</h2>
      {style.proposals.length ? <ul className="style-proposals">{style.proposals.map((item) => <li key={item.id} className="style-proposal">
        <strong>{item.title}</strong>
        <p>{item.detail}</p>
        {item.evidence.length ? <ul className="style-evidence" aria-label="고치신 문장">{item.evidence.map((pair) => <li key={`${pair.before}→${pair.after}`}>
          <span className="style-evidence-before">{pair.before}</span> → <span className="style-evidence-after">{pair.after}</span>
        </li>)}</ul> : null}
        <div className="cluster">
          <Button disabled={busy !== null} onClick={() => void act("proposal", () => approveStyleProposal(item.id), "제안을 반영했어요. 다음 해설부터 적용돼요.")}>반영</Button>
          <Button variant="quiet" disabled={busy !== null} onClick={() => void act("proposal", () => dismissStyleProposal(item.id), "제안을 넘겼어요.")}>넘기기</Button>
        </div>
      </li>)}</ul> : <p className="account-hint">해설을 고친 흐름에서 스타일을 바꾸자는 제안이 생기면 여기에 보여 드려요.</p>}
      {style.styleRules.length ? <>
        <h3 className="style-rules-heading">적용 중인 문장 규칙</h3>
        <ul className="style-rules">{style.styleRules.map((rule) => <li key={rule}>{rule}</li>)}</ul>
      </> : null}
    </section>

    <section className="account-section" aria-labelledby="style-versions">
      <h2 id="style-versions" tabIndex={-1}>판본 기록</h2>
      <ul className="style-versions">{style.versions.map((item) => <li key={item.version} className={`style-version ${item.version === current ? "current" : ""}`}>
        <div className="style-version-head"><strong>{item.version}판</strong><span>{SOURCE_LABELS[item.source]}</span>
          {item.version === current ? <span className="style-version-now">지금 판본</span> : null}</div>
        <span className="style-version-time">{timeLabel(item.createdAt)}</span>
        {item.version !== current ? <Button variant="quiet" disabled={busy !== null} onClick={() => setConfirmRollback(item.version)}>이 판본으로 되돌리기</Button> : null}
      </li>)}</ul>
    </section>

    <AlertDialog open={confirmRollback !== null} title={`${confirmRollback ?? ""}판으로 되돌릴까요?`}
      description="지금 설정 위에 새 판본으로 기록되고, 다음에 만드는 해설부터 적용돼요. 저장하지 않은 수정은 사라져요."
      confirmLabel="이 판본으로 되돌리기" onCancel={() => setConfirmRollback(null)}
      onConfirm={() => {
        const version = confirmRollback;
        setConfirmRollback(null);
        if (version !== null) void act("rollback", () => rollbackStyle(version), `${version}판으로 되돌렸어요. 다음 해설부터 적용돼요.`);
      }} />
    <AlertDialog open={pendingLeave !== null} title="저장하지 않은 스타일 변경이 있어요"
      description="이대로 나가면 고친 설정이 사라져요. 남아서 스타일 저장을 누르거나, 저장하지 않고 나갈 수 있어요."
      confirmLabel="저장하지 않고 나가기" tone="danger" onCancel={() => setPendingLeave(null)}
      onConfirm={() => {
        const move = pendingLeave;
        setPendingLeave(null);
        setDraft(style ? draftOf(style) : draft);  // the changes are dropped on purpose
        move?.();  // the move as the nav made it, so it does not come back to this guard
      }} />
    <Toast message={toast} onDismiss={() => setToast(null)} />
  </div>;
}
