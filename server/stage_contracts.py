"""The stage artifact contracts (problem content, blocks, sources, checks) live with the engine in
experiments/solution_space/artifact_contracts.py, which writes them; the server reads them from there."""

from __future__ import annotations

from artifact_contracts import Asset as Asset  # noqa: PLC0414 - explicit re-export
from artifact_contracts import Block as Block  # noqa: PLC0414 - explicit re-export
from artifact_contracts import Choice as Choice  # noqa: PLC0414 - explicit re-export
from artifact_contracts import ContentBlock as ContentBlock  # noqa: PLC0414 - explicit re-export
from artifact_contracts import Coordinate as Coordinate  # noqa: PLC0414 - explicit re-export
from artifact_contracts import Crop as Crop  # noqa: PLC0414 - explicit re-export
from artifact_contracts import Fingerprint as Fingerprint  # noqa: PLC0414 - explicit re-export
from artifact_contracts import Identity as Identity  # noqa: PLC0414 - explicit re-export
from artifact_contracts import ImageBlock as ImageBlock  # noqa: PLC0414 - explicit re-export
from artifact_contracts import MathBlock as MathBlock  # noqa: PLC0414 - explicit re-export
from artifact_contracts import Model as Model  # noqa: PLC0414 - explicit re-export
from artifact_contracts import Passage as Passage  # noqa: PLC0414 - explicit re-export
from artifact_contracts import ProblemContent as ProblemContent  # noqa: PLC0414 - explicit re-export
from artifact_contracts import SourceRef as SourceRef  # noqa: PLC0414 - explicit re-export
from artifact_contracts import Stage as Stage  # noqa: PLC0414 - explicit re-export
from artifact_contracts import StageArtifact as StageArtifact  # noqa: PLC0414 - explicit re-export
from artifact_contracts import StageCheck as StageCheck  # noqa: PLC0414 - explicit re-export
from artifact_contracts import TableBlock as TableBlock  # noqa: PLC0414 - explicit re-export
from artifact_contracts import TextBlock as TextBlock  # noqa: PLC0414 - explicit re-export
from artifact_contracts import normalized_crop as normalized_crop  # noqa: PLC0414 - explicit re-export
