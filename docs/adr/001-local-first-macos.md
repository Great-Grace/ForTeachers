# ADR-001: Browser SaaS supersedes the macOS-first decision

> Status: revised 2026-10-13 by the user's explicit SaaS decision; amended 2026-12-03 by ADR-015.

> **2026-12 note:** amended by [ADR-015](015-local-agent-driven.md). The product is again a program on the teacher's own computer (one local server, no accounts); the browser UI and document model decided here remain.

## Current decision

The primary product is a browser SaaS. Documents, problems, memos, drafts and job
state are stored on the server per authenticated owner. The browser handles
confirmation, editing and document preview; provider secrets stay server-side.
The first deployment is a single server instance with persistent storage.

Liner informs a calm document-centered experience, not copied branding or copy.
Desktop installation, OS folder registration and macOS Keychain are no longer
release prerequisites. Existing native code remains a historical experiment.

The original 2026-08-28 reasoning below is retained as history and is not the
current implementation contract. Current structure: `docs/ARCHITECTURE.md`.

---

## Historical decision (superseded)

## 맥락

ForTeachers의 핵심 입력은 강사가 보유한 해설지, 강의 슬라이드, 문항 파일과 개인적인 풀이 메모다. 사용자는 로컬 폴더 접근을 요구하며, 원문을 무단으로 외부 저장소에 올리지 않아야 한다. 동시에 고품질의 한국어 해설·수학 추론에는 클라우드 모델 호출이 현실적인 선택일 수 있다. 순수 웹 앱은 브라우저의 파일 권한·동기화·대용량 처리 제약으로 핵심 경험을 약화시키고, 순수 오프라인 앱은 MVP 품질의 생성 모델·업데이트·운영 한계를 높인다.

## 결정

MVP는 Tauri 2 기반 macOS 앱을 제품의 주 실행 환경으로 둔다. 앱은 OS 파일 선택을 통해 승인된 폴더만 접근하고, 원문 파일·정규화 텍스트·검색 인덱스·페르소나 프로필·생성 초안·수학 SVG를 로컬에 보관한다. 계정, 호출 한도, 모델 호출 중계, 집계 사용량에는 stateless HTTPS 게이트웨이를 사용하되, 원문 파일·절대 경로·장기 검색 인덱스·프롬프트 전문을 게이트웨이에 보관하지 않는다.

클라우드로 보내는 콘텐츠는 생성 요청에 필요한 문제·방향 메모·승인된 프로필 snapshot·전송 허용 근거의 최소 발췌문으로 제한한다. 사용자가 선택하면 자신의 API 키를 OS 키체인에 보관하는 비공개 모델 연결을 사용할 수 있도록 Provider 인터페이스를 분리한다. 연결이 끊겨도 로컬 열람·편집·기존 승인본 내보내기는 가능해야 하며, 신규 생성만 불가능한 상태로 전환한다.

## 대안과 결과

| 대안 | 장점 | 채택하지 않은 이유 |
|---|---|---|
| 브라우저 SaaS만 제공 | 설치가 없고 다중 기기 접근이 쉽다. | 로컬 폴더·문서 처리의 통제와 프라이버시 경험을 MVP에서 만족시키기 어렵다. |
| 순수 macOS 오프라인 앱 | 원문이 외부로 나가지 않고 운영 서버가 불필요하다. | MVP에서 한국어 해설과 수학 추론의 품질, 모델 개선·과금 운영의 선택지가 제한된다. |
| 원문까지 클라우드 동기화하는 하이브리드 | 향후 협업과 검색을 쉽게 만들 수 있다. | 데이터 보관·테넌트 격리·비용·보안 범위를 너무 이르게 확대한다. |
| **채택: 로컬 우선 + 최소형 게이트웨이** | 폴더 접근·통제·향후 확장성의 균형이 좋다. | 앱 설치·서명·업데이트와 로컬 DB 운영이 필요하다. |

이 결정으로 MVP는 macOS 전용이고 클라우드 생성에는 네트워크가 필요하다. 이후 Windows 지원·암호화 동기화·조직 관리가 필요해질 경우, 게이트웨이를 다중 테넌트 데이터 저장소로 즉시 확장하지 않고 별도의 ADR과 위협 모델을 거친다.

## 검증

SRS의 `FR-002`, `FR-004`, `FR-006`, `FR-014`, `SEC-001`, `SEC-003`, `SEC-006`, `SEC-008` 및 수용 기준 `AC-002`, `AC-004`, `AC-006`, `AC-014`로 검증한다.

## References

[1]: https://v2.tauri.app/security/capabilities/ "Tauri v2 — Capabilities"
[2]: https://www.law.go.kr/lsEfInfoP.do?lsiSeq "국가법령정보센터 — 개인정보 보호법"
