import { useEffect, useRef } from "react";
import { CloudOff, FileQuestion } from "lucide-react";
import { Brand, Button } from "./ui";
import { navigate, WORKSPACE } from "./router";

/* Centred message pages (DESIGN.md 6.11). They stand outside the app shell: an unknown address or an
   unreachable server must not look like a workspace with broken screens inside. */

function MessagePage({ icon, title, body, action, onAction }: {
  readonly icon: "missing" | "offline";
  readonly title: string;
  readonly body: string;
  readonly action: string;
  readonly onAction: () => void;
}) {
  const page = useRef<HTMLElement>(null);
  useEffect(() => { page.current?.focus(); }, []);
  const Icon = icon === "missing" ? FileQuestion : CloudOff;
  return <main ref={page} className="message-page" tabIndex={-1}>
    <header className="message-bar"><Brand /></header>
    <div className="message-body">
      <Icon className="message-icon" size={32} strokeWidth={1.5} aria-hidden />
      <h1>{title}</h1>
      <p>{body}</p>
      <Button variant="primary" onClick={onAction}>{action}</Button>
    </div>
  </main>;
}

export function NotFoundPage() {
  return <MessagePage icon="missing" title="페이지를 찾을 수 없어요"
    body="주소가 바뀌었거나 없는 주소예요. 작업공간으로 돌아가 이어서 작업해 주세요."
    action="작업공간으로" onAction={() => navigate(WORKSPACE)} />;
}

export function ServerErrorPage({ message, onRetry }: {
  readonly message: string;
  readonly onRetry: () => void;
}) {
  return <MessagePage icon="offline" title="서버에 연결할 수 없어요"
    body={`${message} 계속되면 프로그램을 다시 시작해 주세요.`}
    action="다시 연결" onAction={onRetry} />;
}
