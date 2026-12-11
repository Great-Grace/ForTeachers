# ForTeachers Design System v2

Updated: 2026-11-01 (use-case pass, section 11). v2 dated 2026-10-27; supersedes v1
(2026-10-13). Browser-first worksheet workspace.

> 2026-12: ForTeachers is now a single-user program on the teacher's own computer
> (ADR-015). There is no landing page, sign-in, sign-up or password; the dashboard opens
> straight into the workspace. Sections 1 to 9 are the contract for what remains. Sections
> 10 to 18 are dated audit records: they still name auth and landing screens that existed
> then, and their capture files were never part of this repository.

## v3: the workbench (2026-12-09)

The dashboard is a workbench that sits beside the teacher's terminal or agent, often in a side pane 600-900px wide,
not a web service. v3 changes the shell and the tokens; everything else in this document still holds. Where a value
below differs from `src/styles/tokens.css`, the file is the contract.

- **Density.** Text steps 11/12/13/15/17/20/24/30px (compact phones one step up; v3.1 and v3.2 below). Rows, buttons and fields are 32px
  under a fine pointer (`--target`), 44px under `(pointer: coarse)`; the top bar is 44px. Radii 4/6/8/12px. Panels use
  16px padding, not 20-24.
- **Surfaces.** Cooler neutrals (`--bg-canvas #F2F2EF`, dark `#101211`), 1px borders instead of shadows; popovers keep
  a light shadow over their border. Same green-ink accent.
- **Shell.** The sidebar stays from 720px (188px wide up to 1023px, 232px above); only below 720px is it a drawer. The
  selected worksheet is marked by a 2px accent edge. Steps are tabs on the header's bottom edge, the open one underlined
  (JupyterLab's active tab, an editor's view switcher). Ids, addresses and commands are set in the monospace face (counts beside Korean are not; v3.2).
- **Status bar.** One 26px line under the whole shell (VS Code's status bar): server address, who answers the model
  work with how many requests are answered and waiting, the running job with a meter, and the version. Not connected
  is a warning-coloured button that opens the connection help upward. The top bar shows the agent only when it is
  missing.
- **Start view.** Under the upload well, the same work as terminal commands (`./ft list`, `new`, `make`, `export`).
- **Terminal (`./ft`).** On a terminal only (not under `NO_COLOR` or `TERM=dumb`, always under `FORCE_COLOR`): aligned
  tables with a dim underlined header (`list`, `versions`), ✓/✗/! marks (`doctor`, the worker log), a one-line
  spinner on stderr for `job --wait`, and the next command in grey. A pipe or file gets the old plain lines, which is
  what agents read. `agent/term.py` holds the rules.

References: OpenHands' web UI (borders over shadows, small type steps), bolt.diy's workbench header, VS Code's status
bar and welcome-view guidelines, JupyterLab's active tab, GitHub CLI's table printer, no-color.org and clig.dev.

## v3.1: polish pass (2026-12-11)

Same workbench, same copy and controls; the tokens and the rhythm were tightened after a capture pass at 1440x900,
900x800 and 390x844 in both themes. `src/styles/tokens.css` is the contract; what changed and the rule behind it:

- **Type.** Steps are 11/12/13/15/17/20/24/30px (touch phones 12/13/14/16/18/20/22/26). `--text-lg` moved off the
  body size (16 beside 15 gave section titles no step; on a phone both were 16). The first-run heading alone uses
  `--text-2xl`; stage headings (`문항 확인`, `해설지 양식`) use `--text-xl`; headings inside a stage use `--text-lg`. A
  `.field-hint` is `--text-meta` wherever it sits (the count under 새 항목 used to inherit the 15px body).
- **Radii.** 4/6/8/12px (`xs` badges and chips, `sm` buttons, fields and rows, `md` cards and panels, `lg` the paper,
  the first-run cards, dialogs).
- **Edges.** Three line tokens, one job each: `--line` (hairlines and resting cards), `--line-control` (buttons,
  radio cards, empty slots: the label or the radio inside names the control, so the edge stays at about 1.7:1 light,
  1.9:1 dark) and `--line-strong` (fields, checkboxes, radios: 3:1). A secondary button's edge steps up to
  `--line-strong` on hover. `--accent-edge` is the edge of a selected card: the wash's own tone one step deeper, so
  the selected card is never lighter than its neighbours. Selection is still the wash plus the label and check.
- **Elevation.** `--shadow-control` (a 1px hairline shadow) sits under buttons and pressable cards (tiles, frame
  cards, the paper); it is the only shadow at rest. `--elev-2` got a tighter two-layer shadow for menus.
- **Focus.** Everything keeps the 2px `--focus` outline at 2px offset. A text field shows it on its own edge
  (`outline-offset: -1px`) with a 4px `--focus-halo`, instead of a second box floating outside the field.
- **Dark.** `--line #323733`, `--bg-sunken #212523`, `--bg-raised #252927`: the paper's edge, block rules and
  cards were close to invisible at `#2C302D` on `#171918`. Text pairs stay at or above 4.5:1 (lowest: `--ink-3` on
  `--bg-raised`, 5.1:1; light `--ink-3` on `--bg-sunken`, 4.9:1).
- **Hover.** Controls paint `--bg-hover`, never a surface token directly. On the page it is `--bg-sunken`; a raised
  surface (menu, BlockAssist, agent popover, dialog, toast, 판본 기록, the phone drawer) sets it to
  `--bg-raised-hover` (light `#EDEDE9`, dark `#2D322F`). Dark's sunken tone is darker than a raised surface
  (1.05:1), so a hovered menu row, quick chip or drawer row did not change; the raised tone is 1.13:1 on
  `--bg-raised`, the lightest step that keeps `--ink-3` on it at 4.5:1. A new raised surface sets `--bg-hover` in
  the same rule as its `--bg-raised` background. (v3.2 moved both hover tones one step further; values below.)
- **Raised edge (dark).** `--elev-2`'s 1px ring is `--line-control` in dark (1.6:1 on `--bg-raised`; `--line` was
  1.2:1 and a menu merged with the sunken box under it). Light keeps `--line`, where the shadow carries the edge.
- **Selected card (light).** `--accent-edge` is `#A9C7B2` (1.8:1 on white): `#BFD5C6` was 1.55:1, fainter than the
  1.7:1 `--line-control` of the unselected cards beside it.
- **Invalid field in focus.** The ring and the halo take the error colour (`--danger`, `--danger-halo`) while the
  field is `aria-invalid`: the focus ring sits on the field's edge, so the green ring used to replace the red one
  as soon as the teacher started typing the fix.
- **Chips.** BlockAssist's quick instructions (`.quick-btn`) are buttons: `--line-control` edge, `--shadow-control`,
  edge to `--line-strong` on hover; no shadow when disabled.
- **Mono face.** Only numbers take `--font-mono`. In a sidebar row, and in the phone start view's 내 해설지 list, the
  count does and the time (`방금 전`) does not: a monospace space is a full cell and read as two spaces between
  Korean words. (v3.2: a count beside Korean leaves the mono face too.)
- **Phone sheets.** A `<dialog>` laid out as a bottom sheet or a drawer resets `max-inline-size` (the browser's
  default, `100% - 2em - 6px`, leaves a strip of the page beside it): 판본 기록 and the save-conflict dialog.
- **One left edge.** `--page-gutter` (24px, 16px below 1024px) is the inline padding of the top bar, the step tabs
  and every page body, so the worksheet title, the first tab's number and the page heading start on the same
  pixel. Form pages (해설지 양식, 내 해설 스타일) start at the gutter too; only the start views are centred.
- **Sticky stack.** `--chrome-block` is the header's exact height (top bar + step row + 1px rule). What sticks under
  it (document toolbar, job card, rails) sits flush: there used to be a 7px band where scrolled text showed through.
- **Quiet buttons.** A text-only quiet button on a filled panel or inside a card reads as bold text, so there it
  takes the outline button's edge: the source row's 다른 파일로 바꾸기, the well's 문제를 직접 입력할게요 / 예제 문제지로
  해 볼게요, 이 방법은 피하고 싶어요, 승인 취소, 모든 방법 보기, the first-run 내 해설 스타일 열기. Quiet buttons with
  an icon or in a toolbar stay bare.
- **Panels.** Large grey slabs became ruled panels on `--bg-canvas` with a `--line` edge: the source file row, the
  review panel (`내보내기 전에 확인해 주세요`), 풀이 방향 and the figure section (panels that hold fields), the source
  pane's heading, the first-run style card (the accent
  stays on its icon chip). `--bg-sunken` is kept for what is quoted content: the problem statement, the answer box,
  the teacher memo.
- **Pages.** Problem tiles are 132px tall at least (180px left a 100px blank under a one-line problem; no minimum
  on a phone) in 300px columns. A step's way forward sits on a rule (`.stage-footer`). The editor paper drops to
  24px padding below 1200px so a side pane keeps its line length. 내 해설 스타일 sections are 32px either side of
  their rule (was 48px) and an empty list is a dashed slot the width of its field. The first-run sample lists its
  problems as a ruled list with mono numbers; the upload icon sits on a paper chip.
- **Not changed.** Copy, control names, `aria-label`s, targets (32px fine pointer, 44px touch), the status bar, the
  phone drawer, the PDF frame (its dark band is the browser's own viewer).

## v3.2: finish pass (2026-12-11)

A second capture pass over every screen and state (first run, upload, 문항 확인 전체/하나씩, 양식, 만드는 중, failures,
figure lock, 20 problems, export menu, PDF preview, 판본 기록, save conflict, 내 해설 스타일 with a proposal, phone
drawer) at 1440x900, 900x800 and 390x844 in both themes. Copy, control names and `aria-label`s are unchanged.

- **Hover tones.** `--bg-hover` is its own tone, one step past `--bg-sunken`: light `#E7E7E2` (1.24:1 on paper,
  1.11:1 on the canvas sidebar, where the sunken tone was 1.05:1 and a hovered row did not show), dark `#272B29`
  (1.23:1 on `--bg-surface`). `--bg-raised-hover` is light `#E7E7E2`, dark `#343A36` (1.27:1 on `--bg-raised`; was
  1.13:1). Dark `--ink-3` is `#9EA39B` so tertiary text on a hovered raised row stays at 4.5:1 (4.53; 6.9:1 on
  `--bg-surface`). Light `--ink-3` on `--bg-hover` is 4.6:1. The problem tiles on 문항 확인 and the frame cards on 해설지
  양식 take `--bg-hover` too; they painted `--bg-canvas`, which in dark is darker than the surface (1.065:1).
- **Mono face.** `--font-mono` is for Latin strings a teacher could type or copy: the server address, a command, the
  version, formula source, a bare step number. A count beside Korean stays in the sans face with tabular figures:
  `답하는 중 0 · 대기 0` and `해설 2/3문항` in the status bar, `0 / 4 확인` and `1쪽 읽기 전` on 문항 확인, `1쪽` in the
  source row, `4문항` in the sidebar and the phone list. The mono face has no Hangul, so those words fell back to
  another font and their spaces were a full cell wide.
- **Problem rail.** Rows never shrink (`flex: none`); the rail scrolls. With more problems than fit (20 at 900px
  tall) rows used to be squeezed to 36px with badges over the next row's text. From 681 to 960px, where the rail is
  140px wide, the text line clamps at two lines instead of one (`일차방정식…` on every row said nothing). Its maximum
  height leaves out the status bar too: a stuck rail ended at 884px in a 900px window, 10px under the bar's top edge
  (874px); it now ends 16px above it. UC-E02 checks every row against its content and the window against scrolling.
- **Scroll owner.** `.workspace-main` is `position: relative`, so the visually hidden headings inside it are laid out
  in the scroller. They used to be positioned against the window, which made the window itself scrollable (1109px of
  document in a 900px window on 내 해설 스타일): a wheel turn over the sidebar or a `scrollIntoView` slid the whole
  shell up and left a blank band under the status bar.
- **Quiet buttons on cards** (extends v3.1). The job card's 작업 중단, 만들지 못한 문항 보기/접기 and each 열기, a style
  proposal's 넘기기, the conflict dialog's 나중에 정할게요 and a quiet button inside a notice (the frame step's 그림
  조건 확인으로) take the outline edge: they sat on a card or a wash as bare bold text.
- **Job card, missed list.** The list starts under the title's text like the sentence above it, and number, badge
  and 열기 are columns (subgrid): badges differ in width, so each 열기 used to start at a different x.
- **Style proposal.** A ruled panel (`--bg-canvas`, `--line` edge) like the other cards that hold actions, not a
  grey slab; its title is `--text-md`.
- **Save-conflict dialog.** With the comparison open there is one action row, in the order it is read and tabbed:
  나중에 정할게요 (내 편집본 유지) at the start, the two choices at the end. It was a third row under them at the
  opposite edge. On a phone the way out takes its own row and the two choices sit side by side at the bottom edge.
  Before the comparison, 최신 저장본과 비교 stays first (it takes the dialog's first focus) with the way out beside it.
- **Review panel.** The figure lock's sentence and 그림 조건 확인으로 are 8px apart (they touched).
- **Toast.** It floats above the status bar (`--statusbar-height` + 16px from the bottom, 12px on a phone). At 24px
  it overlapped the bar's top edge by 2px, and at 16px on a phone it covered the bar's text.
- **Phone editor toolbar.** 편집 | 미리보기 fills its row like 전체 | 하나씩 on 문항 확인; 판본 기록 and 내보내기
  take the next row.
- **Brand mark.** `public/favicon.svg` is drawn as shapes on a 32-unit grid with the stem, bar, foot and dot on even
  units, so they land on whole pixels at 16px and 32px; it no longer needs a font. The square is `--accent`
  (`#23302A`), and under `prefers-color-scheme: dark` the mark takes dark's accent pair (`#D5E3D7` square,
  `#18201A` ink) so it does not sink into a dark tab bar. `public/apple-touch-icon.png` (180px, full square: iOS
  rounds it) is linked from `index.html`.
- **Not changed, with the reason.** The PDF preview's dark mat is the browser's own PDF viewer inside the frame:
  the page cannot style it, and cropping or covering it would depend on one browser's viewer layout. The in-app
  brand chip stays live text in `--font-brand`.

This is the contract for tokens, type and shell, the workspace screens, and the account
and error pages. Section 10 is the audit that motivated it; every defect there cites a
capture by file name. File names follow `<screen>-<width>-<theme>.png`, with an `-end`
suffix for a capture scrolled to the end.

## 1. Identity

**A quiet teacher's desk with one sheet of paper on it.** The worksheet and its
explanation are the subject; the interface is the desk around them. Warm neutral
surfaces, one deep green-ink accent, Korean set in Pretendard, mathematics set by
KaTeX. Nothing animates unless the teacher did something.

Kept from v1: warm neutrals, the green-ink action colour, borders over shadows, the
three-step flow (문항과 메모 -> 해설지 양식 -> 해설 편집), the source-beside-recognition
review, selection by wash plus glyph, and "print always uses the light document palette".

Changed in v2:
- Pretendard (OFL, already in `server/fonts/`) replaces the system font stack for
  both UI and on-screen document text. There are no paid fonts and no network fonts.
- The explanation editor reads as a document first. Fields appear only for the block
  being edited (section 6.2).
- Phone layouts get a compact top bar and a drawer. The full sidebar no longer sits
  stacked on top of every phone screen.
- Every status is a word plus a glyph, using its own semantic colour. Danger red is
  no longer used for "older version".
- Korean text never breaks inside a word (`word-break: keep-all`).

Out of bounds: no third-party logos, brand colours or proprietary fonts, and nothing
from private reference material. No gradients, decorative motion, stat tiles or
promotional copy ("한눈에", "손쉽게", "스마트한").

## 2. Color tokens

All UI colour comes from these custom properties. Light is the default. Dark applies
under `prefers-color-scheme: dark` and under an explicit `data-theme="dark"` on
`<html>` (todo 29 adds the toggle: 시스템 / 밝게 / 어둡게, stored in localStorage).
`data-theme="light"` forces light. Print always forces light.

Contrast was computed with the WCAG formula on these exact values. Text pairs are at
least 4.5:1. Control edges (`--line-strong`) are at least 3:1 against both surfaces
they sit on.

| Token | Light | Dark | Use | Contrast (light / dark) |
|---|---|---|---|---|
| `--bg-canvas` | `#F6F5F1` | `#161615` | App background, sidebar, wells | - |
| `--bg-surface` | `#FFFFFF` | `#1E1E1C` | Main column, document paper, cards, fields | - |
| `--bg-sunken` | `#EFEEE8` | `#272724` | Source-pane header, answer box, table header cells, read-only fields | - |
| `--bg-raised` | `#FFFFFF` | `#2A2A27` | Popover, drawer, modal, toast (paired with elevation) | - |
| `--ink` | `#1F201D` | `#EEEDE8` | Primary text | 16.37 / 14.24 on surface |
| `--ink-2` | `#56574F` | `#B8B7AF` | Secondary text, labels' hints, metadata | 7.31 / 8.29 on surface; 6.29 / 7.44 on sunken |
| `--ink-3` | `#6E6E66` | `#9A998F` | Placeholder, disabled label, tertiary metadata | 5.14 / 5.83 on surface; 4.71 / 6.32 on canvas |
| `--line` | `#E3E1D9` | `#33332E` | Hairlines between sections and rows (decorative only) | - |
| `--line-strong` | `#8C897E` | `#76756B` | Field, checkbox and secondary-button edges | 3.50 / 3.60 on surface; 3.21 / 3.23 on canvas/sunken |
| `--accent` | `#2F3A32` | `#D5E3D7` | Primary button fill, checkbox fill, progress fill | - |
| `--accent-hover` | `#3C4A3F` | `#C2D5C6` | Primary hover fill | - |
| `--accent-ink` | `#FFFFFF` | `#18201A` | Text on `--accent` | 11.85 / 12.53 |
| `--accent-wash` | `#E7EEE8` | `#29362C` | Selected row/option/step wash | ink on wash 13.87 / 10.80 |
| `--accent-text` | `#2B5A39` | `#A8CFB2` | Links, selected label text, step number of the current step | 8.00 / 9.73 on surface; 6.78 / 7.38 on wash |
| `--success` / `--success-wash` | `#2C6A3C` / `#E5F0E7` | `#9FD1AA` / `#21332A` | Verified, approved, saved | 5.55 / 7.75 |
| `--warning` / `--warning-wash` | `#7A520F` / `#FAF0D8` | `#E6C980` / `#3A321F` | Needs teacher review, figure check, unconfirmed | 6.09 / 7.87 |
| `--danger` / `--danger-wash` | `#A3372A` / `#FAEAE6` | `#F2A89B` / `#42271F` | Failure, destructive action, invalid input | 5.73 / 7.04; danger on surface 6.69 / 8.63 |
| `--info` / `--info-wash` | `#2A5A86` / `#E6EEF7` | `#A7C7EA` / `#21303F` | Neutral system information, "older version" side of a comparison, running jobs | 6.17 / 7.70 |
| `--focus` | `#3B6B49` | `#A8CFB2` | Focus ring (2px, offset 2px) | 6.20 / 9.73 on surface |
| `--scrim` | `rgb(22 22 21 / .44)` | `rgb(0 0 0 / .56)` | Behind modals and the phone drawer | - |

Rules:
- One colour means one thing. Red is failure and destruction only, never "older" or
  "draft". Amber means the teacher must look. Green means verified, approved or done.
  Blue is neutral system information.
- Every status pairs its colour with a word, and with a glyph wherever space allows
  (section 5.5). Colour alone carries nothing.
- Selection is a `--accent-wash` fill and an `--accent-text` label, plus a check glyph
  only where no status badge sits beside it (a check next to "확인 필요" reads as
  "confirmed"). It is never a coloured outline or a side stripe.
- Disabled controls use `--ink-3` text on their normal surface, with a `--line` edge
  for bordered controls. Never `opacity: .5`, which drops body text below 4.5:1 and
  greys out whole regions.
- Theme switching must not animate colour. `transition` lists name `transform`,
  `opacity` and `box-shadow` only, never `background`/`color` on a theme-dependent
  token. (During capture, a 140ms background transition on `.button` made every
  button flash grey on a theme change.)

## 3. Typography

### 3.1 Families

| Token | Value | Use |
|---|---|---|
| `--font-sans` | `"FT Sans Subset", -apple-system, BlinkMacSystemFont, "Apple SD Gothic Neo", "Malgun Gothic", system-ui, sans-serif` | All UI and on-screen document text |
| `--font-math` | KaTeX bundled fonts (unchanged) | Inline and display math |
| `--font-mono` | `ui-monospace, "SF Mono", Menlo, Consolas, monospace` | Latin strings only: server address, commands, version, LaTeX source (v3.2 "Mono face") |

Pretendard ships self-hosted as woff2 converted from `server/fonts/Pretendard-{Regular,Medium,SemiBold,Bold}.otf`
(weights 400/500/600/700), with `font-display: swap` and the OFL notice copied next to
the files. The subset is a Modified Version under the OFL and 'Pretendard' is a Reserved
Font Name, so it ships as "FT Sans Subset" (`scripts/subset_pretendard.sh`). Use only these four weights. v1 asked for 550 and 650, and a static font
snaps those to the nearest real weight, so they must go. `font-synthesis: none` stays.
Exported PDF/DOCX/HWPX typography belongs to `docs/product/TYPESETTING_SPEC.md` and
is not changed here.

### 3.2 Scale

Two columns: wide (`>= 681px`) and compact (`<= 680px`). On phones, body and
secondary text step up to 17/15px, matching the 390-width baseline in the
visual-qa checklist.

| Token | Wide | Compact | Line height | Weight | Use |
|---|---|---|---|---|---|
| `--text-caption` | 12px | 13px | 1.4 | 500 | Badge text and counts inside badges only |
| `--text-meta` | 13px | 14px | 1.45 | 400 | Timestamps, page refs, save state |
| `--text-sm` | 14px | 15px | 1.5 | 400/500 | Controls, labels, secondary text, rail rows |
| `--text-md` | 16px | 17px | 1.7 | 400 | Body, field values, problem text, explanation prose |
| `--text-lg` | 18px | 18px | 1.45 | 600 | Section titles, block headings, dialog titles |
| `--text-xl` | 22px | 20px | 1.35 | 700 | Page/worksheet title |
| `--text-2xl` | 28px | 24px | 1.3 | 700 | Empty-state and auth headings |
| `--text-3xl` | 40px | 28px | 1.25 | 700 | Landing headline only |

- Headings use `letter-spacing: -0.02em`. Body and controls use `0`.
- Text below `--text-sm` is reserved for badges, counts and metadata. Labels,
  eyebrows, save state, step names and rail statuses use `--text-sm` or larger.
  (12px is currently used for all of them; see D-12.)
- Eyebrows (small text above a title) appear only where the heading alone would
  be misread. Default: no eyebrow.
- Korean line breaking: `word-break: keep-all; overflow-wrap: anywhere;` on `body`,
  plus `line-break: strict` on headings, buttons, labels and notices. Headings and
  short labels add `text-wrap: balance`, and prose adds `text-wrap: pretty`. Math and
  citation strings keep `overflow-wrap: anywhere` so long tokens cannot widen the page.
- Prose measure: the document column is capped at `--measure-doc` (720px), about
  40-45 Hangul syllables per line at 16px.

## 4. Spacing, layout, radius, elevation, motion, layers

### 4.1 Spacing (4px base)

| Token | px | Typical use |
|---|---|---|
| `--space-1` | 4 | Icon-to-text inside badges |
| `--space-2` | 8 | Gap inside a control, between badge and label |
| `--space-3` | 12 | Field label to input, list-row padding (block) |
| `--space-4` | 16 | Control padding (inline), gap between related fields, phone page gutter |
| `--space-5` | 20 | Card padding on phone |
| `--space-6` | 24 | Card padding on wide, gap between groups |
| `--space-8` | 32 | Between sections, wide page gutter |
| `--space-10` | 40 | Above page title on wide, document paper padding |
| `--space-12` | 48 | Between major regions |
| `--space-16` | 64 | Empty-state and auth vertical rhythm |

Rhythm rule: inside a group, 8-12; between groups, 24-32; between regions, 48. No
other values.

### 4.2 Layout tokens and breakpoints

| Token | Value |
|---|---|
| `--nav-width` | 248px |
| `--rail-width` | 232px |
| `--topbar-height` | 56px (header on wide, top bar on compact) |
| `--measure-doc` | 720px (document paper inner measure) |
| `--content-max` | 1120px (form pages: frame select, account) |
| `--workspace-max` | 1440px |

| Name | Range | Shell |
|---|---|---|
| compact | `<= 680px` | Top bar + drawer; one column; rails become a horizontal problem strip |
| medium | `681-1023px` | Collapsible sidebar (icon rail, 64px) + main; source and recognition stack |
| wide | `>= 1024px` | Sidebar 248px + main; list-detail and side-by-side panes |

### 4.3 Radius

| Token | px | Use |
|---|---|---|
| `--radius-xs` | 4 | Badges, table cells, keyboard keys |
| `--radius-sm` | 8 | Buttons, fields, rail rows, chips |
| `--radius-md` | 12 | Cards, panels, document paper, notices |
| `--radius-lg` | 16 | Modal, drawer edge, toast |
| `--radius-full` | 999px | Progress track, avatar |

Nested corners are concentric: inner radius = outer radius - padding (minimum 4).

### 4.4 Elevation

Borders and tone separate surfaces at rest. Shadows exist only for things that float.

| Token | Light | Dark | Use |
|---|---|---|---|
| `--elev-0` | none | none | Everything at rest |
| `--elev-1` | `0 1px 0 var(--line)` | same | Sticky header/footer edge when content scrolls under |
| `--elev-2` | `0 4px 16px rgb(31 32 29 / .08), 0 1px 2px rgb(31 32 29 / .06)` | `0 4px 16px rgb(0 0 0 / .40), 0 0 0 1px var(--line)` | Popover, menu, toast |
| `--elev-3` | `0 16px 48px rgb(31 32 29 / .16), 0 2px 6px rgb(31 32 29 / .08)` | `0 16px 48px rgb(0 0 0 / .55), 0 0 0 1px var(--line)` | Modal, drawer |

Sticky bars over scrolling content use an opaque `--bg-surface`, so text stays
legible without blur.

### 4.5 Motion

| Token | Value | Use |
|---|---|---|
| `--dur-1` | 120ms | Press scale, hover fill |
| `--dur-2` | 180ms | Popover, toast and menu enter/exit |
| `--dur-3` | 240ms | Drawer and modal enter/exit |
| `--ease-out` | `cubic-bezier(.2, .8, .2, 1)` | Enter |
| `--ease-in` | `cubic-bezier(.4, 0, 1, 1)` | Exit (exit is 2/3 the enter duration) |

- Only on `transform` and `opacity`. Press: `scale(.98)`. Drawer: translateX from its
  edge. Modal: opacity plus `translateY(8px)`. Toast: opacity plus `translateY(8px)`.
- Under `prefers-reduced-motion: reduce`, translate and scale become a cross-fade at
  `--dur-2`, and the progress fill keeps moving.
- Progress reflects server job events only. No fake easing toward 90%.
- No looping animation except the 1s indeterminate bar shown when a job has started
  but reported no count yet.

### 4.6 Layers

| Token | Value |
|---|---|
| `--z-base` | 0 |
| `--z-sticky` | 10 (sticky header, rail, action bar) |
| `--z-nav` | 20 (phone top bar) |
| `--z-dropdown` | 30 (select menus, popovers, BlockAssist popover) |
| `--z-drawer` | 40 (phone nav drawer, version-history drawer) |
| `--z-modal` | 50 (dialogs, alert dialogs) |
| `--z-toast` | 60 |
| `--z-tooltip` | 70 |

## 5. Components

Every interactive component has default, hover (pointer only, `@media (hover: hover)`),
pressed, focus-visible, disabled and, where it applies, busy states. The hit target is
at least 44x44 CSS px on every input type. Smaller visuals grow their hit area with
padding or a `::before` inset, never by enlarging the glyph. Icons come from one set:
**Lucide** (ISC licence), vendored as individual inline SVG components at 16/20px with
1.75px stroke. No emoji or text glyphs as icons (the current `✕`, `↑`, `+`, `→`,
`✓` go).

### 5.1 Button

| Variant | Fill | Text | Edge | Use |
|---|---|---|---|---|
| primary | `--accent` | `--accent-ink` | none | The one primary action of the view |
| secondary | `--bg-surface` | `--ink` | 1px `--line-strong` | Peer actions |
| ghost | transparent | `--ink` | none; hover `--bg-sunken` | Toolbar and inline actions |
| danger | `--bg-surface` | `--danger` | 1px `--line-strong` | Destructive action that opens a confirmation |
| danger-solid | `--danger` | `#fff` / dark `#1E1E1C` | none | Only the confirm button inside a destructive alert dialog |

- Sizes: `md` is 44px high, 16px inline padding and `--text-sm` 600 (default).
  `sm` is 36px visual with a 44px hit area, for pointer-dense toolbars on wide
  screens only. On compact, every button is `md`.
- At most one primary per view. Peers differ by variant, never by size.
- Busy: keep the label and add a 16px spinner before it, with `aria-busy="true"` and
  duplicate clicks disabled. The spinner appears only after 400ms.
- Labels are outcome verbs: "해설 만들기", "PDF로 내보내기", "이 판본으로 되돌리기".
  Arrows in labels ("→", "+") become Lucide icons or are removed.
- Icon-only buttons (`IconButton`): 44x44 hit area, `aria-label`, and a tooltip with
  the same text.

### 5.2 Segmented control

Replaces the pairs of buttons that currently swap primary and secondary styles
(전체 보기/집중 보기, 직접 편집/전체 미리보기, 교사용/학생용). It is a `role="radiogroup"`
inside a 44px `--bg-sunken` track with 4px padding. The selected segment is
`--bg-surface` with `--ink` 600 text and `--elev-1`; other segments are `--ink-2`.
Arrow keys move the selection. It is never styled as a primary action.

### 5.3 Field (input, textarea, select)

- Structure: label (`--text-sm` 600, `--ink`) -> optional hint (`--text-sm`, `--ink-2`)
  -> control -> inline error (`--text-sm`, `--danger`, with a `circle-alert` icon,
  linked by `aria-describedby`).
- Control: `--bg-surface`, 1px `--line-strong` edge, `--radius-sm`, 44px minimum
  height, 12px/14px padding, `--text-md`. Hover makes the edge `--ink-3`. Focus keeps
  the 1px edge and adds the 2px `--focus` ring. Invalid makes the edge `--danger`
  and shows an inline error. Disabled uses `--bg-sunken` and `--ink-3`.
- Widths: full width of their column on compact. On wide, use one of three widths:
  `full`, `md` (360px, for title or email) or `sm` (160px, for number or page).
  Password fields use `md`, the same as email (the account page currently uses
  200px, see D-17).
- Placeholder shows the format only, for example "예: 2x+3=11". It is never the
  only label.
- Select: a native `<select>` styled like the control, with a chevron icon.
- Math source field: `--font-mono`, and the KaTeX preview sits directly under it
  inside the same field group, labelled "미리보기".
- Checkbox and radio: 20px box with a 2px `--line-strong` edge. Checked: an `--accent`
  fill with an `--accent-ink` check icon. The whole row (label included) is the
  44px hit area. Do not rely on `accent-color`. Disabled-checked in dark mode
  currently renders as an unreadable grey (D-11).

### 5.4 Notice

A status message. It is never a container for a form.

- Anatomy: icon (20px) | title (`--text-sm` 600) + body (`--text-sm`) | optional
  single action (ghost button) | optional dismiss (IconButton `x`).
- Kinds: `info` (info-wash, `info` icon), `success` (success-wash, `circle-check`),
  `warning` (warning-wash, `triangle-alert`), `danger` (danger-wash, `circle-x`).
  Text uses the kind colour for the title and `--ink` for the body, so long bodies
  stay neutral.
- `role="alert"` for danger, `role="status"` for the rest. Place it next to the
  object it is about. Page-level notices go under the page title.
- One fact, one place: a notice must not repeat a banner or a status badge on the
  same view.
- `info` in use: the new-version notice (6.0), the one notice that is not about an object
  on the page. It is in flow at the top of the body like the error notice, never sticky or
  modal, so it does not cover the rail or a form.

### 5.5 Status badge

A 24px-high pill with `--radius-xs`, `--text-caption` 500, a 12px icon and a word.
One map, used everywhere (problem rail, tiles, version list, document header):

| State | Word | Icon | Colour |
|---|---|---|---|
| unconfirmed | 확인 필요 | `circle-dashed` | warning |
| confirmed | 확인 완료 | `circle-check` | success |
| figure needed / figure confirmed | 그림 확인 / 그림 확인됨 | `image` / `image` + check | warning / success |
| generating | 만드는 중 | `loader` (rotating) | info |
| draft | 검토할 초안 | `file-pen` | warning |
| approved | 승인됨 | `badge-check` | success |
| verified (CAS) / cross-checked | 검산됨 / 교차 확인됨 | `sigma` / `git-compare` | success |
| unverified (teacher-written) | 미검증 | `circle-help` | warning |
| missed, by kind (18) | 그림 확인 필요 / 문항 변경됨 / 글 확인 필요 / 응답 지연 / 길이 초과 / 학년 범위 밖 / 해설 문장 실패 / 스타일과 맞지 않음 | kind's icon | warning |
| failed | 검산 실패 / 제작 실패 | `circle-x` | danger |
| locked | 잠김 | `lock` | neutral (`--ink-2` on `--bg-sunken`) |

Raw machine values (`draft`, `approved`, `needs_review`, ISO timestamps, ids) never
reach the screen. Times are relative and local ("3분 전", "오늘 오후 1:54").

### 5.6 Problem item (rail row) and problem tile (grid card)

- Rail row: 52px minimum height, `--radius-sm`, 12px padding. Left: "1번", or "미적분 24번"
  when the source names the problem's elective section (`problemLabel`, used wherever a problem is named by
  number) (`--text-sm` 600). Right: a status badge. Second line: the problem text on one line with its math
  rendered (never raw LaTeX), ellipsis at the edge. The line is cut twice, both times at a segment boundary
  (`railPreview`, 2026-11-18): the text is first shortened to 80 characters, dropping a formula that would cross the
  budget rather than splitting it, then the CSS clamps the line (`-webkit-line-clamp: 1`) at a word or a whole
  formula, each formula being one inline-block piece. A lone `²` or a bracket at the rail's edge (QA 2026-11-18) is
  not possible; a formula wider than the whole rail is the one case still clipped. Selected: `--accent-wash`,
  `--accent-text` number and `aria-current="true"`; no check glyph, which read as
  "confirmed" next to a "확인 필요" badge. Hover: `--bg-sunken`. The rail is sticky under
  the header (`--chrome-block` in `shell.css`, plus the document toolbar in the editor)
  and scrolls on its own only when it is taller than the viewport.
- Compact: the rail becomes a horizontal, scroll-snapping strip of 44px chips ("1번"
  plus a status dot with an accessible label) under the step bar, with the current
  chip scrolled into view.
- Tile: `--bg-surface`, 1px `--line`, `--radius-md`, 24px padding, header row (number
  plus badge), problem text clamped to 5 lines with math rendered, and a footer line
  in `--text-meta` (`--ink-2`) for the page (multi-page sources) and "풀이 메모 있음",
  shown only when one of them applies. An empty tile says "아직 읽은 내용이 없어요" in
  `--ink-3`. The whole tile is one button. Hover
  makes the edge `--line-strong`.

### 5.7 Step navigation (workflow stepper)

Three steps: 문항 확인, 해설지 양식, 해설 편집. The step names are nouns.
- Each step has a 24px circle with the number, or a `check` when the step's exit
  condition is met (all confirmed, frame plus audience chosen, all approved), plus
  its name. Current step: `--accent-wash` fill, `--accent-text` label,
  `aria-current="step"`. Upcoming step that is not reachable yet: `--ink-3`, still
  focusable, and it explains why in a tooltip.
- It sits in the sticky page header on wide and under the top bar on compact (a
  44px row, names shortened to "확인 · 양식 · 편집" below 360px).
- Destructive actions ("이 해설지 삭제") do not live in the stepper. They move into
  the worksheet overflow menu (`ellipsis` IconButton in the header).

### 5.8 Document section (explanation block)

The editor shows the explanation as it will read, block by block, on a paper
surface (`--bg-surface`, `--radius-md`, 1px `--line`, padding `--space-10` wide and
`--space-5` compact, measure `--measure-doc`).

- **Read mode (default for every block):** heading (`--text-lg` 600), prose
  (`--text-md`, 1.7) with inline math, display math centred, answer box
  (`--bg-sunken`, `--radius-sm`, "정답" label). Block kind ("핵심 개념", "풀이 1", "주의",
  "교사용 메모") is a `--text-meta` `--ink-2` label above the heading.
- **Block toolbar:** appears on hover/focus-within on pointer devices and is always
  visible on touch. It is right-aligned in the block header with ghost IconButtons:
  `pencil` (편집), `sparkles` (AI에게 고쳐 달라고 하기), `lock`/`lock-open` (잠그기),
  `trash-2` (이 단계 삭제, which asks for confirmation). Each has a 44px hit area and a
  tooltip.
- **Edit mode (one block at a time):** the block swaps to fields in place: 단계 제목
  (input), 설명 (auto-growing textarea, no fixed rows), 수식 (mono field plus preview).
  Footer: "완료" (secondary) and "취소" (ghost). Escape cancels and Cmd/Ctrl+Enter
  completes. Leaving edit mode keeps the edits as unsaved worksheet changes.
- **Locked:** a neutral "잠김" badge in the header. The toolbar shows only `lock-open`.
- **Teacher-only blocks** (교사용 메모, checks) sit on `--bg-sunken` with a "교사용"
  badge, so they are visibly not student-facing.
- Review panel ("내보내기 전에 확인해 주세요") stays at the end of the problem as a
  checklist: each check is a row with an icon and a word (`검산됨`, `검토 필요`)
  followed by the message. The approve button is the primary action of the problem.
- Formulas in the editor go through the same display rules as the page (`server/presentation.display_latex`,
  2026-11-19), and the editor reads point names from the problem text like the page does, so a segment written
  `B C` shows as `\overline{BC}` on screen only when the problem names B and C as points.

### 5.9 BlockAssist (AI revision)

It is a popover anchored to the block's `sparkles` button on wide (`--elev-2`,
`--radius-md`, width 400px, `--z-dropdown`) and a bottom sheet on compact
(`--radius-lg` top corners, grabber, 85vh max). It is not an always-open
`<details>` inside every block.
- Content: an instruction field with three quick chips (36px visual / 44px hit,
  `--radius-full`, secondary style), and "제안 받기" (primary, busy state).
- Proposal: a two-column comparison (지금 | AI 제안) on wide, stacked on compact,
  with the changed spans washed in `--info-wash` (no strike-through colour alone).
  Actions: "제안 적용" (primary) and "거절" (ghost). Note: "적용하면 저장할 때 다시
  검산합니다." in `--text-meta`.
- Unavailable reasons (unsaved changes, generation running, locked) appear as
  disabled controls plus one `info` line. They are not hidden.

### 5.10 Modal, alert dialog and drawer

- Use a native `<dialog>` with `showModal()`, which provides the focus trap, Escape
  and inert background. `--bg-raised`, `--radius-lg`, `--elev-3`, `--scrim`
  behind. Widths are 400px (alert), 480px (form) and 640px (comparison). Below 520px a
  modal becomes a full-width bottom sheet.
- Alert dialog replaces every `window.confirm` (delete worksheet, confirm all
  remaining problems, change frame or audience after solutions exist, delete step,
  delete account). Anatomy: title that states the situation ("해설지를 삭제할까요?"),
  one or two short sentences of consequence, then the buttons. The left button is the
  safe one ("닫기", not "취소", which can read as undoing the work in progress; Toss
  UX writing guide) and gets initial focus. The right button carries the outcome verb
  ("삭제", "모두 확인으로 표시", "새로 만들기"), and only destructive outcomes use
  `danger-solid`. Neither is the Enter default for destructive outcomes.
- Drawer: the phone navigation (from the left, 320px or 86vw) and version history on
  wide (from the right, 480px). It has a header with title and close IconButton,
  and its own scroll.

### 5.11 Toast

For outcomes that are not visible in place: export finished ("PDF를 내려받았어요."),
data export ready, password changed, conflict resolved. Bottom-centre on compact and
bottom-right on wide, `--bg-raised`, `--elev-2`, `--radius-lg`, icon plus one sentence
plus an optional action ("열기"). Stays 4s, or until dismissed if it carries an action.
`role="status"`. At most one at a time. Routine saves do not toast; the header save
state shows them.

### 5.12 Progress (jobs)

A job card sits under the page title. It is not a full-width wash panel.
- Running: title ("해설을 만들고 있어요"), count ("8 / 24문항"), a 6px
  `--radius-full` track with an `--accent` fill, and per-item states in the problem
  rail/grid (badge `만드는 중` -> `검토할 초안`, or the kind's badge the moment a problem
  fails, with its reason in the editor). Once one has failed the card adds "N문항은 만들지
  못했어요. 문항을 열면 사유가 보여요." "작업 다시 열기" appears only when the event stream
  is disconnected.
- Second pass: after every problem has had its turn, the job tries once more, by itself, the
  problems that failed for a reason that may not repeat (응답 지연, 길이 초과, 문장 미완성).
  The card says "N문항을 한 번 더 시도하고 있어요.", the count steps back by N, and those
  problems read `만드는 중` again; one that fails twice gets its badge and latest reason back
  (UC-E11).
- Finished: collapses into one line with an icon and a dismiss button. A generation
  that made some drafts and missed others is a partial success, not a failed job:
  "24문항 해설을 만들었어요 · 1문항은 만들지 못했어요 - 보기" with a warning edge and icon.
  The line under the title is the server's summary by kind ("15문항은 만들지 못했어요.
  12문항은 문항 글을 제대로 읽지 못했어요. …", 18), the same reasons the problems show.
  Missed items are listed by name ("미적분 24번") with their kind's badge and are reachable
  as links; the same fact never appears again as a page-level error notice.
- In the editor the card is not sticky: the document toolbar owns that place and the
  rail badges carry per-problem progress.
- The sidebar is not dimmed while a job runs. Only the actions the job actually
  blocks are disabled, each with a reason tooltip.

### 5.13 Empty state

Icon (32px, `--ink-3`), a heading that says what is missing, one sentence on what to
do next, and the one primary action. No decorative copy. Examples:
- No worksheets: the first-run page (6.2), "첫 해설지를 만들어 볼까요?", the one empty state that also
  shows the steps ahead, because a teacher who has not made a worksheet yet has not seen them.
- Upload well: "문제지를 올려 주세요" / "PDF, JPG, PNG, TXT" / [파일 선택] plus drag and drop.
- No versions: "저장한 판본이 아직 없어요."

### 5.14 Table

- Data table (the problem's tables in read mode, the account data summary): 1px `--line`
  rules, `--bg-sunken` header cells (`--text-sm` 600), 8/12px cell padding, numbers
  right-aligned with tabular figures, horizontal scroll inside its own container
  with a fade edge on compact.
- Table editor: a grid of 44px cells (inputs without inner borders, separated by
  `--line`). The header row is toggled by a checkbox. Row/column actions sit in one
  overflow menu per table ("행 추가", "열 추가", "마지막 행 삭제", "마지막 열 삭제"), not
  as four quiet text buttons. The placement select ("해설지 배치") aligns with the
  table title on one row.

### 5.15 Version list and comparison

- List: rows with "버전 11" (`--text-sm` 600), relative time and "승인 4/4", in a
  drawer that owns its scroll (no nested scroller inside the main column). The current
  version shows a `현재` neutral badge and stays at full contrast. Times come from
  `src/time.ts` ("3분 전", "오늘 오후 1:54", "어제 …", "10월 30일 …").
- The drawer is list/detail: the full-height list first; choosing a version swaps the
  body to the comparison with a back button ("판본 목록으로"). One scroll owner, no
  nested list scroller.
- Comparison: per problem, a two-column diff "버전 8 | 지금". The older side uses
  `--info-wash` and the newer side uses `--success-wash`, with text labels. Status
  values go through the badge map (5.5) and block labels render math. Primary action:
  "이 판본으로 되돌리기".

### 5.16 PDF preview

A one-row preview toolbar (판본 segmented control "교사용 | 학생용", problem count, and
"PDF로 내보내기" as primary) under the sticky document toolbar. "PDF로 내보내기" follows the
export rule (5.17): with no approved problem it is disabled, and one line under the toolbar,
on every screen, says why ("승인한 문항이 없어 아직 내보낼 수 없어요."); with some approved it is
enabled and the same line says how many print without an explanation ("아직 승인하지 않은
2문항은 해설 없이 문제만 실려요."), naming problems with no explanation at all apart from unapproved drafts
("해설이 없는 1문항과 아직 승인하지 않은 1문항은 문제만 실려요.", QA 2026-11-24). The button names that line as its description (QA 2026-11-08:
it stayed enabled while every export was refused). It does not stick itself: a second sticky bar at the same
offset covered the 편집/미리보기 switch. Then the browser PDF frame filling the
remaining viewport height. On compact the frame starts within the first viewport (the toolbar
collapses to one 44px row), with "새 탭에서 열기" offered because the embedded viewer
is cramped at 390.

### 5.17 Export

Export lives in one "내보내기" menu button (secondary, `download` icon) in the editor
header. Its items: "PDF", "한글(HWPX)", "Word(DOCX)", "Markdown", each with its
format hint, plus the 판본 choice as a segmented control. A file takes every approved
problem; a problem without an approved explanation (failed, a draft, waiting for figure
facts) prints in its place as 해설 없음 with its question only, in every format and the quick
answer table (QA 2026-11-08: one failed problem used to lock PDF, 한글 and Word). With no
approved problem exports are locked: the button stays enabled, the items are disabled and
the menu explains once ("승인한 문항이 없어 아직 내보낼 수 없어요." with "확인할 문항 보기"),
and the menu itself takes focus so Escape still closes it. With some approved the items
are enabled and the menu says how many print without an explanation, with the same link.
The rule lives in `printable`/`exportNote` (`src/client.ts`) and the server repeats it
(`printable` in `server/export_document.py`), so a direct API call gets the same file or the
same refusal. Success shows a toast. Failure shows a danger notice near the menu with the cause.

## 6. Page layouts

`Layout:` lines name the pattern, the scroll owner and the anti-patterns that must
not appear. Widths are checked at 390 (compact) and 1280 (wide).

### 6.0 App shell

`Layout: fixed-sidenav-shell (wide) / topbar-drawer-shell (compact) | scroll owner: .workspace-main | anti-patterns: nav stacked above content on phone, nested same-direction scrollers, dimmed sidebar during jobs`

- Wide: a 248px sidebar (`--bg-canvas`) holds the brand, the "새 해설지" button, the
  내 해설지 list (its own scroll) and a footer (theme, 내 계정). The main column (`--bg-surface`) has a sticky header: 56px with the
  worksheet title (editable inline), save state, 저장 (also Cmd/Ctrl+S) and the overflow
  menu, then the step bar. Without an open worksheet the header is only "내 해설지":
  no save state, save or menu.
- Compact: a 56px top bar with menu IconButton, worksheet title (one line, ellipsis)
  and save-state icon, plus "저장" while there is something to save. The step bar sits
  under it. The drawer holds everything the wide sidebar holds. Content starts at most
  100px from the top.
- Sticky offsets come from `--chrome-block` (the header's exact height: top bar + step row + its 1px rule, 77px
  under a fine pointer and 97px on touch; v3.1)
  and `--doc-toolbar-block`; nothing hard-codes "56 + 44". The shell clips overflow
  (`overflow: clip`) so a focused field can never scroll the whole shell.
- Opening another worksheet, step, view or page starts at its top. Picking a problem
  from the sticky rail brings that problem's top into view if it was scrolled past.
  A worksheet that already has explanations reopens in 해설 편집.
- Worksheet list rows show title, then problem count and relative updated time as
  two columns (never a "5문항 · 방금 전" dot string), so two worksheets with the same
  name can be told apart. New worksheets get a dated default title ("10월 27일 해설지"),
  not the file stem; a second one on the same day gets a number ("10월 27일 해설지 2").
- No step guide (removed 2026-12-08): what to do next is said by the page itself (the upload
  well, the scan card, the frame page's blocking notices) and by the agent skill.
- The open worksheet is in the address (`/?worksheet=<id>`, replaced, never pushed), so
  a reload or a shared link reopens it. The tab title is "<worksheet> - ForTeachers".
  A "본문으로 건너뛰기" link is the first focus stop.
- No new-version notice (removed 2026-12-08): the program runs locally and `./ft update`
  restarts it, so a stale tab is reloaded by the teacher, not chased by the app. The build
  writes no `version.json`.
- The worksheet title is the page's only `h1` even while it is being edited (`<h1><input>`): the field lives inside the
  heading, so every screen keeps one visible heading (R11), and its negative margins may paint past the heading
  (`overflow: visible`) instead of losing the field's side borders.
- Deploy: `vite.config.ts` `build.rollupOptions.output.manualChunks` puts `katex` and `react`/`react-dom`/`scheduler`
  in their own chunks (no `React.lazy`), so an app-code deploy leaves the two large, rarely-changed files in the browser
  cache; KaTeX's stylesheet travels in `katex-*.css`, which index.html links before the app stylesheet.

### 6.1 Auth: landing and sign-in

Removed with accounts (ADR-015). The first screen is the workspace (6.2).

### 6.2 Empty workspace and first run

`Layout: centred, max 960px | scroll owner: .workspace-main | anti-patterns: second primary competing with the well's, a tour or overlay, start buttons below the first screen on a phone`

- First run (no worksheet yet, 2026-11-05): "첫 해설지를 만들어 볼까요?" and one sentence,
  then two equal ways in side by side: the upload well (5.13, "내 문제지로 시작": "파일
  선택" primary, drag and drop, "문제를 직접 입력할게요") and the sample card ("예제
  문제지로 먼저 해 보기" with its problems listed and "예제 문제지로 해 볼게요"). Under them
  the four steps as one ruled row (문항 확인, 학년과 양식, 검토와 승인, 내려받기) and a
  quiet card that points to 내 해설 스타일 ("나중에 정해도 돼요"). On a phone the cards
  stack, the sample's list hides, and every start button is in the first screen (UC-A06).
- With worksheets: the upload well alone, "새 문제지를 올려 주세요", max 640px. While a
  file is read the well says so in place.
- "새 해설지 만들기" closes the open worksheet onto this view (or the first-run page) and
  moves focus to its heading; the address drops `?worksheet=`. The dated worksheet is made
  only when the teacher picks 파일 선택, 문제를 직접 입력할게요 or 예제 문제지로 해 볼게요, so
  leaving the view leaves nothing in 내 해설지 (QA 2026-11-08: the button made a 0-problem
  worksheet at once).

### 6.3 Problems: upload, grid, focus (todo 30)

`Layout: stack (upload) -> list-detail (focus) / intrinsic-grid (grid) | scroll owner: .workspace-main; rail sticky | anti-patterns: audience select before any file, rail scrolling away, form inside a notice`

- Order on the page: page title "문항 확인" -> upload well (until a file exists) or a
  source summary row ("worksheet.pdf · 1쪽 · 4문항" plus quiet "다른 파일로 바꾸기") ->
  job card -> toolbar (segmented "전체 | 하나씩", "문항 추가", secondary "남은 N문항 모두
  확인" in both views) -> content -> "해설지 양식 선택", primary only once every problem
  is confirmed. A scan that has not been read yet shows one card, "스캔한 쪽을 읽어
  문항으로 나눠요" with "스캔한 쪽 읽기" as the page's primary; it hides while the job runs.
  A 한글 or Word upload (drawn to PDF by the server) shows the same card as "한글/Word 파일을
  읽어 문항으로 나눠요" with "한글/Word 파일 읽기"; the job card reads "문제지 N쪽을 읽었어요".
  A text PDF whose formulas are not stored as text (an HWP export; `source.unreadable` is
  "math") shows the card as "쪽 이미지를 읽어 문항으로 나눠요" with "쪽 이미지 읽기", and its
  line says why and what it costs: "이 PDF는 수식이 글자로 저장되지 않아 글자만 꺼내면 분수와
  첨자가 깨져요. N쪽을 이미지로 읽어야 문항이 생기고, 쪽을 하나씩 읽어서 몇 분 걸릴 수 있어요."
  Problems carry the elective their page's header named (`subject`: 확률과 통계 · 미적분 · 기하).
  A PDF may have up to 60 pages (an exam original with both of its forms is 40).
- Focus view, wide: rail 232px | source pane (1fr) | recognition pane (1fr), with the
  source pane sticky. A text upload has nothing to compare, so it gets no source pane:
  the editor is one column at `--measure-doc` and "원본 파일 열기" moves to the section
  head. At 681-1199px the source sits above the recognition pane. Compact: problem
  strip, then source, then recognition, then the memo.
- Source pane: a problem whose upload located it shows only its band of the page
  (`.source-crop`, "쪽 전체 보기" switches to the page, "이 문항 부분만 보기" back). The
  band is scaled so it fills the pane, but the page is never shown larger than 2.5× its
  pane-width size (`BAND_ZOOM_CAP`, 2026-11-18): a short, tight band (the server tightens
  bands to their content) would otherwise be blown up and blurred. Under the cap the band's
  box is narrower than the pane (2.5 × the band's share of the page width) and sits in the
  middle; the page image inside is still sized against the box.
- Recognition pane: number (and page, only for multi-page sources), then the problem
  text. For a picture or PDF source the teacher reads the recognised problem first as
  rendered math under the name "인식한 문제" (always shown, also without a formula; the
  text's own lines are kept, so choices and a `$$` block on its line stay on their lines),
  and meets the `$…$` source only in the edit field under it, labelled "틀린 곳은 여기서
  고쳐요". A text upload keeps its "문제" field first with the "미리보기" under it when the
  text holds a formula. Rendered math reads `$$x$$` as the formula x (inline), and Hangul
  inside math (a boxed blank `\boxed{(가)}`, a 보기 label `\text{ㄱ}`) renders instead of
  falling back to the source. Then the problem's figures with their placement, the figure
  section, tables ("문제에 표 추가" when there are none), the memo and depth (hint under
  the select), then the confirm bar: one sentence on what to compare and "확인 완료 · 다음
  문항" (primary; "확인 완료" for the last one). A confirmed problem shows "원문과 비교해
  확인했어요" with "다음 문항" and "확인 취소" instead. The bar is sticky at the bottom
  on compact.
- A problem with an explanation keeps its text, memo, depth, figure facts and tables
  read-only behind a notice ("문항 고치기" -> alert "해설을 지우고 문항을 고칠까요?"),
  because any of those edits drops the explanation. Deleting a problem with text or an
  explanation asks first.
- Figure section (`needsFigure`): a titled section (`--bg-sunken` card, not a warning
  notice) with a warning badge "그림 확인 필요", the one-line rule under the title, the
  figure facts as math fields, "조건 추가", "그림 없이 풀 수 있어요" and "그림과
  비교했고, 조건이 맞아요". A second line says what follows: without any condition the
  problem's explanation cannot be made; with unconfirmed ones a draft is made and waits
  for the confirmation before approval (FIGURE_PROBLEMS_SPEC §7). The explanation
  editor's review panel repeats that sentence with "그림 조건 확인으로" and keeps the
  approve button locked until the facts are confirmed.

### 6.4 Frame and audience select (todo 30)

`Layout: stack within --content-max | scroll owner: .workspace-main | anti-patterns: identical decorative previews, selected and hover looking alike`

Title "해설지 양식" -> 해설 대상 (`md`; the worksheet title is edited in the header, not
here) -> frame options as a radio-card group (3 columns on wide, 1 on compact). Each
card shows the frame name, one sentence and its block order as a numbered list taken
from the server's `FRAME_ORDER` (`frames[].blocks` in `src/client.ts`), so the card
cannot promise blocks the sheet does not have. Selected: wash plus a filled check
circle (the native radio is visually hidden). Blocking notices (unconfirmed problems,
missing audience, figures without conditions, figure conditions not yet confirmed) gather in one notice list above the primary, each
item linking to the place to fix it. The primary reads "해설 만들기", "남은 N문항 해설
만들기" when some exist, or "해설 편집으로" when every problem has one.

### 6.5 Generation progress (todo 30)

`Layout: list-detail with job card on top | scroll owner: .workspace-main | anti-patterns: job card scrolled out of view, whole UI dimmed`

The job card (5.12) is pinned under the sticky header while running. The rail shows
per-problem badges. The editor shows a placeholder skeleton of the block layout for a
problem that is still being made, and finished problems are reviewable at once.

### 6.6 Explanation editor (todo 30)

`Layout: list-detail; rail sticky | document paper centred in the detail column at --measure-doc | scroll owner: .workspace-main | anti-patterns: all blocks as open forms, AI panel open per block, two save buttons`

- Header actions: save state, "저장" (secondary, enabled when dirty, Cmd/Ctrl+S),
  "미리보기" (segmented with "편집"), "판본 기록" (ghost, opens the drawer), "내보내기"
  (menu). One save control per view: the footer "수정 내용 저장" goes.
- Detail column: the original problem (sunken box, rendered math) -> figure/table ->
  document blocks (5.8) -> "풀이 단계 추가" (ghost, dashed edge) -> review panel with
  the approve primary.
- Compact: the problem strip on top and the paper full width at the 16px gutter. The
  block toolbar is always visible and BlockAssist opens as a bottom sheet.
- Failed or missing problem: an empty state in the paper (the kind's badge, "해설을 만들지
  못했어요" or "아직 해설이 없어요", then the server's reason with its next step, or the
  kind's own sentence for a job stored before reasons) with "다시 만들기"/"해설 만들기"
  (primary) and "직접 쓰기" (secondary). A problem that fails mid-job shows this at once,
  not the pending skeleton.
- Approved problem: the review panel shows "승인했어요. 고치면 다시 승인해야 해요." with
  "다음 검토할 문항" (primary, when one is left) and "승인 취소". Block headings and the
  solution title render math. The answer block shows its value once (no inner "정답"
  label); a teacher note does not repeat a "교사용" badge under its own kind label.
  Checks: pass is green `circle-check`, "검토 필요" is amber `triangle-alert`, and only a
  failed check ("맞지 않음") is red.

### 6.7 PDF preview (todo 30)

`Layout: toolbar + full-height frame | scroll owner: the PDF frame | anti-patterns: frame below the first viewport on phone, three prominent buttons`

See 5.16. On compact the order is the top bar, then the one-row preview toolbar, then
the frame.

### 6.8 Version history (todo 30)

`Layout: right drawer (wide) / full-screen sheet (compact) | scroll owner: drawer body | anti-patterns: nested list scroller inside main, raw enum values`

See 5.15.

### 6.9 Conflict recovery (todo 30)

`Layout: alert dialog (comparison width) | scroll owner: dialog body | anti-patterns: collapsed comparison after pressing compare, whole page dimmed behind a non-modal panel`

The dialog explains the situation in one sentence and, after "최신 저장본과 비교", lists
only what differs ("최신 저장본 버전 5 -> 내 편집본 버전 4": 제목, 양식, per problem
added/removed/changed with field-level before -> after, math rendered), or says the
content is the same. Actions: "최신본 사용" (secondary) and "내 편집본으로 계속" (primary).

### 6.10 Account

`Layout: own page within --content-max, sections stacked | scroll owner: .workspace-main | anti-patterns: account panel injected above the open worksheet, mixed field widths`

No account page (removed 2026-12-08). Email, password, consent and account deletion went
with accounts (ADR-015); the teacher's data is the `./data` folder, and `/account` is an
unknown path (6.11). The server's `GET /api/account/export` ZIP stays for scripts.

### 6.11 Errors and not found (todo 31)

`Layout: centred message page | scroll owner: document | anti-patterns: raw JSON, \u escapes, app shell rendered for unknown paths`

- 404 (any unknown path, including asset-like paths requested as HTML): "페이지를 찾을
  수 없어요" + one sentence + "작업공간으로" (primary). The server answers HTML
  requests (`Accept: text/html`) with the app, and the app renders this page. API
  callers keep JSON.
- Server unreachable / 5xx at boot: same template, "서버에 연결할 수 없어요", "다시
  연결" (primary). In-workspace failures stay as danger notices next to the failed
  action, and the edits are kept.
- Boot loading: a shell skeleton (sidebar and header blocks in `--bg-sunken`), not a
  centred brand with a sentence. The text appears only after 1s.

## 7. Content and copy rules

- Interface copy states what a thing is or does. Use 해요체 for guidance and the
  plain form for labels. Button labels are outcome verbs, tab and segment labels are
  nouns, and one capitalisation style is used throughout.
- No subtitle under every heading. Keep one only where the heading alone would be
  misread.
- Numbers: "3 / 4 확인", "24문항", "1쪽". Meta strings are never joined with middle
  dots ("A · B · C" is generated-page chrome): use two columns, a comma or a sentence.
  The 가운뎃점 stays where Korean uses it, between listed words ("번호·조건·수식").
- Loading words end with "…" ("저장 중…"); a loading button keeps its label and adds a
  spinner.
- Errors say what happened and what to do next, beside the failed object, without
  blame.

## 8. Accessibility contract

Visible labels on all fields. Landmarks: `header`, `nav`, `main`, `aside`. Focus
order follows reading order, with a 2px `--focus` ring and 2px offset. Escape closes
the topmost overlay. Enter never confirms a destructive outcome. Icon-only controls
have a name and a tooltip. Math output keeps KaTeX's MathML. Live regions:
the save state and job card are `role="status"`, and danger notices are
`role="alert"`. Every gesture has a button alternative (the bottom-sheet grabber also
has a close button). Zoom to 200% without horizontal scroll of primary content.

## 9. Print and documents

Unchanged from v1 and `TYPESETTING_SPEC.md`: A4, 18mm margins, heading
keep-with-next, widows/orphans 3, light palette forced, and checks are not printed.
The on-screen preview is the server PDF.

Page rules added 2026-11-19:

- One display rule set (`server/presentation.display_latex`) serves the page, the lint render and the screen. It only
  changes how a formula reads, never its value: `X·1/n` reads as a fraction, a fraction over a fraction is written as
  the computation it is (`a/(b/c)` as `a·c/b`, coefficients not divided), a part that is a sum is not folded, a spaced point
  product becomes a segment only when the problem names the points (three or more points stay `BCD`), `\sin(A)`
  loses its brackets, a primed point (F', A'B') is kept as written, and counting problems keep combinations. A case
  split (`:`) breaks at `\text{ 또는 }`, not at commas.
- A formula the grammar cannot print counts as no formula: that step's sentence states the result, and it is never
  the anchor a later step folds under.
- Standard frame: a check step that only plugs the answer back in is left off the page (the engine still verifies it);
  a folded step prints a short title only when it passes the label checks; every figure and figure stage has a caption
  (the step's or the first step's title when the model gave none).
- Cautions per explanation depth: standard frame short 1, standard 1, deep 2; lesson 1/2/2; mistakes 3. A caution whose
  wrong example is a formula of the solution itself is left out (the mistakes frame only empties the formula). The
  check block is optional in the standard frame when cautions already cover its traps.
- Figure stages: at most 3 in the standard and mistakes frames, 5 in lesson (`scene.STAGE_CAPS`); extra stages are
  merged, not refused.
- Fixed phrases on the student page are in the explanation's plain -다 style ("…없다", "…했다"), not 해요체.

## 10. Audit (2026-10-27)

### 10.1 Method

- Build: `./node_modules/.bin/vite build` on `8481337`. Server:
  `scripts/offline_server.py` (deterministic generator, no model calls) with a
  throwaway data directory and a free port.
- Browser: a headless Chrome driven by omowright with a task-owned profile. Widths
  1280 (DPR 1) and 390 (iPhone 14 emulation, DPR 3). Light and dark through emulated
  `prefers-color-scheme`. Each capture waited 320ms after the theme change, so
  colour transitions had settled.
- Fixtures: a 4-problem TXT (including '증명', '꼭짓점' and '실패' triggers), a
  text PDF and a scanned PNG rendered in the same browser, and a 24-problem TXT for
  the running-progress state. Network failures were simulated by blocking `/api/*`,
  and a slow boot by an 8s latency.
- Output: 268 PNGs across 54 screen states, plus `metrics.json`, which records per
  state the horizontal overflow, scroll owners, text below 14px, WCAG contrast of
  every visible text node, and interactive elements under 44px.
- Scoring: the visual-qa checklist (A-J). Objective items come from `metrics.json`;
  layout, hierarchy, copy and Korean-wrapping items come from reading the captures.
  Hover, pressed and motion frames were not captured (resting states only).

### 10.2 Scorecard

PASS, FAIL or PART (partly). Contrast refers to text against its background at
current v1 values. Field edges are scored separately as D-10.

| Screen group | Hierarchy | Spacing | Type | Contrast | Alignment | Targets | States | Consistency | Korean wrap | Dark parity |
|---|---|---|---|---|---|---|---|---|---|---|
| Landing / sign-in | PASS | PASS | PART | PASS | PASS | PASS | PART | PASS | PASS | PASS |
| Sign-up modal | PART | PASS | PART | PASS | PASS | FAIL | PASS | FAIL | PASS | PASS |
| Empty workspace | FAIL | PASS | PART | PASS | PART | PASS | PASS | PART | PASS | PASS |
| Upload | FAIL | PASS | PART | PASS | PASS | PASS | PART | PASS | FAIL | PASS |
| Problems grid / focus | FAIL | PART | FAIL | PASS | PART | FAIL | PART | FAIL | FAIL | PASS |
| Figure facts / table editor | FAIL | FAIL | PART | PASS | FAIL | FAIL | PART | FAIL | PASS | PASS |
| Frame select | PART | PASS | PART | PASS | PASS | PASS | PART | PART | PASS | PASS |
| Generation progress / done | FAIL | PART | PART | PASS | PASS | PASS | FAIL | PART | PASS | PASS |
| Explanation editor | FAIL | FAIL | PART | PASS | FAIL | FAIL | PART | FAIL | FAIL | PART |
| BlockAssist | FAIL | PART | PART | PASS | PART | FAIL | PASS | FAIL | PASS | PASS |
| Version history | PART | PASS | PART | PART | PASS | PASS | PASS | FAIL | PASS | PASS |
| PDF preview / export | FAIL | PART | PASS | PASS | PASS | PASS | FAIL | FAIL | PASS | PART |
| Conflict recovery | PART | PASS | PASS | PASS | PASS | PASS | FAIL | PART | PASS | PASS |
| Account | PART | PASS | PASS | PASS | FAIL | FAIL | PART | FAIL | PASS | PASS |
| Errors / 404 / loading | PART | PASS | PASS | FAIL (404 page) | PASS | PASS | FAIL | FAIL | FAIL | FAIL (404 page) |

What already works and must not regress: text contrast passes at v1 values in both
themes on every app screen (`metrics.json` reports zero text below 4.5:1 outside the
raw 404 page). No screen scrolls horizontally at 390. The main column is the single
scroll owner everywhere except version history. The partial-failure state names the
failed problem in the rail. The conflict flow never overwrites silently. Dark mode
covers every app surface.

### 10.3 Defects

Priority: **P0** blocks a production-grade first impression or the core task on a
phone, **P1** is a visible quality or accessibility failure, and **P2** is polish.
"Owner" is the todo that fixes it. Paths are relative to
the audit's capture folder (not in this repository).

#### P0

- **D-01 Shell: the phone nav sits stacked above every screen.** On 390 the
  brand, "새 해설지 만들기", the worksheet chip and 내 계정/로그아웃 take about 200 of 844
  CSS px before any content, on every workspace screen. Evidence:
  `problems-focus-390-light.png`, `upload-empty-390-dark.png`,
  `pdf-preview-student-390-light.png`, `editor-approved-390-dark.png`. Fix: compact
  top bar plus drawer (6.0). Owner: 29.
- **D-02 Korean words break mid-word.** `word-break` is left at normal, so Hangul
  splits between syllables: "확인을 마 / 치면" (`upload-empty-390-dark.png`), "다시 시 /
  도해 주세요" (`error-server-unreachable-390-light.png`), "짝수이 / 다"
  (`problems-grid-1280-dark.png`), "확인했 / 습니다" and "근 / 거와"
  (`editor-approved-390-dark.png`), "구하시 / 오" and "좌 / 표를" in grid tiles
  (`transcribe-progress-1280-light.png`). Fix: the `keep-all` rule in 3.2. Owner: 29.
- **D-03 The explanation editor is a stack of open forms, not a document.** Every
  block renders kind label, title input, description textarea, LaTeX textarea,
  preview, a centred "이 단계 삭제" and an AI panel. A 3-step solution is 4-5 screens
  of fields at 1280 and about 12 at 390, and the teacher never sees the explanation as
  it reads. Evidence: `editor-problem-1280-light.png`, `editor-problem-1280-light-end.png`,
  `blockassist-proposal-390-light.png`, `editor-figure-1280-light-end.png`. Fix: read
  mode by default, a block toolbar and single-block edit (5.8). Owner: 30.
- **D-04 The problem rail scrolls away and leaves an empty column.** Once the detail
  column scrolls, the left 232px is blank, and there is no way to switch problems
  without scrolling back. Evidence: `blockassist-proposal-1280-light.png`,
  `figure-facts-editor-1280-light.png`, `table-editor-1280-light.png`,
  `version-history-1280-light.png`. Fix: sticky rail (5.6). Owner: 30.

#### P1

- **D-05 More than one prominent control per view.** Toggle pairs swap primary and
  secondary styles ("전체 보기/집중 보기", "직접 편집/전체 미리보기", "교사용/학생용"), so a
  preview screen shows three dark-filled buttons. The sidebar "새 해설지 만들기" is
  always primary as well. Evidence: `pdf-preview-student-390-light.png`,
  `problems-focus-1280-light.png`, `editor-problem-1280-dark.png`,
  `workspace-empty-first-1280-light.png` (two primaries). Fix: segmented control
  (5.2) and one primary per view. Owner: 29/30.
- **D-06 PDF preview is pushed off the first phone viewport.** It sits below the
  nav, header, stepper, a 3-button row, a 4-button export row and the edition pair.
  Evidence: `pdf-preview-student-390-light.png`, `pdf-preview-teacher-1280-light.png`.
  Fix: 5.16 and 5.17. Owner: 30.
- **D-07 Typeface and weights.** The system font stack renders differently on every
  OS, and the CSS asks for weights 550/650 that a static font cannot provide.
  Pretendard is bundled but unused on screen. Evidence: `landing-signin-1280-light.png`,
  `workspace-empty-first-1280-light.png`. Fix: 3.1. Owner: 29.
- **D-08 Raw machine text on screen.** Version comparison shows `draft` / `approved` /
  `(없음)` (`version-history-compare-1280-light.png`). Worksheet titles default to the
  file stem `worksheet`, `many`, `scan`, so two lists look identical
  (`frame-select-ready-1280-light.png`, `conflict-recovery-1280-light.png`). Job lines end
  with a dangling separator, "24 / 24문항 처리 ·" (`generation-complete-1280-light.png`,
  `transcribe-progress-1280-light.png`). Fix: 5.5, 5.12 and 6.0 titles. Owner: 30.
- **D-09 Colour meaning collides.** Version comparison paints the older value with the
  danger wash (`version-history-compare-1280-light.png`). The "확인 필요" status is
  neutral grey while "그림" is amber (`problems-grid-1280-dark.png`). Fix: 2 (rules) and
  5.5. Owner: 30.
- **D-10 Field edges are too faint.** `--line` `#DEDED7` on white is 1.35:1 and
  `#494942` on dark surface is 1.71:1, under the 3:1 needed for control edges, so empty
  inputs nearly disappear. Evidence: `landing-signin-1280-light.png`,
  `signup-modal-390-light.png`, `account-panel-1280-dark.png`. Fix: `--line-strong` (2).
  Owner: 29.
- **D-11 Touch targets below 44px.** Measured in `metrics.json`: lock toggle 49x26,
  quick-instruction chips 26px high, "AI에게 고쳐 달라고 하기" summary 18px high,
  checkboxes 18-20px, modal close 31x36, "로그인하기" link 60x20, "원본 파일 열기" link 17px
  high, figure-fact inputs 28px, table-editor cells 36px. The checked-and-disabled proof
  checkboxes in dark render as low-contrast grey squares. Evidence:
  `editor-problem-390-light.png`, `blockassist-open-390-light.png`,
  `signup-modal-390-light.png`, `account-panel-390-light.png`,
  `figure-facts-editor-390-light.png`, `table-editor-390-light.png`,
  `editor-approved-390-dark.png`. Fix: 5.1, 5.3 and 5.14. Owner: 29/30.
- **D-12 12px text for working labels.** The save state, step numbers and names on
  phone, rail statuses, status badges, eyebrows, the account email and "이 해설지 삭제"
  are all 12px (`metrics.json`, for example `problems-focus-1280-light`). Evidence:
  `problems-focus-1280-light.png`, `upload-empty-390-dark.png`. Fix: 3.2 scale.
  Owner: 29.
- **D-13 A notice is used as a form container.** The figure-facts editor (inputs,
  delete buttons, add button, two checkboxes, help text) lives inside an amber notice,
  with browser-default 28px inputs and raw LaTeX. Evidence:
  `figure-facts-editor-1280-light.png`, `figure-facts-editor-390-light.png`. Fix: 6.3
  figure section. Owner: 30.
- **D-14 Job card behaviour.** A finished job stays as a large wash panel with a full
  bar and a lone "닫기" that pushes the page down (`problems-focus-pdf-crop-1280-light.png`,
  `problems-grid-pdf-1280-light.png`). A running job dims the whole sidebar, including
  the worksheet list (`generation-progress-1280-light.png`). The card scrolls out of
  view in the editor (`editor-while-generating-1280-light.png`). Fix: 5.12 and 6.5.
  Owner: 30.
- **D-15 Destructive actions and confirmations.** "이 해설지 삭제" sits in the stepper
  row as a quiet button (`problems-focus-1280-light.png`). Delete, confirm-all and
  frame/audience changes use `window.confirm`, which cannot be styled or captured, has
  no outcome verbs and focuses OK by default. Fix: 5.7 overflow menu and 5.10 alert
  dialog. Owner: 30.
- **D-16 The problems stage asks for the audience before any file exists.** The
  audience select and its long hint sit above the upload well, and "문제지 업로드" is
  disabled after an upload with no replace path. Evidence: `upload-empty-1280-light.png`,
  `upload-empty-390-dark.png`, `problems-grid-1280-dark.png`. Fix: 6.3 order. Owner: 30.
- **D-17 The account screen is injected above the open worksheet.** Password fields
  are 200px while others are full width, the ZIP download is an underlined link
  dressed as a button, and the consent checkbox is 18px. Evidence:
  `account-panel-1280-dark.png`, `account-panel-390-light.png`,
  `account-password-mismatch-1280-light.png`, `account-delete-armed-390-light.png`.
  Fix: 6.10. Owner: 31.
- **D-18 No 404 or error page.** A missing file path returns raw JSON with `\uXXXX`
  escapes. An unknown app path silently shows the workspace. Evidence:
  `route-404-file-1280-dark.png`, `route-404-file-390-light.png`,
  `route-unknown-path-1280-light.png`. Fix: 6.11. Owner: 31.
- **D-19 Export gives no feedback and no grouping.** Four format buttons sit in a row
  with no label. Clicking one shows no progress, toast or download confirmation (the
  save state flickers for under a frame). When exports are locked, the reason is one
  sentence above the rail. Evidence: `document-toolbar-export-ready-1280-light.png`,
  `editor-problem-1280-dark.png`. Fix: 5.17 and 5.11. Owner: 30.
- **D-20 Two save controls with different labels.** "변경 저장" in the header and
  "수정 내용 저장" in the editor footer do the same thing. Evidence:
  `editor-figure-1280-light-end.png`, `editor-problem-1280-dark.png`. Fix: 6.6.
  Owner: 30.
- **D-21 The mobile sign-in form starts below the product pitch.** The form begins
  at about 360px, and the login button sits at the bottom edge of the first viewport.
  Evidence: `landing-signin-390-dark.png`, `error-server-unreachable-390-light.png`.
  Fix: 6.1 (form first on compact). Owner: 31.

#### P2

- **D-22 Empty workspace.** The header title "선생님의 다음 해설지" is not a title. A
  second primary duplicates the sidebar's. The "01 문제지 확인 · 02 · 03" guide repeats
  the landing page. The content floats left in a wide empty main column. Evidence:
  `workspace-empty-first-1280-light.png`, `workspace-empty-first-390-light.png`,
  `workspace-empty-returning-1280-light.png`. Fix: 5.13 and 6.2. Owner: 30.
- **D-23 Sign-up is an overlay modal with a second brand lockup** and the copy "AI 해설지
  작업공간". Evidence: `signup-modal-390-light.png`, `signup-modal-mismatch-1280-dark.png`.
  Fix: 6.1 tabs. Owner: 31.
- **D-24 Frame cards show three identical grey skeletons** that carry no information.
  The selected wash and the hover canvas look alike. Evidence:
  `frame-select-ready-1280-light.png`, `frame-select-390-light.png`. Fix: 6.4. Owner: 30.
- **D-25 The table editor is misaligned.** The "해설지 배치" label floats above its select
  next to "표 1". Four quiet text buttons wrap onto two rows. Cells are 36px. Evidence:
  `table-editor-1280-light.png`, `table-editor-390-light.png`. Fix: 5.14. Owner: 30.
- **D-26 Version list.** The list scrolls inside the main scroller. The selected row
  uses a dark 1px outline. The current row is greyed out. Evidence:
  `version-history-1280-light.png`, `version-history-390-light.png`. Fix: 5.15 drawer.
  Owner: 30.
- **D-27 Conflict comparison stays collapsed.** After "최신 저장본과 비교" both sides
  are closed `<details>`, and the page behind is dimmed but not modal. Evidence:
  `conflict-compare-1280-light.png`, `conflict-recovery-390-light.png`. Fix: 6.9.
  Owner: 30.
- **D-28 Boot loading is a centred brand and a sentence** with no skeleton. Evidence:
  `loading-boot-1280-dark.png`, `loading-boot-390-light.png`. Fix: 6.11. Owner: 29.
- **D-29 Text glyphs used as icons.** `✕` close, `↑` upload, `+` and `→` in labels,
  `그림 ✓`. Evidence: `signup-modal-390-light.png`, `upload-empty-390-dark.png`,
  `problems-focus-pdf-crop-1280-light.png`. Fix: Lucide (5). Owner: 29.
- **D-30 The embedded PDF viewer's dark chrome** sits inside the light page, and on
  phone its toolbar crowds a 390 frame. Evidence: `pdf-preview-teacher-1280-light.png`,
  `pdf-preview-student-390-light.png`. Fix: 5.16 ("새 탭에서 열기", frame edge on
  `--line`). Owner: 30.

### 10.4 States not captured offline

- Running figure detection, running transcription and running export: offline
  these finish before a capture lands. Only their finished states were captured
  (`problems-grid-pdf-*`, `transcribe-progress-*`, which shows the finished card).
  Export shows no visible state at all (see D-19). The running state of generation was
  captured with 24 problems (`generation-progress-*`, rail badges "제작 중" at 8/24). The
  job card itself had already scrolled above the viewport (D-14).
- Native `window.confirm` dialogs (delete worksheet, confirm all, frame/audience
  change): browser chrome, not part of the page screenshot (see D-15).
- Graph-choice editor (`GraphChoiceEditor`): the offline transcriber never returns
  a `graph_choice`.
- Scene illustrations (`diagram.kind = "scene"`): the offline generator only emits
  function graphs (`editor-figure-*`).
- Account deletion completed: deliberately not executed, to keep the account for
  later captures. The end state is the sign-in screen (`landing-signin-*`).
- Password reset, invite and terms screens: not implemented yet (todos 17, 19).
- Dev showcase (`?showcase=1`): stripped from the production build.
- Hover, pressed, focus and motion frames: not captured. The interaction rules in 5
  and 4.5 are specified for todos 29-31 to verify.

## 11. Use-case pass (2026-11-01)

Method: the offline server (`scripts/offline_server.py`, a throwaway data folder) and a
headless Chromium at 1440x900 and 390x844 (DPR 2, touch), light and dark. Each use case
was run end to end, fixed, rebuilt and run again. The sections above already describe the
result; this list keeps why each rule exists.

| Use case | Found | Now |
|---|---|---|
| UC1 First teacher: sign up, upload TXT, confirm, frame, generate (one failure), review, approve, preview, export | English "Request input is invalid." for a short password; the sign-up hint promised a 영문·숫자 rule the server does not have; the hero and the how-it-works section listed the same three steps; tabs jumped when switching; an empty workspace header showed 저장됨/저장/메뉴 with no worksheet; "문제지 올리기" only made an empty worksheet; rails showed raw `\overline{AB}`; two primaries per view; step headings showed `$3$`; the PDF preview toolbar covered 편집/미리보기 (no way back but the stepper); the sticky rail slid under the document toolbar; the paper shrank to its content and jumped width on edit; a partial generation showed a red "작업을 마치지 못했어요" card plus a second error notice; Cmd+S opened the browser's save dialog | 6.0, 6.1, 6.2, 5.6, 5.12, 5.16, 6.3, 6.6 |
| UC2 Scan: upload PNG, read pages, check figure facts | "해설지 양식 선택" was the primary while reading was the next step; the read card stayed during the job; the figure image sat below its facts with two "그림 1" labels | 6.3 |
| UC3 Editing: block edit, AI suggestion, lock, delete | the AI diff split `$2x = 8$` at its spaces into raw pieces; "제안 받기" and "제안 적용" were both primary; the answer block said 정답 twice; amber "검토 필요" used the red failure icon | 5.8, 5.9, 6.6 |
| UC4 Failure and recovery | approving left a disabled "이 문항 검토 완료" ghost with no way back; typing one letter in an approved problem's memo silently deleted its explanation; the frame and editor kept the last view's scroll offset; offline errors were fine | 6.3, 6.6, 6.0 |
| UC5 Account and errors | client messages mixed 합니다체 into 해요체 guidance | 7 |
| UC6 Phone (390) | no way to save from the top bar; the paper kept a 20px inner padding inside the 16px gutter | 6.0, 6.6 |
| UC7 Dark mode | no regressions | - |
| UC8 Two tabs editing the same worksheet | the conflict comparison listed every problem's memo ("풀이 메모 없음") instead of what differs | 6.9 |
| Version history | nested list scroller; times older than a day were only "N일 전" | 5.15 |
| Export menu | with every format locked, nothing in the menu took focus, so Escape could not close it | 5.17 |

## 12. References (2026-11-01)

The rules above lean on four outside sources, checked at their origin on 2026-11-01.
Where a source and this document disagree, this document wins (Hallmark's own
pre-flight says the same of a project `DESIGN.md`).

| Source | Why it counts | What we took |
|---|---|---|
| Anthropic `frontend-design` skill (`anthropics/skills`, `skills/frontend-design/SKILL.md`) | Anthropic's official skill for design that does not read as templated | Ground the page in the subject's own material (the landing specimen, 6.1); its list of generated-page tells: eyebrows above every heading, meta strings joined with middle dots, numbered markers on things that are not a sequence |
| Vercel Web Interface Guidelines (`vercel-labs/web-interface-guidelines`, MIT; the `web-design-guidelines` agent skill) | Vercel's published checklist for accessible, fast interfaces | Submit stays enabled and a refused submit focuses the first error; "…" on loading words; 16px+ fields on phones; `touch-action: manipulation`; `overscroll-behavior: contain` in drawers and dialogs; skip link; `scroll-margin` under the sticky header; the tab title names the worksheet; state in the URL; `theme-color` |
| Hallmark (`Nutlope/hallmark`, MIT, about 44k stars) and its `sloplint` checker | The most used anti-slop design skill; `sloplint` checks CSS, markup and a rendered page | Floor rules that fit an app: `overflow-x: clip` on `html` and `body`, tokens for every colour and face, the container capped at 1920, the hero inside the 1440x900 fold. Run on 2026-11-01 (`--scope app` on `src`, render tier on the landing) |
| Toss writing: "토스의 8가지 라이팅 원칙들" and "좋은 에러 메시지를 만드는 6가지 원칙" (toss.tech), Apps in Toss UI/UX 가이드 (developers-apps-in-toss.toss.im) | The reference Korean product-writing system | 해요체 throughout, active voice, one fact once, errors that say how to fix them, the dialog's safe button "닫기" |

`sloplint` findings kept on the record as not applying here: 20 (Hallmark's own CSS
stamp), 48 in `print-layout.css` (the printed sheet's palette is fixed by
`TYPESETTING_SPEC.md` and mirrored in the Typst template), 62 (the phone drawer is app
state, not a reveal; the app needs JavaScript), 39a (it reads the field's hover
border-colour step as a focus border; focus is an outline), 41 (dark surfaces whose text
swaps through the theme tokens), 73 (KaTeX's visually hidden MathML under its own
glyphs), and the landing-page rhythm gates 59, 77, 78 and 83 (this is a sign-in page with
product screenshots, not a marketing page).

## 13. Browser-agent QA pass (2026-11-02)

Five Aside browser agents ran use cases against the offline server, one isolated server and host per agent:
design review, first worksheet end to end, deep editing and versions, worksheet management and state, keyboard and
390px. They operated the app rather than collecting screenshots. Two regression agents then re-checked each fix.

| Area | Found | Now |
|---|---|---|
| Editing | unsaved edits turned review checks into "교사용 메모" blocks; block actions invisible on keyboard focus; AI panel ran off-screen; "그림 삭제" read as a caption | checks stay in the review panel; actions show on focus and on touch; the panel sits by its trigger inside the viewport; a real button |
| Focus | dialogs, approval and stage changes dropped focus to the page | focus returns to the opener, moves to the replacement button, or to the new stage heading |
| Export menu | 판본 could not be chosen by keyboard | arrows reach it, Space/Enter select |
| State | 내 계정 skipped the unsaved-changes guard; Back dropped `?worksheet=`; reload painted the empty state first | guarded; the address stays; "해설지를 여는 중…" while restoring |
| Forms | sign-up errors collected at the form's end; account errors outlived the retry and lost focus | each error under its field; cleared on retry; focus on the field at fault |
| Copy | "CAS", 합니다체 server messages, run-on job summaries, "버전 7으로", "해설 제작 전" for a failed problem | plain words, 해요체, two sentences, the right particle, "해설 없음" |
| Theme | the HTML print sheet followed the dark theme | printed matter keeps the light palette on `--paper-print` |
| Diff | a title-only change compared as "같아요" | the solution title is part of the diff |

Not app defects: unrelated explanation text, `sqrt(3)`/`*` in printed math and "새로 추가한 식" checks come from the
offline stub; a password change that "did not apply" and foreign worksheets came from a stray agent session logged into
the same account (2026-11-02). Kept as designed: the phone landing shows the form first (6.1),
drafts with an empty problem can be saved (generation explains the gate).

## 14. Post-refactor QA pass (2026-11-02)

After the module split (stage modules, SolutionEditor parts, workspace hooks, all stylesheets under `src/styles/`),
the same five browser-agent use cases ran again, then two regression agents. The refactor itself broke nothing they
checked; the round surfaced older gaps, now fixed:

| Area | Found | Now |
|---|---|---|
| Focus | lost after 확인하고 다음 문항으로, 다음 검토할 문항, step delete, opening/cancelling a block edit, AI 거절, saving, the guard notice's 닫기 | moves to the next problem, the neighbouring block, the edit field or back to the trigger; 저장 keeps focus (`aria-disabled`) |
| Dialogs | Esc in the restore dialog also closed the version drawer; the AI panel never took focus | Esc closes only the dialog; the panel focuses its instruction field and returns focus on close |
| Keyboard | the preview's 판본 radios were disabled while loading, so arrows did nothing | always operable |
| Unsaved changes | a cancelled edit stayed dirty; the guard notice could appear off-screen; 로그아웃 was disabled with a tooltip-only reason | dirty means "differs from saved"; the notice scrolls into view with focus; 로그아웃 shows its own guard sentence |
| Forms | several sign-up faults showed one message; account server errors sat under the button; hints were read as part of labels | every field shows its own error and clears it on edit; errors sit under their field; hints via `aria-describedby` |
| Copy | "버전 9 과", raw `$3$` in conflict rows, "최신본 사용", "LaTeX" labels, duplicated format hints | the right particle, rendered math, "최신 저장본 사용", "수식", purpose hints |
| Print | inline math touching a particle ("8이다" read as "80이다") | a 0.2em gap before a Hangul syllable, on screen and in the Typst PDF |

Left for a product decision: approvals and confirmations stay unsaved until 저장; export needs every problem approved;
the PDF's two-column flow can set a figure beside the previous problem.

## 15. First-MVP end-to-end pass with ADR-012 (2026-11-04)

One headless Chrome (puppeteer-core, the installed Google Chrome) drove the built app against the offline server at
1440px and 390px, light and dark, through the whole teacher journey and the new teacher-style features. Everything was
operated through the UI; the API was read only to confirm what the screen claimed.

Covered and passing: sign-up, text upload, confirm all, audience + frame, generation with a job card, one problem
failing ('실패'), proof checklist ('증명'), figure problem, block edit, AI 수정 제안 accept and reject, approve all,
manual explanation for the failed problem, PDF preview in both editions, PDF/HWPX/DOCX/Markdown downloads (valid
files, figure embedded), 내 해설 스타일 save (version 2) and a new worksheet generated under it while the old
explanations keep version 1, 풀이 방법 panel with "다음엔 이 방법으로" and "이 방법은 피하고 싶어요" (versions 3, 4),
rollback (5), six shortening edits → 세밀도 proposal → 반영 (6), six lengthening edits → proposal → 넘기기, two-tab
409 conflict with 다시 불러오기, account ZIP with `feedback_events.json`, account delete, deep links (`/style`,
`?worksheet=`, back/forward, unknown worksheet), not-found page signed in and out.

| Area | Found | Now |
|---|---|---|
| Account | deleting the account left the style versions, runs and engine feedback in the run store when the generator brought its own store (the offline server; any generator without `forget`) | `delete_account` clears the app's run store whenever the generator cannot forget on its own (`server/account.py`), with a test for the shared-store case |
| Feedback | every save recorded `block_added`/`block_removed` pairs for the check-copied 교사용 메모 blocks, which the recheck remakes with new ids | blocks whose id is a check id are left out of `solution_events` (`server/feedback.py`) |
| Copy | "경우 나누기, 수 계산·대입·식 정리(으)로 풀었어요", "'보통'로 바꾸면" | the particle follows the final consonant (`roParticle` in `MethodsPanel.tsx`, `_ro` in `server/style.py`) |
| Focus | a style 409 showed the notice but left focus on the page | the notice takes focus so 다시 불러오기 is next |
| Chrome | every page load logged a 404 for `/favicon.ico` | `public/favicon.svg` linked from `index.html` |

Not app defects: "새로 추가한 식" review notes, "(요청: 더 짧게)" proposal text and the identical stub explanation for
every problem come from the offline generator; a doubled step body in the exports came from the test driver's field
clearing, not the editor (2026-11-04). Kept as designed then (changed 2026-11-08, 6.2): 새 해설지 만들기 creates the dated
worksheet before a file is chosen; an unknown `?worksheet=` drops the query and shows the workspace; routine moves
(수 계산·대입·식 정리) are named in the 풀이 방법 panel; Markdown export has no edition and carries the teacher notes.

Needs a paid run to check: whether the live model actually labels steps with catalog method ids (ADR-012 §5), so the
풀이 방법 panel shows real method names rather than the stub's.

## 16. Use-case suite pass (2026-11-05)

The browser checks are now a suite in the repo: `bash scripts/e2e.sh` builds the app and drives every use case in
`docs/product/USE_CASES.md` (groups A-M, 83 use cases) in headless Chrome against offline servers, one server and
account per use case, at no model cost. After every step the whole screen is checked against the always-true rules of
USE_CASES §2 (no sideways scroll, no raw LaTeX, no developer text, named controls, 44px touch targets on touch
screens, 해요체, 4.5:1 contrast, focus kept inside dialogs and never dropped to the page body, no 4xx/5xx or console
errors). `--all-screens` repeats each use case on desktop and phone, light and dark, tablet and 200% zoom. Final run
on 2026-11-05: 494/494 screen runs passed with 0 warnings (`e2e/.out/all-screens3`), and `scripts/verify.sh` passed.

| Area | Found | Now |
|---|---|---|
| First run | nothing to try without a file of one's own | 예제 문제지로 해 볼게요 on the empty workspace and the upload step: four self-written problems (`src/sample.ts`) |
| First run | 문제를 직접 입력할게요 opened a second upload well with the same choice | it opens one empty problem, ready to type |
| Upload | a refused first file left an empty "N월 N일 해설지" in 내 해설지 | the worksheet made for it is deleted again |
| Session | an expired session only said "로그인한 뒤 이용해 주세요" and edits could not be saved | 다시 로그인 dialog in place (save, job watch, AI 수정 제안 all route there); edits stay and save after |
| Problems | delete + add gave two 4번; moving kept 2번 above 1번 | numbers that ran in order stay in order by position; an added problem takes the next unused number |
| Problems | an emptied choice (③ with nothing after it) printed as a bare mark, unannounced | "③ 선지가 비어 있어요" under the text, tied to the field |
| Editor | 취소 after editing a step left "저장하지 않은 변경" | the solution goes back exactly as saved |
| Editor | the formula hint showed raw `\frac{1}{2}` | the examples are code |
| Review | a teacher-written explanation showed no verification state | 미검증 badge (5.5) |
| Focus | Ctrl+S, closing the job card, 그림 삭제, 풀이 방법 choice, style save/rollback/proposals, consent and ZIP on 내 계정, the conflict comparison, a dialog opened from the phone drawer: focus fell to the page body | `src/focus.ts`: back to the control once usable, else the next control or the main content |
| Forms | 내 계정 had two fields named 지금 비밀번호; the delete refusals named no field | 삭제를 확인할 비밀번호; refusals are tied to their field with focus there |
| Export | exporting unsaved edits saved them silently | "수정 내용을 저장하고 PDF 파일을 내려받았어요." |
| Address | a reload on 해설지 양식 came back on 문항 확인; a dead link for a teacher with no worksheets loaded forever | `&step=` keeps the step; an empty list is an answer, and a dead link says so |
| Style | unsaved style settings vanished on reload or a nav click; 피타고라스 정리 and three other methods were listed twice | the browser asks on reload and a dialog asks inside the app; aliases of one method are one row and one choice |
| Copy | review and job messages in 합니다체 | 해요체 in the app and the offline generator (printed documents keep their written style) |
| Touch | skip link 34px, sign-in tabs 36px, toast close 36px on phones | 44px targets |
| Short window | at 200% zoom (720x450) the header, step row and document toolbar pinned about 40% of the screen; the AI panel and the export menu ran past the bottom, and the last export's toast took clicks meant for the menu | below 520px of height the chrome scrolls with the page; the AI panel is never taller than the window; menus come into view and end above a toast, scrolling inside if needed |
| Job card | 열기 on a problem that failed left the view on the card; the rail read a failed problem as "해설 없음"; the result card could show before its last draft | 열기 moves focus to the problem and brings its reason into view; the rail says what its badge says; the card appears with the drafts |
| AI proposal | the action bar floated 16px above the panel's edge with text under it, and the proposal could be scrolled out of view while 제안 적용 showed | the bar sits on the edge and the panel scrolls to the proposal when it arrives |

Not app defects: native `<select>` lists cannot be opened from the keyboard in headless Chrome, so those steps set
the value and check focus and the visible ring (USE_CASES §4).

## 17. First-run pass (2026-11-05)

Audit of the empty workspace and the sample worksheet's journey (1440 and 390). What a first-time teacher lacked,
and what changed (the landing rows of this pass went with the landing, ADR-015):

| Where | Before | Now |
|---|---|---|
| First screen | one upload well, the sample as a quiet text button, 내 해설 스타일 only in the sidebar footer | two equal ways in (own file, sample card with its problems), the four steps, a pointer to 내 해설 스타일 (6.2) |
| Inside a worksheet | the steps said what they were, not what to do | one guide line per step until the first export or "안내 끄기" (6.0) |

Kept as decided earlier: no tour or overlay, every start button in a phone's first screen (UC-A06; its check covers
the sample card's button too). Guide copy avoids words that use cases assert are gone (`승인했어요`), and the frame
page's guide leaves the missing audience to the page's own notice.

## 18. Failure reasons and live failure state (2026-11-08)

A QA round on real exam papers (230 problems) left 96 problems "제작 실패" with one line for all of them, "원문 조건을
확인한 뒤 다시 만들어 보세요.", English verifier text in check notes ("(원인: Formula could not be decided
(unchecked))"), failed problems shown as 만드는 중 until the whole job ended, and three 24번s nobody could tell apart.

Every way a problem can be left without a draft now has a kind (`server/reasons.py`). The engine's failure code and
reason pick the kind; the teacher sees only the kind's badge and a 해요체 reason that ends in the next step:

| Kind | Badge | Engine source (count in that round) | Reason → next step |
|---|---|---|---|
| source | 글 확인 필요 | `source_ambiguous` at extract (83), `source_invalid` | 다른 문항·안내 문구가 섞임 / 읽을 수 없는 조건 N개 / 수학 문제로 읽히지 않음 → 원본과 비교해 고친 뒤 다시 만들기 |
| unverified | 검산 실패 | `unverified_solution` (4), every path contradicting itself (2) | 검산을 통과한 풀이를 만들지 못함 → 조건 확인 뒤 다시, 또는 직접 쓰기 |
| narration | 해설 문장 실패 | narration fallback (9) | 풀이 단계는 검증됨 → 직접 쓰기 |
| transient | 응답 지연 | stage deadline (1), network, quota, busy run | 잠시 뒤 다시 만들기 |
| limit | 길이 초과 | `input_limit` (1), output limit, stage token cap | 다른 문항 조각·안내 문구를 줄인 뒤 다시 |
| audience | 학년 범위 밖 | `above_audience` | 해설 대상 바꾸기 |
| style | 스타일과 맞지 않음 | teacher method constraints | 풀이 방법 선호 확인 |
| figure / changed | 그림 확인 필요 / 문항 변경됨 | job-side (figure: a figure with no facts to solve from) | 그림 조건 적고 확인, 또는 '그림 없이 풀 수 있어요' / 바뀐 문항으로 다시 |
| unknown | 제작 실패 | anything else | 다시 만들고, 되풀이되면 직접 쓰기 |

- The job's summary groups by kind and names up to four problems per kind, counting the rest ("12문항은 …"); one kind
  adds its next step, several point to the problems ("문항을 열면 무엇을 하면 되는지 보여요."). The model's own words
  (the extract stage's `unknowns`) never reach the screen; only their count does.
- Each failure is written to the job as it happens and streams with the job's other updates, so the rail badge and
  the editor's reason appear while the rest are made (UC-E10). Reload, 작업 중단 and the final card keep them.
- No English on screen: verifier evidence is translated (`presentation.check_message`) or replaced by its status's
  sentence; checks stored with "(원인: …)" lose it on screen (`SolutionReview`); a generator message that is not
  Korean prose falls back to the kind's sentence. `server/tests/test_reasons.py` guards every path.
- Problems are named "미적분 24번" when `Problem.subject` holds the elective section: rail, grid, focus heading, delete
  dialog, frame notices, job card, version and conflict comparisons, and the server's job summary.
