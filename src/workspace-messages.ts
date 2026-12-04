/* Notices the workspace raises from more than one place. Each is written once here; the screens and hooks name it
   by key, so a notice is recognised by the constant it came from and never by a retyped sentence. */

/** Notices that ask for a save before moving on, by what the teacher was about to do: leave the open worksheet
 * (another worksheet, 내 데이터, 내 해설 스타일) or start a new one. */
export const SAVE_PROMPT = {
  beforeLeaving: "다른 작업을 열기 전에 현재 수정 내용을 저장해 주세요.",
  beforeStarting: "새 작업을 시작하기 전에 수정 내용을 저장해 주세요.",
} as const;

/** The notice offers the save itself for these, so the teacher is not sent looking for the button. */
export const SAVE_PROMPTS: ReadonlySet<string> = new Set(Object.values(SAVE_PROMPT));
