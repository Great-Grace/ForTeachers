"""Hancom (HWP, HWPX) and Word (DOC, DOCX) worksheets, and iPhone photos (HEIC), turned into files the upload reads.

Most teachers keep their worksheets as 한글 files, so an upload that took only PDF and images asked them to save
every file as PDF first. LibreOffice renders the document to PDF (H2Orestart, a Java extension, adds the Hancom
formats), and the upload then treats every page as one to read from its image: LibreOffice draws an equation as
positioned glyphs, so its text layer would read a fraction as two lines and a root as a stray sign. A HWPX is read
from its own XML first (server/hwpx_import.py) and comes here only when that reading gives nothing.

The renderer parses untrusted files, so each conversion runs on a copy of a prepared profile (macros off, links
never updated) in its own folder, inside sandbox-exec on macOS or bubblewrap on Linux (server/sandbox.py), with no
network and nothing of the host's folders beyond that folder, the fonts and the system: a document that links a
local file or a URL cannot pull it into the PDF. A public server without that isolation refuses the conversion.

Prepare the profile once per machine (the Docker image does this when it is built, see Dockerfile):
    python -m server.office prepare --oxt H2Orestart.oxt
"""

from __future__ import annotations

import argparse
import io
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import zipfile
import zlib
from pathlib import Path

from server import sandbox
from server.models import APIError

log = logging.getLogger(__name__)

OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
READY = "forteachers-ready.json"
UNAVAILABLE = "지금은 한글·Word 파일을 바꿀 수 없어요. 파일을 PDF로 저장해서 올려 주세요."
FAILED = "한글·Word 파일을 열지 못했어요. 암호가 걸려 있거나 손상되지 않았는지 확인하고, 안 되면 PDF로 저장해서 올려 주세요."
# Macros never run and links (a linked image, an INCLUDETEXT field, an OLE link) are never updated on load.
HARDENING = """\
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="BlockUntrustedRefererLinks" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Writer/Content/Update"><prop oor:name="Link" oor:op="fuse"><value>{never}</value></prop></item>
"""
LINK_UPDATE_NEVER = 2  # officecfg Writer.xcs Content/Update/Link: 0 always, 1 on request, 2 never
# Headless LibreOffice on macOS finds fonts through fontconfig, which without a configuration sees only the fonts
# LibreOffice bundles: no Hangul, so every Korean letter came out blank. The configuration names the system and
# user font folders and our own fonts, and sends the usual 한글 font names to fonts that exist here.
HANGUL_SERIF = ("함초롬바탕", "HCR Batang", "한컴바탕", "바탕", "Batang", "신명조", "휴먼명조", "serif")
HANGUL_SANS = ("함초롬돋움", "HCR Dotum", "한컴돋움", "돋움", "Dotum", "굴림", "Gulim", "맑은 고딕", "Malgun Gothic", "중고딕",
               "sans-serif")


def office_kind(data: bytes) -> str | None:
    """hwp, hwpx, doc or docx from the file's own structure (the browser's type for these files is often empty)."""
    if data.startswith(OLE):
        # Compound-file directory entries carry their stream names in UTF-16.
        if "HwpSummaryInformation".encode("utf-16-le") in data or "FileHeader".encode("utf-16-le") in data:
            return "hwp"
        if "WordDocument".encode("utf-16-le") in data:
            return "doc"
        return None
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                names = set(archive.namelist())
                if "mimetype" in names and archive.getinfo("mimetype").file_size <= 64 \
                        and archive.read("mimetype").strip() == b"application/hwp+zip":
                    return "hwpx"
                if "word/document.xml" in names:
                    return "docx"
        except (zipfile.BadZipFile, KeyError, OSError, RuntimeError):
            return None
    return None


def is_heic(data: bytes) -> bool:
    """An iPhone photo (HEIC/HEIF): an ISO media file whose brand is an image brand."""
    return data[4:8] == b"ftyp" and data[8:12] in (b"heic", b"heix", b"heim", b"heis", b"hevc", b"mif1", b"msf1")


_SECTION = re.compile(r"Contents/section\d+\.xml")
_HEADER_FOOTER = re.compile(rb"<hp:(header|footer)\b.*?</hp:\1>", re.DOTALL)
_PAGE_CONTROL_RUN = re.compile(rb"<hp:run\b[^>]*>\s*<hp:ctrl>\s*<hp:pageNum\b[^>]*/>\s*</hp:ctrl>\s*</hp:run>")
_UNPACKED_LIMIT = 200 * 1024 * 1024


def without_header_footer_page_controls(data: bytes) -> bytes:
    """A HWPX without positioned page-number controls (hp:pageNum) inside its headers and footers.

    LibreOffice crashes opening a header or footer that holds one, which python-hwpx writes next to the page field
    (ForTeachers' own HWPX exports did until 2026-11-07). Only where a page number is drawn changes, never a question,
    and the page field itself stays. Anything else, or a package that cannot be read, comes back as it was."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if sum(entry.file_size for entry in entries) > _UNPACKED_LIMIT:
                return data
            contents = {entry.filename: archive.read(entry) for entry in entries}
    except (zipfile.BadZipFile, KeyError, OSError, RuntimeError, ValueError, EOFError, zlib.error):
        return data
    changed = False
    for name, content in contents.items():
        if _SECTION.fullmatch(name):
            cleaned = _HEADER_FOOTER.sub(lambda block: _PAGE_CONTROL_RUN.sub(b"", block.group(0)), content)
            changed |= cleaned != content
            contents[name] = cleaned
    if not changed:
        return data
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as rewritten:
        for entry in entries:  # same order, names and compression: mimetype stays first and stored
            rewritten.writestr(entry, contents[entry.filename])
    return buffer.getvalue()


_DTD = re.compile(rb"<!DOCTYPE|<!ENTITY", re.IGNORECASE)


def declares_dtd(data: bytes) -> bool:
    """Whether an XML part of a zipped document (HWPX, DOCX) declares a document type or an entity. Neither format
    ever does. A package too large or broken to look into says False: reading or converting it fails on its own."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > 2000 or sum(entry.file_size for entry in entries) > _UNPACKED_LIMIT:
                return False
            return any(_DTD.search(archive.read(entry)) for entry in entries
                       if entry.filename.lower().endswith((".xml", ".hpf", ".rdf", ".rels")))
    except (zipfile.BadZipFile, KeyError, OSError, RuntimeError, ValueError, EOFError, zlib.error):
        return False


def soffice() -> str | None:
    configured = os.environ.get("FORTEACHERS_SOFFICE")
    if configured:
        return configured if Path(configured).is_file() else None
    bundled = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")
    if bundled.is_file():
        return str(bundled)
    return shutil.which("soffice") or shutil.which("libreoffice")


def profile_template() -> Path:
    return Path(os.environ.get("FORTEACHERS_OFFICE_PROFILE") or Path.home() / ".forteachers" / "office-profile")


def java_home() -> str | None:
    for candidate in (os.environ.get("FORTEACHERS_JAVA_HOME"), os.environ.get("JAVA_HOME"),
                      "/opt/homebrew/opt/openjdk/libexec/openjdk.jdk/Contents/Home", "/usr/lib/jvm/default-java"):
        if candidate and Path(candidate, "bin", "java").is_file():
            return candidate
    return None


def font_dirs() -> list[Path]:
    candidates = [Path("/System/Library/Fonts"), Path("/Library/Fonts"), Path.home().resolve() / "Library" / "Fonts",
                  Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), Path(__file__).resolve().parent / "fonts"]
    return [path for path in candidates if path.is_dir()]


def fontconfig(cache: Path) -> str:
    def alias(name: str, prefer: tuple[str, ...]) -> str:
        families = "".join(f"<family>{family}</family>" for family in prefer)
        return f"<alias><family>{name}</family><prefer>{families}</prefer></alias>"
    # macOS fonts first, then the Linux server's (fonts-nanum, fonts-noto-cjk).
    serif = ("NanumMyeongjo", "Nanum Myeongjo", "AppleMyungjo", "Noto Serif CJK KR", "Apple SD Gothic Neo")
    sans = ("Apple SD Gothic Neo", "Pretendard", "AppleGothic", "NanumGothic", "Noto Sans CJK KR")
    lines = ['<?xml version="1.0"?>', '<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">', "<fontconfig>",
             *(f"<dir>{path}</dir>" for path in font_dirs()), f"<cachedir>{cache}</cachedir>",
             *(alias(name, serif) for name in HANGUL_SERIF), *(alias(name, sans) for name in HANGUL_SANS),
             "</fontconfig>"]
    return "\n".join(lines)


def office_ready() -> bool:
    """LibreOffice is installed, the profile with the Hancom filter has been prepared, and the conversion may run
    here (a public server needs isolation for it)."""
    return soffice() is not None and (profile_template() / READY).is_file() and not sandbox.refused()


def _quote(path: Path) -> str:
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


def sandbox_policy(work: Path) -> str:
    """Everything a renderer needs except the network and the users' folders, apart from its own work folder and
    the fonts a user installed. Later rules win, so the work folder stays open even when it sits under /Users.
    A tool resolving a path stats every folder above it, so those folders' metadata (not their contents) stays
    readable too: without it sips and LibreOffice fail whenever TMPDIR lies under /Users."""
    opened = [*font_dirs(), work.resolve()]
    parents = sorted({parent for path in opened for parent in Path(path).parents if parent != parent.parent})
    return "\n".join([
        "(version 1)",
        "(allow default)",
        '(deny network-outbound (remote ip "*:*"))',
        '(deny file-read* file-write* (subpath "/Users"))',
        *(f"(allow file-read-metadata (literal {_quote(path)}))" for path in parents),
        *(f"(allow file-read* (subpath {_quote(path)}))" for path in font_dirs()),
        f"(allow file-read* file-write* (subpath {_quote(work.resolve())}))",
    ])


def _sandboxed(command: list[str], work: Path) -> list[str]:
    seatbelt = Path("/usr/bin/sandbox-exec")
    if sys.platform == "darwin" and seatbelt.is_file():
        return [str(seatbelt), "-p", sandbox_policy(work), *command]
    if sandbox.use_linux():
        return sandbox.linux_command(command, readable=font_dirs(), writable=[work.resolve()], cwd=work.resolve())
    return command


def _environment(home: Path, fonts: Path | None = None) -> dict[str, str]:
    environment = {"HOME": str(home), "TMPDIR": str(home), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
                   "LANG": "ko_KR.UTF-8", "LC_ALL": "ko_KR.UTF-8"}
    if fonts is not None:
        environment["FONTCONFIG_FILE"] = str(fonts)
    java = java_home()
    if java:
        environment["JAVA_HOME"] = java
    return environment


def _run(command: list[str], environment: dict[str, str], timeout: float,
         cwd: Path | None = None) -> subprocess.CompletedProcess[bytes]:
    # The working folder matters: LibreOffice reads it while resolving its arguments, and a sandbox closes the
    # server's own folder, so a conversion runs in its work folder.
    process = subprocess.Popen(command, env=environment, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, start_new_session=True)
    try:
        out, err = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        raise
    return subprocess.CompletedProcess(command, process.returncode, out, err)


def office_to_pdf(data: bytes, kind: str, timeout: float = 90) -> bytes:
    """The document as a PDF, rendered by LibreOffice on a throwaway copy of the prepared profile."""
    binary = soffice()
    template = profile_template()
    if binary is None or not (template / READY).is_file() or sandbox.refused():
        raise APIError(503, "office_unavailable", UNAVAILABLE)
    if kind in ("hwpx", "docx") and declares_dtd(data):
        # A zipped document never declares a DTD; one that does is made to have the parser expand or fetch an
        # entity (an XXE, as H2Orestart issue #85 reports for HWPX). The sandbox would keep it from reading the
        # host or the network, and the file is refused before the renderer sees it anyway.
        log.warning("office conversion of a %s file refused: it declares a DTD", kind)
        raise APIError(422, "office_failed", FAILED)
    with tempfile.TemporaryDirectory(prefix="forteachers-office-") as temporary:
        work = Path(temporary).resolve()
        profile = work / "profile"
        shutil.copytree(template, profile, symlinks=True)
        (work / "home").mkdir()
        (work / "out").mkdir()
        source = work / f"worksheet.{kind}"
        source.write_bytes(without_header_footer_page_controls(data) if kind == "hwpx" else data)
        fonts = work / "fonts.conf"
        fonts.write_text(fontconfig(profile / "fontcache"), encoding="utf-8")
        command = [binary, f"-env:UserInstallation={profile.as_uri()}", "--headless", "--invisible", "--norestore",
                   "--nologo", "--nodefault", "--nolockcheck"]
        if kind in ("hwp", "hwpx"):
            command.append("--infilter=Hwp2002_File")
        command += ["--convert-to", "pdf:writer_pdf_Export", "--outdir", str(work / "out"), str(source)]
        try:
            result = _run(_sandboxed(command, work), _environment(work / "home", fonts), timeout, cwd=work)
        except subprocess.TimeoutExpired:
            raise APIError(422, "processing_timeout",
                           "한글·Word 파일을 바꾸는 데 시간이 너무 오래 걸려요. 쪽 수를 줄이거나 PDF로 저장해서 올려 주세요.") from None
        pdf = work / "out" / "worksheet.pdf"
        if not pdf.is_file() or not pdf.read_bytes().startswith(b"%PDF-"):
            # The renderer's own message (never the document) for the operator: a crash and a refused file differ
            detail = (result.stderr or result.stdout).decode("utf-8", "replace").strip().splitlines()[-5:]
            log.warning("office conversion of a %s file failed: exit %s, %s", kind, result.returncode, " | ".join(detail))
            raise APIError(422, "office_failed", FAILED)
        return pdf.read_bytes()


def heic_decoder(source: Path, target: Path) -> list[str] | None:
    """The command that writes the photo as PNG: macOS's own decoder (sips), or libheif's on Linux (heif-dec,
    called heif-convert before libheif 1.17; package libheif-examples)."""
    sips = Path("/usr/bin/sips")
    if sys.platform == "darwin" and sips.is_file():
        return [str(sips), "-s", "format", "png", str(source), "--out", str(target)]
    for name in ("heif-dec", "heif-convert"):
        binary = shutil.which(name)
        if binary:
            return [binary, str(source), str(target)]
    return None


def heic_to_png(data: bytes, timeout: float = 30) -> bytes:
    """An iPhone photo as PNG, decoded in the same isolation as a document conversion."""
    probe = heic_decoder(Path("photo.heic"), Path("photo.png"))
    if probe is None or sandbox.refused():
        raise APIError(415, "unsupported_source", "HEIC 사진은 JPG로 바꿔서 올려 주세요.")
    with tempfile.TemporaryDirectory(prefix="forteachers-heic-") as temporary:
        work = Path(temporary).resolve()
        source, target = work / "photo.heic", work / "photo.png"
        source.write_bytes(data)
        try:
            _run(_sandboxed(heic_decoder(source, target) or [], work), _environment(work), timeout, cwd=work)
        except subprocess.TimeoutExpired:
            raise APIError(422, "processing_timeout", "사진을 바꾸는 데 시간이 너무 오래 걸려요. JPG로 바꿔서 올려 주세요.") from None
        if not target.is_file() or not target.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"):
            raise APIError(422, "invalid_image", "사진을 열지 못했어요. JPG로 바꿔서 올려 주세요.")
        return target.read_bytes()


def minimal_docx(paragraphs: list[str], extra_body: str = "") -> bytes:
    """A one-section Word file with the given paragraphs: the font-cache warm-up in prepare() and test documents."""
    from xml.sax.saxutils import escape
    body = "".join(f"<w:p><w:r><w:t xml:space=\"preserve\">{escape(text)}</w:t></w:r></w:p>" for text in paragraphs)
    files = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/document.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                             + body + extra_body + "</w:body></w:document>",
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return buffer.getvalue()


def prepare(oxt: Path, template: Path | None = None) -> Path:
    """Create the profile every conversion copies: LibreOffice's first-run files, the H2Orestart extension and the
    hardening above. Replaces an existing profile.

    unopkg cannot enable the extension's Java filter on macOS (it waits for an office process that never answers)
    and LibreOffice's bundled Python is barred from running outside the app (a launch constraint), so the office
    adds the extension itself: a Basic macro in the new profile, run once from the command line before the
    hardening turns macros off and then emptied again."""
    binary = soffice()
    if binary is None:
        raise SystemExit("LibreOffice is not installed (macOS: brew install --cask libreoffice; Ubuntu: apt install libreoffice-writer)")
    if java_home() is None:
        raise SystemExit("H2Orestart needs Java (macOS: brew install openjdk; Ubuntu: apt install default-jre-headless)")
    template = (template or profile_template()).expanduser()
    if template.exists():
        shutil.rmtree(template)
    template.mkdir(parents=True)
    home = template.parent / f".{template.name}-home"
    home.mkdir(exist_ok=True)
    environment = _environment(home)
    uri = f"-env:UserInstallation={template.resolve().as_uri()}"
    _run([binary, uri, "--headless", "--norestore", "--terminate_after_init"], environment, 120)
    registry = template / "user" / "registrymodifications.xcu"
    module = template / "user" / "basic" / "Standard" / "Module1.xba"
    if not registry.is_file() or not module.is_file():
        raise SystemExit(f"LibreOffice did not create its profile in {template}")
    empty = module.read_text(encoding="utf-8")
    module.write_text(ADD_EXTENSION_MODULE, encoding="utf-8")
    report = home / "added.txt"
    call = f'macro:///Standard.Module1.AddExtension("{oxt.resolve().as_uri()}","{report.as_uri()}")'
    try:
        _run([binary, uri, "--headless", "--norestore", "--nologo", "--nodefault", call], environment, 240)
    except subprocess.TimeoutExpired:
        raise SystemExit("LibreOffice did not finish adding H2Orestart") from None
    result = report.read_text(encoding="utf-8").strip() if report.is_file() else "no report"
    if not result.startswith("registered"):
        raise SystemExit(f"could not add H2Orestart: {result}")
    module.write_text(empty, encoding="utf-8")
    text = registry.read_text(encoding="utf-8")
    hardening = HARDENING.replace("{never}", str(LINK_UPDATE_NEVER))
    registry.write_text(text.replace("</oor:items>", hardening + "</oor:items>"), encoding="utf-8")
    # Build fontconfig's cache of every system font once, into the profile, so conversions start from it.
    fonts = home / "fonts.conf"
    fonts.write_text(fontconfig(template / "fontcache"), encoding="utf-8")
    warm = home / "warm.docx"
    warm.write_bytes(minimal_docx(["가나다 ABC 123"]))
    _run([binary, uri, "--headless", "--norestore", "--convert-to", "pdf", "--outdir", str(home), str(warm)],
         _environment(home, fonts), 180, cwd=home)
    if not (home / "warm.pdf").is_file():
        raise SystemExit("LibreOffice could not convert a test document with the new profile")
    shutil.rmtree(home, ignore_errors=True)
    (template / READY).write_text(json.dumps({"extension": oxt.name, "result": result}), encoding="utf-8")
    return template


# Basic run by prepare() inside the office: add the extension to the user repository, approving its license,
# write whether its components registered, and close the office.
ADD_EXTENSION_MODULE = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE script:module PUBLIC "-//OpenOffice.org//DTD OfficeDocument 1.0//EN" "module.dtd">
<script:module xmlns:script="http://openoffice.org/2000/script" script:name="Module1" script:language="StarBasic">
Sub AddExtension(url As String, report As String)
    Dim manager As Object, environment As Object, extension As Object, state As Object, result As String
    On Error GoTo Failed
    manager = GetDefaultContext().getValueByName(&quot;/singletons/com.sun.star.deployment.ExtensionManager&quot;)
    environment = CreateUnoListener(&quot;Env_&quot;, &quot;com.sun.star.ucb.XCommandEnvironment&quot;)
    extension = manager.addExtension(url, Array(), &quot;user&quot;, manager.createAbortChannel(), environment)
    state = extension.isRegistered(manager.createAbortChannel(), environment)
    If state.IsPresent And Not state.Value.IsAmbiguous And state.Value.Value Then
        result = &quot;registered &quot; &amp; extension.getIdentifier().Value
    Else
        result = &quot;not registered&quot;
    End If
    GoTo Done
Failed:
    result = &quot;error &quot; &amp; Error$
Done:
    Dim out As Integer
    out = FreeFile
    Open ConvertFromURL(report) For Output As #out
    Print #out, result
    Close #out
    StarDesktop.terminate()
End Sub

Function Env_getInteractionHandler() As Object
    Env_getInteractionHandler = CreateUnoListener(&quot;Handler_&quot;, &quot;com.sun.star.task.XInteractionHandler&quot;)
End Function

Function Env_getProgressHandler() As Object
    Env_getProgressHandler = CreateUnoListener(&quot;Progress_&quot;, &quot;com.sun.star.ucb.XProgressHandler&quot;)
End Function

Sub Handler_handle(request As Object)
    Dim continuation As Object
    For Each continuation In request.getContinuations()
        If HasUnoInterfaces(continuation, &quot;com.sun.star.task.XInteractionApprove&quot;) Then
            continuation.select()
            Exit Sub
        End If
    Next
End Sub

Sub Progress_push(status)
End Sub

Sub Progress_update(status)
End Sub

Sub Progress_pop()
End Sub
</script:module>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    prepared = commands.add_parser("prepare", help="create the conversion profile with the H2Orestart extension")
    prepared.add_argument("--oxt", type=Path, required=True)
    prepared.add_argument("--profile", type=Path)
    convert = commands.add_parser("convert", help="convert one file to PDF, as an upload would")
    convert.add_argument("source", type=Path)
    convert.add_argument("target", type=Path)
    arguments = parser.parse_args()
    if arguments.command == "prepare":
        print(f"prepared {prepare(arguments.oxt, arguments.profile)}")
    else:
        data = arguments.source.read_bytes()
        kind = office_kind(data)
        if kind is None:
            raise SystemExit("not a HWP, HWPX, DOC or DOCX file")
        arguments.target.write_bytes(office_to_pdf(data, kind))
        print(f"{kind} -> {arguments.target}")


if __name__ == "__main__":
    main()
