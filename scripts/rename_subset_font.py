"""Renames a Pretendard subset so it no longer carries the Reserved Font Name (OFL 1.1, condition 3).

Usage: rename_subset_font.py <font.woff2>... (rewritten in place)
The copyright (name ID 0), trademark (7), designer credit (9) and licence (13/14) records stay as they are.
"""

import sys

from fontTools.ttLib import TTFont

FAMILY = "FT Sans Subset"
POSTSCRIPT = "FTSansSubset"
RENAMED_IDS = {1, 3, 4, 6, 16, 17, 18, 21, 22}


def rename(path: str) -> None:
    font = TTFont(path)
    for record in font["name"].names:
        if record.nameID not in RENAMED_IDS:
            continue
        text = record.toUnicode()
        replaced = text.replace("Pretendard-", f"{POSTSCRIPT}-") if record.nameID == 6 else text
        replaced = replaced.replace("Pretendard", POSTSCRIPT if record.nameID in {3, 6} else FAMILY)
        if replaced != text:
            record.string = replaced
    cff = font["CFF "].cff
    old = cff.fontNames[0]
    top = cff[old]
    new = old.replace("Pretendard", POSTSCRIPT)
    cff.fontNames[0] = new
    top.FullName = top.FullName.replace("Pretendard", FAMILY)
    top.FamilyName = top.FamilyName.replace("Pretendard", FAMILY)
    for record in font["name"].names:
        if record.nameID in RENAMED_IDS and "Pretendard" in record.toUnicode():
            raise SystemExit(f"{path}: name ID {record.nameID} still says {record.toUnicode()!r}")
    font.save(path)


if __name__ == "__main__":
    for argument in sys.argv[1:]:
        rename(argument)
