# ADR-012: 선생님별 해설 스타일과 피드백 기록

- 상태: 채택 (2026-11-03, 사용자 결정: 연결·수집·설정·학습 모두 진행)
- 관련: ADR-005(생성 단계), ADR-007(동의한 모델 개선), ADR-008(문제 반응형 하네스)
- 2026-12 개정: [ADR-015](015-local-agent-driven.md). 스타일과 피드백은 이 컴퓨터의 `./data`에만 남는다. 계정 삭제·동의한 모델 개선 추출(ADR-007)에 관한 문장은 더 해당하지 않는다.

## 배경

엔진에는 선생님별 스타일(`TeacherPolicy`: 규칙, 풀이 방법 가중치 `move_preferences`, 지시문, 설명 세밀도, 강조점)과
판본(`policy_snapshots`/`policy_heads`), 생성 기록(`runs`, `run_events`), 피드백 제안·승인(`feedback`)이 이미 있다.
생성할 때 스타일 판본을 고정하고, 가중치는 풀이 경로 선택에, 지시문·세밀도·강조점은 탐색·해설 작성 지시문
(`pedagogy`)에 들어간다. 그러나 앱에는 연결이 없다. 화면에서 스타일을 정할 수 없어 모든 선생님이 빈 1판을 쓰고,
해설지에 저장된 해설에는 생성 기록 ID가 없어 "어느 생성·어느 스타일 판본에서 나온 해설을 선생님이 어떻게 고쳤는지"를
이을 수 없다. 피드백 기록은 0건이다.

## 결정

1. **연결.** `Solution`에 `generationId`(엔진 `runs.run_id`)와 `policyVersion`을 저장한다. 캐시에서 다시 쓴 해설은 원래
   생성의 값을 그대로 가진다. 선생님이 직접 쓴 해설은 둘 다 비어 있다.
2. **기록.** 앱 DB에 `feedback_events`를 둔다(선생님, 해설지, 문항, 생성 ID, 스타일 판본, 종류, 내용, 시각). 서버가
   저장과 생성에서 직접 알아내는 것: 승인·승인 취소, 블록 수정(전후 글), 블록 추가·삭제, 해설 제목 수정, 다시 만들기.
   화면이 보내는 것: AI 수정 제안 수락·거절(지시문 포함). 계정 삭제 때 지우고, 내 데이터 ZIP에 넣는다. 모델 개선
   추출(ADR-007)은 동의한 선생님 것만 읽는다.
3. **설정.** "내 해설 스타일" 화면에서 설명 세밀도(간단히·보통·자세히), 강조할 점, 지시문, 풀이 방법 선호(선호·피함)를
   정한다. 저장하면 스타일 판본이 하나 올라가고 다음에 만드는 해설부터 적용된다(이미 만든 해설은 그대로). 판본 기록과
   되돌리기를 둔다. 반드시 쓰기/쓰지 않기 같은 강제 조건은 생성을 실패시킬 수 있어 화면에 두지 않는다(선호·피함만).
4. **학습 반영.**
   - 선생님이 직접 누른 신호는 바로 반영한다: 해설 검토의 "풀이 방법"에서 다른 후보 풀이를 "다음엔 이 방법으로"
     고르거나 "이 방법은 피하고 싶어요"를 누르면 엔진 피드백을 제안하고 곧바로 승인해 새 판본을 만든다(되돌리기 가능).
   - 추론한 신호는 제안으로만 보여 주고 선생님이 승인해야 반영한다: 최근 블록 수정에서 글 길이가 꾸준히 줄거나
     늘면(5건 이상, 중앙값 비율 0.7 이하 또는 1.3 이상) 설명 세밀도를 한 단계 바꾸자고 제안한다. AI 수정 지시문
     ("더 짧게", "이유를 더 자세히")도 같은 방향의 근거로 센다.
   - 엔진의 피드백 승인은 판본이 바뀌었어도 지금 판본 위에 가중치 변화를 더한다(가중치 변화는 순서와 무관하게
     합쳐진다). 제안은 거절할 수 있다.

5. **풀이 방법 어휘(2026-11-03 사용자 결정).** 개방형 탐색의 단계 `move`는 모델이 자유롭게 쓰는 문자열이라 선생님이
   고를 이름이 없었다. 탐색 단계가 각 단계의 `move`를 `curriculum/methods_2022.json`의 id에서 고르게 한다(추가 호출
   없음, 프롬프트 v17). 목록 밖 값 때문에 풀이를 거부하지는 않는다. 화면의 방법 목록(`methodCatalog`)은 methods_2022에
   카탈로그 문제 유형의 이동(`catalog_contract.METHODS`) 중 겹치지 않는 것을 더한 것이다(`method_names.py`). 방법 분류
   호출(`FORTEACHERS_METHOD_CHECK`)은 비용 때문에 쓰지 않았다. 품질 영향은 다음 유료 실측에서 확인한다.

## 결과

- 스타일 판본이 생성 캐시 키에 이미 들어 있어(`policy_hash`), 스타일을 바꾸면 같은 문항도 새로 만든다.
- 오프라인 서버는 실제 `RunStore`에 가짜 생성 기록(후보 풀이 2개)을 남겨, 유료 호출 없이 전체 흐름을 검사할 수 있다.
- 남은 것: 지시문 같은 자유 글을 피드백에서 자동으로 고쳐 쓰는 일(모델 호출 필요, 비용), 선생님 사이 공유는 하지 않는다.

## API 계약 (화면·서버 공통)

```
Solution += { generationId?: string | null, policyVersion?: number | null }

GET  /api/style
  → { policy: { version, granularity: "coarse"|"normal"|"fine", emphasis: string[], instructions: string,
                methods: { [methodId]: "prefer" | "avoid" } },
      methodCatalog: [{ id, name, hint }],            // methods_2022.json + 카탈로그 이동(결정 5)
      versions: [{ version, createdAt, source: "initial"|"settings"|"method"|"proposal"|"rollback" }],  // 최신순
      proposals: [{ id, kind: "granularity", title, detail, target }] }   // 지금 판본 기준, 거절한 것 제외
PUT  /api/style            { expectedVersion, granularity, emphasis, instructions, methods } → 위와 같은 응답
                           (409 revision_conflict: 다른 곳에서 바뀜. instructions ≤ 500자, emphasis ≤ 8개·각 20자)
POST /api/style/rollback   { version } → 위와 같은 응답
POST /api/style/proposals/{id}/approve → 위와 같은 응답
POST /api/style/proposals/{id}/dismiss → 위와 같은 응답
GET  /api/worksheets/{id}/problems/{pid}/methods
  → { selected: { id, name, methods: [{ id, name }] } | null, others: [{ id, name, verified, methods }] }
     (해설에 generationId가 없거나 기록이 없으면 selected=null, others=[])
POST /api/worksheets/{id}/problems/{pid}/method-feedback  { choice: "prefer", pathId } | { choice: "avoid" }
  → { version }                                       // 새 스타일 판본
POST /api/feedback-events  { worksheetId, problemId, kind: "assist_accepted"|"assist_rejected", blockId, instruction }
  → 204
```
방법 선호 저장 값: 선호 +2, 피함 -2, 선택 해제는 키 삭제. 학습으로 생긴 소수 값은 부호로 선호·피함을 보여 준다.
