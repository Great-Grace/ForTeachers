"""Offline E2E server: the real app (DB, jobs, exports, UI) with a deterministic generator. No model calls, no cost.

Usage: server/.venv/bin/python scripts/offline_server.py <data-dir> <port>   (then open http://127.0.0.1:<port>/)
FORTEACHERS_OFFLINE_DIST=<dir> serves a built frontend other than dist/ (the E2E runner pins a copy, so a rebuild
during a run cannot pull assets from under it). FORTEACHERS_OFFLINE_AGENT=off leaves no agent connected, as on a
fresh install before `./ft up`; by default one Claude worker counts as connected for the server's whole life, so the
screens look the way they do with a teacher's agent answering.

Problem text drives special cases: '증명' -> proof checklist, '실패' -> generation failure, '글자가 깨진' -> a source
the engine could not read (the pilot's most common failure), '느린' -> a draft that takes ten seconds (so a failure
shows while the job still runs), '잠깐 끊긴' -> a dropped answer the first time the problem is asked and a draft,
three seconds later, the second time (the job's own second try), '그래프'/'꼭짓점' -> figure.
Scans are "read" into three fixed problems; figure detection returns one fixed box per page (the real layout model
would download 212 MB). Build the frontend first (bash scripts/verify.sh builds dist/).
"""
import hashlib
import os
import re
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "experiments/solution_space")]
from server.app import Application, HTTPServer
from server.config import Config
from server.diagrams import DiagramSpec, FunctionPlot, PlotPoint
from server.doc_blocks import assemble_document
from server.harness import scene_figure_blocks
from server.models import (
    BlockProposal,
    Check,
    ProofReviewItem,
    Solution,
    SolutionReference,
    Step,
)
from server.reasons import failure_error

# Two original problems whose figure grows from step to step (todo 46). The stub stands in for the illustrate stage.
TRIG_STAGES = [{"stepId": "", "caption": "주어진 삼각형"},
               {"stepId": "s1", "caption": "변을 그린다"},
               {"stepId": "s2", "caption": "수선의 발을 잡는다"}]
TRIG_SCENE = {
    "draw": True, "caption": "코사인법칙을 쓰는 삼각형", "axes": False, "stages": TRIG_STAGES,
    "points": [{"name": "A", "x": "0", "y": "0", "aux": False, "show_coordinates": False, "stage": 0},
               {"name": "B", "x": "8", "y": "0", "aux": False, "show_coordinates": False, "stage": 0},
               {"name": "C", "x": "5/2", "y": "5*sqrt(3)/2", "aux": False, "show_coordinates": False, "stage": 0}],
    "segments": [{"from": "A", "to": "B", "aux": False, "length": "8", "stage": 0},
                 {"from": "A", "to": "C", "aux": False, "length": "5", "stage": 0},
                 {"from": "B", "to": "C", "aux": False, "length": "7", "stage": 1}],
    "polygons": [], "circles": [], "curves": [], "regions": [],
    "marks": [{"kind": "angle", "vertex": "A", "from": "B", "to": "C", "value": "60", "stage": 0}],
    "on_curves": [],
    "aux": [{"recipe": "altitude", "args": ["C", "A", "B"], "name": "H", "stage": 2}],
}
TRIG_STEPS = [
    Step(id="s1", heading="BC를 코사인법칙으로 구한다", body="두 변과 끼인각을 알므로 코사인법칙을 쓴다.",
         latex="BC^2=8^2+5^2-2*8*5*cos(60)=49"),
    Step(id="s2", heading="수선의 발로 확인한다", body="C에서 AB에 내린 수선의 발 H를 잡아 높이를 확인한다.",
         latex="CH=5*sin(60)=5*sqrt(3)/2"),
]
SERIES_STAGES = [{"stepId": "", "caption": "주어진 정삼각형"},
                 {"stepId": "s2", "caption": "닮은 삼각형을 그린다"},
                 {"stepId": "s3", "caption": "다음 닮은 삼각형"}]
SERIES_SCENE = {
    "draw": True, "caption": "닮음비가 같은 정삼각형", "axes": False, "stages": SERIES_STAGES,
    "points": [{"name": "A", "x": "0", "y": "0", "aux": False, "show_coordinates": False, "stage": 0},
               {"name": "B", "x": "4", "y": "0", "aux": False, "show_coordinates": False, "stage": 0},
               {"name": "C", "x": "2", "y": "2*sqrt(3)", "aux": False, "show_coordinates": False, "stage": 0},
               {"name": "D", "x": "2", "y": "0", "aux": False, "show_coordinates": False, "stage": 1},
               {"name": "E", "x": "3", "y": "sqrt(3)", "aux": False, "show_coordinates": False, "stage": 1},
               {"name": "F", "x": "1", "y": "sqrt(3)", "aux": False, "show_coordinates": False, "stage": 1},
               {"name": "G", "x": "5/2", "y": "sqrt(3)/2", "aux": False, "show_coordinates": False, "stage": 2},
               {"name": "I", "x": "3/2", "y": "sqrt(3)/2", "aux": False, "show_coordinates": False, "stage": 2},
               {"name": "J", "x": "2", "y": "sqrt(3)", "aux": False, "show_coordinates": False, "stage": 2}],
    "segments": [{"from": "A", "to": "B", "aux": False, "length": "4", "stage": 0},
                 {"from": "B", "to": "C", "aux": False, "length": "", "stage": 0},
                 {"from": "C", "to": "A", "aux": False, "length": "", "stage": 0},
                 {"from": "D", "to": "E", "aux": False, "length": "", "stage": 1},
                 {"from": "E", "to": "F", "aux": False, "length": "", "stage": 1},
                 {"from": "F", "to": "D", "aux": False, "length": "", "stage": 1},
                 {"from": "G", "to": "I", "aux": False, "length": "", "stage": 2},
                 {"from": "I", "to": "J", "aux": False, "length": "", "stage": 2},
                 {"from": "J", "to": "G", "aux": False, "length": "", "stage": 2}],
    "polygons": [{"vertices": ["D", "E", "F"], "shade": True, "stage": 1},
                 {"vertices": ["G", "I", "J"], "shade": True, "stage": 2}],
    "circles": [], "curves": [], "regions": [], "marks": [], "on_curves": [], "aux": [],
}
SERIES_STEPS = [
    Step(id="s1", heading="R1의 넓이를 구한다", body="한 변이 4인 정삼각형의 넓이를 구한다.",
         latex="S_1=(sqrt(3)/4)*4^2=4*sqrt(3)"),
    Step(id="s2", heading="R2를 만든다", body="세 변의 중점 D, E, F를 이으면 닮음비가 2:1인 정삼각형이 된다.",
         latex="r=1/4"),
    Step(id="s3", heading="R3의 넓이를 구한다", body="R2의 세 변의 중점 G, I, J를 이어 R3를 만들면 넓이는 R2의 1/4이다.",
         latex="S_3=sqrt(3)/4"),
    Step(id="s4", heading="등비급수의 합을 구한다", body="첫째항과 공비로 무한등비급수의 합을 구한다.",
         latex="S=4*sqrt(3)/(1-1/4)=16*sqrt(3)/3"),
]


class OfflineGenerator:
    """Policies and a fake finished run per generation live in a real RunStore under the data dir, so the style
    screen, the methods panel and method feedback work end to end with no paid call (ADR-012)."""
    cache_identity = "e2e:offline:v1"

    def __init__(self, data_path: Path):
        from store import RunStore
        self.store = RunStore(data_path / "runs.sqlite3")
        self.dropped: set[tuple[str, str]] = set()  # problems whose first answer was already dropped

    def get_policy(self, user):
        return self.store.get_policy(user.id)

    def _record_run(self, user, request, steps, answer, title):
        """Two candidate paths with distinct catalog methods, the first selected, saved as a finished run."""
        from contracts import GenerationResult
        from method_names import method_catalog

        from server.style import ROUTINE_MOVES
        first, second = [m["id"] for m in method_catalog() if m["id"] not in ROUTINE_MOVES][:2]
        run_id = f"offline-{uuid.uuid4().hex[:12]}"
        selected = {"id": "path-1", "name": title, "verified": True, "final_answer": answer,
                    "moves": [first, "routine_calculation"],
                    "steps": [{"id": s.id or f"s{n}", "move": first if n == 1 else "routine_calculation", "claim": s.heading,
                               "math": s.latex or "", "depends_on": [], "checks": []} for n, s in enumerate(steps, 1)]}
        other = {"id": "path-2", "name": "다른 방법으로 풀기", "verified": False, "final_answer": answer,
                 "moves": [second, "substitution_check"],
                 "steps": [{"id": "alt-1", "move": second, "claim": "다른 방법으로 푼다", "math": "", "depends_on": [], "checks": []}]}
        policy = self.store.get_policy(user.id)
        version = request.policy_version if request.policy_version else policy["version"]
        # Keys are unique per draft; a repeated key is the same request, so the run already recorded is reused.
        run = self.store.begin_run(run_id, user.id, version, hashlib.sha256(request.key.encode()).hexdigest(), request.key)
        if not run.get("created"):
            return run["run_id"], version
        self.store.save_result(GenerationResult(
            generation_id=run_id, state="draft_ready", teacher_id=user.id, policy_version=version,
            candidates=[selected, other], selected_path=selected,
            checks=[{"target": "path-1", "status": "pass", "evidence": "offline"}],
            provenance={"verification_level": "cross_checked"}))
        return run_id, version

    def transcribe(self, user, image_png, key, figure_labels=None):
        time.sleep(0.5)
        problems = [
            {"number": "1", "text": "일차방정식 $2x+3=11$의 해를 구하시오.", "choices": ["$2$", "$3$", "$4$", "$5$", "$6$"],
             "needs_figure": False, "figure_note": "", "figures": [], "figure_facts": [], "graph_choice": None},
            {"number": "2", "text": "이차함수 $y=x^2-4x+3$의 꼭짓점의 좌표를 구하시오.", "choices": [],
             "needs_figure": False, "figure_note": "", "figures": [], "figure_facts": [], "graph_choice": None},
        ]
        if figure_labels:
            problems.append({"number": "3", "text": "그림에서 $x$의 값을 구하시오.", "choices": [], "needs_figure": True,
                             "figure_note": "직각삼각형", "figures": [figure_labels[0]],
                             "figure_facts": ["$\\overline{AB}=13$", "$\\overline{BC}=5$", "$\\angle C=90^\\circ$"],
                             "graph_choice": None})
        return problems

    def generate(self, user, request):
        time.sleep(0.8)
        text = request.problem.text
        # The real harness's failure codes and teacher messages (server.reasons), not copies of them.
        if "글자가 깨진" in text:
            raise failure_error("source_unread")
        if "실패" in text:
            raise failure_error("generation_failed")
        if "느린" in text:
            time.sleep(10)
        if "잠깐 끊긴" in text:
            asked = (user.id, request.problem.id)
            if asked not in self.dropped:
                self.dropped.add(asked)
                raise failure_error("provider_failure")
            time.sleep(3)  # long enough for the card's "한 번 더 시도" line to be seen
        proof = "증명" in text
        if "코사인법칙" in text or "등비급수" in text:
            trig = "코사인법칙" in text
            steps = TRIG_STEPS if trig else SERIES_STEPS
            illustration = TRIG_SCENE if trig else SERIES_SCENE
            answer = "$7$" if trig else "$\\dfrac{16\\sqrt{3}}{3}$"
            title = "코사인법칙으로 변의 길이 구하기" if trig else "닮은 정삼각형의 넓이의 합"
            solution = Solution(title=title, summary="그림이 단계마다 자란다.", steps=steps, finalAnswer=answer,
                                checks=[Check(status="pass", message="이 단계의 식이 성립하는지 계산해서 확인했어요.")],
                                status="draft", model="offline", verification="cross_checked",
                                reference=SolutionReference(answer=answer, steps={}))
            document = {"concept": "그림이 단계마다 자라며 새로 더한 부분을 보여 준다.",
                        "check": "구한 값을 문제의 조건에 대입해 확인한다.",
                        "teacher_points": "각 단계 그림이 무엇을 더하는지 짚어 준다."}
            figures = scene_figure_blocks(illustration)
            run_id, version = self._record_run(user, request, steps, answer, title)
            return solution.model_copy(update={"document": assemble_document(request.frame, solution, document, figures),
                                               "generationId": run_id, "policyVersion": version})
        steps = [Step(heading="조건을 식으로 쓴다", body="문제의 조건을 그대로 식으로 옮긴다.", latex="2x+3=11"),
                 Step(heading="양변에서 $3$을 뺀다", body="상수항을 이항하면 $2x=8$이다.", latex="2x=8"),
                 Step(heading="양변을 $2$로 나눈다", body="따라서 $x=4$이다.", latex="x=4")]
        answer = "증명 문제입니다. 풀이 단계를 확인해 주세요." if proof else "$x = 4$"
        checks = [Check(status="pass", message="이 단계의 식이 성립하는지 계산해서 확인했어요."),
                  Check(status="warning", message="설명 흐름과 학생 눈높이가 적절한지 직접 확인해 주세요.")]
        solution = Solution(title="등식의 성질로 풀기" if not proof else "증명", summary="조건 → 이항", steps=steps,
                            finalAnswer=answer, checks=checks, status="draft", model="offline",
                            verification="needs_review" if proof else "cross_checked",
                            reference=SolutionReference(answer=None if proof else "x = 4", steps={}),
                            proofReview=[ProofReviewItem(id=f"s{i}", text=f"{i}단계: 근거와 논리가 맞다") for i in (1, 2, 3)]
                            if proof else [])
        document = {"concept": "등식의 양변에 같은 수를 더하거나 빼도 등식은 성립한다.", "check": "구한 값 $x=4$를 대입해 확인한다.",
                    "teacher_points": "이항할 때 부호가 바뀌는 이유를 짚어 준다.",
                    "mistakes": [{"category": "arithmetic", "step_id": "s2", "text": "이항하면서 부호를 바꾸지 않는 실수가 많다.",
                                  "wrong_math": "2*x=11+3"}] if request.frame == "mistakes" else []}
        figures = []
        if re.search("그래프|꼭짓점", text):
            from server.models import DocBlock
            figures.append(DocBlock(id="figure-graph", kind="figure", diagram=DiagramSpec(
                functions=[FunctionPlot(expr="x^2-4*x+3", start="-1", end="5", label="y=x^2-4*x+3")],
                points=[PlotPoint(x="2", y="-1", label="(2, -1)")])))
        run_id, version = self._record_run(user, request, steps, answer, solution.title)
        return solution.model_copy(update={"document": assemble_document(request.frame, solution, document, figures),
                                           "generationId": run_id, "policyVersion": version})

    def revise(self, user, worksheet, problem, block, instruction):
        time.sleep(0.5)
        return BlockProposal(blockId=block.id, heading=block.heading, body=f"{block.body} (요청: {instruction[:20]})")


from server import figures
from server.figures import FigureBox

# The layout model would download 212 MB on first use; E2E uses one fixed figure box per page instead.
def _detect_figures(pages, cache_dir=None, timeout=300, progress=None):
    boxes = []
    for _ in pages:
        time.sleep(0.2)  # the job card moves page by page, as with the real model
        boxes.append([FigureBox(label="image", score=0.9, crop=(0.55, 0.1, 0.95, 0.4))])
        if progress is not None:
            progress(len(boxes))
    return boxes


figures.detect_figures = _detect_figures

dist = os.environ.get("FORTEACHERS_OFFLINE_DIST")
config = Config(data_path=Path(sys.argv[1]), port=int(sys.argv[2]), **({"dist_path": Path(dist)} if dist else {}))
app = Application(config, OfflineGenerator(Path(sys.argv[1])))
if os.environ.get("FORTEACHERS_OFFLINE_AGENT", "on") != "off":
    # One poll marks a worker as seen; it is never forgotten, and the generator above answers in its place.
    app.broker.claim("offline", backend="claude", wait=0)
    app.broker.seen_for = float("inf")
server = HTTPServer(app)
print(f"listening {sys.argv[2]}", flush=True)
server.serve_forever()
