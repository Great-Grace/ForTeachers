"""The label placer over a fixed set of scenes never reads worse than its recorded baseline (ADR-016 C).

The corpus is every scene drawn in live runs F-J (2026-12-05~06), the chord on y = x that run K dropped on the repository's own test problems, plus a
synthetic crowd of curves at the origin and the 20 figure-theme cases (experiments/live_eval/figure_theme). After an intended improvement, record the new numbers with
`server/.venv/bin/python -m server.tests.test_label_metrics --write`.
"""

import json
import sys
import unittest
from pathlib import Path

from server.label_metrics import measured, total
from server.scene_spec import SceneSpec

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
CORPUS = FIXTURES / "label_corpus.json"
BASELINE = FIXTURES / "label_baseline.json"
PER_SCENE = ("overlap_mm2", "dropped", "outside")   # never worse in any one scene
OVERALL = ("ink_hits", "far_names", "crowded")      # never worse summed over the corpus


def _measure_all() -> dict:
    corpus = json.loads(CORPUS.read_text(encoding="utf-8"))
    # The first layout of a process loads the fonts (about a second); the time asked of a scene is its own
    measured(SceneSpec.model_validate(corpus[0]["spec"]))
    return {item["id"]: measured(SceneSpec.model_validate(item["spec"]))[1] for item in corpus}


class LabelMetricsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.now = _measure_all()
        cls.baseline = json.loads(BASELINE.read_text(encoding="utf-8"))

    def test_no_scene_gains_an_overlap_a_dropped_label_or_a_label_off_the_sheet(self):
        worse = [f"{scene} {key}: {self.baseline[scene][key]} -> {getattr(metrics, key)}"
                 for scene, metrics in self.now.items() for key in PER_SCENE
                 if getattr(metrics, key) > self.baseline[scene][key] + 1e-6]
        self.assertEqual(worse, [])

    def test_the_corpus_has_no_more_lines_through_labels_far_names_or_crowded_labels(self):
        now = total(list(self.now.values()))
        before = {key: sum(scene[key] for scene in self.baseline.values()) for key in OVERALL}
        self.assertEqual({key: now[key] for key in OVERALL if now[key] > before[key]}, {}, (now, before))

    def test_no_scene_takes_seconds_to_lay_out(self):
        # A guard against a placer that turns several times slower, not a benchmark. The slowest scenes take about
        # 0.8-1.0 s of CPU on an idle Mac and 1.2-1.4 s while other work loads it (2026-12-08, load average ~8):
        # CPU time is not steady under load either, so the line sits well above both.
        slowest = max(self.now.items(), key=lambda item: item[1].millis)
        self.assertLess(slowest[1].millis, 3000, slowest[0])


if __name__ == "__main__":
    if "--write" in sys.argv:
        measured_now = _measure_all()
        BASELINE.write_text(json.dumps({scene: {k: v for k, v in m.as_dict().items() if k != "millis"}
                                        for scene, m in measured_now.items()}, indent=0, sort_keys=True))
        print(total(list(measured_now.values())))
    else:
        unittest.main()
