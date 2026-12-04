import { z } from "zod";
import {
  agentStatusSchema, blockProposalSchema, jobSchema, sessionSchema, solutionMethodsSchema, styleSchema, summarySchema, versionSummarySchema, worksheetSchema,
} from "./harness-contracts";
import type {
  BlockProposal, Diagram, FeedbackEvent, MethodChoice, StyleInput, VersionSummary, Worksheet,
} from "./harness-contracts";
import { api, request, response } from "./api-transport";

export const getSession = () => response(() => api.get("session"), sessionSchema);
/** Whether the teacher's agent is connected and how much waits for it; the workspace asks again every few seconds. */
export const getAgentStatus = () => response(() => api.get("agent/status", { timeout: 8000 }), agentStatusSchema);
export const getWorksheets =() => response(() => api.get("worksheets"), z.object({ worksheets: z.array(summarySchema) }));
export const getWorksheet = (id: string) => response(() => api.get(`worksheets/${encodeURIComponent(id)}`), worksheetSchema);
export const getWorksheetVersion = (id: string, revision: number) => response(
  () => api.get(`worksheets/${encodeURIComponent(id)}/versions/${revision}`),
  worksheetSchema,
);
export const getWorksheetVersions = async (id: string): Promise<VersionSummary[]> => {
  const result = await response(
    () => api.get(`worksheets/${encodeURIComponent(id)}/versions`),
    z.object({ versions: z.array(versionSummarySchema) }),
  );
  return result.versions;
};
export const restoreWorksheet = (worksheet: Worksheet, fromRevision: number) => response(
  () => api.post(`worksheets/${encodeURIComponent(worksheet.id)}/restore`, { json: { revision: worksheet.revision, fromRevision } }),
  worksheetSchema,
);
export const createWorksheet = (title: string) => response(() => api.post("worksheets", { json: { title } }), worksheetSchema);
export const saveWorksheet = (worksheet: Worksheet) => response(() => api.patch(`worksheets/${encodeURIComponent(worksheet.id)}`, {
  json: { revision: worksheet.revision, title: worksheet.title, frame: worksheet.frame, audience: worksheet.audience, problems: worksheet.problems },
}), worksheetSchema);
export const MAX_UPLOAD_BYTES = 20 * 1024 * 1024;
export const uploadSource = (id: string, file: File) => response(() => api.post(`worksheets/${encodeURIComponent(id)}/source`, {
  body: file,
  headers: { "Content-Type": file.type || "application/octet-stream", "X-File-Name": encodeURIComponent(file.name) },
  timeout: 120000,
}), worksheetSchema);
/** A figure block's graph as SVG, drawn by the server's renderer (the same drawing as the exports). */
export function renderDiagram(diagram: Diagram): Promise<Blob> {
  return request(() => api.post("diagrams/render", { json: diagram }).blob());
}
export const generateWorksheet = (worksheet: Worksheet, problemIds: readonly string[]) => response(
  () => api.post(`worksheets/${encodeURIComponent(worksheet.id)}/generate`, { json: { revision: worksheet.revision, problemIds } }),
  z.object({ jobId: z.string() }),
);
/** Text PDFs: find figures and give them to the problems they sit in (no model call). */
export const detectFigures = (worksheet: Worksheet) => response(
  () => api.post(`worksheets/${encodeURIComponent(worksheet.id)}/figures`, { json: { revision: worksheet.revision } }),
  z.object({ jobId: z.string() }),
);
export const transcribeWorksheet = (worksheet: Worksheet) => response(
  () => api.post(`worksheets/${encodeURIComponent(worksheet.id)}/transcribe`, { json: { revision: worksheet.revision } }),
  z.object({ jobId: z.string() }),
);
export const reviseBlock = (worksheet: Worksheet, problemId: string, blockId: string, instruction: string): Promise<BlockProposal> => response(
  () => api.post(`worksheets/${encodeURIComponent(worksheet.id)}/revise-block`, {
    json: { revision: worksheet.revision, problemId, blockId, instruction },
    timeout: 150000,
  }),
  blockProposalSchema,
);

export const getJob = (id: string) => response(() => api.get(`jobs/${encodeURIComponent(id)}`), jobSchema);
/** Stops a running job: problems or pages already made are kept, the rest are skipped, and the job ends `failed`
 * with a message saying so. A finished job answers 409 `job_finished`. */
export const cancelJob = (id: string) => response(() => api.post(`jobs/${encodeURIComponent(id)}/cancel`, { json: {} }), jobSchema);

export const deleteWorksheet = (id: string) => response(() => api.delete(`worksheets/${encodeURIComponent(id)}`), z.unknown());

/* Teacher style and feedback (ADR-012). Every style call answers with the whole style, so the page replaces its
   state from one shape. */
export const getStyle = () => response(() => api.get("style"), styleSchema);
/** Saves a new style version; a `revision_conflict` (409) means another tab moved the version first. */
export const saveStyle = (input: StyleInput) => response(() => api.put("style", { json: input }), styleSchema);
export const rollbackStyle = (version: number) => response(() => api.post("style/rollback", { json: { version } }), styleSchema);
export const approveStyleProposal = (id: string) =>
  response(() => api.post(`style/proposals/${encodeURIComponent(id)}/approve`), styleSchema);
export const dismissStyleProposal = (id: string) =>
  response(() => api.post(`style/proposals/${encodeURIComponent(id)}/dismiss`), styleSchema);
/** The candidate solution paths of the generation an explanation came from, with their method names. */
export const getSolutionMethods = (worksheetId: string, problemId: string) => response(
  () => api.get(`worksheets/${encodeURIComponent(worksheetId)}/problems/${encodeURIComponent(problemId)}/methods`),
  solutionMethodsSchema,
);
/** "다음엔 이 방법으로" / "이 방법은 피하고 싶어요": applied to the style at once; answers with the new version. */
export const sendMethodFeedback = (worksheetId: string, problemId: string, choice: MethodChoice) => response(
  () => api.post(`worksheets/${encodeURIComponent(worksheetId)}/problems/${encodeURIComponent(problemId)}/method-feedback`, { json: choice }),
  z.object({ version: z.number().int().nonnegative() }),
);
/** A teacher signal the server cannot see on its own (an AI proposal taken or refused). The server answers 204, so
 * there is no body to decode; callers treat it as fire-and-forget. */
export async function sendFeedbackEvent(event: FeedbackEvent): Promise<void> {
  await request(() => api.post("feedback-events", { json: event }));
}
