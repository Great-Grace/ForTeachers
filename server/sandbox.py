"""Isolation for the child processes that parse untrusted input: LibreOffice (한글·Word uploads), the HEIC decoder
and Typst (every PDF and drawing).

On macOS the callers use sandbox-exec with their own policy. On Linux they use bubblewrap: a new user, network,
PID and IPC namespace, the system folders read-only, a private /tmp, and only the folders the caller names on top
of that. Nothing else of the host is visible, so a document that links the server's files or database cannot pull
them into the output, and a renderer cannot reach the network.

The Docker image runs with `FORTEACHERS_SANDBOX=off`: bubblewrap cannot make its namespaces inside an unprivileged
container, and there the container is the boundary (one teacher, their own files). `FORTEACHERS_SANDBOX=required`
makes a caller with no working isolation refuse the work instead of running it bare, for anyone who serves other
people's documents.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

# Host folders a renderer needs read-only: programs, libraries, configuration (fonts, Java alternatives, the
# dynamic linker cache). The server's own secrets never live in these folders except /etc/forteachers, which is
# hidden again below (and is readable only by root on the server in any case).
SYSTEM_READ_ONLY = ("/usr", "/etc", "/lib", "/lib64", "/lib32", "/bin", "/sbin", "/var/cache/fontconfig")
HIDDEN_SYSTEM = ("/etc/forteachers",)

_probe: dict[str, bool] = {}


def mode() -> str:
    value = (os.environ.get("FORTEACHERS_SANDBOX") or "auto").strip().lower()
    return value if value in ("auto", "required", "off") else "auto"


def required() -> bool:
    return mode() == "required"


def bwrap() -> str | None:
    configured = os.environ.get("FORTEACHERS_BWRAP")
    if configured:
        return configured if Path(configured).is_file() else None
    return shutil.which("bwrap")


def _base(binary: str) -> list[str]:
    command = [binary, "--die-with-parent", "--new-session", "--unshare-all", "--cap-drop", "ALL"]
    for path in SYSTEM_READ_ONLY:
        command += ["--ro-bind-try", path, path]
    for path in HIDDEN_SYSTEM:
        if Path(path).is_dir():
            command += ["--tmpfs", path]
    return [*command, "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]


def linux_available() -> bool:
    """bubblewrap is installed and can create its namespaces here. Ubuntu 24.04 restricts unprivileged user
    namespaces through AppArmor unless bwrap has a profile that allows them, so
    being installed is not enough: run it once and cache the answer."""
    if not sys.platform.startswith("linux"):
        return False
    binary = bwrap()
    if binary is None:
        return False
    if binary not in _probe:
        try:
            result = subprocess.run([*_base(binary), "--", "/bin/true"], capture_output=True, timeout=10, check=False)
            _probe[binary] = result.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            _probe[binary] = False
    return _probe[binary]


def available() -> bool:
    """Some isolation exists for this platform: sandbox-exec on macOS, a working bubblewrap on Linux."""
    if sys.platform == "darwin":
        return Path("/usr/bin/sandbox-exec").is_file()
    return linux_available()


def refused() -> bool:
    """The renderer must not run: isolation is required and there is none."""
    return required() and not available()


def linux_command(command: list[str], *, readable: Iterable[Path] = (), writable: Iterable[Path] = (),
                  hidden: Iterable[Path] = (), cwd: Path | None = None) -> list[str]:
    """`command` inside bubblewrap. `readable` folders are bound read-only, `writable` ones read-write, and
    `hidden` paths inside them are covered again (an empty folder over a folder, /dev/null over a file)."""
    binary = bwrap()
    if binary is None:
        raise RuntimeError("bubblewrap is not installed")
    wrapped = _base(binary)
    for path in readable:
        wrapped += ["--ro-bind-try", str(path), str(path)]
    for path in writable:
        wrapped += ["--bind", str(path), str(path)]
    for path in hidden:
        if path.is_dir():
            wrapped += ["--tmpfs", str(path)]
        elif path.exists():
            wrapped += ["--ro-bind", "/dev/null", str(path)]
    if cwd is not None:
        wrapped += ["--chdir", str(cwd)]
    return [*wrapped, "--", *command]


def use_linux() -> bool:
    """Wrap with bubblewrap: on Linux, unless switched off where isolation is not required."""
    if not sys.platform.startswith("linux") or mode() == "off":
        return False
    return linux_available()


def check() -> dict[str, object]:
    """Health detail: failing only when isolation is required and missing, so a developer machine without
    bubblewrap stays healthy while a public server without it reports `sandbox` and a deploy waits."""
    isolated = available() and mode() != "off"
    ok = isolated or not required()
    if isolated:
        detail = "sandbox-exec" if sys.platform == "darwin" else "bubblewrap"
    elif required():
        detail = "isolation required but bubblewrap is missing or cannot create namespaces"
    else:
        detail = "no isolation (development only)"
    return {"ok": ok, "isolated": isolated, "required": required(), "detail": detail}
