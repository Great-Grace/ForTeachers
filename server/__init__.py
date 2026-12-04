"""Local browser backend for ForTeachers."""

import sys
from pathlib import Path

# The reused experiment modules use sibling imports. Resolve them once for every
# server entry point, including isolated presentation and HTTP tests.
sys.path.append(str(Path(__file__).parent.parent / "experiments" / "solution_space"))
