"""Every engine module is loaded under one name.

A file imported both as `stage_execution` and as `experiments.solution_space.stage_execution` is executed twice and
its classes exist twice: an `except PipelineStop` written against one copy does not catch the other (2026-11-23).
"""
import json
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PROBE = """
import json, sys
from pathlib import Path
here, root = sys.argv[1], sys.argv[2]
sys.path.insert(0, here)
sys.path.insert(0, root)
import pipeline, block_revision, page_transcription, store, stage_replay, fixtures  # noqa: E401,F401
import server.harness, server.edit_checks, server.presentation  # noqa: E401,F401
names = {}
for name, module in list(sys.modules.items()):
    file = getattr(module, "__file__", None)
    if file and Path(file).resolve().is_relative_to(Path(here)):
        names.setdefault(str(Path(file).resolve().relative_to(here)), []).append(name)
print(json.dumps({file: sorted(found) for file, found in names.items() if len(found) > 1}))
"""


class OneNamePerModule(unittest.TestCase):
    def test_no_engine_file_is_loaded_under_two_module_names(self):
        ran = subprocess.run([sys.executable, "-c", PROBE, str(HERE), str(ROOT)], capture_output=True, text=True,
                             cwd=HERE, check=False)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(json.loads(ran.stdout.strip().splitlines()[-1]), {})


if __name__ == "__main__":
    unittest.main()
