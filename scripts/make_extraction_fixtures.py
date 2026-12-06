"""Regenerate the upload-extraction fixtures from public cases (server/tests/testdata).

Usage: server/.venv/bin/python scripts/make_extraction_fixtures.py

The two-column papers go through the student-edition PDF exporter (server/pdf_export.py); problems are unsolved,
so the exporter prints them as a paper to solve. Choice values are drawn from public answer oracles only.
Same content as experiments/live_eval/cases.json; nothing from references/.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT)]

from server.models import Problem, Worksheet
from server.pdf_export import build_pdf, font_paths, string

CASES = ROOT / "experiments/live_eval/cases.json"
OUT = ROOT / "server/tests/testdata"
CHOICES = ["10", "1", "6", "36", "70"]
SPARSE_TITLE = "마지막 문항이 오른쪽 열에만 있는 평가"
SPARSE_IDS = ["lin-E", "quad-E", "ineq-E", "vtx-E", "sph-M", "mid-M"]
MULTI_PAGE_TITLE = "다쪽 단원 평가"
MULTI_PAGE_IDS = ["lin-E", "lin-M", "lin-H", "quad-E", "quad-M", "quad-H", "ineq-E", "ineq-M", "ineq-H",
                  "vtx-E", "vtx-M", "vtx-H", "dist-E", "dist-M", "dist-H", "mid-E", "mid-M", "mid-H",
                  "pyth-E", "pyth-M"]
OFFSET_TITLE = "후반부 단원 평가"
OFFSET_IDS = ["pyth-M", "pyth-H", "sim-E", "sim-M", "sim-H", "prism-E", "prism-M", "prism-H"]
FIXTURES = [
    ("two_column_short.pdf", "중간고사 대비 단원 평가", True,
     ["ps-M2", "ps-M1", "sim-E", "sim-M", "sim-H", "mid-H2", "pyth-M", "prism-H"]),
    ("two_column_choices.pdf", "객관식 단원 평가", True,
     ["ps-H1", "com-H1", "com-M2", "com-H2", "dist-M", "mid-M", "quad-M", "com-E1"]),
    ("two_column_long.pdf", "서술형 긴 문장 평가", True,
     ["ps-H2", "mid-H1", "com-H2", "com-M2", "com-H1", "ps-M1", "geo-H2", "mid-H2"]),
    ("single_column.pdf", "단일 단 평가", False,
     ["lin-E", "quad-E", "ineq-E", "dist-E"]),
]


def sheet(title: str, problems: list[Problem]) -> Worksheet:
    return Worksheet(id="fixture", title=title, revision=1, frame="standard", updatedAt="2026-01-01T00:00:00Z",
                     problems=problems)


def single_column(title: str, problems: list[Problem]) -> bytes:
    import typst

    lines = "\n\n".join(f"#text({string(p.number + '. ' + p.text)})" for p in problems)
    source = ('#set page(paper: "a4", margin: 15mm)\n#set text(font: "Pretendard", size: 10pt)\n'
              f"#block[#text(size: 14pt, weight: \"bold\")[{title}]]\n\n{lines}\n")
    return typst.compile(source.encode(), font_paths=font_paths())


def sparse_right_column(title: str, problems: list[Problem]) -> bytes:
    import typst

    head = ('#set page(paper: "a4", margin: 15mm, columns: 2)\n#set columns(gutter: 9mm)\n'
            '#set text(font: "Pretendard", size: 10pt)\n'
            f'#block[#text(size: 14pt, weight: "bold")[{title}]]\n\n')
    left = "\n\n".join(f"#text({string(p.number + '. ' + p.text)})\n\n#v(3cm)" for p in problems[:-1])
    right = f"#colbreak()\n#text({string(problems[-1].number + '. ' + problems[-1].text)})"
    return typst.compile((head + left + "\n\n" + right).encode(), font_paths=font_paths())


def attack_pdf(body: str) -> bytes:
    import typst

    source = ('#set page(paper: "a4", margin: 15mm)\n#set text(font: "Pretendard", size: 10pt)\n'
              f'{body}\n')
    return typst.compile(source.encode(), font_paths=font_paths())


def attack_two_columns(left: list[tuple[int, str]], right: list[tuple[int, str]]) -> bytes:
    import typst

    head = ('#set page(paper: "a4", margin: 15mm, columns: 2)\n#set columns(gutter: 9mm)\n'
            '#set text(font: "Pretendard", size: 10pt)\n')
    left_md = "\n\n".join(f"{number}. {text}\n\n#v(2cm)" for number, text in left)
    right_md = "\n\n".join(f"{number}. {text}\n\n#v(2cm)" for number, text in right)
    return typst.compile((head + left_md + "\n\n#colbreak()\n" + right_md).encode(), font_paths=font_paths())


def attack_stream(problems: list[tuple[int, str]]) -> bytes:
    return ("\n".join(f"{number}. {text}" for number, text in problems) + "\n").encode()


def write_exporter_fixtures(cases: dict[str, dict], manifest: dict) -> None:
    """The student-edition exporter's own bare heads: one paper that runs onto a second page, and one numbered
    from the middle of an exam (21-28). 8681af1 seeded the head sequence at 1 on every page, so the first lost
    page 2 and the second collapsed into one problem."""
    import io

    from pypdf import PdfReader
    for name, title, ids, first, single_column_pages in (
            ("exporter_two_page_20.pdf", MULTI_PAGE_TITLE, MULTI_PAGE_IDS, 1, [2]),
            ("exporter_from21.pdf", OFFSET_TITLE, OFFSET_IDS, 21, [])):
        numbers = list(range(first, first + len(ids)))
        problems = [Problem(id=f"{name}-{number}", number=str(number), text=cases[case_id]["text"],
                            confirmed=False, page=1) for number, case_id in zip(numbers, ids)]
        data = build_pdf(sheet(title, problems), "student", preview=True)
        (OUT / name).write_bytes(data)
        pages = len(PdfReader(io.BytesIO(data)).pages)
        manifest["fixtures"].append({
            "file": name, "title": title, "columns": 2, "gutter": 0.5, "pages": pages,
            "single_column_pages": single_column_pages,
            "numbers": [str(number) for number in numbers],
            "problems": [{"case": case_id, "text": cases[case_id]["text"]}
                         for case_id in ids],
        })
        print(f"{name}: {len(problems)} problems on {pages} pages, {len(data)} bytes")


def write_attacks(cases: dict[str, dict], manifest: dict) -> None:
    two_column_left = [(1, cases["lin-E"]["text"]), (2, cases["quad-E"]["text"]),
                       (3, cases["ineq-E"]["text"]), (4, cases["vtx-E"]["text"]),
                       (5, cases["dist-E"]["text"])]
    short = (6, cases["sph-M"]["text"])
    mirror_right = [(number + 1, text) for number, text in two_column_left]
    answer_text = (f'1. {cases["quad-E"]["text"]}\n3 × 4 =\n2\n2. {cases["ineq-E"]["text"]}\n'
                   f'3. {cases["lin-E"]["text"]}\n')
    table_text = (f'1. {cases["ps-M1"]["text"]}\n순위\n2\n3\n4\n2. {cases["quad-E"]["text"]}\n'
                  f'3. {cases["lin-E"]["text"]}\n')
    figure_text = (f'1. {cases["sim-E"]["text"]}\n2\n3\n4\n2. {cases["quad-E"]["text"]}\n'
                   f'3. {cases["lin-E"]["text"]}\n')
    attacks = [
        ("attack_answer_line_before_head.txt", answer_text.encode(), "text", 1, 3,
         "a bare answer line 2 continues problem 1's number and must not head a problem"),
        ("attack_answer_line_before_head.pdf",
         attack_pdf(f'1. {cases["quad-E"]["text"]}\n\n3 × 4 =\n\n2\n\n2. {cases["ineq-E"]["text"]}\n\n'
                    f'3. {cases["lin-E"]["text"]}'), "pdf", 1, 3,
         "the same bare answer line 2 in a PDF keeps its problem"),
        ("attack_number_table.txt", table_text.encode(), "text", 1, 3,
         "a vertical table of 2, 3, 4 inside problem 1 stays in its problem"),
        ("attack_number_table.pdf",
         attack_pdf(f'1. {cases["ps-M1"]["text"]}\n\n#table(columns: 1, [순위], [2], [3], [4])\n\n'
                    f'2. {cases["quad-E"]["text"]}\n\n3. {cases["lin-E"]["text"]}'), "pdf", 1, 3,
         "a one-cell-wide table of consecutive numbers is not a run of problem heads"),
        ("attack_figure_digits.txt", figure_text.encode(), "text", 1, 3,
         "figure digits 2, 3, 4 stay in their problem"),
        ("attack_figure_digits.pdf",
         attack_pdf(f'1. {cases["sim-E"]["text"]}\n\n#text(size: 13pt, weight: "bold")[2]\n\n'
                    '#text(size: 13pt, weight: "bold")[3]\n\n#text(size: 13pt, weight: "bold")[4]\n\n'
                    f'2. {cases["quad-E"]["text"]}\n\n3. {cases["lin-E"]["text"]}'), "pdf", 1, 3,
         "large bold figure digits at the left edge are not heads without the exporter's accent head"),
        ("attack_right_one_line_column.txt",
         attack_stream([*two_column_left, short]), "text", 1, 6,
         "the right column's one-line problem 6 is read after the five left problems"),
        ("attack_right_one_line_column.pdf",
         attack_two_columns(two_column_left, [short]), "pdf", 2, 6,
         "a right column holding one one-line problem is still a column"),
        ("attack_left_one_line_column.txt",
         attack_stream([(1, short[1]), *mirror_right]),
         "text", 1, 6, "the mirror: the left column's one-line problem 1 does not swallow problem 2"),
        ("attack_left_one_line_column.pdf",
         attack_two_columns([(1, short[1])], mirror_right), "pdf", 2, 6,
         "a left column holding one one-line problem is still a column"),
    ]
    manifest["attacks"] = []
    for name, data, kind, columns, expected, note in attacks:
        (OUT / name).write_bytes(data)
        manifest["attacks"].append({"file": name, "kind": kind, "columns": columns,
                                    "gutter": 0.5 if columns == 2 else 1.0,
                                    "expected": expected, "note": note})
        print(f"{name}: {expected} problems, {len(data)} bytes")


def main() -> None:
    cases = {c["id"]: c for c in json.loads(CASES.read_text(encoding="utf-8"))}
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = {
        "source": "experiments/live_eval/cases.json (public cases)",
        "choices": CHOICES,
        "known_limits": [
            ("two-column fixtures: the running-head date above the right column is appended to the last "
             "problem of the left column, and the footer is appended to the last problem. In "
             "two_column_choices.pdf problem 6 also continues from the bottom of the left column into the "
             "right column; its single crop covers only the left-column part.")
        ],
        "fixtures": [],
    }
    for name, title, two_columns, ids in FIXTURES:
        assert 6 <= len(ids) <= 8 or not two_columns, name
        problems, entries = [], []
        for index, case_id in enumerate(ids, 1):
            text = cases[case_id]["text"]
            choices = CHOICES if (two_columns and "choices" in name) else None
            printed = text + ("\n" + " ".join(f"{mark}{value}" for mark, value in zip("①②③④⑤", choices))
                              if choices else "")
            problems.append(Problem(id=f"{name}-{index}", number=str(index), text=printed, confirmed=False, page=1))
            entries.append({"case": case_id, "text": text, **({"choices": choices} if choices else {})})
        data = (build_pdf(sheet(title, problems), "student", preview=True) if two_columns
                else single_column(title, problems))
        (OUT / name).write_bytes(data)
        manifest["fixtures"].append({"file": name, "title": title, "columns": 2 if two_columns else 1,
                                     "gutter": 0.5 if two_columns else 1.0, "problems": entries})
        print(f"{name}: {len(ids)} problems, {len(data)} bytes")
    problems, entries = [], []
    for index, case_id in enumerate(SPARSE_IDS, 1):
        text = cases[case_id]["text"]
        problems.append(Problem(id=f"sparse-{index}", number=str(index), text=text, confirmed=False, page=1))
        entries.append({"case": case_id, "text": text})
    data = sparse_right_column(SPARSE_TITLE, problems)
    (OUT / "two_column_sparse_right.pdf").write_bytes(data)
    manifest["fixtures"].append({"file": "two_column_sparse_right.pdf", "title": SPARSE_TITLE, "columns": 2,
                                 "gutter": 0.5, "problems": entries})
    print(f"two_column_sparse_right.pdf: {len(problems)} problems, {len(data)} bytes")
    write_exporter_fixtures(cases, manifest)
    write_attacks(cases, manifest)
    (OUT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
