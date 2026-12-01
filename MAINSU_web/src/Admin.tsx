import { useEffect, useState, type ReactNode } from "react";
import { workspaceRequest } from "./workspace";
import { scores, grade, isTextSession } from "./reportScores";
import type { Session } from "./VoiceInterview";

// Lets the notification bell open a specific admin tab, whether or not the admin page is already showing.
let requestedTab: "users" | "deletions" | undefined;
export function openAdminTab(tab: "users" | "deletions") {
  requestedTab = tab;
  window.dispatchEvent(new CustomEvent("mainsu-admin-tab", { detail: tab }));
}

type RenderReport = (session: Session, owner: string, onBack: () => void) => ReactNode;

type AdminUser = {
  id: string;
  name: string;
  email: string | null;
  createdAt: string | null;
  pointBalance: number;
  isAdmin: boolean;
  canLogin: boolean;
  interviews: number;
  completedInterviews: number;
  portfolios: number;
  lastInterview: string | null;
};

type PointEntry = { delta: number; balanceAfter: number; reason: string; createdAt: string; grantedBy: string | null };
type AdminSession = Session & { updatedAt?: string };

const date = (value: string | null | undefined) =>
  value ? new Date(value).toLocaleString("zh-TW", { dateStyle: "medium", timeStyle: "short" }) : "—";
const clock = (seconds: number) =>
  `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;

export function AdminPanel({ accountId, renderReport }: { accountId: string; renderReport: RenderReport }) {
  const [users, setUsers] = useState<AdminUser[] | null>(null);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<string>();
  const [report, setReport] = useState<{ session: Session; owner: string }>();

  async function load() {
    try {
      setUsers((await workspaceRequest<{ users: AdminUser[] }>("/api/admin/users", "GET", undefined, accountId)).users);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  }
  useEffect(() => { void load(); }, []);

  const current = users?.find(u => u.id === selected);
  const top = () => window.scrollTo({ top: 0 });
  const [tab, setTab] = useState<"users" | "deletions">(() => { const t = requestedTab ?? "users"; requestedTab = undefined; return t; });
  const [pendingCount, setPendingCount] = useState(0);
  const [deletionsVersion, setDeletionsVersion] = useState(0);
  useEffect(() => {
    const open = (event: Event) => {
      requestedTab = undefined;
      setTab((event as CustomEvent<"users" | "deletions">).detail);
      setSelected(undefined);
      setReport(undefined);
      setDeletionsVersion(v => v + 1);
      top();
    };
    window.addEventListener("mainsu-admin-tab", open);
    return () => window.removeEventListener("mainsu-admin-tab", open);
  }, []);

  return (
    <>
      {report && renderReport(report.session, report.owner, () => { setReport(undefined); top(); })}
      <div hidden={!!report}>
        {!current && (
          <div className="admin-tabs" role="tablist">
            <button role="tab" aria-selected={tab === "users"} className={tab === "users" ? "active" : ""} onClick={() => setTab("users")}>使用者</button>
            <button role="tab" aria-selected={tab === "deletions"} className={tab === "deletions" ? "active" : ""} onClick={() => setTab("deletions")}>
              備審刪除申請{pendingCount > 0 && <span className="admin-tab-count">{pendingCount}</span>}
            </button>
          </div>
        )}
        <div hidden={!!current || tab !== "deletions"}>
          <DeletionRequests key={deletionsVersion} accountId={accountId} onPendingCount={setPendingCount} onHandled={load} />
        </div>
        {current ? (
          <UserPage
            key={current.id}
            user={current}
            self={current.id === accountId}
            accountId={accountId}
            onBack={() => { setSelected(undefined); top(); }}
            onChanged={load}
            onOpenReport={session => { setReport({ session, owner: current.name }); top(); }}
          />
        ) : tab === "users" ? (
          <UserList users={users} error={error} onReload={load} onSelect={id => { setSelected(id); top(); }} />
        ) : null}
      </div>
    </>
  );
}

type DeletionRequest = {
  id: string; userId: string; userName: string; email: string | null;
  school: string; department: string; reason: string; pdfs: number; deleteCount: number; deleteLimit: number;
  status: "pending" | "approved" | "rejected"; adminNote: string | null;
  requestedAt: string; handledAt: string | null; handledBy: string | null;
  result: { filesDeleted?: number; movedTo?: string[]; analysis?: string; error?: string } | null;
};

const statusText = { pending: "待審核", approved: "已同意刪除", rejected: "未同意" } as const;
const statusTone = { pending: "amber", approved: "green", rejected: "gray" } as const;

function DeletionRequests({ accountId, onPendingCount, onHandled }: {
  accountId: string; onPendingCount: (n: number) => void; onHandled: () => Promise<void>;
}) {
  const [items, setItems] = useState<DeletionRequest[] | null>(null);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState<"pending" | "all">("pending");

  async function load() {
    try {
      const data = await workspaceRequest<{ requests: DeletionRequest[] }>("/api/admin/deletions", "GET", undefined, accountId);
      setItems(data.requests);
      onPendingCount(data.requests.filter(r => r.status === "pending").length);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  }
  useEffect(() => { void load(); }, []);

  const shown = items?.filter(r => filter === "all" || r.status === "pending") ?? [];
  return (
    <div className="card admin-card">
      <div className="admin-toolbar">
        <h2>備審刪除申請</h2>
        <select value={filter} onChange={e => setFilter(e.target.value as "pending" | "all")} aria-label="篩選申請">
          <option value="pending">只看待審核</option>
          <option value="all">全部申請</option>
        </select>
        <button className="btn btn-secondary" onClick={() => void load()}>重新整理</button>
      </div>
      {error && <p role="alert" className="admin-error">{error}</p>}
      {!items ? <p className="admin-muted">載入中……</p> : !shown.length ? (
        <p className="admin-muted">{filter === "pending" ? "目前沒有待審核的刪除申請。" : "還沒有任何刪除申請。"}</p>
      ) : (
        <div className="admin-requests">
          {shown.map(r => <DeletionItem key={r.id} item={r} accountId={accountId} onDone={async () => { await Promise.all([load(), onHandled()]); }} />)}
        </div>
      )}
    </div>
  );
}

function DeletionItem({ item, accountId, onDone }: { item: DeletionRequest; accountId: string; onDone: () => Promise<void> }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  async function decide(approve: boolean) {
    if (!approve && !note.trim()) { setMessage("不同意時請填寫說明，讓使用者知道原因。"); return; }
    if (approve && !window.confirm(`確定要刪除「${item.userName}」的 ${item.school} ${item.department} 備審資料？刪除後無法復原。`)) return;
    setBusy(true);
    setMessage("");
    try {
      await workspaceRequest(`/api/admin/deletions/${item.id}`, "POST", { approve, note: note.trim() }, accountId);
      await onDone();
    } catch (e) {
      setMessage(`${approve ? "刪除失敗" : "處理失敗"}：${(e as Error).message}`);
      setBusy(false);
    }
  }

  const analysis = item.result?.analysis ?? "";
  return (
    <article className={`admin-request ${item.status}`}>
      <header>
        <div>
          <strong>{item.userName}</strong>
          <small>{item.email ?? "（無電子郵件）"} · 申請於 {date(item.requestedAt)}</small>
        </div>
        <span className={`badge badge-${statusTone[item.status]}`}>{item.status === "pending" && item.result?.error ? "刪除失敗，可重試" : statusText[item.status]}</span>
      </header>
      <p className="admin-request-target">{item.school} · {item.department}{item.status === "pending" && <small>（{item.pdfs} 份原檔 · 已自助刪除 {item.deleteCount}/{item.deleteLimit} 次）</small>}</p>
      <p className="admin-request-reason"><span>申請原因</span>{item.reason}</p>
      {item.status === "pending" ? (
        <div className="admin-request-actions">
          <textarea rows={2} maxLength={500} placeholder="給使用者的說明（不同意時必填）" value={note} onChange={e => { setNote(e.target.value); setMessage(""); }} />
          <div>
            <button className="btn btn-danger" disabled={busy} onClick={() => void decide(true)}>{busy ? "處理中…" : "執行刪除"}</button>
            <button className="btn btn-secondary" disabled={busy} onClick={() => void decide(false)}>不同意</button>
          </div>
          {(message || item.result?.error) && <p role="alert" className="admin-error">{message || item.result?.error}</p>}
        </div>
      ) : (
        <div className="admin-request-result">
          <p>{item.handledBy ?? "管理者"} 於 {date(item.handledAt)} 處理{item.adminNote ? `：${item.adminNote}` : ""}</p>
          {item.status === "approved" && item.result && (
            <small>
              已刪除 {item.result.filesDeleted ?? 0} 個檔案
              {item.result.movedTo?.length ? `；共用的 PDF 已移交給 ${item.result.movedTo.join("、")}` : ""}
              {analysis.startsWith("kept_used") ? "；分析資料仍被面試紀錄使用，已保留" : analysis === "kept_shared" ? "；其他校系使用相同 PDF，分析資料已保留" : analysis === "deleted" ? "；分析資料已一併刪除" : ""}
            </small>
          )}
        </div>
      )}
    </article>
  );
}

function UserList({ users, error, onReload, onSelect }: {
  users: AdminUser[] | null; error: string; onReload: () => Promise<void>; onSelect: (id: string) => void;
}) {
  const [query, setQuery] = useState("");
  if (error && !users) return <div className="card admin-card"><p role="alert" className="admin-error">{error}</p></div>;
  if (!users) return <div className="card admin-card"><p>載入中……</p></div>;

  const term = query.trim().toLowerCase();
  const shown = users.filter(u => !term || u.name.toLowerCase().includes(term) || (u.email ?? "").toLowerCase().includes(term));
  const stats: [string, number][] = [
    ["使用者", users.length],
    ["管理者", users.filter(u => u.isAdmin).length],
    ["面試場次", users.reduce((n, u) => n + u.interviews, 0)],
    ["流通點數", users.reduce((n, u) => n + u.pointBalance, 0)],
  ];

  return (
    <>
      <div className="admin-stats">
        {stats.map(([label, value]) => <div className="card" key={label}><span>{label}</span><strong>{value}</strong></div>)}
      </div>
      <div className="card admin-card">
        <div className="admin-toolbar">
          <h2>使用者</h2>
          <input placeholder="搜尋姓名或電子郵件" value={query} onChange={e => setQuery(e.target.value)} />
          <button className="btn btn-secondary" onClick={() => void onReload()}>重新整理</button>
        </div>
        {error && <p role="alert" className="admin-error">{error}</p>}
        <div className="admin-table-wrap">
          <table className="admin-table">
            <thead>
              <tr><th>姓名</th><th>電子郵件</th><th>點數</th><th>面試（完成）</th><th>最近面試</th><th>身分</th><th></th></tr>
            </thead>
            <tbody>
              {shown.map(u => (
                <tr key={u.id} className="clickable" onClick={() => onSelect(u.id)}>
                  <td><strong>{u.name}</strong></td>
                  <td>{u.email ?? <em>（無）</em>}</td>
                  <td>{u.pointBalance}</td>
                  <td>{u.interviews}（{u.completedInterviews}）</td>
                  <td>{date(u.lastInterview)}</td>
                  <td>
                    {u.isAdmin ? <span className="badge badge-purple">管理者</span> : <span className="badge badge-gray">一般</span>}
                    {!u.canLogin && <span className="badge badge-amber">無法登入</span>}
                  </td>
                  <td><button className="btn btn-secondary admin-manage" onClick={e => { e.stopPropagation(); onSelect(u.id); }}>管理</button></td>
                </tr>
              ))}
              {!shown.length && <tr><td colSpan={7}>找不到符合的使用者。</td></tr>}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}

function UserPage({ user, self, accountId, onBack, onChanged, onOpenReport }: {
  user: AdminUser; self: boolean; accountId: string; onBack: () => void;
  onChanged: () => Promise<void>; onOpenReport: (session: Session) => void;
}) {
  const [roleMessage, setRoleMessage] = useState("");
  const [busy, setBusy] = useState(false);

  async function toggleAdmin() {
    const next = !user.isAdmin;
    if (!window.confirm(next ? `確定要讓「${user.name}」成為管理者？` : `確定要移除「${user.name}」的管理者權限？`)) return;
    setBusy(true);
    try {
      await workspaceRequest(`/api/admin/users/${user.id}/role`, "POST", { isAdmin: next }, accountId);
      await onChanged();
      setRoleMessage(next ? "已設為管理者。" : "已移除管理者權限。");
    } catch (e) {
      setRoleMessage((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <button className="admin-back" onClick={onBack}>‹ 返回使用者列表</button>
      <div className="card admin-card admin-profile">
        <div className="admin-avatar">{user.name.slice(0, 1)}</div>
        <div className="admin-profile-info">
          <h2>
            {user.name}
            {user.isAdmin ? <span className="badge badge-purple">管理者</span> : <span className="badge badge-gray">一般</span>}
          </h2>
          <p>{user.email ?? "（無電子郵件）"} · 註冊於 {date(user.createdAt)}</p>
          <p>面試 {user.interviews} 場（完成 {user.completedInterviews}）· 備審 {user.portfolios} 份</p>
          {roleMessage && <p role="status" className="admin-message">{roleMessage}</p>}
        </div>
        <button className="btn btn-ghost" disabled={busy || self} title={self ? "不能移除自己的管理者權限" : undefined} onClick={() => void toggleAdmin()}>
          {user.isAdmin ? "移除管理者" : "設為管理者"}
        </button>
      </div>
      <div className="admin-user-grid">
        <PointsCard user={user} accountId={accountId} onChanged={onChanged} />
        <InterviewsCard user={user} accountId={accountId} onOpenReport={onOpenReport} />
      </div>
    </>
  );
}

function PointsCard({ user, accountId, onChanged }: { user: AdminUser; accountId: string; onChanged: () => Promise<void> }) {
  const [history, setHistory] = useState<PointEntry[] | null>(null);
  const [amount, setAmount] = useState("1");
  const [reason, setReason] = useState("");
  const [message, setMessage] = useState<{ text: string; ok: boolean }>();
  const [busy, setBusy] = useState(false);
  const base = `/api/admin/users/${user.id}/points`;

  async function loadHistory() {
    try {
      setHistory((await workspaceRequest<{ history: PointEntry[] }>(base, "GET", undefined, accountId)).history);
    } catch (e) {
      setMessage({ text: (e as Error).message, ok: false });
    }
  }
  useEffect(() => { void loadHistory(); }, [user.id]);

  async function adjust(sign: 1 | -1) {
    const value = Number(amount);
    if (!Number.isInteger(value) || value <= 0) { setMessage({ text: "請輸入大於 0 的整數點數。", ok: false }); return; }
    if (!reason.trim()) { setMessage({ text: "請填寫調整原因。", ok: false }); return; }
    if (sign < 0 && value > user.pointBalance) { setMessage({ text: `目前只有 ${user.pointBalance} 點，無法扣 ${value} 點。`, ok: false }); return; }
    setBusy(true);
    setMessage(undefined);
    try {
      await workspaceRequest(base, "POST", { delta: sign * value, reason: reason.trim() }, accountId);
      setReason("");
      setMessage({ text: sign > 0 ? `已增加 ${value} 點。` : `已扣除 ${value} 點。`, ok: true });
      await Promise.all([onChanged(), loadHistory()]);
    } catch (e) {
      setMessage({ text: (e as Error).message, ok: false });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card admin-card admin-points-card">
      <h2>點數</h2>
      <div className="admin-balance"><strong>{user.pointBalance}</strong><span>點</span></div>
      <label>點數
        <div className="admin-stepper">
          <button type="button" onClick={() => setAmount(String(Math.max(1, (Number(amount) || 1) - 1)))} aria-label="減少">−</button>
          <input type="number" min={1} step={1} value={amount} onChange={e => setAmount(e.target.value)} />
          <button type="button" onClick={() => setAmount(String((Number(amount) || 0) + 1))} aria-label="增加">＋</button>
        </div>
      </label>
      <label>原因
        <input placeholder="例如：活動贈送、補償、退款" maxLength={100} value={reason} onChange={e => setReason(e.target.value)} />
      </label>
      <div className="admin-point-actions">
        <button className="btn btn-primary" disabled={busy} onClick={() => void adjust(1)}>＋ 加點</button>
        <button className="btn btn-secondary" disabled={busy} onClick={() => void adjust(-1)}>− 扣點</button>
      </div>
      {message && <p role="status" className={message.ok ? "admin-message ok" : "admin-message admin-error"}>{message.text}</p>}
      <h3>點數紀錄</h3>
      {!history ? <p className="admin-muted">載入中……</p> : !history.length ? <p className="admin-muted">尚無點數紀錄。</p> : (
        <ul className="admin-ledger">
          {history.map((h, i) => (
            <li key={i}>
              <span className={h.delta > 0 ? "plus" : "minus"}>{h.delta > 0 ? `+${h.delta}` : h.delta}</span>
              <div><p>{h.reason}</p><small>{date(h.createdAt)} · {h.grantedBy ?? "系統"} · 餘額 {h.balanceAfter}</small></div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function InterviewsCard({ user, accountId, onOpenReport }: { user: AdminUser; accountId: string; onOpenReport: (session: Session) => void }) {
  const [sessions, setSessions] = useState<AdminSession[] | null>(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<string>();
  useEffect(() => {
    let active = true;
    workspaceRequest<{ interviews: AdminSession[] }>(`/api/admin/users/${user.id}/interviews`, "GET", undefined, accountId)
      .then(data => { if (active) setSessions(data.interviews); })
      .catch(e => { if (active) setError((e as Error).message); });
    return () => { active = false; };
  }, [user.id]);

  return (
    <div className="card admin-card">
      <h2>面試紀錄{sessions && <small>{sessions.length} 場</small>}</h2>
      {error ? <p role="alert" className="admin-error">{error}</p> : !sessions ? <p className="admin-muted">載入中……</p> : !sessions.length ? (
        <p className="admin-muted">這位使用者還沒有面試紀錄。</p>
      ) : (
        <div className="admin-sessions">
          {sessions.map(s => {
            const free = s.id.startsWith("free-");
            const mark = free ? null : scores(s).total;
            const expanded = open === s.id;
            const reviews = s.reportReview?.questions ?? [];
            return (
              <section key={s.id} className={expanded ? "admin-session open" : "admin-session"}>
                <button className="admin-session-head" onClick={() => setOpen(expanded ? undefined : s.id)} aria-expanded={expanded}>
                  <div>
                    <strong>{free ? "免費基礎練習" : s.target ? `${s.target.school} · ${s.target.department}` : "面試"}</strong>
                    <small>
                      {date(s.completedAt ?? s.updatedAt)} · {free ? "基礎" : isTextSession(s) ? "文字" : "語音"}面試
                      {s.noPortfolio ? "（無備審）" : ""} · {s.answers?.length ?? 0} 題
                    </small>
                  </div>
                  {!s.finished ? <span className="badge badge-amber">未完成</span>
                    : !free && !s.reportReview?.complete ? <span className="badge badge-gray">待 AI 評分</span> : null}
                  <span className="admin-session-score">
                    {mark === null ? "—" : Math.round(mark * 10) / 10}
                    {!free && mark !== null && <small>{grade(mark)}</small>}
                  </span>
                  <span className="admin-chevron" aria-hidden="true">{expanded ? "▴" : "▾"}</span>
                </button>
                {expanded && (
                  <div className="admin-session-body">
                    {!s.answers?.length ? <p className="admin-muted">這場面試沒有作答內容。</p> : s.answers.map((a, i) => {
                      const review = reviews.find(r => r.number === i + 1);
                      return (
                        <article key={i} className="admin-qa">
                          <header>
                            <span className="badge badge-purple">第 {i + 1} 題{a.kind === "followup" ? " · 追問" : a.kind === "restate" ? " · 重述" : ""}</span>
                            <small>{clock(a.duration)} · {a.mode === "voice" ? "語音" : "文字"}{a.timedOut ? " · 超時" : ""}</small>
                          </header>
                          <p className="admin-q">{a.question}</p>
                          <p className="admin-a">{a.text || <em>未作答</em>}</p>
                          {review && (
                            <div className="admin-qa-review">
                              <span>相關度 <b>{review.relevance ?? "—"}</b></span>
                              <span>一致性 <b>{review.consistency ?? (review.consistencyStatus === "pending" ? "待核對" : review.consistencyStatus === "not_applicable" ? "不適用" : "—")}</b></span>
                              {review.advice && <p>建議：{review.advice}</p>}
                            </div>
                          )}
                        </article>
                      );
                    })}
                    {!!s.answers?.length && <button className="btn btn-secondary" onClick={() => onOpenReport(s)}>查看完整報告</button>}
                  </div>
                )}
              </section>
            );
          })}
        </div>
      )}
    </div>
  );
}
