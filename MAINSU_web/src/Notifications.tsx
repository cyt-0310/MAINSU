import { useEffect, useRef, useState } from "react";
import { workspaceRequest } from "./workspace";

type Notice = { id: string; kind: string; title: string; body: string | null; createdAt: string; read: boolean };
type Listing = { unread: number; items: Notice[] };

const POLL_MS = 60_000;

function ago(value: string) {
  const minutes = Math.floor((Date.now() - new Date(value).getTime()) / 60_000);
  if (minutes < 1) return "剛剛";
  if (minutes < 60) return `${minutes} 分鐘前`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} 小時前`;
  const days = Math.floor(hours / 24);
  if (days < 7) return `${days} 天前`;
  return new Date(value).toLocaleDateString("zh-TW");
}

function kindStyle(n: Notice) {
  if (n.kind === "points") return n.title.includes("扣除") ? "minus" : "plus";
  if (n.kind === "deletion_approved") return "plus";
  if (n.kind === "deletion_rejected") return "minus";
  return "info";
}

function linkText(kind: string) {
  if (kind === "deletion_request") return "前往審核";
  if (kind === "deletion_approved" || kind === "deletion_rejected") return "查看備審資料";
  if (kind === "points") return "查看點數";
  return "";
}

function kindIcon(n: Notice) {
  if (n.kind === "points") return n.title.includes("扣除") ? "−" : "＋";
  if (n.kind === "deletion_approved") return "✓";
  if (n.kind === "deletion_rejected") return "✕";
  if (n.kind === "deletion_request") return "!";
  return "•";
}

export function NotificationBell({ accountId, onPointsChanged, onOpen }: { accountId: string; onPointsChanged?: () => void; onOpen?: (kind: string) => void }) {
  const [data, setData] = useState<Listing>({ unread: 0, items: [] });
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const lastUnread = useRef(0);

  async function load() {
    try {
      const next = await workspaceRequest<Listing>("/api/notifications", "GET", undefined, accountId);
      if (next.unread > lastUnread.current && next.items.some(n => !n.read && n.kind === "points")) onPointsChanged?.();
      lastUnread.current = next.unread;
      setData(next);
    } catch {
      // A missing bell count is not worth interrupting the page.
    }
  }

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => { if (!document.hidden) void load(); }, POLL_MS);
    const onFocus = () => void load();
    window.addEventListener("focus", onFocus);
    return () => { window.clearInterval(timer); window.removeEventListener("focus", onFocus); };
  }, [accountId]);

  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent | KeyboardEvent) => {
      if (event instanceof KeyboardEvent ? event.key === "Escape" : !box.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", close); };
  }, [open]);

  function toggle() {
    const next = !open;
    setOpen(next);
    if (next && data.unread) {
      // Show which ones were new while the panel is open, then clear the count.
      lastUnread.current = 0;
      setData(current => ({ ...current, unread: 0 }));
      void workspaceRequest("/api/notifications/read", "POST", {}, accountId).catch(() => {});
    }
    if (!next) setData(current => ({ ...current, items: current.items.map(n => ({ ...n, read: true })) }));
  }

  return (
    <div className="notify" ref={box}>
      <button
        className="icon-button notify-button"
        onClick={toggle}
        aria-label={data.unread ? `通知，${data.unread} 則未讀` : "通知"}
        aria-expanded={open}
      >
        <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M6 8a6 6 0 1 1 12 0c0 7 3 8 3 8H3s3-1 3-8" />
          <path d="M10.3 20a1.9 1.9 0 0 0 3.4 0" />
        </svg>
        {data.unread > 0 && <span className="notify-count">{data.unread > 99 ? "99+" : data.unread}</span>}
      </button>
      {open && (
        <div className="notify-panel" role="dialog" aria-label="通知">
          <header>通知</header>
          {!data.items.length ? (
            <p className="notify-empty">目前沒有通知。</p>
          ) : (
            <ul>
              {data.items.map(n => (
                <li key={n.id} className={n.read ? "" : "unread"}>
                  <button type="button" onClick={() => { setOpen(false); setData(current => ({ ...current, items: current.items.map(x => ({ ...x, read: true })) })); onOpen?.(n.kind); }}>
                    <span className={`notify-kind ${kindStyle(n)}`} aria-hidden="true">{kindIcon(n)}</span>
                    <div>
                      <strong>{n.title}</strong>
                      {n.body && <p>{n.body}</p>}
                      <small>{ago(n.createdAt)}{linkText(n.kind) && <em> · {linkText(n.kind)} ›</em>}</small>
                    </div>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
