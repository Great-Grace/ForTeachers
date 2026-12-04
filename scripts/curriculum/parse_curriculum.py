"""Structure the 2022 math curriculum text: course -> area -> unit -> standards with notes and area considerations."""
import json, re, sys
lines = open(sys.argv[1], encoding="utf-8").read().split("\n")
CODE = re.compile(r"^\[(\d+[가-힣]+(?:[0-9ⅠⅡ]-)?)(\d{2})-(\d{2})\]\s*(.*)$")
AREA = re.compile(r"^\((\d+)\)\s*(.+?)\s*$")
standards, areas = {}, {}
mode, area_key, unit, course_prefix, note_code = None, None, None, None, None
for raw in lines:
    line = raw.strip()
    if not line:
        continue
    if line.startswith("나. 성취기준") or line.startswith("[중학교"):
        mode, area_key = "std", None; continue
    if re.match(r"^\d\. 교수", line) or line.startswith("가. 내용 체계"):
        mode = None; continue
    if mode is None:
        continue
    if line.startswith("(가) 성취기준 해설"):
        mode, note_code = "expl", None; continue
    if line.startswith("(나) 성취기준 적용"):
        mode = "consider"; continue
    m = AREA.match(line)
    if m and not CODE.match(line) and len(line) < 40:
        mode, unit = "std", None
        area_key = m.group(2)
        pending_area = (m.group(1), m.group(2))
        continue
    m = CODE.match(line)
    if m:
        prefix, area_no, idx, text = m.groups()
        prefix = prefix.rstrip("-")
        code = f"[{m.group(1)}{area_no}-{idx}]"
        if mode == "std":
            key = (prefix, area_no)
            areas.setdefault(f"{prefix}{area_no}", {"prefix": prefix, "area_no": area_no, "area": area_key, "considerations": []})
            standards[code] = {"code": code, "prefix": prefix, "area_no": area_no, "area": area_key, "unit": unit,
                               "text": text.strip(), "notes": []}
        elif mode == "expl" and code in standards:
            standards[code]["notes"].append(text.strip()); note_code = code
        elif mode == "consider":
            last = list(areas.values())[-1]; last["considerations"].append(line)
        continue
    if mode == "std":
        unit = re.sub(r"^[^가-힣A-Za-z0-9(]+", "", line).strip()
    elif mode == "expl" and note_code:
        standards[note_code]["notes"].append(line)  # continuation of the previous note
    elif mode == "consider" and areas:
        list(areas.values())[-1]["considerations"].append(line)
json.dump({"standards": list(standards.values()), "areas": list(areas.values())}, sys.stdout, ensure_ascii=False, indent=1)
