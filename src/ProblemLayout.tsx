import { Ellipsis, Plus } from "lucide-react";
import { RichText } from "./DocBlocks";
import type { Problem } from "./harness-contracts";
import { changeProblem } from "./worksheet-rules";
import { AlertDialog, Menu, MenuAction } from "./controls";
import { Button } from "./ui";
import { useState } from "react";

type Block = NonNullable<Problem["blocks"]>[number];
type Table = Extract<Block, { kind: "table" }>;
type Placement = "right" | "below";

export const isTable = (block: Block): block is Table => block.kind === "table";

/** Where a figure or table goes on the explanation sheet: beside the question text or under it (F7). */
function PlacementSelect({ problem, id, label = "해설지 배치", disabled, onChange }: {
  readonly problem: Problem; readonly id: string; readonly label?: string; readonly disabled: boolean; readonly onChange: (problem: Problem) => void;
}) {
  return <label className="field placement-field">{label}<select value={problem.figureLayout[id] ?? "below"} disabled={disabled}
    onChange={(event) => onChange({ ...problem, figureLayout: { ...problem.figureLayout, [id]: event.target.value as Placement } })}>
    <option value="right">글 오른쪽</option><option value="below">글 아래</option></select></label>;
}

export function FigurePlacements({ problem, disabled, onChange }: {
  readonly problem: Problem; readonly disabled: boolean; readonly onChange: (problem: Problem) => void;
}) {
  const assets = (problem.assets ?? []).filter((asset) => !problem.figureCaptions[asset.id]);  // graph choices stay in a row
  if (!assets.length) return null;
  return <div className="placement-row">
    {assets.map((asset, index) => <PlacementSelect key={asset.id} problem={problem} id={asset.id}
      label={assets.length > 1 ? `그림 ${index + 1} 배치` : "그림 배치"} disabled={disabled} onChange={onChange} />)}
    {!problem.needsFigure ? <label className="confirm-control"><input type="checkbox" checked={false} disabled={disabled}
      onChange={() => onChange(changeProblem(problem, { needsFigure: true, figureFactsConfirmed: false, confirmed: false }))} />
      <span>풀이에 그림의 내용이 필요해요 (그림 조건을 확인한 뒤 해설을 만들어요)</span></label> : null}
  </div>;
}

function replaceTable(problem: Problem, table: Table | null, id: string): Problem {
  const blocks = (problem.blocks ?? []).flatMap((block) => block.id !== id ? [block] : table ? [table] : []);
  const figureLayout = { ...problem.figureLayout };
  if (!table) delete figureLayout[id];
  return { ...changeProblem(problem, { blocks, confirmed: false }), figureLayout };
}

/** The row and column actions of one table. */
function TableMenu({ table, index, disabled, onEdit, onRemove }: {
  readonly table: Table; readonly index: number; readonly disabled: boolean;
  readonly onEdit: (rows: string[][]) => void; readonly onRemove: () => void;
}) {
  const columns = table.rows[0].length;
  return <Menu label={`표 ${index + 1} 편집`} iconOnly trigger="" icon={<Ellipsis size={20} strokeWidth={1.75} aria-hidden />}>
    {(close) => <>
      <MenuAction disabled={disabled || table.rows.length >= 30} onSelect={() => {
        close(); onEdit([...table.rows, Array(columns).fill("")]);
      }}>행 추가</MenuAction>
      <MenuAction disabled={disabled || columns >= 12} onSelect={() => {
        close(); onEdit(table.rows.map((cells) => [...cells, ""]));
      }}>열 추가</MenuAction>
      <MenuAction disabled={disabled || table.rows.length <= 1} onSelect={() => {
        close(); onEdit(table.rows.slice(0, -1));
      }}>마지막 행 삭제</MenuAction>
      <MenuAction disabled={disabled || columns <= 1} onSelect={() => {
        close(); onEdit(table.rows.map((cells) => cells.slice(0, -1)));
      }}>마지막 열 삭제</MenuAction>
      <div className="menu-separator" role="presentation" />
      <MenuAction danger disabled={disabled} onSelect={() => {
        close();
        onRemove();
      }}>표 삭제</MenuAction>
    </>}
  </Menu>;
}

/** One table as an editable grid, with its placement, its actions and whether its first row is a header. */
function TableEdit({ problem, table, index, header, disabled, onChange, onEdit, onHeader, onRemove }: {
  readonly problem: Problem; readonly table: Table; readonly index: number; readonly header: boolean; readonly disabled: boolean;
  readonly onChange: (problem: Problem) => void; readonly onEdit: (rows: string[][]) => void;
  readonly onHeader: (header: boolean) => void; readonly onRemove: () => void;
}) {
  const columns = table.rows[0].length;
  return <div className="table-edit">
    <div className="table-edit-head"><strong>표 {index + 1}</strong>
      <PlacementSelect problem={problem} id={table.id} disabled={disabled} onChange={onChange} />
      <TableMenu table={table} index={index} disabled={disabled} onEdit={onEdit} onRemove={onRemove} /></div>
    <label className="confirm-control"><input type="checkbox" checked={header} disabled={disabled}
      onChange={(event) => onHeader(event.target.checked)} /><span>첫 행을 표 머리글로</span></label>
    <div className="table-grid" style={{ gridTemplateColumns: `repeat(${columns}, minmax(4.5rem, 1fr))` }}>
      {/* biome-ignore lint/suspicious/noArrayIndexKey: a cell is its row and column; it has no other identity */}
      {table.rows.flatMap((row, r) => row.map((cell, c) => <input key={`${r}-${c}`} aria-label={`표 ${index + 1} ${r + 1}행 ${c + 1}열`}
        value={cell} disabled={disabled} className={header && r === 0 ? "table-head" : undefined}
        onChange={(event) => onEdit(table.rows.map((cells, at) => at !== r ? cells
          : cells.map((value, col) => col === c ? event.target.value : value)))} />))}
    </div>
    <p className="table-actions">{table.rows.length}행 {columns}열</p>
    {table.rows.flat().some((cell) => cell.includes("$")) ? <ProblemTable table={table} header={header} /> : null}
  </div>;
}

/** The problem's data tables as editable grids; a table is part of the problem text the teacher confirms (F6, 5.14). */
export function TableEditor({ problem, disabled, onChange }: {
  readonly problem: Problem; readonly disabled: boolean; readonly onChange: (problem: Problem) => void;
}) {
  const tables = (problem.blocks ?? []).filter(isTable);
  const [withoutHeader, setWithoutHeader] = useState<ReadonlySet<string>>(new Set());
  // A table with something in its cells asks before it goes, like a worksheet does; an empty grid just goes.
  const [removing, setRemoving] = useState<{ table: Table; index: number } | null>(null);
  const remove = (table: Table) => onChange(replaceTable(problem, null, table.id));
  const edit = (table: Table, rows: string[][]) => onChange(replaceTable(problem, { ...table, rows }, table.id));
  const add = () => {
    const table: Table = { id: crypto.randomUUID(), kind: "table", rows: [["", ""], ["", ""]] };
    onChange({ ...changeProblem(problem, { blocks: [...problem.blocks ?? [], table], confirmed: false }),
      figureLayout: { ...problem.figureLayout, [table.id]: "below" } });
  };
  return <section className="table-editor">{tables.length ? <div className="section-head compact"><span className="eyebrow">문제의 표</span>
    <Button variant="quiet" disabled={disabled} onClick={add}><Plus size={20} strokeWidth={1.75} aria-hidden />표 추가</Button></div>
    : <Button className="table-add" variant="quiet" disabled={disabled} onClick={add}><Plus size={20} strokeWidth={1.75} aria-hidden />문제에 표 추가</Button>}
    {tables.map((table, index) => <TableEdit key={table.id} problem={problem} table={table} index={index} disabled={disabled}
      header={!withoutHeader.has(table.id)} onChange={onChange} onEdit={(rows) => edit(table, rows)}
      onHeader={(checked) => setWithoutHeader((current) => {
        const next = new Set(current);
        if (checked) next.delete(table.id); else next.add(table.id);
        return next;
      })}
      // A table with something in its cells asks before it goes; an empty grid just goes.
      onRemove={() => { if (table.rows.flat().some((cell) => cell.trim())) setRemoving({ table, index }); else remove(table); }} />)}
    <AlertDialog open={removing !== null} tone="danger" title={`표 ${(removing?.index ?? 0) + 1}을 삭제할까요?`}
      description={`${removing?.table.rows.length ?? 0}행 ${removing?.table.rows[0].length ?? 0}열 표와 적은 내용이 지워져요. 지운 표는 다시 만들어야 해요.`}
      confirmLabel="표 삭제" onCancel={() => setRemoving(null)}
      onConfirm={() => { if (removing) remove(removing.table); setRemoving(null); }} />
  </section>;
}

export function ProblemTable({ table, header = true }: { readonly table: Table; readonly header?: boolean }) {
  return <table className="problem-table"><tbody>{table.rows.map((row, r) =>
    // biome-ignore lint/suspicious/noArrayIndexKey: table cells have no identity beyond their position
    <tr key={r}>{row.map((cell, c) => header && r === 0 ? <th key={c}><RichText text={cell} /></th> : <td key={c}><RichText text={cell} /></td>)}</tr>)}
  </tbody></table>;
}

export function ProblemTables({ problem }: { readonly problem: Problem }) {
  const tables = (problem.blocks ?? []).filter(isTable);
  return tables.length ? <div className="problem-tables">{tables.map((table) => <ProblemTable key={table.id} table={table} />)}</div> : null;
}
