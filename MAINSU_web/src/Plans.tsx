import { useEffect, useState } from "react";
import { workspaceRequest } from "./workspace";

export type PlanPackage = { name: string; points: number; bonus: number; price: number; note: string };
export type PlanContent = { title: string; subtitle: string; description: string; packages: PlanPackage[]; features: string[] };
type PlansResponse = { content: PlanContent | null; updatedAt: string | null; updatedBy: string | null };

export const defaultPlans: PlanContent = {
  title: "個人化備審模擬面試",
  subtitle: "每場使用 1 點",
  description: "個人化備審模擬面試每場使用 1 點。",
  packages: [
    { name: "5 點方案", points: 5, bonus: 1, price: 150, note: "" },
    { name: "10 點方案", points: 10, bonus: 3, price: 300, note: "" },
  ],
  features: [
    "每人最多上傳 6 組備審資料，可沿用既有資料",
    "每場以 20 分鐘為基準，包含自我介紹、2 個備審主題與 2 題常見題庫",
    "每單元 1 題主問題、最多 2 次動態追問，自我介紹最多追問 1 次",
    "檢核回答與備審的一致性，提供加權總分、A～E 等第與逐題改善建議",
    "語音面試可選擇攝影機預覽，面部分析尚未開放",
  ],
};

export const packageSummary = (packages: PlanPackage[]) =>
  packages.map(p => p.bonus > 0 ? `買 ${p.points} 點送 ${p.bonus} 點，共 ${p.points + p.bonus} 點` : `${p.name}：${p.points} 點`).join("，");
export const packageNote = (p: PlanPackage) =>
  p.note || `含贈點共 ${p.points + p.bonus} 點，可練習 ${p.points + p.bonus} 場個人化面試。`;

// One request per page load; the editor refreshes it after saving.
let cached: Promise<PlansResponse> | null = null;
const fetchPlans = () => (cached ??= workspaceRequest<PlansResponse>("/api/plans").catch(error => { cached = null; throw error; }));

/** The saved plans, or the built-in defaults while loading or when nothing is saved. */
export function usePlans(): PlanContent {
  const [plans, setPlans] = useState<PlanContent>(defaultPlans);
  useEffect(() => {
    let active = true;
    fetchPlans().then(data => { if (active && data.content) setPlans(data.content); }).catch(() => {});
    return () => { active = false; };
  }, []);
  return plans;
}

const date = (value: string | null) => value ? new Date(value).toLocaleString("zh-TW", { dateStyle: "medium", timeStyle: "short" }) : "";

export function PlansEditor({ accountId }: { accountId: string }) {
  const [data, setData] = useState<PlansResponse | null>(null);
  const [error, setError] = useState("");
  const [draft, setDraft] = useState<PlanContent | null>(null);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ text: string; ok: boolean }>();

  useEffect(() => {
    workspaceRequest<PlansResponse>("/api/plans").then(result => {
      setData(result);
      setDraft(structuredClone(result.content ?? defaultPlans));
    }).catch(e => setError((e as Error).message));
  }, []);
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  if (error && !data) return <div className="card admin-card"><p role="alert" className="admin-error">{error}</p></div>;
  if (!draft || !data) return <div className="card admin-card"><p>載入中……</p></div>;

  const change = (patch: Partial<PlanContent>) => { setDraft({ ...draft, ...patch }); setDirty(true); setMessage(undefined); };
  const setPackage = (i: number, patch: Partial<PlanPackage>) =>
    change({ packages: draft.packages.map((p, n) => n === i ? { ...p, ...patch } : p) });
  const number = (value: string) => value === "" ? 0 : Math.trunc(Number(value));

  function applied(result: PlansResponse, text: string) {
    cached = Promise.resolve(result);
    setData(result);
    setDraft(structuredClone(result.content ?? defaultPlans));
    setDirty(false);
    setMessage({ text, ok: true });
  }
  async function save() {
    setBusy(true);
    setMessage(undefined);
    try {
      applied(await workspaceRequest<PlansResponse>("/api/admin/plans", "PUT", draft, accountId), "已儲存，首頁與購買方案頁現在會顯示新的內容。");
    } catch (e) {
      setMessage({ text: (e as Error).message, ok: false });
    } finally {
      setBusy(false);
    }
  }
  async function reset() {
    if (!window.confirm("確定要還原成系統預設的方案內容？目前儲存的內容會被刪除。")) return;
    setBusy(true);
    try {
      applied(await workspaceRequest<PlansResponse>("/api/admin/plans", "DELETE", undefined, accountId), "已還原成預設內容。");
    } catch (e) {
      setMessage({ text: (e as Error).message, ok: false });
    } finally {
      setBusy(false);
    }
  }
  function discard() {
    if (!window.confirm("放棄尚未儲存的修改？")) return;
    setDraft(structuredClone(data!.content ?? defaultPlans));
    setDirty(false);
    setMessage(undefined);
  }

  return (
    <>
      <div className="card admin-card guide-editor-bar">
        <div>
          <strong>{data.content ? `目前使用自訂內容 · ${data.updatedBy ?? "管理者"} 於 ${date(data.updatedAt)} 更新` : "目前使用系統預設內容"}</strong>
          <small>{dirty ? "有尚未儲存的修改。" : "修改後按「儲存」，首頁與購買方案頁會立即更新。"}</small>
        </div>
        <button className="btn btn-primary" disabled={busy || !dirty} onClick={() => void save()}>{busy ? "處理中…" : "儲存"}</button>
        <button className="btn btn-secondary" disabled={busy || !dirty} onClick={discard}>放棄修改</button>
        <button className="btn btn-ghost" disabled={busy || !data.content} onClick={() => void reset()}>還原預設內容</button>
        {message && <p role="status" className={message.ok ? "admin-message ok" : "admin-message admin-error"}>{message.text}</p>}
      </div>

      <div className="card admin-card plans-edit">
        <h2>方案說明</h2>
        <label>方案標題（首頁方案卡片）<input value={draft.title} maxLength={60} onChange={e => change({ title: e.target.value })} /></label>
        <label>副標題（首頁方案卡片）<input value={draft.subtitle} maxLength={100} onChange={e => change({ subtitle: e.target.value })} /></label>
        <label>購買方案頁說明<input value={draft.description} maxLength={200} onChange={e => change({ description: e.target.value })} /></label>
      </div>

      <div className="card admin-card plans-edit">
        <h2>點數方案<small>{draft.packages.length} 個，最多 6 個</small></h2>
        {draft.packages.map((p, i) => (
          <div key={i} className="plans-edit-package">
            <label>名稱<input value={p.name} maxLength={30} onChange={e => setPackage(i, { name: e.target.value })} /></label>
            <label>點數<input type="number" min={1} step={1} value={p.points} onChange={e => setPackage(i, { points: number(e.target.value) })} /></label>
            <label>贈點<input type="number" min={0} step={1} value={p.bonus} onChange={e => setPackage(i, { bonus: number(e.target.value) })} /></label>
            <label>價格（NT$）<input type="number" min={0} step={1} value={p.price} onChange={e => setPackage(i, { price: number(e.target.value) })} /></label>
            <label className="wide">說明（選填，空白時自動顯示「含贈點共 {p.points + p.bonus} 點……」）
              <input value={p.note} maxLength={200} onChange={e => setPackage(i, { note: e.target.value })} />
            </label>
            <div className="plans-edit-actions">
              <button className="btn btn-ghost" disabled={i === 0} onClick={() => { const next = [...draft.packages]; [next[i - 1], next[i]] = [next[i], next[i - 1]]; change({ packages: next }); }} aria-label="上移">↑</button>
              <button className="btn btn-ghost" disabled={draft.packages.length <= 1} onClick={() => change({ packages: draft.packages.filter((_, n) => n !== i) })}>刪除</button>
            </div>
          </div>
        ))}
        <button className="btn btn-secondary" disabled={draft.packages.length >= 6} onClick={() => change({ packages: [...draft.packages, { name: "", points: 1, bonus: 0, price: 0, note: "" }] })}>＋ 新增方案</button>
      </div>

      <div className="card admin-card plans-edit">
        <h2>方案特色<small>顯示在首頁方案卡片，最多 12 項</small></h2>
        <p className="admin-muted">第一行會自動列出各方案的點數與贈點（{packageSummary(draft.packages)}），下面是其餘的特色。</p>
        {draft.features.map((f, i) => (
          <div key={i} className="guide-edit-head">
            <input value={f} maxLength={150} onChange={e => change({ features: draft.features.map((x, n) => n === i ? e.target.value : x) })} aria-label={`第 ${i + 1} 項特色`} />
            <button className="btn btn-ghost" onClick={() => change({ features: draft.features.filter((_, n) => n !== i) })}>刪除</button>
          </div>
        ))}
        <button className="btn btn-secondary" disabled={draft.features.length >= 12} onClick={() => change({ features: [...draft.features, ""] })}>＋ 新增特色</button>
      </div>

      <div className="card admin-card plans-preview">
        <h2>預覽：購買方案頁</h2>
        <div className="plans-preview-grid">
          {draft.packages.map((p, i) => (
            <div key={i}>
              {p.bonus > 0 && <span className="badge badge-purple">加贈 {p.bonus} 點</span>}
              <strong>{p.name || "（未命名）"}</strong>
              <b>NT${p.price}</b>
              <small>{packageNote(p)}</small>
            </div>
          ))}
        </div>
      </div>
    </>
  );
}
