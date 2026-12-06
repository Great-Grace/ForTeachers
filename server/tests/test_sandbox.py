"""Renderer isolation on the Linux server (server/sandbox.py, ADR-013)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from server import office, sandbox, typst_worker


def _env(**values: str) -> dict[str, str]:
    cleaned = {k: v for k, v in os.environ.items() if k != "FORTEACHERS_SANDBOX"}
    return {**cleaned, **values}


class PolicyTests(unittest.TestCase):
    def test_isolation_is_required_only_when_asked_for(self):
        with patch.object(sys, "platform", "linux"), patch.dict(os.environ, _env(FORTEACHERS_SANDBOX="off"), clear=True):
            self.assertFalse(sandbox.required())
        with patch.object(sys, "platform", "linux"), patch.dict(os.environ, _env(), clear=True):
            self.assertFalse(sandbox.required())
        with patch.dict(os.environ, _env(FORTEACHERS_SANDBOX="required"), clear=True):
            self.assertTrue(sandbox.required())

    def test_required_isolation_that_is_missing_refuses_the_renderer(self):
        with (patch.object(sys, "platform", "linux"), patch.object(sandbox, "linux_available", return_value=False),
              patch.dict(os.environ, _env(FORTEACHERS_SANDBOX="required"), clear=True)):
            self.assertTrue(sandbox.refused())
            self.assertFalse(sandbox.check()["ok"])
            self.assertFalse(office.office_ready())
            with self.assertRaises(typst_worker.TypstWorkerError):
                typst_worker.compile_source("hi", fonts=[], root=None, timeout=5)

    def test_a_development_machine_without_isolation_stays_healthy(self):
        with (patch.object(sys, "platform", "linux"), patch.object(sandbox, "linux_available", return_value=False),
              patch.dict(os.environ, _env(), clear=True)):
            self.assertFalse(sandbox.refused())
            self.assertTrue(sandbox.check()["ok"])
            self.assertFalse(sandbox.check()["isolated"])

    def test_the_command_binds_only_what_the_caller_names_and_hides_secrets(self):
        work = Path(tempfile.mkdtemp()).resolve()
        try:
            (work / ".env").write_text("SECRET=1")
            (work / "data").mkdir()
            with patch.object(sandbox, "bwrap", return_value="/usr/bin/bwrap"):
                command = sandbox.linux_command(["/bin/cat", "x"], readable=[Path("/fonts")], writable=[work],
                                                hidden=[work / ".env", work / "data", work / "absent"], cwd=work)
            joined = " ".join(command)
            self.assertIn("--unshare-all", command)
            self.assertIn("--ro-bind-try /fonts /fonts", joined)
            self.assertIn(f"--bind {work} {work}", joined)
            self.assertIn(f"--ro-bind /dev/null {work / '.env'}", joined)
            self.assertIn(f"--tmpfs {work / 'data'}", joined)
            self.assertNotIn("absent", joined)
            self.assertEqual(command[-3:], ["--", "/bin/cat", "x"])
            # /tmp is private and comes before the binds, so a work folder under /tmp is mounted on top of it
            self.assertLess(command.index("/tmp"), command.index(str(work)))
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def test_the_folder_link_a_uv_venv_python_goes_through_is_bound(self):
        # uv: venv/bin/python -> uv/python/cpython-3.12-<platform>/bin/python3.12, where cpython-3.12-<platform> is
        # a link to cpython-3.12.16-<platform>. Resolved prefixes alone leave the link path missing in the sandbox.
        top = Path(tempfile.mkdtemp()).resolve()
        try:
            real = top / "uv" / "cpython-3.12.16-linux" / "bin"
            real.mkdir(parents=True)
            (real / "python3.12").write_text("")
            link = top / "uv" / "cpython-3.12-linux"
            link.symlink_to(real.parent)
            venv = top / "venv" / "bin"
            venv.mkdir(parents=True)
            (venv / "python").symlink_to(link / "bin" / "python3.12")
            (venv / "python3").symlink_to("python")
            self.assertEqual(typst_worker._interpreter_links(venv / "python3"), {link})
            self.assertEqual(typst_worker._interpreter_links(real / "python3.12"), set())
        finally:
            shutil.rmtree(top, ignore_errors=True)


@unittest.skipUnless(sandbox.linux_available(), "Linux with a working bubblewrap")
class LinuxIsolationTests(unittest.TestCase):
    """The hosted server: a renderer sees its work folder and the system, not the server's files or the network."""

    def test_the_work_folder_is_readable_and_the_servers_files_are_not(self):
        work = Path(tempfile.mkdtemp()).resolve()
        elsewhere = Path(tempfile.mkdtemp(dir=Path.home())).resolve()
        try:
            (work / "inside.txt").write_text("inside")
            (elsewhere / "secret.txt").write_text("secret")

            def cat(path: Path) -> subprocess.CompletedProcess[bytes]:
                return subprocess.run(office._sandboxed(["/bin/cat", str(path)], work), capture_output=True,
                                      check=False)
            self.assertEqual(cat(work / "inside.txt").stdout, b"inside")
            denied = cat(elsewhere / "secret.txt")
            self.assertNotEqual(denied.returncode, 0)
            self.assertNotIn(b"secret", denied.stdout)
        finally:
            shutil.rmtree(work, ignore_errors=True)
            shutil.rmtree(elsewhere, ignore_errors=True)

    def test_the_renderer_has_no_network(self):
        work = Path(tempfile.mkdtemp()).resolve()
        try:
            probe = [sys.executable, "-I", "-c",
                     ("import socket\ntry:\n socket.create_connection(('1.1.1.1', 53), timeout=3)\n print('open')\n"
                      "except OSError:\n print('closed')")]
            # The interpreter must start inside: the venv, the Python it links to and any folder link on the way
            readable = sorted(typst_worker._python_prefixes())
            result = subprocess.run(sandbox.linux_command(probe, readable=readable, writable=[work]),
                                    capture_output=True, check=False, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
            self.assertEqual(result.stdout.strip(), b"closed")
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def test_typst_compiles_inside_the_sandbox(self):
        with tempfile.TemporaryDirectory() as root:
            pdf = typst_worker.compile_source("= 안녕", fonts=[], root=Path(root), timeout=60)
            self.assertTrue(pdf.startswith(b"%PDF"))

if __name__ == "__main__":
    unittest.main()
