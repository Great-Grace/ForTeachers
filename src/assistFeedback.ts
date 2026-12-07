import { sendFeedbackEvent } from "./client";

/** Records that an AI proposal was taken or refused (ADR-012 §2). The server learns from it later; the editor
 * never waits for it, so a failure is dropped rather than shown. */
export function reportAssistDecision(worksheetId: string, problemId: string, blockId: string, instruction: string, accepted: boolean): Promise<void> {
  return sendFeedbackEvent({ worksheetId, problemId, kind: accepted ? "assist_accepted" : "assist_rejected", blockId, instruction })
    .catch(() => undefined);
}
