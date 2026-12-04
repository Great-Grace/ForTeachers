/* Static lists the screens pick from; each mirrors a list the server or the engine owns. */

/** Each frame's block order on the sheet, as `FRAME_ORDER` in server/doc_blocks.py lays it out (figures and the
 * teacher-only blocks aside). The frame cards show it, so it must stay in step with the server. */
export const frames = [
  { id: "standard", name: "기본 해설", description: "핵심 발상부터 풀이와 정답까지, 필요한 내용을 차분하게 설명해요.", blocks: ["핵심 개념", "풀이 단계", "정답", "확인"] },
  { id: "lesson", name: "수업 설명", description: "식을 세우는 이유와 개념을 연결해 충분히 설명해요.", blocks: ["핵심 개념", "단계마다 이유", "확인", "정답"] },
  { id: "mistakes", name: "오답 대비", description: "헷갈리기 쉬운 조건과 학생이 놓치는 지점을 짚어요.", blocks: ["핵심 개념", "풀이 단계", "자주 하는 실수", "정답", "확인"] },
] as const;

export const depths = [
  { id: "auto", label: "자동(문제에 맞춰)" },
  { id: "short", label: "짧게" },
  { id: "standard", label: "보통" },
  { id: "deep", label: "깊게(다른 풀이 포함)" },
] as const;
export const depthLabels: Record<string, string> = { short: "짧게", standard: "보통", deep: "깊게" };

/** A semester or a whole grade (ADR-006 amendment 3): worksheets come that way, and a 2015-curriculum paper picks the
 * same grade as a 2022 one. The engine's curriculum_levels.AUDIENCES is the source. */
export const audiences = [
  { id: "auto", label: "대상을 고르세요", school: null },
  { id: "m1s1", label: "중1-1", school: "중학교" },
  { id: "m1s2", label: "중1-2", school: "중학교" },
  { id: "m1", label: "중1 전체", school: "중학교" },
  { id: "m2s1", label: "중2-1", school: "중학교" },
  { id: "m2s2", label: "중2-2", school: "중학교" },
  { id: "m2", label: "중2 전체", school: "중학교" },
  { id: "m3s1", label: "중3-1", school: "중학교" },
  { id: "m3s2", label: "중3-2", school: "중학교" },
  { id: "m3", label: "중3 전체", school: "중학교" },
  { id: "h1s1", label: "고1-1", school: "고등학교" },
  { id: "h1s2", label: "고1-2", school: "고등학교" },
  { id: "h1", label: "고1 전체", school: "고등학교" },
  { id: "h2s1", label: "고2-1", school: "고등학교" },
  { id: "h2s2", label: "고2-2", school: "고등학교" },
  { id: "h2", label: "고2 전체", school: "고등학교" },
  { id: "h3", label: "고3·수능", school: "고등학교" },
] as const;

/** Frame and audience ids read as the names the teacher picked them by; an id this build lacks never shows raw. */
export const frameLabel = (frame: string) => frames.find((item) => item.id === frame)?.name ?? "다른 양식";
export const audienceLabel = (audience: string) => audience === "auto" ? "고르기 전"
  : audiences.find((item) => item.id === audience)?.label ?? "다른 대상";
