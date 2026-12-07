import { useEffect, useRef, useState } from "react";
import { Download, LoaderCircle } from "lucide-react";
import { ApiError, downloadAccountData } from "./client";
import { Toast } from "./controls";
import { Button } from "./ui";
import { focusedControl, restoreFocus } from "./focus";
import "./styles/account.css";

/* 내 데이터 (DESIGN.md 6.10): a page of its own inside the workspace shell, never a panel pushed above the open
   worksheet. The program runs on the teacher's own computer, so the page holds one thing: taking the data out. */

export function AccountPage({ focusPage = true }: {
  /** A route change inside the app hands focus here; a fresh page load starts at the document top. */
  readonly focusPage?: boolean;
}) {
  const page = useRef<HTMLDivElement>(null);
  const [exportBusy, setExportBusy] = useState(false);
  const [toast, setToast] = useState<string | null>(null);

  useEffect(() => { if (focusPage) page.current?.focus(); }, [focusPage]);

  const download = async () => {
    const opener = focusedControl();
    setExportBusy(true);
    try {
      await downloadAccountData();
      setToast("내 데이터 ZIP을 내려받았어요.");
    } catch (cause) {
      setToast(cause instanceof ApiError ? cause.message : "내 데이터를 만들지 못했어요.");
    } finally {
      setExportBusy(false);
      restoreFocus(opener);
    }
  };

  return <div ref={page} className="account-page" tabIndex={-1}>
    <section className="account-section" aria-labelledby="account-export">
      <h2 id="account-export">내 데이터 내려받기</h2>
      <p className="account-hint">해설지, 판본 기록, 올린 원문 파일을 ZIP 파일 하나로 받아요.</p>
      <Button onClick={() => void download()} disabled={exportBusy} aria-busy={exportBusy || undefined}>
        {exportBusy ? <LoaderCircle size={16} strokeWidth={1.75} aria-hidden className="spin" /> : <Download size={20} strokeWidth={1.75} aria-hidden />}ZIP 파일 내려받기
      </Button>
    </section>
    <Toast message={toast} onDismiss={() => setToast(null)} />
  </div>;
}
