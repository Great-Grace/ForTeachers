import { useEffect, useState } from "react";
import { ApiError, getSession, getWorksheets } from "./client";
import type { Session, WorksheetSummary } from "./client";

/** What this install can do and the worksheet list, read on load and again whenever `setBoot` bumps the counter. */
export function useSession(setError: (message: string | null) => void) {
  const [session, setSession] = useState<Session | null>(null);
  const [initializing, setInitializing] = useState(true);
  const [boot, setBoot] = useState(0);
  const [worksheets, setWorksheets] = useState<WorksheetSummary[]>([]);
  // Whether this check has read the worksheet list: an empty list then means "no worksheets", not "not yet".
  const [listed, setListed] = useState(false);

  // biome-ignore lint/correctness/useExhaustiveDependencies: boot은 서버 재확인을 강제로 다시 실행하기 위한 트리거 카운터다.
  useEffect(() => {
    let active = true;
    setInitializing(true);
    setListed(false);
    getSession().then(async (next) => {
      if (!active) return;
      setSession(next); setError(null);
      const saved = await getWorksheets();
      if (active) { setWorksheets(saved.worksheets); setListed(true); }
    }).catch((cause: unknown) => {
      if (cause instanceof ApiError) { if (active) setError(cause.message); }
      else throw cause;
    }).finally(() => { if (active) setInitializing(false); });
    return () => { active = false; };
  }, [boot]);

  return { session, initializing, setBoot, worksheets, setWorksheets, listed };
}
