"""Data lifecycle tests: worksheet deletion, the data export, and the engine store's per-teacher removal."""

import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from store import RunStore

from server.testing import RunningServer


class DataLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.running = RunningServer()
        self.addCleanup(self.running.close)
        self.browser = self.running.browser

    def test_delete_worksheet_when_owned(self):
        # Given: 해설지를 생성하고 소스를 업로드하고 버전을 만든 상태
        worksheet = self.browser.worksheet()
        worksheet = self.browser.source(worksheet, b"1. x=2\n2. y=3")
        worksheet["title"] = "Updated Worksheet"
        _ = self.browser.patch(worksheet)
        identifier = worksheet["id"]

        # When: 소유자가 해설지 삭제
        response = self.browser.request("DELETE", f"/api/worksheets/{identifier}")

        # Then: 200 {}, GET 404, 목록에서 사라짐, versions 404
        self.assertEqual(response.status, 200)
        self.assertEqual(response.data, {})
        get_res = self.browser.request("GET", f"/api/worksheets/{identifier}")
        self.assertEqual(get_res.status, 404)
        list_res = self.browser.request("GET", "/api/worksheets")
        self.assertEqual(list_res.data["worksheets"], [])
        ver_res = self.browser.request("GET", f"/api/worksheets/{identifier}/versions")
        self.assertEqual(ver_res.status, 404)

    def test_delete_worksheet_that_does_not_exist(self):
        # Given: 해설지 하나
        identifier = self.browser.worksheet()["id"]

        # When: 없는 해설지 삭제 시도
        response = self.browser.request("DELETE", f"/api/worksheets/{'0' * 32}")

        # Then: 404, 있는 해설지는 유지
        self.assertEqual(response.status, 404)
        self.assertEqual(response.data["error"]["code"], "not_found")
        self.assertEqual(self.browser.request("GET", f"/api/worksheets/{identifier}").status, 200)

    def test_account_export_zip(self):
        # Given: 해설지 1개 + 텍스트 소스 업로드 + 수정(v2)
        ws_a = self.browser.source(self.browser.worksheet(), b"1. x=2\n2. y=3")
        ws_a["title"] = "Teacher A Worksheet"
        ws_a = self.browser.patch(ws_a).data

        # When: 데이터 내보내기 요청
        response = self.browser.request("GET", "/api/account/export")

        # Then: 200, ZIP 파일, account.json(소유자 id만), 해설지 JSON, 판본, 원문 파일 포함
        self.assertEqual(response.status, 200)
        self.assertEqual(response.headers.get("Content-Type"), "application/zip")
        self.assertIn('filename="forteachers-export.zip"', response.headers.get("Content-Disposition", ""))
        with zipfile.ZipFile(io.BytesIO(response.body)) as zf:
            namelist = zf.namelist()
            self.assertIn("account.json", namelist)
            account_data = json.loads(zf.read("account.json").decode("utf-8"))
            self.assertEqual(account_data, {"id": "local"})

            self.assertIn(f"worksheets/{ws_a['id']}.json", namelist)
            ws_doc = json.loads(zf.read(f"worksheets/{ws_a['id']}.json").decode("utf-8"))
            self.assertEqual(ws_doc["title"], "Teacher A Worksheet")

            self.assertIn(f"worksheets/{ws_a['id']}/versions/1.json", namelist)
            self.assertIn(f"worksheets/{ws_a['id']}/versions/2.json", namelist)

            self.assertIn(f"worksheets/{ws_a['id']}/source.txt", namelist)
            self.assertEqual(zf.read(f"worksheets/{ws_a['id']}/source.txt"), b"1. x=2\n2. y=3")

    def test_run_store_delete_teacher(self):
        # Given: 임시 DB에 두 교사의 정책과 run을 생성
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "test_runs.sqlite3"
            store = RunStore(db_path)
            try:
                store.get_policy("teacher_a", initial={"rules": ["rule_a"]})
                store.get_policy("teacher_b", initial={"rules": ["rule_b"]})
                store.begin_run(run_id="run_a", teacher_id="teacher_a", policy_version=1, request_hash="h_a", idempotency_key="k_a")
                store.begin_run(run_id="run_b", teacher_id="teacher_b", policy_version=1, request_hash="h_b", idempotency_key="k_b")

                # When: teacher_a 삭제
                deleted_runs = store.delete_teacher("teacher_a")

                # Then: teacher_a의 run_id 반환 및 데이터 삭제, teacher_b 데이터 유지
                self.assertEqual(deleted_runs, ["run_a"])
                with store._lock:
                    self.assertIsNone(store._db.execute("SELECT 1 FROM runs WHERE teacher_id = ?", ("teacher_a",)).fetchone())
                    self.assertIsNone(store._db.execute("SELECT 1 FROM policy_heads WHERE teacher_id = ?", ("teacher_a",)).fetchone())
                    self.assertIsNone(store._db.execute("SELECT 1 FROM policy_snapshots WHERE teacher_id = ?", ("teacher_a",)).fetchone())

                    self.assertIsNotNone(store._db.execute("SELECT 1 FROM runs WHERE teacher_id = ?", ("teacher_b",)).fetchone())
                    self.assertIsNotNone(store._db.execute("SELECT 1 FROM policy_heads WHERE teacher_id = ?", ("teacher_b",)).fetchone())
                    self.assertIsNotNone(store._db.execute("SELECT 1 FROM policy_snapshots WHERE teacher_id = ?", ("teacher_b",)).fetchone())
            finally:
                store.close()
