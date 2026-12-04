import { describe, expect, it } from "vitest";
import { docBlockSchema, solutionSchema } from "./harness-contracts";
import type { DocBlock, Solution } from "./harness-contracts";
import { editionBlocks, layoutProblem, solutionDocument, withDocument, VERIFIED_NOTE } from "./doc-blocks";

describe("DocBlock 스키마와 mistake 제약", () => {
  it("kind가 mistake이면 category와 stepRef가 모두 필요하다", () => {
    // Given / When: mistake 블록에서 stepRef 누락
    const missingStepRef = docBlockSchema.safeParse({ kind: "mistake", body: "부호 실수", category: "arithmetic" });
    expect(missingStepRef.success).toBe(false);

    // Given / When: mistake 블록에서 category 누락
    const missingCategory = docBlockSchema.safeParse({ kind: "mistake", body: "부호 실수", stepRef: "step-1" });
    expect(missingCategory.success).toBe(false);

    // Given / When: mistake 블록에서 둘 다 누락
    const missingBoth = docBlockSchema.safeParse({ kind: "mistake", body: "부호 실수" });
    expect(missingBoth.success).toBe(false);
  });

  it("kind가 mistake가 아니면 category와 stepRef를 둘 다 가질 수 없다", () => {
    // Given / When: step에 category 포함
    const stepWithCategory = docBlockSchema.safeParse({ kind: "step", heading: "단계", body: "설명", category: "concept" });
    expect(stepWithCategory.success).toBe(false);

    // Given / When: concept에 stepRef 포함
    const conceptWithStepRef = docBlockSchema.safeParse({ kind: "concept", body: "개념", stepRef: "step-1" });
    expect(conceptWithStepRef.success).toBe(false);

    // Given / When: answer에 category와 stepRef 모두 포함
    const answerWithBoth = docBlockSchema.safeParse({ kind: "answer", body: "x = 4", category: "arithmetic", stepRef: "step-1" });
    expect(answerWithBoth.success).toBe(false);
  });

  it("유효한 mistake 및 비-mistake 블록은 통과한다", () => {
    // Given / When
    const validMistake = docBlockSchema.safeParse({ kind: "mistake", body: "부호 뒤집기 실수", category: "direction", stepRef: "step-1" });
    const validStep = docBlockSchema.safeParse({ kind: "step", heading: "1단계", body: "양변에 3을 더합니다." });

    // Then
    expect(validMistake.success).toBe(true);
    expect(validStep.success).toBe(true);
  });
});

describe("옛 해설 변환 규칙 (solutionDocument)", () => {
  it("옛 해설 필드를 steps, answer, teacher_notes 순서로 변환한다", () => {
    // Given
    const solution: Solution = {
      title: "일차방정식",
      summary: "이항 후 나눕니다.",
      steps: [
        { id: "step-1", heading: "상수항 이항", body: "양변에 3을 더합니다.", latex: "2x=6" },
        { id: "step-2", heading: "계수 나누기", body: "양변을 2로 나눕니다.", latex: "x=3" },
      ],
      finalAnswer: "x = 3",
      checks: [
        { id: "check-1", status: "pass", message: "대입 검산 완료" },
        { id: "check-2", status: "warning", message: "계수 확인 필요" },
        { id: "check-3", status: "fail", message: "조건 불일치" },
      ],
      status: "draft",
      model: null,
      contractStatus: "legacy_unverified",
      acknowledgedChecks: [],
    };

    // When
    const blocks = solutionDocument(solution);

    // Then
    expect(blocks).toHaveLength(6);
    expect(blocks.map((block) => block.kind)).toEqual(["step", "step", "answer", "teacher_note", "teacher_note", "teacher_note"]);

    expect(blocks[0]).toEqual({
      id: "step-1", kind: "step", edition: "both", heading: "상수항 이항", body: "양변에 3을 더합니다.", latex: "2x=6", edited: false, locked: false,
    });
    expect(blocks[1]).toEqual({
      id: "step-2", kind: "step", edition: "both", heading: "계수 나누기", body: "양변을 2로 나눕니다.", latex: "x=3", edited: false, locked: false,
    });
    expect(blocks[2]).toEqual({
      id: "answer", kind: "answer", edition: "both", body: "x = 3", edited: false, locked: false,
    });
    expect(blocks[3]).toEqual({
      id: "check-1", kind: "teacher_note", edition: "teacher", heading: "확인", body: "대입 검산 완료", edited: false, locked: false,
    });
    expect(blocks[4]).toEqual({
      id: "check-2", kind: "teacher_note", edition: "teacher", heading: "주의", body: "계수 확인 필요", edited: false, locked: false,
    });
    expect(blocks[5]).toEqual({
      id: "check-3", kind: "teacher_note", edition: "teacher", heading: "실패", body: "조건 불일치", edited: false, locked: false,
    });
  });

  it("document가 이미 있으면 그대로 반환한다", () => {
    // Given
    const existingDoc: DocBlock[] = [
      { id: "concept-1", kind: "concept", edition: "both", body: "개념 설명", edited: false, locked: false },
    ];
    const solution: Solution = {
      title: "방정식",
      summary: "설명",
      steps: [{ id: "step-1", heading: "단계", body: "본문", latex: null }],
      finalAnswer: "x = 1",
      checks: [],
      status: "draft",
      model: null,
      contractStatus: "legacy_unverified",
      acknowledgedChecks: [],
      document: existingDoc,
    };

    // When
    const blocks = solutionDocument(solution);

    // Then
    expect(blocks).toBe(existingDoc);
  });

  it("document 필드가 없는 옛 JSON을 solutionSchema로 읽고 변환할 수 있다", () => {
    // Given: document 필드가 없는 이전 형식의 JSON 데이터
    const rawLegacy = {
      title: "방정식",
      summary: "요약",
      steps: [{ id: "step-1", heading: "단계 1", body: "x를 구합니다.", latex: "x=1" }],
      finalAnswer: "x = 1",
      checks: [{ id: "check-1", status: "pass", message: "정상" }],
      status: "draft",
    };

    // When: solutionSchema 파싱 및 solutionDocument 호출
    const parsed = solutionSchema.parse(rawLegacy);
    const blocks = solutionDocument(parsed);

    // Then
    expect(parsed.document).toBeUndefined();
    expect(blocks).toHaveLength(3);
    expect(blocks.map((block) => block.kind)).toEqual(["step", "answer", "teacher_note"]);
    expect(blocks[0].body).toBe("x를 구합니다.");
    expect(blocks[1].body).toBe("x = 1");
    expect(blocks[2].heading).toBe("확인");
  });
});

describe("판본 블록 필터링 (editionBlocks)", () => {
  const blocks: DocBlock[] = [
    { id: "b-1", kind: "step", edition: "both", body: "공통 풀이", edited: false, locked: false },
    { id: "b-2", kind: "teacher_note", edition: "teacher", body: "교사용 메모", edited: false, locked: false },
  ];

  it("student 판본은 edition이 both인 블록만 필터링한다", () => {
    const student = editionBlocks(blocks, "student");
    expect(student).toHaveLength(1);
    expect(student[0].id).toBe("b-1");
  });

  it("teacher 판본은 모든 블록을 포함한다", () => {
    const teacher = editionBlocks(blocks, "teacher");
    expect(teacher).toHaveLength(2);
    expect(teacher.map((b) => b.id)).toEqual(["b-1", "b-2"]);
  });
});

describe("문서-해설 동기화 (withDocument)", () => {
  it("blocks의 step과 answer를 steps 및 finalAnswer 필드와 동기화한다", () => {
    const base: Solution = {
      title: "방정식", summary: "요약", steps: [], finalAnswer: "", checks: [],
      status: "draft", model: null, contractStatus: "legacy_unverified", acknowledgedChecks: [],
    };
    const blocks: DocBlock[] = [
      { id: "s-1", kind: "step", edition: "both", heading: "1단계", body: "이항", latex: "2x=6", edited: true, locked: false },
      { id: "ans", kind: "answer", edition: "both", body: "x = 3", edited: true, locked: false },
      { id: "note", kind: "teacher_note", edition: "teacher", body: "참고", edited: true, locked: false },
    ];
    const synced = withDocument(base, blocks);
    expect(synced.document).toEqual(blocks);
    expect(synced.steps).toEqual([{ id: "s-1", heading: "1단계", body: "이항", latex: "2x=6" }]);
    expect(synced.finalAnswer).toBe("x = 3");
  });
});

describe("조판 순서 배치 (layoutProblem)", () => {
  it("다른 풀이는 답 바로 뒤에 온다", () => {
    const solution: Solution = {
      title: "문제", summary: "", steps: [], finalAnswer: "3", checks: [],
      status: "approved", model: null, contractStatus: "versioned", acknowledgedChecks: [],
      document: [
        { id: "s1", kind: "step", edition: "both", heading: "1단계", body: "설명 1", latex: null, edited: false, locked: false },
        { id: "alternative", kind: "alternative", edition: "both", heading: "다른 풀이", body: "좌표로도 풀린다.", latex: null, edited: false, locked: false },
        { id: "c1", kind: "check", edition: "both", body: "대입해 확인한다.", latex: null, edited: false, locked: false },
      ],
    };
    expect(layoutProblem(solution, "student").map((i) => i.type)).toEqual(["step", "check", "answer", "alternative"]);
  });

  it("mistake가 해당 단계 뒤로 이동한다", () => {
    // Given
    const solution: Solution = {
      title: "문제", summary: "", steps: [], finalAnswer: "3", checks: [],
      status: "approved", model: null, contractStatus: "versioned", acknowledgedChecks: [],
      document: [
        { id: "s1", kind: "step", edition: "both", heading: "1단계", body: "설명 1", latex: null, edited: false, locked: false },
        { id: "s2", kind: "step", edition: "both", heading: "2단계", body: "설명 2", latex: null, edited: false, locked: false },
        { id: "m1", kind: "mistake", edition: "both", body: "1단계 주의", category: "arithmetic", stepRef: "s1", latex: null, edited: false, locked: false },
      ],
    };

    // When
    const items = layoutProblem(solution, "teacher");

    // Then
    expect(items.map((i) => i.type)).toEqual(["step", "mistake", "step", "answer"]);
    expect(items[0]).toMatchObject({ type: "step", id: "s1", stepNumber: 1 });
    expect(items[1]).toMatchObject({ type: "mistake", id: "m1", body: "1단계 주의" });
    expect(items[2]).toMatchObject({ type: "step", id: "s2", stepNumber: 2 });
  });

  it("학생용에서 teacher_note를 제외한다", () => {
    // Given
    const solution: Solution = {
      title: "문제", summary: "", steps: [], finalAnswer: "3", checks: [],
      status: "approved", model: null, contractStatus: "versioned", acknowledgedChecks: [],
      document: [
        { id: "s1", kind: "step", edition: "both", heading: "1단계", body: "설명", latex: null, edited: false, locked: false },
        { id: "n1", kind: "teacher_note", edition: "teacher", heading: "참고", body: "교사용 비공개", latex: null, edited: false, locked: false },
      ],
    };

    // When
    const studentItems = layoutProblem(solution, "student");
    const teacherItems = layoutProblem(solution, "teacher");

    // Then
    expect(studentItems.some((i) => i.type === "note")).toBe(false);
    expect(teacherItems.some((i) => i.type === "note" && i.body === "교사용 비공개")).toBe(true);
  });

  it("답 상자 내용은 answer 블록 body를 우선하고, 없으면 finalAnswer를 쓴다", () => {
    // Given
    const withAnswer: Solution = {
      title: "문제", summary: "", steps: [], finalAnswer: "기본답", checks: [],
      status: "approved", model: null, contractStatus: "versioned", acknowledgedChecks: [],
      document: [{ id: "ans", kind: "answer", edition: "both", body: "블록답", edited: false, locked: false }],
    };
    const withoutAnswer: Solution = {
      title: "문제", summary: "", steps: [], finalAnswer: "기본답", checks: [],
      status: "approved", model: null, contractStatus: "versioned", acknowledgedChecks: [],
      document: [],
    };

    // When
    const itemsWithAnswer = layoutProblem(withAnswer, "student");
    const itemsWithoutAnswer = layoutProblem(withoutAnswer, "student");

    // Then
    expect(itemsWithAnswer.find((i) => i.type === "answer")).toEqual({ type: "answer", id: "ans", text: "블록답" });
    expect(itemsWithoutAnswer.find((i) => i.type === "answer")).toEqual({ type: "answer", id: "answer", text: "기본답" });
  });

  it("자동 검산 통과 시 VERIFIED_NOTE를 더 이상 개별 문항에 넣지 않는다", () => {
    const solution: Solution = {
      title: "문제", summary: "", steps: [], finalAnswer: "3", checks: [],
      status: "approved", model: null, contractStatus: "versioned", acknowledgedChecks: [], verification: "verified",
      document: [{ id: "s1", kind: "step", edition: "both", heading: "1단계", body: "설명", latex: null, edited: false, locked: false }, { id: "ans", kind: "answer", edition: "both", body: "3", edited: false, locked: false }],
    };
    const items = layoutProblem(solution, "teacher");
    expect(items.some((i) => i.type === "note" && i.body === VERIFIED_NOTE)).toBe(false);
  });

  it("단계 번호는 문항 안에서 1부터 시작한다", () => {
    const solA: Solution = {
      title: "문제 A", summary: "", steps: [], finalAnswer: "1", checks: [],
      status: "approved", model: null, contractStatus: "versioned", acknowledgedChecks: [],
      document: [
        { id: "a1", kind: "step", edition: "both", heading: "단계 1", body: "설명 A", latex: null, edited: false, locked: false },
        { id: "a2", kind: "step", edition: "both", heading: "단계 2", body: "설명 B", latex: null, edited: false, locked: false },
      ],
    };
    const solB: Solution = {
      title: "문제 B", summary: "", steps: [], finalAnswer: "2", checks: [],
      status: "approved", model: null, contractStatus: "versioned", acknowledgedChecks: [],
      document: [{ id: "b1", kind: "step", edition: "both", heading: "단계 1", body: "설명 C", latex: null, edited: false, locked: false }],
    };
    const stepsA = layoutProblem(solA, "teacher").filter((i): i is Extract<typeof i, { type: "step" }> => i.type === "step");
    expect(stepsA.map((s) => s.stepNumber)).toEqual([1, 2]);

    const stepsB = layoutProblem(solB, "teacher").filter((i): i is Extract<typeof i, { type: "step" }> => i.type === "step");
    expect(stepsB.map((s) => s.stepNumber)).toEqual([1]);
  });

  it("인정한 검산 경고 메모(교사용 · 검산)는 유지한다", () => {
    const solution: Solution = {
      title: "문제", summary: "", steps: [], finalAnswer: "5", checks: [],
      status: "approved", model: null, contractStatus: "versioned",
      acknowledgedChecks: ["chk-1", "chk-2"], verification: "verified",
      document: [{ id: "s1", kind: "step", edition: "both", heading: "단계", body: "설명", latex: null, edited: false, locked: false }],
    };
    const teacherItems = layoutProblem(solution, "teacher");
    const ackNote = teacherItems.find((i): i is Extract<typeof i, { type: "note" }> => i.type === "note" && i.heading === "교사용 · 검산");
    expect(ackNote).toBeDefined();
    expect(ackNote?.body).toBe("자동 검산 경고 2건을 확인하고 승인했습니다.");

    const studentItems = layoutProblem(solution, "student");
    expect(studentItems.some((i) => i.type === "note")).toBe(false);
  });
});
