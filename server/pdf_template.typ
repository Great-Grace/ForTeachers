// Answer sheet page design (docs/product/TYPESETTING_SPEC.md). server/pdf_export.py prepends doc-title.
#let L = 14pt                      // line pitch: 9 pt text frame + 5 pt leading
#let gap = 5pt                     // paragraph spacing = leading, so paragraphs stay on the 14 pt pitch
// Not `accent`: a top-level name shadows the math function of that name, and both formula converters write vectors
// as accent(A B, arrow), which then printed the colour's source text on the page (QA 2027-09 v5, 기하 30).
#let accent-color = rgb("#1F7A6D")
#let tint = rgb("#E9F2F0")         // accent 8%
#let rule-tint = rgb("#A5CAC5")    // accent 40%
#let ink = rgb("#231F20")
#let gray-chip = rgb("#E6E4DF")
#let brand = rgb("#303832")        // the app's brand mark and primary action (docs/product/DESIGN.md)
#let wash = rgb("#F7F6F3")         // the app canvas: the problem panel
#let hair = rgb("#DEDED7")
#let muted = rgb("#64645E")
#let gothic = ("Pretendard", "Noto Sans KR", "Noto Sans CJK KR", "Apple SD Gothic Neo")
// Myeongjo fonts draw ASCII (>, digits) in CJK style: Latin, digits and operators in problem text come from the
// math font, so they match the italic variables and the formulas around them.
#let serif = ((name: "STIX Two Math", covers: "latin-in-cjk"), "NanumMyeongjo", "Noto Serif KR", "Noto Serif CJK KR",
  "AppleMyungjo")
#let page-height = 297mm
#let column-width = 86.5mm
#let margin = (top: 18mm, bottom: 20mm, x: 14mm)

// A zero-height box whose top is the text baseline, for placing a footer line by its baseline.
#let on-baseline(body) = box(text(top-edge: "baseline", bottom-edge: "baseline", tracking: 0pt, body))

// Column rule: only on pages of the two-column body, from the body's first line on page one to the
// bottom margin, or to the end of the text when the last body page uses only its left column.
#let column-rule = context {
  let starts = query(<body-start>)
  let ends = query(<body-end>)
  if starts.len() > 0 and ends.len() > 0 {
    let s = starts.first().location().position()
    let e = ends.first().location().position()
    let p = here().page()
    if p >= s.page and p <= e.page {
      let y0 = if p == s.page { s.y } else { margin.top }
      let y1 = if p == e.page and e.x < 105mm { e.y } else { page-height - margin.bottom }
      if y1 > y0 {
        place(top + left, dx: 105mm, dy: y0,
          line(start: (0pt, 0pt), end: (0pt, y1 - y0), stroke: 0.4pt + rule-tint))
      }
    }
  }
}

// The page carries the teacher's own title and nothing of this program: it is their handout.
// Running head from page 2: the title on the right, over a hairline.
#let running-head = context {
  if here().page() > 1 {
    set text(font: gothic, size: 7pt, fill: muted, tracking: 0pt)
    align(right, doc-title)
    v(-3pt)
    line(length: 100%, stroke: 0.4pt + hair)
  }
}

// Footer: page number on the outer side (odd pages right, even pages left), the title 3 mm inward from it.
#let footer-marks = context {
  let y = page-height - 10mm
  let number = on-baseline(text(font: gothic, size: 9pt, weight: "medium", fill: ink, counter(page).display()))
  let title = on-baseline(text(font: gothic, size: 6.5pt, fill: luma(128), doc-title))
  if calc.odd(here().page()) {
    place(top + right, dx: -margin.x, dy: y, box(title + h(3mm) + number))
  } else {
    place(top + left, dx: margin.x, dy: y, box(number + h(3mm) + title))
  }
}

#set page(paper: "a4", margin: margin, columns: 2, header: running-head, header-ascent: 35%, footer: none,
  background: column-rule + footer-marks)
#set columns(gutter: 9mm)
#set text(font: gothic, size: 9pt, fill: ink, lang: "ko", region: "kr", tracking: -0.02em,
  top-edge: 0.8em, bottom-edge: -0.2em, cjk-latin-spacing: none, hyphenate: false)
// Justified lines absorb slack partly in letter spacing, so a formula that cannot break leaves no wide word gaps.
#set par(leading: gap, spacing: gap, justify: true, first-line-indent: 0pt,
  justification-limits: (tracking: (min: -0.02em, max: 0.04em), spacing: (min: 75%, max: 140%)))
#show math.equation: set text(font: ("STIX Two Math", ..gothic), tracking: 0pt)  // Hangul in formulas: gothic
#show math.equation.where(block: true): set align(left)
#show math.equation.where(block: true): set block(above: 0pt, below: 0pt)
// An inline formula takes its real height, so a line holding a tall fraction grows instead of touching its neighbours.
#show math.equation.where(block: false): set text(top-edge: "bounds", bottom-edge: "bounds")

// First-page head: the date, the title, the edition line and the automatic-check badge, over a brand rule.
#let header(title, meta, date: "", badge: "") = place(top, scope: "parent", float: true, clearance: L,
  block(width: 100%, {
    set par(justify: false)
    align(right, text(size: 7.5pt, fill: muted, tracking: 0pt, date))
    block(above: 4mm, below: 0pt, text(size: 18pt, weight: "bold", tracking: -0.03em, title))
    block(above: 2.2mm, below: 0pt, grid(columns: (1fr, auto), align: (left + bottom, right + bottom),
      text(size: 7.5pt, fill: muted, tracking: 0pt, meta),
      if badge != "" { box(fill: tint, inset: (x: 1.6mm, y: 1mm), radius: 0.6mm,
        text(size: 7pt, weight: "semibold", fill: accent-color, tracking: 0pt, badge)) }))
    block(above: 3mm, below: 0pt, line(length: 100%, stroke: 1.1pt + brand))
  }))

#let dotted-rule = line(length: 100%, stroke: (paint: ink.lighten(40%), thickness: 0.35pt,
  dash: (array: (0.17mm, 0.17mm), phase: 0pt)))

// Problem head: a large number and the points chip. The solution's generated title is not printed.
#let problem-head(number, points, status: "") = block(above: 2.2 * L, below: 0pt, sticky: true, {
  set par(justify: false)
  text(size: 13pt, weight: "bold", fill: accent-color, tracking: -0.02em, number)
  if points != "" {
    h(2mm)
    box(fill: gray-chip, inset: (x: 1mm, y: 0.6mm), radius: 0.4mm, baseline: -0.3mm,
      text(size: 7pt, weight: "semibold", fill: ink, tracking: 0pt, points))
  }
  if status != "" {  // 해설 없음: a problem printed without an explanation (not made, or not approved yet)
    h(1.5mm)
    box(fill: rgb("#FAF1DA"), inset: (x: 1mm, y: 0.6mm), radius: 0.4mm, baseline: -0.3mm,
      text(size: 7pt, weight: "semibold", fill: rgb("#76531B"), tracking: 0pt, status))
  }
})

// The problem sits on the app's canvas tone: body paragraphs in Myeongjo, condition lines in a white box,
// a formula that stands on its own line centred, and the five choices on one row of equal slots.
#let question(body, sticky: true) = block(width: 100%, above: 2mm, below: gap + 0.6 * L, sticky: sticky,
  fill: wash, inset: (x: 2.5mm, y: 2.2mm), radius: 0.6mm, {
    set text(font: serif, size: 9.5pt, fill: ink)
    set par(leading: L - 9.5pt)
    body
  })

#let question-display(body) = block(width: 100%, above: gap + 0.2 * L, below: gap + 0.2 * L, align(center, body))

#let condition(body) = block(width: 100%, above: gap + 0.2 * L, below: gap + 0.2 * L, fill: white,
  stroke: 0.4pt + hair, inset: (x: 2.5mm, y: 1.8mm), radius: 0.4mm, {
    set par(spacing: 3pt)
    body
  })

// Choice numbers are drawn, not taken from a font: circled digits differ in size and weight between fonts.
#let choice-mark(n) = box(width: 3.3mm, height: 3.3mm, radius: 50%, stroke: 0.45pt + muted, baseline: 0.55mm,
  align(center + horizon, text(font: gothic, size: 6.5pt, fill: ink, tracking: 0pt,
    top-edge: "cap-height", bottom-edge: "baseline", str(n))))

#let choices(..items) = block(width: 100%, above: gap + 0.3 * L, below: 0pt, {
  set par(justify: false)
  let n = items.pos().len()
  // Five short choices share one row; a choice too wide for a fifth of the column takes a row of its own.
  context {
    let widest = calc.max(..items.pos().map(it => measure(it).width))
    let cols = if widest < column-width / 5 - 5mm { n } else if widest < column-width / 2 - 5mm { 2 } else { 1 }
    grid(columns: (1fr,) * cols, row-gutter: gap + 0.2 * L, column-gutter: 1mm, align: left + horizon,
      ..items.pos().enumerate().map(((i, it)) => choice-mark(i + 1) + h(1.2mm) + it))
  }
})

// A problem's figures flow as inline boxes, up to three a row (graph choices sit side by side like on the
// original page). Rows can break across columns; the question block before them is sticky, so the first row stays.
#let problem-figures(items) = block(width: 100%, above: gap + 0.3 * L, below: gap + 0.6 * L, {
  set par(justify: false, leading: 2mm)
  align(center, items.map(it => box(inset: (x: 1.5mm, y: 0.5mm), stack(dir: ttb, spacing: 1.2mm,
    image(it.at(0), width: it.at(1), height: it.at(2)),
    if it.at(3) != "" { align(center, text(size: 7.5pt, fill: ink.lighten(20%), tracking: 0pt, it.at(3))) },
  ))).join([ ]))
})

// What the page set beside the question text (a small table or diagram) stays to the right of the text (F7).
#let beside(body, side) = grid(columns: (1fr, auto), column-gutter: 3.5mm, align: (left + top, center + top),
  body, side)

// A problem's data table, typeset as a table: thin rules, the first row shaded as the header (F6).
#let data-table(cols, ..cells) = block(above: gap + 0.3 * L, below: gap + 0.3 * L, breakable: false,
  align(center, table(columns: cols, align: center + horizon, inset: (x: 2mm, y: 1.1mm),
    stroke: 0.5pt + ink.lighten(30%), fill: (_, row) => if row == 0 { ink.lighten(93%) },
    ..cells.pos().map(cell => text(size: 8.5pt, tracking: 0pt, cell)))))

#let inline-label(body, color: accent-color) = text(weight: "semibold", fill: color, body) + h(1em)

#let step-title(number, body) = block(above: gap + 0.3 * L, below: gap, sticky: true, {
  text(size: 8.5pt, weight: "semibold", fill: accent-color, tracking: 0pt, number + ".")
  h(1.5mm)
  text(weight: "medium", body)
})

// A display formula wider than the column is scaled down to fit instead of running past the column rule.
#let fit-width(body) = layout(size => {
  let w = measure(body).width
  if w > size.width { scale(x: size.width / w * 100%, y: size.width / w * 100%, reflow: true, body) } else { body }
})

#let display-math(body, sticky: false) = block(width: 100%, above: gap + 0.3 * L, below: gap + 0.3 * L,
  sticky: sticky, fit-width(body))

#let chip(body, fill: tint, color: accent-color) = box(fill: fill, height: 3.4mm, inset: (x: 1mm),
  align(horizon, text(size: 8.5pt, weight: "bold", fill: color, tracking: 0pt,
    top-edge: "cap-height", bottom-edge: "baseline", body)))

// Caution: chip and text, no box. Check: accent rule on the left. Teacher note: grey box with a grey chip.
#let callout(chip-label, body, kind: "mistake", sticky: false) = {
  let content = {
    if kind == "teacher" { chip(chip-label, fill: gray-chip, color: ink) } else { chip(chip-label) }
    parbreak()
    body
  }
  if kind == "teacher" {
    // The box follows its problem and may continue in the next column. Unbreakable, a box too tall for what was
    // left of the column moved whole to the top of the next one, away from its problem (QA 2026-11-08). The chip
    // keeps with the first lines of the body.
    block(width: 100%, breakable: true, sticky: sticky, above: gap + 0.5 * L, below: gap + 0.5 * L,
      inset: (y: 2.5mm, x: 3mm), fill: rgb("#F4F4F2"), {
        block(sticky: true, chip(chip-label, fill: gray-chip, color: ink))
        body
      })
  } else if kind == "check" {
    block(width: 100%, breakable: false, sticky: sticky, above: gap + 0.25 * L, below: gap + 0.25 * L,
      inset: (left: 2.5mm, y: 0.6mm), stroke: (left: 0.6pt + accent-color), content)
  } else {
    block(width: 100%, breakable: false, sticky: sticky, above: gap + 0.25 * L, below: gap + 0.25 * L, content)
  }
}

#let answer-icon = box(width: 3mm, height: 3mm, radius: 0.4mm, fill: rgb("#4A4A4A"), baseline: 0pt,
  align(center + horizon, text(size: 7pt, weight: "bold", fill: white, tracking: 0pt,
    top-edge: "cap-height", bottom-edge: "baseline", [답])))

#let answer(body) = block(width: 100%, breakable: false, above: gap, align(right, answer-icon + h(1mm) + body))

// Quick answers at the end of the body, in the column: 5 pairs per row. An answer wider than its slot takes as many
// following slots as it needs (a pair that no longer fits in the row starts the next row), so answers never wrap;
// only an answer wider than a whole row drops to 7.5 pt and wraps.
#let quick-answers(pairs, breakable: false) = {
  block(above: 2.2 * L, below: gap + 0.2 * L, sticky: true, text(size: 10pt, weight: "bold", tracking: 0pt,
    [빠른 정답]))
  let slot = column-width / 5
  let number-width = slot * 0.32
  let answer-width = slot - number-width
  let pad = 1.2mm  // clear space on each side of an answer, so it never touches the next number
  let strut = box(width: 0pt, height: 2.4mm, baseline: 0.35mm)
  context block(width: 100%, breakable: breakable, {
    set text(tracking: 0pt, top-edge: "cap-height", bottom-edge: "baseline")
    set par(justify: false, leading: 2pt)
    let cells = ()
    let used = 0  // slots used in the current row
    for (number, value) in pairs {
      if number == "" {  // a subject's name (수능 electives) opens a row of its own
        if used > 0 { cells.push(table.cell(colspan: (5 - used) * 2, [])) }
        used = 0
        cells.push(table.cell(colspan: 10, inset: (left: 0.5mm, right: 0pt, y: 0.6mm),
          strut + text(size: 8pt, weight: "bold", value)))
        continue
      }
      // 1 mm of slack: an answer measured within 0.4 pt of its slot still wrapped ("(3, 3.5)", 2026-10-19).
      let natural = measure(text(size: 8.5pt, value)).width + 2 * pad + 1mm
      let slots = calc.min(5, 1 + calc.ceil(calc.max(0, (natural - answer-width) / slot)))
      let size = if natural > answer-width + 4 * slot { 7.5pt } else { 8.5pt }
      if used + slots > 5 {
        cells.push(table.cell(colspan: (5 - used) * 2, []))
        used = 0
      }
      used = calc.rem(used + slots, 5)
      cells.push(table.cell(inset: (left: 0.5mm, right: 0pt, y: 0.6mm),
        strut + text(size: 8pt, weight: "bold", fill: accent-color, number)))
      cells.push(table.cell(colspan: 2 * slots - 1, inset: (left: 0pt, right: 2 * pad, y: 0.6mm),
        strut + text(size: size, value)))
    }
    table(
      columns: (number-width, answer-width) * 5,
      inset: (y: 0.6mm),
      align: left + horizon,
      fill: (x, y) => if calc.odd(y) { tint } else { none },
      stroke: (x: none, y: 0.35pt + ink),
      ..cells,
    )
  })
}
