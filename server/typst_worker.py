"""Typst compilation in an isolated child process.

Every document and drawing is compiled by `compile_source`, which runs this module as a child with CPU and file-size
limits, a wall-clock timeout, a scrubbed environment, the given empty directory as the compile root and a sandbox
(sandbox-exec on macOS, bubblewrap on Linux: server/sandbox.py) that keeps the child off the network and out of the
host's folders apart from the system, the interpreter, the checkout (minus its data folder and `.env`) and the
root. A public server without that isolation refuses to compile. A child that times out is killed, so a request thread never
waits on a runaway compile.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from pathlib import Path

from server import sandbox

CHECKOUT = Path(__file__).resolve().parent.parent
SIGNATURES = {"pdf": b"%PDF", "png": b"\x89PNG\r\n\x1a\n", "svg": b"<"}


class TypstWorkerError(RuntimeError):
    """The child returned no document: it timed out, crashed, or Typst refused the source.

    `reason` says which, for the message the user sees: "timeout" (the wall clock or the CPU limit ran out),
    "resources" (killed for memory or the file-size limit), "unavailable" (no isolation, or the child could not
    start) or "failed" (Typst refused the source, or the child failed some other way)."""

    def __init__(self, message: str, reason: str = "failed") -> None:
        super().__init__(message)
        self.reason = reason


# Signals the kernel sends a child over a limit: the CPU limit is time, the others are size.
LIMIT_SIGNALS = {getattr(signal, "SIGXCPU", 24): "timeout", signal.SIGKILL: "resources",
                 getattr(signal, "SIGXFSZ", 25): "resources"}
STDERR_KEPT = 1500  # characters of the child's last stderr lines kept in the error (and so in the server log)


def _failure(returncode: int, stderr: bytes) -> TypstWorkerError:
    """Why the child returned no document, with the end of what it wrote to stderr."""
    lines = [line.strip() for line in stderr.decode("utf-8", "replace").strip().splitlines() if line.strip()]
    detail = " | ".join(lines)[-STDERR_KEPT:]
    # A signal shows as a negative code, or as 128 + its number through bubblewrap, which outlives its child.
    number = -returncode if returncode < 0 else returncode - 128 if 128 < returncode < 160 else 0
    if number in LIMIT_SIGNALS:
        name = signal.Signals(number).name
        return TypstWorkerError(f"the worker was killed by {name}" + (f": {detail}" if detail else ""),
                                LIMIT_SIGNALS[number])
    if "MemoryError" in detail:
        return TypstWorkerError(detail, "resources")
    return TypstWorkerError(detail or f"the worker exited with {returncode}")


def _worker_command() -> list[str]:
    return [sys.executable, "-m", "server.typst_worker"]


def _quote(path: Path) -> str:
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


def sandbox_policy(root: Path | None, fonts: list[str]) -> str:
    """Later rules win: the users' folders are closed, then the interpreter, the checkout, the fonts and the compile
    root are opened again, then the checkout's data folder and `.env` are closed for good."""
    readable = sorted({CHECKOUT, *_python_prefixes(), *(Path(p).resolve() for p in fonts if Path(p).is_dir())})
    if root is not None:
        readable.append(root.resolve())
    # Resolving a path walks its parents: stat alone on the folders above an opened one, nothing of their contents.
    parents = sorted({parent for path in readable for parent in path.parents if parent != parent.parent})
    lines = ["(version 1)", "(allow default)", '(deny network-outbound (remote ip "*:*"))',
             '(deny file-read* file-write* (subpath "/Users"))',
             *(f"(allow file-read-metadata (literal {_quote(path)}))" for path in parents),
             *(f"(allow file-read* (subpath {_quote(path)}))" for path in readable)]
    if root is not None:
        lines.append(f"(allow file-read* file-write* (subpath {_quote(root.resolve())}))")
    lines += [f"(deny file-read* file-write* (subpath {_quote(CHECKOUT / 'server' / 'data')}))",
              f"(deny file-read* file-write* (literal {_quote(CHECKOUT / '.env')}))"]
    return "\n".join(lines)


def _python_prefixes() -> set[Path]:
    return {Path(p).resolve() for p in (sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix)} | (
        _interpreter_links(Path(sys.executable)))


def _interpreter_links(executable: Path) -> set[Path]:
    """Folder symlinks the interpreter is reached through. A venv made from a uv-managed Python points at the
    minor-version link (`…/uv/python/cpython-3.12-linux-x86_64-gnu/bin/python3.12`), not at the folder it resolves
    to, so binding only resolved prefixes leaves that path missing inside bubblewrap and the exec fails."""
    links: set[Path] = set()
    path = Path(os.path.abspath(executable))
    for _ in range(40):
        links |= {parent for parent in path.parents if parent.is_symlink()}
        if not path.is_symlink():
            break
        path = Path(os.path.normpath(path.parent / os.readlink(path)))
    return links


def _sandboxed(command: list[str], root: Path | None, fonts: list[str]) -> list[str]:
    seatbelt = Path("/usr/bin/sandbox-exec")
    if sys.platform == "darwin" and seatbelt.is_file():
        return [str(seatbelt), "-p", sandbox_policy(root, fonts), *command]
    if sandbox.use_linux():
        readable = sorted({CHECKOUT, *_python_prefixes(), *(Path(p).resolve() for p in fonts if Path(p).is_dir())})
        data = Path(os.environ["FORTEACHERS_DATA_PATH"]).resolve() if os.environ.get("FORTEACHERS_DATA_PATH") else None
        # A data folder outside the checkout is not bound at all; one inside it is covered like server/data.
        inside = data is not None and data.is_relative_to(CHECKOUT)
        hidden = [CHECKOUT / "server" / "data", CHECKOUT / ".env", *([data] if inside and data else [])]
        return sandbox.linux_command(command, readable=readable, writable=[root.resolve()] if root is not None else [],
                                     hidden=hidden, cwd=CHECKOUT)
    return command


def compile_source(source: str, *, fonts: list[str], root: Path | None, timeout: float, fmt: str = "pdf",
                   ppi: int | None = None, command: list[str] | None = None) -> bytes:
    """The compiled document (one page for png and svg). `command` replaces the child for tests."""
    if fmt not in SIGNATURES:
        raise TypstWorkerError(f"unknown format {fmt}")
    if command is None and sandbox.refused():
        raise TypstWorkerError("isolation is required on this server and is not available", "unavailable")
    payload: dict[str, object] = {"source": source, "font_paths": fonts, "format": fmt}
    if root is not None:
        payload["root"] = str(root)
    if ppi is not None:
        payload["ppi"] = ppi
    try:
        result = subprocess.run(
            _sandboxed(command or _worker_command(), root, fonts),
            input=json.dumps(payload).encode("utf-8"), capture_output=True, timeout=timeout,
            env={"PATH": os.environ.get("PATH", ""), "PYTHONIOENCODING": "utf-8"}, cwd=CHECKOUT, check=False,
        )
    except subprocess.TimeoutExpired:
        raise TypstWorkerError(f"the compile did not finish within {timeout:g}s", "timeout") from None
    except OSError as error:
        raise TypstWorkerError(f"the worker could not start: {error}", "unavailable") from None
    if result.returncode != 0 or not result.stdout.startswith(SIGNATURES[fmt]):
        raise _failure(result.returncode, result.stderr)
    return result.stdout


def compile_sources(sources: list[str], *, fonts: list[str], root: Path | None, timeout: float, fmt: str = "png",
                    ppi: int | None = None, command: list[str] | None = None) -> list[bytes | None]:
    """Several one-page documents compiled by one child, which scans the fonts once (0.26 s) and then compiles each
    source in about 15 ms, against a process start and a font scan for each (measured 2026-11-23). The same
    isolation, limits and root as `compile_source`; the timeout covers the whole batch. One entry per source, None
    where Typst refused that source. Raises TypstWorkerError when the child itself failed or timed out."""
    if fmt not in SIGNATURES:
        raise TypstWorkerError(f"unknown format {fmt}")
    if command is None and sandbox.refused():
        raise TypstWorkerError("isolation is required on this server and is not available", "unavailable")
    payload: dict[str, object] = {"sources": sources, "font_paths": fonts, "format": fmt}
    if root is not None:
        payload["root"] = str(root)
    if ppi is not None:
        payload["ppi"] = ppi
    try:
        result = subprocess.run(
            _sandboxed(command or _worker_command(), root, fonts),
            input=json.dumps(payload).encode("utf-8"), capture_output=True, timeout=timeout,
            env={"PATH": os.environ.get("PATH", ""), "PYTHONIOENCODING": "utf-8"}, cwd=CHECKOUT, check=False,
        )
    except subprocess.TimeoutExpired:
        raise TypstWorkerError(f"the compile did not finish within {timeout:g}s", "timeout") from None
    except OSError as error:
        raise TypstWorkerError(f"the worker could not start: {error}", "unavailable") from None
    if result.returncode != 0:
        raise _failure(result.returncode, result.stderr)
    documents: list[bytes | None] = []
    data, at = result.stdout, 0
    while at < len(data):
        if at + FRAME_HEAD > len(data):
            raise TypstWorkerError("the worker's answer is cut short")
        ok, size = data[at], int.from_bytes(data[at + 1:at + FRAME_HEAD], "big")
        body = data[at + FRAME_HEAD:at + FRAME_HEAD + size]
        if len(body) != size:
            raise TypstWorkerError("the worker's answer is cut short")
        documents.append(body if ok == 1 and body.startswith(SIGNATURES[fmt]) else None)
        at += FRAME_HEAD + size
    if len(documents) != len(sources):
        raise TypstWorkerError("the worker answered for a different number of sources")
    return documents


FRAME_HEAD = 9  # one byte (1: a document, 0: Typst's refusal) and the body's length in eight


def _compile_batch(request: dict, kwargs: dict[str, object]) -> None:
    """Each source in turn on one compiler; a refused source is answered with its reason and the rest go on."""
    import typst

    made = {key: value for key, value in kwargs.items() if key in ("font_paths", "root")}
    compiler = typst.Compiler(**made)
    options = {key: value for key, value in kwargs.items() if key in ("format", "ppi")}
    for source in request["sources"]:
        try:
            document = compiler.compile(input=str(source).encode("utf-8"), **options)
            if not isinstance(document, bytes):
                raise TypeError("the document has more than one page")
            ok, body = 1, document
        except Exception as error:  # noqa: BLE001 - whatever Typst raises for this source is its refusal
            ok, body = 0, str(error).encode("utf-8")[:2000]
        sys.stdout.buffer.write(bytes([ok]) + len(body).to_bytes(FRAME_HEAD - 1, "big") + body)
    sys.stdout.buffer.flush()


def _worker() -> None:
    try:
        import resource
        import warnings

        resource.setrlimit(resource.RLIMIT_CPU, (55, 55))
        resource.setrlimit(resource.RLIMIT_FSIZE, (64 * 1024 * 1024, 64 * 1024 * 1024))
        warnings.simplefilter("error")
    except (ImportError, AttributeError, ValueError, OSError):
        pass

    try:
        raw = sys.stdin.buffer.read()
        if not raw.strip():
            sys.exit(0)
        request = json.loads(raw.decode("utf-8"))
        font_paths: list[str] = request.get("font_paths") or request.get("fontPaths") or []
        root: str | None = request.get("root") or request.get("root_dir")
        fmt: str = request.get("format") or "pdf"

        import typst

        kwargs: dict[str, object] = {"format": fmt}
        if font_paths:
            kwargs["font_paths"] = font_paths
        if root is not None:
            kwargs["root"] = Path(root)
        if request.get("ppi") is not None:
            kwargs["ppi"] = int(request["ppi"])

        if "sources" in request:
            _compile_batch(request, kwargs)
            return
        source: str = request["source"]
        document = typst.compile(source.encode("utf-8"), **kwargs)
        if not isinstance(document, bytes):
            raise TypeError("the document has more than one page")
        sys.stdout.buffer.write(document)
        sys.stdout.buffer.flush()
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"typst worker failed: {type(exc).__name__}: {exc}\n")
        sys.stderr.flush()
        sys.exit(1)


if __name__ == "__main__":
    _worker()
