import { z } from "zod";

export const frameSchema = z.enum(["standard", "lesson", "mistakes"]);
export const audienceSchema = z.enum([
  "auto", "m1s1", "m1s2", "m1", "m2s1", "m2s2", "m2", "m3s1", "m3s2", "m3",
  "h1s1", "h1s2", "h1", "h2s1", "h2s2", "h2", "h3",
]);
const identitySchema = z.string().min(1).max(100);
export const fingerprintSchema = z.string().regex(/^sha256:[0-9a-f]{64}$/);
export const cropSchema = z.tuple([
  z.number().min(0).max(1), z.number().min(0).max(1), z.number().min(0).max(1), z.number().min(0).max(1),
]).refine(([left, top, right, bottom]) => left < right && top < bottom, "Invalid normalized crop");
export const stageSchema = z.enum(["restore", "confirm", "solve", "verify", "narrate", "approve", "export"]);
export const sourceRefSchema = z.strictObject({
  sourceId: identitySchema, documentHash: fingerprintSchema, page: z.number().int().min(1).max(60), crop: cropSchema,
  textSpan: z.tuple([z.number().int().nonnegative(), z.number().int().nonnegative()])
    .refine(([start, end]) => start < end, "Invalid text span").nullable().optional(),
  imageRef: fingerprintSchema.nullable().optional(),
});
const blockFields = { id: identitySchema, sourceRefs: z.array(sourceRefSchema).optional() };
export const blockSchema = z.discriminatedUnion("kind", [
  z.strictObject({ ...blockFields, kind: z.literal("text"), text: z.string().max(20000) }),
  z.strictObject({ ...blockFields, kind: z.literal("math"), latex: z.string().max(10000) }),
  z.strictObject({ ...blockFields, kind: z.literal("image"), assetId: identitySchema, alt: z.string().max(2000).optional() }),
  z.strictObject({ ...blockFields, kind: z.literal("table"), rows: z.array(z.array(z.string())).min(1).max(200)
    .refine((rows) => rows[0].length > 0 && rows.every((row) => row.length === rows[0].length), "Invalid table rows") }),
]);
export const assetSchema = z.strictObject({
  id: identitySchema, problemId: identitySchema, contentHash: fingerprintSchema,
  mediaType: z.enum(["image/png", "image/jpeg"]), source: sourceRefSchema,
});
const passageSchema = z.strictObject({ id: identitySchema, blockIds: z.array(identitySchema).min(1) });
const choiceSchema = z.strictObject({
  id: identitySchema, label: z.string().min(1).max(100), blockIds: z.array(identitySchema).min(1),
  passageIds: z.array(identitySchema).optional(),
});
const contentFields = {
  sourceRefs: z.array(sourceRefSchema).optional(), blocks: z.array(blockSchema).optional(),
  passages: z.array(passageSchema).optional(), choices: z.array(choiceSchema).optional(),
  assets: z.array(assetSchema).optional(), subject: z.string().max(100).nullable().optional(),
  curriculum: z.array(z.string()).optional(),
};
type ProblemContent = z.infer<z.ZodObject<typeof contentFields>>;
function relationshipErrors(content: ProblemContent, problemId: string): string[] {
  const blocks = new Set(content.blocks?.map((block) => block.id));
  const assets = new Set(content.assets?.map((asset) => asset.id));
  const passages = new Set(content.passages?.map((passage) => passage.id));
  const errors: string[] = [];
  const documents = new Map(content.sourceRefs?.map((source) => [source.sourceId, source.documentHash]));
  const references = [
    ...content.sourceRefs ?? [], ...content.blocks?.flatMap((block) => block.sourceRefs ?? []) ?? [],
    ...content.assets?.map((asset) => asset.source) ?? [],
  ];
  if (references.some((source) => documents.get(source.sourceId) !== source.documentHash)) {
    errors.push("Unknown or inconsistent source reference");
  }
  for (const items of [content.blocks, content.assets, content.passages, content.choices]) {
    if (items && new Set(items.map((item) => item.id)).size !== items.length) errors.push("Duplicate content identity");
  }
  if (content.assets?.some((asset) => asset.problemId !== problemId)) errors.push("Foreign problem asset");
  if (content.blocks?.some((block) => block.kind === "image" && !assets.has(block.assetId))) errors.push("Unknown image asset");
  if (content.passages?.some((passage) => passage.blockIds.some((id) => !blocks.has(id)))) errors.push("Unknown passage block");
  if (content.choices?.some((choice) => choice.blockIds.some((id) => !blocks.has(id))
    || choice.passageIds?.some((id) => !passages.has(id)))) errors.push("Unknown choice relationship");
  return errors;
}
export const artifactSchema = z.strictObject({
  ...contentFields, artifactId: identitySchema, problemId: identitySchema, inputFingerprint: fingerprintSchema,
  sourceRefs: z.array(sourceRefSchema), policyVersion: z.string().min(1).max(100),
  checks: z.array(z.strictObject({
    stage: stageSchema, status: z.enum(["pass", "warning", "fail", "unsupported", "unassessed"]),
    message: z.string().max(2000), verifierVersion: z.string().min(1).max(100).nullable().optional(),
  })),
  createdFromRevision: z.number().int().positive(), stage: stageSchema,
  status: z.enum(["pending", "ready", "failed", "needs_review", "approved"]),
}).superRefine((artifact, context) => {
  for (const message of relationshipErrors(artifact, artifact.problemId)) context.addIssue({ code: "custom", message });
});
const formula = z.string().min(1).max(200);
const functionGraphSchema = z.object({
  schemaVersion: z.literal("1").default("1"),
  kind: z.literal("function_graph").default("function_graph"),
  functions: z.array(z.object({
    expr: formula, var: z.string().min(1).max(20).default("x"), start: formula, end: formula,
    label: z.string().max(60).default(""),
  })).min(1).max(3),
  points: z.array(z.object({
    x: formula, y: formula, label: z.string().max(20).default(""), guides: z.boolean().default(true),
  })).max(8).default([]),
  xLabel: z.string().max(20).default("x"),
  yLabel: z.string().max(20).default("y"),
});
const sceneName = z.string().regex(/^[A-Z][A-Za-z0-9']{0,3}$/);
// The stage a drawable first appears in: 0 is the figure as the problem gives it, k the k-th step's addition.
const sceneStage = z.number().int().min(0).max(4).default(0);
// An explanation drawing checked against its coordinates by the server (F8). A staged drawing carries the whole
// scene and a frame, so every stage shares one extent and one set of label positions.
const sceneSchema = z.object({
  schemaVersion: z.enum(["2", "3"]).default("2"),
  kind: z.literal("scene"),
  caption: z.string().max(40).default(""),
  axes: z.boolean().default(false),
  axisNames: z.array(z.string().regex(/^[a-zA-Z]$/)).max(2).default([]),
  stages: z.array(z.object({ stepId: z.string().max(100).default(""), caption: z.string().max(40).default("") }))
    .max(5).default([]),
  frame: sceneStage,
  points: z.array(z.object({ name: sceneName, x: formula, y: formula, aux: z.boolean().default(false),
    showCoordinates: z.boolean().default(false), named: z.boolean().default(true), open: z.boolean().default(false),
    hidden: z.boolean().default(false),
    stage: sceneStage })).max(24).default([]),
  segments: z.array(z.object({ a: sceneName, b: sceneName, aux: z.boolean().default(false),
    length: z.string().max(60).default(""), stage: sceneStage })).max(30).default([]),
  polygons: z.array(z.object({ vertices: z.array(sceneName).min(3).max(8), shade: z.boolean().default(false),
    stage: sceneStage })).max(10).default([]),
  circles: z.array(z.object({ center: sceneName, radius: formula, aux: z.boolean().default(false),
    stage: sceneStage })).max(10).default([]),
  curves: z.array(z.object({ expr: formula, start: formula, end: formula, label: z.string().max(60).default(""),
    aux: z.boolean().default(false), stage: sceneStage })).max(3).default([]),
  // A parabola, ellipse or hyperbola in textbook form (server/scene_drawing.SceneConic): kept here so a saved
  // worksheet does not drop it.
  conics: z.array(z.object({ kind: z.enum(["parabola", "ellipse", "hyperbola"]), h: formula.default("0"),
    k: formula.default("0"), a: formula.default("1"), b: formula.default("1"), p: formula.default("1"),
    axis: z.enum(["x", "y"]).default("x"), reach: z.string().max(200).default(""),
    asymptotes: z.boolean().default(false), directrix: z.boolean().default(false), aux: z.boolean().default(false),
    stage: sceneStage })).max(3).default([]),
  regions: z.array(z.object({ upper: formula, lower: formula, start: formula, end: formula, stage: sceneStage }))
    .max(10).default([]),
  marks: z.array(z.object({ kind: z.enum(["right_angle", "angle"]), vertex: sceneName, a: sceneName, b: sceneName,
    value: z.string().max(30).default(""), stage: sceneStage })).max(10).default([]),
  // Auxiliary constructions the server computes from these points before drawing (F8).
  aux: z.array(z.object({ recipe: z.enum(["altitude", "median", "incircle", "centroid", "external_tangents"]),
    args: z.array(sceneName).min(2).max(3), name: sceneName.or(z.literal("")).default(""), stage: sceneStage }))
    .max(6).default([]),
});
// The problem's own figure shown again in the explanation (F8).
const sourceFigureSchema = z.object({
  schemaVersion: z.literal("1").default("1"), kind: z.literal("source"), assetId: z.string().min(1).max(100),
});
export const diagramSchema = z.union([sceneSchema, sourceFigureSchema, functionGraphSchema]);
export type Diagram = z.infer<typeof diagramSchema>;
export const docBlockSchema = z.object({
  id: z.string().nullish(),
  kind: z.enum(["concept", "step", "answer", "check", "mistake", "teacher_note", "figure", "alternative"]),
  edition: z.enum(["both", "teacher"]).default("both"),
  heading: z.string().max(1000).nullish(),
  body: z.string().max(10000).default(""),
  latex: z.string().max(10000).nullish(),
  stepRef: z.string().max(100).nullish(),
  category: z.enum(["concept", "condition", "case", "direction", "reading", "arithmetic"]).nullish(),
  edited: z.boolean().default(false),
  locked: z.boolean().default(false),
  diagram: diagramSchema.nullish(),
}).superRefine((block, context) => {
  if ((block.kind === "figure") !== (block.diagram != null)) {
    context.addIssue({ code: "custom", message: "A figure block, and only a figure block, carries a diagram" });
  }
  if (block.kind === "mistake") {
    if (block.category == null || block.stepRef == null) {
      context.addIssue({ code: "custom", message: "Mistake block requires category and stepRef" });
    }
  } else if (block.kind === "figure") {
    // A staged explanation figure names the step that draws it, so the document can place it right after that step.
    if (block.category != null) {
      context.addIssue({ code: "custom", message: "A figure block must not have a category" });
    }
  } else if (block.category != null || block.stepRef != null) {
    context.addIssue({ code: "custom", message: "Non-mistake block must not have category or stepRef" });
  }
});

const solutionObjectSchema = z.object({
  title: z.string(),
  summary: z.string(),
  steps: z.array(z.object({ id: z.string().nullish(), heading: z.string(), body: z.string(), latex: z.string().nullable().default(null) })),
  finalAnswer: z.string(),
  checks: z.array(z.object({ id: z.string().nullish(), status: z.enum(["pass", "warning", "fail"]), message: z.string() })),
  acknowledgedChecks: z.array(z.string()).default([]),
  proofReview: z.array(z.object({ id: z.string(), text: z.string().max(1000), confirmed: z.boolean().default(false) }))
    .max(100).optional(),
  // Conditions read as meant rather than as printed (a misprint): the teacher compares each with the original.
  sourceReview: z.array(z.object({ id: z.string(), text: z.string().max(1000), confirmed: z.boolean().default(false) }))
    .max(20).optional(),
  status: z.enum(["draft", "approved"]),
  audience: audienceSchema.exclude(["auto"]).nullable().optional(),
  depth: z.enum(["short", "standard", "deep"]).nullable().optional(),
  model: z.string().nullable().default(null),
  artifact: artifactSchema.nullable().optional(),
  contractStatus: z.enum(["legacy_unverified", "versioned"]).optional(),
  verification: z.enum(["verified", "cross_checked", "needs_review"]).nullable().optional(),
  document: z.array(docBlockSchema).max(300).optional(),
  /** The engine run this explanation came from and the style version it was made with (ADR-012); both empty for
   * a teacher-written explanation. A cached reuse keeps the original run's values. */
  generationId: z.string().max(200).nullable().optional(),
  policyVersion: z.number().int().nonnegative().nullable().optional(),
  /** Made from figure facts the teacher has not confirmed yet: shown on the draft; approval and export wait for
   * the confirmation (server-owned, FIGURE_PROBLEMS_SPEC §7). */
  unconfirmedFigureFacts: z.boolean().optional(),
}).superRefine((solution, context) => {
  if (Boolean(solution.artifact) !== (solution.contractStatus === "versioned")) {
    context.addIssue({ code: "custom", message: "Artifact and contract status disagree" });
  }
});
export const solutionSchema = solutionObjectSchema.transform((solution): z.infer<typeof solutionObjectSchema> => ({
  ...solution, contractStatus: solution.contractStatus ?? "legacy_unverified",
}));
export const graphChoiceShapeSchema = z.object({
  label: z.string().min(1).max(4),
  start: z.enum(["negative", "zero", "positive"]),
  endVsStart: z.enum(["lower", "equal", "higher"]),
  monotonic: z.enum(["increasing", "decreasing", "none"]),
  concavity: z.array(z.enum(["up", "down", "line"])).min(1).max(4),
});
export const graphChoiceSchema = z.object({
  variable: z.string().min(1).max(20),
  rangeStart: z.string().min(1).max(40),
  rangeEnd: z.string().min(1).max(40),
  choices: z.array(graphChoiceShapeSchema).min(2).max(5),
});
export type GraphChoice = z.infer<typeof graphChoiceSchema>;
export const problemSchema = z.object({
  ...contentFields,
  id: z.string(),
  number: z.string(),
  text: z.string(),
  memo: z.string().default(""),
  depth: z.enum(["auto", "short", "standard", "deep"]).default("auto"),
  page: z.number().int().min(1).max(60).default(1),
  confirmed: z.boolean().default(false),
  solution: solutionSchema.nullable().default(null),
  crop: cropSchema.nullable().optional(),
  inputFingerprint: fingerprintSchema.nullable().optional(),
  artifacts: z.array(artifactSchema).optional(),
  needsFigure: z.boolean().default(false),
  figureNote: z.string().max(1000).default(""),
  figureFacts: z.array(z.string().max(300)).max(20).default([]),
  figureFactsConfirmed: z.boolean().default(false),
  graphChoice: graphChoiceSchema.nullable().optional(),
  figureCaptions: z.record(z.string(), z.string().max(20)).default({}),
  figureLayout: z.record(z.string(), z.enum(["right", "below"])).default({}),
  // A placeholder waiting for its page to be read: the choices the file's text layer shows under this number.
  expectedChoices: z.number().int().min(0).max(5).nullable().optional(),
  // What the server's rule checks found in this problem's reading (server/read_checks.py); the server rewrites it
  // on every save.
  readIssues: z.array(z.string().max(200)).max(8).default([]),
}).superRefine((problem, context) => {
  const errors = relationshipErrors(problem, problem.id);
  const artifacts = [...problem.artifacts ?? [], ...problem.solution?.artifact ? [problem.solution.artifact] : []];
  if (artifacts.some((artifact) => artifact.problemId !== problem.id)) errors.push("Foreign problem artifact");
  if (new Set(problem.artifacts?.map((artifact) => artifact.artifactId)).size !== (problem.artifacts?.length ?? 0)) {
    errors.push("Duplicate artifact identity");
  }
  for (const message of errors) context.addIssue({ code: "custom", message });
});
export const worksheetSchema = z.object({
  id: z.string(),
  title: z.string(),
  revision: z.number().int().nonnegative(),
  frame: frameSchema.default("standard"),
  audience: audienceSchema.default("auto"),
  source: z.object({
    name: z.string(),
    kind: z.enum(["pdf", "image", "text"]),
    pageCount: z.number().int().positive(),
    url: z.string().startsWith("/api/"),
    sourceId: identitySchema.nullable().optional(),
    documentHash: fingerprintSchema.nullable().optional(),
    unreadable: z.enum(["scan", "codes", "math", "office", "layer"]).nullable().optional(),
    // The file held the same paper in two forms (홀수형·짝수형); the second form's pages were left out.
    skippedForm: z.object({ kept: z.string(), skipped: z.string(), pages: z.array(z.number().int()) }).nullable().optional(),
  }).nullable().default(null),
  problems: z.array(problemSchema).default([]),
  updatedAt: z.string(),
  jobId: z.string().nullable().default(null),
});
export const summarySchema = z.object({
  id: z.string(), title: z.string(), problemCount: z.number().int(), updatedAt: z.string(),
});
export const versionSummarySchema = z.object({
  revision: z.number().int(),
  updatedAt: z.string(),
  problemCount: z.number().int(),
  approvedCount: z.number().int(),
});
/** The local program has one teacher and no sign-in; the session only says what this install can do. */
export const sessionSchema = z.object({
  user: z.object({ id: z.string(), email: z.string() }),
  capabilities: z.object({ generation: z.boolean(), extraction: z.boolean(), reason: z.string().nullable() }),
});
/** Who answers the model work (GET /api/agent/status). `provider` "agent" is the teacher's own agent, connected
 * through a worker (`./ft up`) or a skill; any other provider is an API key, where agents do not matter. `backend`
 * is "claude", "codex", "skill" (an agent answering by hand) or a test's own word. `waiting` counts requests no
 * agent has picked up yet, `answering` those an agent is working on. */
export const agentStatusSchema = z.object({
  provider: z.string(),
  connected: z.boolean(),
  workers: z.array(z.object({ name: z.string(), backend: z.string().default(""), busy: z.boolean().default(false) })).default([]),
  waiting: z.number().int().nonnegative().default(0),
  answering: z.number().int().nonnegative().default(0),
});
export type AgentStatus = z.infer<typeof agentStatusSchema>;
/** Why a generation left a problem without a draft, by kind (server/models.py MissedCause). */
export const missedCauseSchema = z.enum([
  "figure", "changed", "unverified", "source", "transient", "limit", "audience", "narration", "style", "unknown",
]);
export type MissedCause = z.infer<typeof missedCauseSchema>;
export const jobSchema = z.object({
  id: z.string(),
  state: z.enum(["queued", "running", "completed", "failed"]),
  completed: z.number().int().nonnegative(),
  total: z.number().int().nonnegative(),
  message: z.string(),
  worksheetId: z.string(),
  kind: z.enum(["generate", "transcribe", "figures"]).default("generate"),
  /** Problems a generation job left without a draft, and why: each one is here as soon as it fails, not when the job
   * ends. `cause` is the kind the screen shows (server/reasons.py), `message` the reason with the next step. */
  missed: z.array(z.object({
    problemId: z.string(),
    reason: z.enum(["figure", "unverified", "changed", "failed"]),
    cause: missedCauseSchema.default("unknown"),
    message: z.string().default(""),
  })).default([]),
});

export const blockProposalSchema = z.object({
  blockId: z.string(),
  heading: z.string().nullable(),
  body: z.string(),
});

/* Teacher style and feedback (ADR-012 "API 계약"). */
export const granularitySchema = z.enum(["coarse", "normal", "fine"]);
export const methodPreferenceSchema = z.enum(["prefer", "avoid"]);
export const STYLE_LIMITS = { instructions: 500, emphasisCount: 8, emphasisLength: 20 } as const;
export const stylePolicySchema = z.object({
  version: z.number().int().nonnegative(),
  granularity: granularitySchema,
  emphasis: z.array(z.string()),
  instructions: z.string(),
  methods: z.record(z.string(), methodPreferenceSchema),
});
export const styleVersionSourceSchema = z.enum(["initial", "settings", "method", "proposal", "rollback"]);
export const styleSchema = z.object({
  policy: stylePolicySchema,
  /** The methods the generation domain allows, named as methods_2022.json names them. */
  methodCatalog: z.array(z.object({ id: z.string(), name: z.string(), hint: z.string().default("") })),
  /** Newest first. */
  versions: z.array(z.object({ version: z.number().int().nonnegative(), createdAt: z.string(), source: styleVersionSourceSchema })),
  /** Against the current version, dismissed ones left out. */
  proposals: z.array(z.object({
    id: z.string(), kind: z.string(), title: z.string(), detail: z.string(), target: z.string(),
    /** A rule of prose (ADR-016 A) shows the edited sentences it was learned from. */
    evidence: z.array(z.object({ before: z.string(), after: z.string() })).default([]),
  })),
  /** The approved rules of prose, as sentences; they change through proposals and roll back with the versions. */
  styleRules: z.array(z.string()).default([]),
});
/** What PUT /api/style takes: the whole policy, pinned to the version the teacher was looking at. */
export const styleInputSchema = stylePolicySchema.omit({ version: true }).extend({ expectedVersion: z.number().int().nonnegative() });
const pathMethodSchema = z.object({ id: z.string(), name: z.string() });
export const solutionMethodsSchema = z.object({
  selected: z.object({ id: z.string(), name: z.string(), methods: z.array(pathMethodSchema) }).nullable(),
  others: z.array(z.object({ id: z.string(), name: z.string(), verified: z.boolean(), methods: z.array(pathMethodSchema) })),
});
export const methodChoiceSchema = z.discriminatedUnion("choice", [
  z.object({ choice: z.literal("prefer"), pathId: z.string() }),
  z.object({ choice: z.literal("avoid") }),
]);
export const feedbackEventSchema = z.object({
  worksheetId: z.string(),
  problemId: z.string(),
  kind: z.enum(["assist_accepted", "assist_rejected"]),
  blockId: z.string(),
  instruction: z.string(),
});

export type Worksheet = z.infer<typeof worksheetSchema>;
export type Problem = z.infer<typeof problemSchema>;
export type Solution = z.infer<typeof solutionSchema>;
export type Session = z.infer<typeof sessionSchema>;
export type WorksheetSummary = z.infer<typeof summarySchema>;
export type VersionSummary = z.infer<typeof versionSummarySchema>;
export type Job = z.infer<typeof jobSchema>;
export type Frame = z.infer<typeof frameSchema>;
export type Audience = z.infer<typeof audienceSchema>;
export type StageArtifact = z.infer<typeof artifactSchema>;
export type DocBlock = z.infer<typeof docBlockSchema>;
export type BlockProposal = z.infer<typeof blockProposalSchema>;
export type Granularity = z.infer<typeof granularitySchema>;
export type MethodPreference = z.infer<typeof methodPreferenceSchema>;
export type StylePolicy = z.infer<typeof stylePolicySchema>;
export type Style = z.infer<typeof styleSchema>;
export type StyleInput = z.infer<typeof styleInputSchema>;
export type StyleVersionSource = z.infer<typeof styleVersionSourceSchema>;
export type SolutionMethods = z.infer<typeof solutionMethodsSchema>;
export type MethodChoice = z.infer<typeof methodChoiceSchema>;
export type FeedbackEvent = z.infer<typeof feedbackEventSchema>;

export async function semanticInputFingerprint(problem: Problem): Promise<string> {
  // Source coordinates are provenance; an image's selected bytes are identified by contentHash.
  const semantic = {
    text: problem.text, memo: problem.memo, subject: problem.subject ?? null, curriculum: problem.curriculum ?? [],
    blocks: (problem.blocks ?? []).map((block) => {
      switch (block.kind) {
        case "text": return { kind: block.kind, text: block.text };
        case "math": return { kind: block.kind, latex: block.latex };
        case "image": return { kind: block.kind, assetId: block.assetId, alt: block.alt ?? "" };
        case "table": return { kind: block.kind, rows: block.rows };
        default: return assertNever(block);
      }
    }),
    passages: problem.passages ?? [],
    choices: (problem.choices ?? []).map((choice) => ({ ...choice, passageIds: choice.passageIds ?? [] })),
    assets: (problem.assets ?? []).map((asset) => ({ id: asset.id, contentHash: asset.contentHash, mediaType: asset.mediaType })),
  };
  const canonical = JSON.stringify(semantic, (_key, value: unknown) => {
    if (value !== null && typeof value === "object" && !Array.isArray(value)) {
      return Object.fromEntries(Object.entries(value).sort(([a], [b]) => a.localeCompare(b, "en")));
    }
    return value;
  });
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(canonical));
  return `sha256:${Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("")}`;
}

function assertNever(value: never): never {
  throw new Error(`Unexpected block kind: ${JSON.stringify(value)}`);
}
