"""The server's audience ids are the engine's (ADR-006 amendment 3)."""
from __future__ import annotations

import unittest

from curriculum_levels import AUDIENCES
from curriculum_levels import LEGACY_AUDIENCES as ENGINE_LEGACY

from server.models import AUDIENCE_IDS, LEGACY_AUDIENCES


class AudienceCatalogTests(unittest.TestCase):
    def test_the_server_accepts_exactly_the_engine_audiences(self):
        self.assertEqual(AUDIENCE_IDS, tuple(a["id"] for a in AUDIENCES))

    def test_old_course_ids_map_to_the_same_semester_on_both_sides(self):
        self.assertEqual(LEGACY_AUDIENCES, ENGINE_LEGACY)


if __name__ == "__main__":
    unittest.main()
