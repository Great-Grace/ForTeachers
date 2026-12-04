"""Plain text from an HWP 5 file. Equation objects are put back in place as ⟦script⟧ (Hancom equation script)."""
import struct, sys, zlib
import olefile

EQ = ""  # placeholder for an inline equation control

def para_text(data: bytes) -> str:
    out, i = [], 0
    while i + 1 < len(data):
        ch = struct.unpack_from("<H", data, i)[0]
        if ch in (1, 2, 3, 11, 12, 14, 15, 16, 17, 18, 21, 22, 23, 4, 5, 6, 7, 8, 19, 20, 9):
            ctrl = data[i + 2:i + 6][::-1].decode("latin-1")
            if ch == 9:
                out.append("\t")
            elif ch == 11 and ctrl == "eqed":
                out.append(EQ)
            i += 16; continue
        if ch in (10, 13): out.append("\n")
        elif ch == 24: out.append("-")
        elif ch == 30 or ch == 31: out.append(" ")
        elif ch >= 32: out.append(chr(ch))
        i += 2
    return "".join(out)

ole = olefile.OleFileIO(sys.argv[1])
header = ole.openstream("FileHeader").read()
compressed = bool(struct.unpack_from("<I", header, 36)[0] & 1)
sections = sorted((s for s in ole.listdir() if s[0] == "BodyText"), key=lambda s: int(s[1][7:]))
paras: list[str] = []
for section in sections:
    raw = ole.openstream(section).read()
    if compressed:
        raw = zlib.decompress(raw, -15)
    i = 0
    while i < len(raw):
        head = struct.unpack_from("<I", raw, i)[0]; i += 4
        tag, size = head & 0x3FF, head >> 20
        if size == 0xFFF:
            size = struct.unpack_from("<I", raw, i)[0]; i += 4
        body = raw[i:i + size]
        if tag == 67:
            paras.append(para_text(body).rstrip("\n"))
        elif tag == 88:  # HWPTAG_EQEDIT: attr(4) len(2) script(WCHAR*len)
            n = struct.unpack_from("<H", body, 4)[0]
            script = body[6:6 + 2 * n].decode("utf-16-le", "replace").strip()
            for k in range(len(paras) - 1, max(-1, len(paras) - 40), -1):
                if EQ in paras[k]:
                    paras[k] = paras[k].replace(EQ, f"⟦{script}⟧", 1); break
        i += size
text = "\n".join(p.replace(EQ, "⟦?⟧") for p in paras) + "\n"
sys.stdout.write(text.encode("utf-8", "replace").decode())
