import { useEffect, useState, type FormEvent } from "react";

const categories = [
  { id: "statement", label: "學習歷程自述", limit: 1 },
  { id: "activities", label: "多元表現", limit: 60 },
  { id: "coursework", label: "課程學習成果", limit: 18 },
  { id: "other", label: "其他備審文件", limit: 18 },
] as const;
type Category = (typeof categories)[number]["id"];
type OptionalCategory = Exclude<Category, "statement">;
const optionalCategories = categories.filter(c => c.id !== "statement");
type Reuse = {portfolio?:string;library?:true;file:string;category:OptionalCategory;name:string;size:number};
type LibraryFile = {id:string;category:Category;name:string;size:number};
export type ApplicationTarget = { school: string; department: string };
type Portfolio = {
  id: string;
  school: string;
  department: string;
  submittedAt: string;
  status: "queued" | "parsing" | "analyzing" | "ready" | "failed";
  message: string;
  files: { id: string; name: string; category: Category; size: number; libraryId?: string }[];
};

type DeletionUsage = {used:number;limit:number};
type DeletionRequest = {id:string;portfolio:string;reason:string;status:"pending"|"approved"|"rejected";adminNote:string|null;deleteError:string|null;requestedAt:string;handledAt:string|null};

const pending = (portfolio: Portfolio) => ["queued", "parsing", "analyzing"].includes(portfolio.status);
const normalize = (value: string) => value.normalize("NFKC").toLowerCase().replace(/\s/g, "").replace(/臺/g, "台");
const sameTarget = (a: ApplicationTarget, b: ApplicationTarget) =>
  normalize(a.school) === normalize(b.school) && normalize(a.department) === normalize(b.department);

const statusLabels:Record<Portfolio['status'],string> = {queued:'等待分析',parsing:'讀取文件中',analyzing:'分析中',ready:'分析完成',failed:'待重試'};
function PortfolioIcon({kind='file'}:{kind?:'file'|'upload'|'school'|'plus'|'chevron'|'close'|'check'}) {
  const paths={file:'M13 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V10l-7-7z M13 3v7h7 M8 15h8 M8 18h6',upload:'M12 16V3 M7 8l5-5 5 5 M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4',school:'M3 10l9-6 9 6 M5 10v9 M19 10v9 M3 20h18 M9 11v8 M15 11v8',plus:'M12 5v14 M5 12h14',chevron:'M9 18l6-6-6-6',close:'M6 6l12 12 M18 6L6 18',check:'M5 12l4 4L19 6'};
  return <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[kind]}/></svg>;
}
function StatusPill({status}:{status:Portfolio['status']}){return <span className={`portfolio-status-pill ${status}`}><i/>{statusLabels[status]}</span>;}
const fileSize=(bytes:number)=>bytes>=1024*1024?`${(bytes/1024/1024).toFixed(1)} MB`:`${Math.max(1,Math.round(bytes/1024))} KB`;

async function readApi<T>(url: string, options?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url, options);
  } catch (error) {
    if (options?.signal?.aborted) throw error;
    throw new Error("暫時無法連線，請稍後重試。");
  }
  const payload = await response.json().catch(() => null);
  if (!response.ok || payload === null) {
    throw new Error(payload?.error || "暫時無法取得資料，請重新載入。");
  }
  return payload as T;
}

function errorText(error: unknown) {
  return error instanceof Error ? error.message : "操作未完成，請再試一次。";
}

function SupplementDocuments({ portfolio, library, category, onSave }: {
  portfolio: Portfolio;
  library: LibraryFile[];
  category: (typeof optionalCategories)[number];
  onSave: (portfolio: Portfolio) => void;
}) {
  const [selected, setSelected] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const existing = portfolio.files.filter(file => file.category === category.id);
  const remaining = category.limit - existing.length;
  const options = library.filter(file => file.category === category.id && !existing.some(item => item.libraryId === file.id));
  const fileIds = selected.filter(id => options.some(file => file.id === id));

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving || pending(portfolio) || !fileIds.length || fileIds.length > remaining) return;
    setSaving(true);
    setError("");
    setMessage("");
    try {
      const result = await readApi<Portfolio>(`/api/portfolios/${portfolio.id}/${category.id}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ fileIds }),
      });
      setSelected([]);
      onSave(result);
      setMessage(result.files.length > portfolio.files.length ? `${category.label}已加入，系統會重新分析這組備審。` : "勾選的文件已包含在這組備審中。");
    } catch (failure) {
      setError(errorText(failure));
    } finally {
      setSaving(false);
    }
  }

  return <details className="portfolio-supplement">
    <summary>補選{category.label}</summary>
    {remaining <= 0 ? <p>這組備審的{category.label}已達上限。</p> : options.length ? <form onSubmit={submit}>
      <fieldset disabled={saving || pending(portfolio)}>
        <legend>從個人文件庫勾選，還可加入 {remaining} 份</legend>
        <div className="portfolio-supplement-files">{options.map(file => {
          const checked = fileIds.includes(file.id);
          return <label key={file.id}>
            <input type="checkbox" checked={checked} disabled={!checked && fileIds.length >= remaining}
              onChange={event => setSelected(current => event.target.checked ? [...current, file.id] : current.filter(id => id !== file.id))}/>
            <span>{file.name}</span>
          </label>;
        })}</div>
        <button className="portfolio-primary" type="submit" disabled={!fileIds.length || fileIds.length > remaining}>
          {saving ? "儲存中…" : "加入並重新分析"}
        </button>
      </fieldset>
    </form> : <p>可先在個人文件庫上傳{category.label} PDF。</p>}
    {pending(portfolio) && <p>這組備審正在分析，完成後可補選。</p>}
    {message && <p role="status">{message}</p>}
    {error && <p className="portfolio-error" role="alert">{error}</p>}
  </details>;
}

export function PortfolioManager({ applicationTargets, onTargetsChanged }: { applicationTargets: ApplicationTarget[]; onTargetsChanged?:()=>void }) {
  const [records, setRecords] = useState<Portfolio[]>();
  const [library,setLibrary]=useState<LibraryFile[]>([]);
  const [libraryError,setLibraryError]=useState("");
  const [libraryCategory,setLibraryCategory]=useState<Category>("activities");
  const [libraryUpload,setLibraryUpload]=useState<File>();
  const [libraryBusy,setLibraryBusy]=useState(false);
  const [active, setActive] = useState<string>();
  const [target, setTarget] = useState({ school: "", department: "" });
  const [statement, setStatement] = useState<File>();
  const [reuse,setReuse]=useState<Reuse[]>([]);
  const [adding, setAdding] = useState(false);
  const [dragging,setDragging]=useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [saving, setSaving] = useState(false);
  const [retrying, setRetrying] = useState<string>();
  const [refresh, setRefresh] = useState(0);
  const [error, setError] = useState("");
  const [loadError, setLoadError] = useState("");
  const [deletions, setDeletions] = useState<Record<string, DeletionRequest>>({});
  const [deleteUsage, setDeleteUsage] = useState<DeletionUsage>();
  const [deletionLoadError, setDeletionLoadError] = useState("");
  const [deleting, setDeleting] = useState<Portfolio>();
  const [removeSchool,setRemoveSchool]=useState(false);
  const [deleteReason, setDeleteReason] = useState("");
  const [deleteError, setDeleteError] = useState("");
  const [deleteSaving, setDeleteSaving] = useState(false);
  const [deleteSuccess, setDeleteSuccess] = useState("");
  const selected = records?.find((portfolio) => portfolio.id === active);
  const duplicate = records?.find((portfolio) => sameTarget(portfolio, target));
  const savedTargets = applicationTargets.filter((entry, index) =>
    applicationTargets.findIndex((candidate) => sameTarget(candidate, entry)) === index);
  const selectedTarget = savedTargets.findIndex((entry) => sameTarget(entry, target));
  const polling = records?.some(pending) ?? false;
  const awaitingDeletion = Object.values(deletions).some(request => request.status === "pending");
  const remainingDeletes = deleteUsage ? deleteUsage.limit - deleteUsage.used : 0;

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const [list, requests] = await Promise.all([
          readApi<Portfolio[]>("/api/portfolios", { signal: controller.signal }),
          readApi<DeletionUsage & {requests:DeletionRequest[]}>("/api/portfolio-deletions", { signal: controller.signal })
            .catch((failure) => {
              if (!controller.signal.aborted) setDeletionLoadError(errorText(failure));
              return null;
            }),
        ]);
        if (!controller.signal.aborted) {
          setRecords(list);
          if (requests) {
            setDeletions(Object.fromEntries(requests.requests.map(r => [r.portfolio, r])));
            setDeleteUsage({used:requests.used,limit:requests.limit});
            setDeletionLoadError("");
          }
          setLoadError("");
        }
      } catch (failure) {
        if (!controller.signal.aborted) setLoadError(errorText(failure));
      }
    }
    void load();
    const timer = polling || awaitingDeletion ? window.setInterval(load, polling ? 2000 : 15_000) : undefined;
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [polling, awaitingDeletion, refresh]);

  useEffect(() => {
    const controller = new AbortController();
    void readApi<LibraryFile[]>("/api/portfolio-library", {signal:controller.signal}).then(files=>{
      if(!controller.signal.aborted)setLibrary(files);
    }).catch(failure=>{if(!controller.signal.aborted)setLibraryError(errorText(failure));});
    return ()=>controller.abort();
  }, []);

  async function uploadLibraryFile(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if(!libraryUpload || libraryBusy)return;
    if(!/\.pdf$/i.test(libraryUpload.name) || !libraryUpload.size || libraryUpload.size > 5 * 1024 * 1024){
      setLibraryError("請選擇 5 MB 以內的 PDF。");
      return;
    }
    const form=event.currentTarget;
    const payload=new FormData();
    payload.append("category",libraryCategory);
    payload.append("file",libraryUpload);
    setLibraryBusy(true);
    setLibraryError("");
    try{
      const file=await readApi<LibraryFile>("/api/portfolio-library",{method:"POST",body:payload});
      setLibrary(current=>current.some(item=>item.id===file.id)?current:[...current,file]);
      setLibraryUpload(undefined);
      form.reset();
    }catch(failure){
      setLibraryError(errorText(failure));
    }finally{
      setLibraryBusy(false);
    }
  }

  async function removeLibraryFile(file:LibraryFile){
    if(libraryBusy || !window.confirm(`要從文件庫刪除「${file.name}」嗎？已提交的校系備審會保留這份文件。`))return;
    setLibraryBusy(true);
    setLibraryError("");
    try{
      await readApi(`/api/portfolio-library/${file.id}`,{method:"DELETE"});
      setLibrary(current=>current.filter(item=>item.id!==file.id));
      setReuse(current=>current.filter(item=>!(item.library&&item.file===file.id)));
    }catch(failure){
      setLibraryError(errorText(failure));
    }finally{
      setLibraryBusy(false);
    }
  }


  function chooseStatement(files: FileList | null) {
    if (!files?.length) return;
    const file = files[0];
    if (files.length !== 1 || !/\.pdf$/i.test(file.name) || !file.size || file.size > 5 * 1024 * 1024) {
      setError("請上傳 1 份 5 MB 以內的學習歷程自述 PDF。");
      return;
    }
    setStatement(file);
    setConfirmed(false);
    setError("");
  }

  function chooseOptionalFile(category: OptionalCategory, value: string) {
    const [portfolio, file] = value.split(":");
    const fromLibrary = portfolio === "library";
    const source = fromLibrary
      ? library.find(f => f.id === file && f.category === category)
      : records?.find(r => r.id === portfolio)?.files.find(f => f.id === file && f.category === category);
    if (!source) return;
    if (reuse.filter(r => r.category === category).length >= categories.find(c => c.id === category)!.limit) {
      setError("已達此類別檔案數量上限。");
      return;
    }
    setReuse(current => [...current, {
      ...(fromLibrary ? { library: true as const } : { portfolio }),
      file, category, name: source.name, size: source.size,
    }]);
    setConfirmed(false);
    setError("");
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (selectedTarget<0 || !statement || duplicate || saving) return;
    if (!confirmed) {
      setConfirmed(true);
      return;
    }
    const form = new FormData();
    form.append("school", target.school);
    form.append("department", target.department);
    form.append("reuse",JSON.stringify(reuse));
    form.append("statement", statement);
    setError("");
    setSaving(true);
    try {
      const portfolio = await readApi<Portfolio>("/api/portfolios", { method: "POST", body: form });
      setRecords((current) => [portfolio, ...(current ?? []).filter(({ id }) => id !== portfolio.id)]);
      setActive(portfolio.id);
      setAdding(false);
      setTarget({ school: "", department: "" });
      setStatement(undefined);
      setReuse([]);
      setConfirmed(false);
      setRefresh((previous) => previous + 1);
    } catch (failure) {
      setError(errorText(failure));
      setRefresh((previous) => previous + 1);
    } finally {
      setSaving(false);
    }
  }

  async function retry(portfolio: Portfolio) {
    setRetrying(portfolio.id);
    setError("");
    try {
      const updated = await readApi<Portfolio>(`/api/portfolios/${portfolio.id}/retry`, { method: "POST" });
      setRecords((current) => current?.map((record) => (record.id === updated.id ? updated : record)));
    } catch (failure) {
      setError(errorText(failure));
    } finally {
      setRetrying(undefined);
    }
  }

  function openDelete(portfolio: Portfolio, removeTarget = false) {
    setDeleting(portfolio);
    setRemoveSchool(removeTarget);
    setDeleteReason("");
    setDeleteError("");
  }

  async function submitDelete(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!deleting || !deleteUsage || deleteSaving) return;
    const submission = deleting;
    const selfService = remainingDeletes > 0;
    const reason = deleteReason.trim();
    if (!selfService && reason.length < 2) { setDeleteError("請填寫刪除原因（至少 2 個字）。"); return; }
    setDeleteSaving(true);
    setDeleteError("");
    try {
      const payload = { portfolio: submission.id, submittedAt: submission.submittedAt, removeTarget: removeSchool };
      const headers = { "Content-Type": "application/json" };
      if (selfService) {
        const usage = await readApi<DeletionUsage>("/api/portfolio-deletions", {
          method: "DELETE", headers, body: JSON.stringify(payload),
        });
        setDeleteUsage(usage);
        setRecords(current => current?.filter(record => record.id !== submission.id || record.submittedAt !== submission.submittedAt));
        setActive(undefined);
        if(removeSchool)onTargetsChanged?.();
        setDeleteSuccess(removeSchool?`${submission.school} · ${submission.department} 已從申請校系移除。`:`${submission.school} · ${submission.department} 的備審資料已刪除，現在可以重新上傳。`);
      } else {
        const created = await readApi<DeletionRequest>("/api/portfolio-deletions", {
          method: "POST", headers, body: JSON.stringify({ ...payload, reason }),
        });
        setDeletions(current => ({ ...current, [created.portfolio]: created }));
      }
      setDeleting(undefined);
      setRefresh(current => current + 1);
    } catch (failure) {
      setDeleteError(`${selfService ? "刪除失敗" : "申請失敗"}：${errorText(failure)}`);
    } finally {
      setDeleteSaving(false);
    }
  }

  const startAdding=()=>{setAdding(true);setTarget({school:"",department:""});setStatement(undefined);setReuse([]);setConfirmed(false);setError("");};
  const cancelAdding=()=>{setAdding(false);setTarget({school:"",department:""});setStatement(undefined);setReuse([]);setConfirmed(false);setError("");setDragging(false);};
  const totalFiles=Number(!!statement) + reuse.length;
  const changeTarget=(next:ApplicationTarget)=>{setTarget(next);setConfirmed(false);setError("");};
  return <div className="portfolio-workspace portfolio-redesign">
    {!adding?<>
      <section className="portfolio-panel portfolio-personal-library" aria-labelledby="library-title">
        <div className="portfolio-library-title">
          <span className="portfolio-hero-icon"><PortfolioIcon kind="file"/></span>
          <div><h2 id="library-title">個人文件庫</h2><p>選填的備審文件上傳一次，就能供不同校系選用。</p></div>
        </div>
        <form className="portfolio-fields library-upload" onSubmit={uploadLibraryFile}>
          <label className="library-field">文件類型
            <select value={libraryCategory} disabled={libraryBusy} onChange={e=>setLibraryCategory(e.target.value as Category)}>
              {optionalCategories.map(c=><option key={c.id} value={c.id}>{c.label}（{library.filter(f=>f.category===c.id).length} / {c.limit}）</option>)}
            </select>
          </label>
          <label className="library-field">PDF 檔案
            <span className="library-file-picker">
              <input type="file" className="library-file-input" aria-label="選擇文件庫 PDF" required accept=".pdf,application/pdf"
                disabled={libraryBusy} onChange={e=>setLibraryUpload(e.target.files?.[0])}/>
              <PortfolioIcon kind="upload"/>
              <span className="library-file-label">{libraryUpload?.name ?? "選擇 PDF"}<small>{libraryUpload ? fileSize(libraryUpload.size) : "每份上限 5 MB"}</small></span>
            </span>
          </label>
          <button className="portfolio-primary library-submit" type="submit" disabled={libraryBusy||!libraryUpload}>
            {libraryBusy?"上傳中…":"上傳至文件庫"}
          </button>
        </form>
        {libraryError&&<p role="alert" className="portfolio-error">{libraryError}</p>}
        {!!library.length&&<ul className="portfolio-file-list">{library.map(file=><li key={file.id}>
          <div className="portfolio-file-name"><strong>{file.name}</strong><small>{categories.find(c=>c.id===file.category)?.label} · {fileSize(file.size)}</small></div>
          <button type="button" className="portfolio-remove" disabled={libraryBusy} onClick={()=>void removeLibraryFile(file)}>刪除</button>
        </li>)}</ul>}
      </section>
      <section className="portfolio-panel portfolio-library-head">
        <div className="portfolio-library-title"><span className="portfolio-hero-icon"><PortfolioIcon kind="school"/></span><div><h2>我的備審資料</h2><p>依申請校系管理備審文件與分析進度。</p></div></div>
        <button className="portfolio-primary" type="button" disabled={!records} onClick={startAdding}><PortfolioIcon kind="plus"/> 新增校系備審</button>
      </section>
      {loadError&&<div className="portfolio-panel portfolio-load-error" role="alert">{loadError}<button type="button" onClick={()=>setRefresh(n=>n+1)}>重新載入</button></div>}
      {deleteSuccess&&<div className="portfolio-confirmation" role="status">{deleteSuccess}</div>}
      {!loadError&&!records&&<section className="portfolio-panel" role="status">載入校系中…</section>}
      {records?.length===0&&<section className="portfolio-panel portfolio-empty"><span className="portfolio-hero-icon"><PortfolioIcon kind="upload"/></span><h3>尚未上傳備審資料</h3><p>新增申請校系的備審文件，開始準備個人化面試。</p><button className="portfolio-primary" type="button" onClick={startAdding}><PortfolioIcon kind="plus"/> 上傳備審資料</button></section>}
      {!!records?.length&&<div className={`portfolio-browser ${selected?'has-selection':''}`}>
        <section className="portfolio-panel portfolio-collection"><div className="portfolio-section-heading"><h2>已提交備審的校系</h2><span className="portfolio-count">{records.length} 組</span></div>
          <div className="portfolio-school-list">{records.map((record)=><button type="button" key={record.id} className="portfolio-school-card" aria-expanded={active===record.id} onClick={()=>{setActive(active===record.id?undefined:record.id);setError("");}}>
            <span className="portfolio-school-icon"><PortfolioIcon kind="school"/></span><span className="portfolio-school-content"><strong>{record.school}</strong><span>{record.department}</span><span className="portfolio-school-meta"><StatusPill status={record.status}/><small>{record.files.length} 份文件</small>{deletions[record.id]?.status==="pending"&&<span className="portfolio-delete-tag">刪除審核中</span>}</span></span><PortfolioIcon kind="chevron"/>
          </button>)}</div>
        </section>
        {selected&&<section className="portfolio-panel portfolio-detail"><div className="portfolio-detail-head"><div><small>備審文件</small><h2>{selected.school}</h2><p>{selected.department}</p></div><div className="portfolio-detail-actions"><StatusPill status={selected.status}/>{deletions[selected.id]?.status==="pending"?<span className="portfolio-delete-tag">刪除審核中</span>:<><button type="button" className="portfolio-delete-button" disabled={!deleteUsage || !!deletionLoadError} onClick={()=>openDelete(selected)}>{deleteUsage && remainingDeletes === 0 ? "申請刪除自述" : "刪除學習歷程自述"}</button><button type="button" className="portfolio-delete-button" disabled={!deleteUsage || !!deletionLoadError} onClick={()=>openDelete(selected,true)}>{deleteUsage && remainingDeletes === 0 ? "申請刪除校系" : "刪除校系"}</button></>}</div></div>
          {deletionLoadError&&<div className="portfolio-load-error" role="alert">{deletionLoadError}<button type="button" onClick={()=>setRefresh(n=>n+1)}>重新載入</button></div>}
          {deletions[selected.id]?.status==="pending"&&<div className="portfolio-delete-notice" role="status"><strong>{deletions[selected.id].deleteError ? "管理員刪除失敗，等待重新處理" : "已送出刪除申請，等待管理員處理"}</strong><p>申請時間：{new Date(deletions[selected.id].requestedAt).toLocaleString("zh-TW",{dateStyle:"medium",timeStyle:"short"})}</p><p>原因：{deletions[selected.id].reason}</p></div>}
          {deletions[selected.id]?.status==="rejected"&&<div className="portfolio-delete-notice rejected" role="status"><strong>上次的刪除申請未通過</strong>{deletions[selected.id].adminNote&&<p>管理者說明：{deletions[selected.id].adminNote}</p>}<p>如仍需刪除，可以再次申請。</p></div>}
          {pending(selected)&&<div className="portfolio-processing" role="status"><span className="portfolio-spinner"/>{statusLabels[selected.status]}…</div>}
          {selected.status==='failed'&&<div className="portfolio-processing failed" role="status">{selected.message || "分析未完成，請重試。"}<button type="button" className="portfolio-primary" disabled={!!retrying} onClick={()=>retry(selected)}>{retrying?'重新分析中…':'重新分析原檔'}</button></div>}
          {categories.map(category=>{const { id, label } = category;const files=selected.files.filter(f=>f.category===id);return <div className="portfolio-file-group" key={id}><div className="portfolio-section-heading"><h3>{label}</h3><span className="portfolio-count">{files.length} 份</span></div>{files.length?<ul className="portfolio-file-list">{files.map(file=><li key={file.id}><span className="portfolio-pdf-icon">PDF</span><div className="portfolio-file-name"><strong>{file.name}</strong><small>{fileSize(file.size)}</small></div><a className="portfolio-file-link" href={`/api/portfolios/${selected.id}/files/${file.id}`}>查看 <PortfolioIcon kind="chevron"/></a></li>)}</ul>:<div className="portfolio-empty-category">未提供</div>}
            {category.id !== "statement" && <SupplementDocuments key={selected.id} portfolio={selected} library={library} category={category}
              onSave={updated => setRecords(current => current?.map(record => record.id === updated.id ? updated : record))}/>}
          </div>;})}
        </section>}
      </div>}
      {deleting&&deleteUsage&&<div className="portfolio-modal-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget&&!deleteSaving)setDeleting(undefined);}}>
        <form className="portfolio-modal" role="dialog" aria-modal="true" aria-labelledby="delete-title" onSubmit={submitDelete}>
          <h2 id="delete-title">{remainingDeletes > 0 ? "刪除" : "申請刪除"}{removeSchool?"校系":"學習歷程自述"}</h2>
          <p className="portfolio-modal-target">{deleting.school} · {deleting.department}（{deleting.files.length} 份文件）</p>
          <p className="portfolio-modal-quota">剩餘自助刪除 <b>{remainingDeletes} / {deleteUsage.limit}</b> 次，各校系共用。</p>
          <p className="portfolio-modal-hint">{removeSchool?"此校系及學習歷程自述將一併移除。":"校系會保留，之後可重新上傳學習歷程自述。"}文件庫及其他校系已選用的內容會保留。</p>
          {remainingDeletes > 0 ? <p className="portfolio-modal-hint">刪除無法復原，成功後扣除 1 次自助刪除次數。</p> : <>
            <p className="portfolio-modal-hint">自助刪除次數已用完，請填寫原因。管理員刪除後，系統會通知你。</p>
            <label htmlFor="delete-reason">刪除原因（必填）</label>
            <textarea id="delete-reason" rows={4} maxLength={500} disabled={deleteSaving} value={deleteReason} onChange={e=>{setDeleteReason(e.target.value);setDeleteError("");}}/>
          </>}
          <div className="portfolio-modal-meta"><span role="alert">{deleteError}</span>{remainingDeletes === 0 && <small>{deleteReason.trim().length}/500</small>}</div>
          <div className="portfolio-modal-actions"><button type="button" className="portfolio-secondary" disabled={deleteSaving} onClick={()=>setDeleting(undefined)}>取消</button><button type="submit" className="portfolio-danger" disabled={deleteSaving || (remainingDeletes === 0 && deleteReason.trim().length < 2)}>{remainingDeletes > 0 ? (deleteSaving ? "刪除中…" : "確認刪除") : (deleteSaving ? "送出中…" : "送出申請")}</button></div>
        </form>
      </div>}
    </>:<form className="portfolio-panel portfolio-upload-form" onSubmit={submit}>
      <div className="portfolio-upload-heading"><div className="portfolio-library-title"><span className="portfolio-hero-icon"><PortfolioIcon kind="upload"/></span><div><h2>新增校系備審</h2><p>為校系上傳學習歷程自述，並選用文件庫中的其他資料。</p></div></div><button type="button" className="portfolio-close" aria-label="取消新增" disabled={saving} onClick={cancelAdding}><PortfolioIcon kind="close"/></button></div>
      <div className="portfolio-steps"><span className={!target.school||!target.department?'active':'done'}><b>1</b> 選擇校系</span><i/><span className={target.school&&target.department&&!confirmed?'active':confirmed?'done':''}><b>2</b> 上傳文件</span><i/><span className={confirmed?'active':''}><b>3</b> 確認提交</span></div>
      <fieldset disabled={saving}>
        <section className="portfolio-upload-section"><div className="portfolio-section-heading"><h3>申請校系</h3></div>
          <div className="portfolio-fields"><label>從已儲存的申請校系選擇<select required disabled={!savedTargets.length} value={selectedTarget<0?'':String(selectedTarget)} onChange={e=>changeTarget(e.target.value===''?{school:'',department:''}:savedTargets[Number(e.target.value)])}><option value="">請選擇申請校系</option>{savedTargets.map((t,i)=><option key={i} value={i}>{t.school} · {t.department}</option>)}</select></label></div>
          {!savedTargets.length&&<p className="portfolio-error" role="status">尚未儲存申請校系，請先至「申請校系」頁面新增並儲存校系。</p>}
        </section>
        {duplicate?<div className="portfolio-duplicate"><span>這個校系已提交備審。</span><button type="button" className="portfolio-primary" onClick={()=>{setActive(duplicate.id);cancelAdding();}}>查看檔案</button></div>:<>
          <section className="portfolio-upload-section">
            <div className="portfolio-section-heading">
              <div>
                <h3>學習歷程自述</h3>
                <p>每個校系需各自上傳 1 份 PDF，檔案上限 5 MB。</p>
              </div>
              <span className="portfolio-required required">必傳</span>
            </div>
            {statement ? <ul className="portfolio-file-list"><li>
              <span className="portfolio-pdf-icon">PDF</span>
              <div className="portfolio-file-name"><strong>{statement.name}</strong><small>{fileSize(statement.size)}</small></div>
              <button type="button" className="portfolio-remove" aria-label={"移除 " + statement.name} onClick={() => {
                setStatement(undefined);
                setConfirmed(false);
              }}><PortfolioIcon kind="close"/></button>
            </li></ul> : <label className={dragging ? "portfolio-dropzone dragging" : "portfolio-dropzone"}
              onDragOver={e => {e.preventDefault(); if (!saving) setDragging(true);}}
              onDragLeave={() => setDragging(false)}
              onDrop={e => {e.preventDefault(); setDragging(false); if (!saving) chooseStatement(e.dataTransfer.files);}}>
              <input type="file" accept=".pdf,application/pdf" aria-label="上傳學習歷程自述 PDF"
                onChange={e => {chooseStatement(e.currentTarget.files); e.currentTarget.value = "";}}/>
              <span className="portfolio-upload-icon"><PortfolioIcon kind="upload"/></span>
              <strong>選擇 PDF 或拖曳至此</strong>
            </label>}
          </section>
          <section className="portfolio-upload-section">
            <div className="portfolio-section-heading"><div><h3>選用其他備審文件</h3><p>可依校系選用個人文件庫或先前已上傳的文件。</p></div></div>
            <div className="portfolio-optional-list">
              {optionalCategories.map(category => {
                const chosen = reuse.filter(file => file.category === category.id);
                const personal = library.filter(f => f.category === category.id && !chosen.some(x => x.library && x.file === f.id));
                const existing = records?.flatMap(r => r.files
                  .filter(f => f.category === category.id && !chosen.some(x => x.portfolio === r.id && x.file === f.id))
                  .map(f => ({ file: f, portfolio: r }))) ?? [];
                const haveFiles = personal.length + existing.length > 0;
                return <div className="portfolio-optional-group" key={category.id}>
                  <div className="portfolio-optional-row">
                    <div><h4>{category.label}</h4><small>已選 {chosen.length} / {category.limit} 份</small></div>
                    <select value="" aria-label={"選用" + category.label}
                      disabled={!haveFiles || chosen.length >= category.limit}
                      onChange={e => chooseOptionalFile(category.id, e.target.value)}>
                      <option value="">{haveFiles ? "選擇已上傳的 PDF" : "沒有可選用的 PDF"}</option>
                      {personal.map(f => <option key={f.id} value={"library:" + f.id}>{f.name}（個人文件庫）</option>)}
                      {existing.map(({file, portfolio}) => <option key={portfolio.id + file.id} value={portfolio.id + ":" + file.id}>{file.name} · {portfolio.school}</option>)}
                    </select>
                  </div>
                  {!!chosen.length && <ul className="portfolio-file-list">{chosen.map(file =>
                    <li key={(file.portfolio ?? "library") + file.file}>
                      <div className="portfolio-file-name"><strong>{file.name}</strong><small>{fileSize(file.size)}</small></div>
                      <button type="button" className="portfolio-remove" aria-label={"移除 " + file.name} onClick={() => {
                        setReuse(current => current.filter(item => item !== file));
                        setConfirmed(false);
                      }}><PortfolioIcon kind="close"/></button>
                    </li>)}</ul>}
                </div>;
              })}
            </div>
          </section>
        </>}
        {confirmed&&!duplicate&&<div className="portfolio-confirmation" role="status"><span className="portfolio-hero-icon"><PortfolioIcon kind="check"/></span><div><strong>確認提交備審</strong><p>{target.school} · {target.department}，共 {totalFiles} 份文件。提交後可從個人文件庫補選三類選填文件。</p></div></div>}
        {error&&<p className="portfolio-error" role="alert">{error}</p>}
        <div className="portfolio-actions"><button type="button" className="portfolio-secondary" onClick={cancelAdding}>取消</button>{!duplicate&&<button className="portfolio-primary" type="submit" disabled={selectedTarget<0||!statement||saving}>{saving?'提交中…':confirmed?'確認提交':'檢查並送出'}<PortfolioIcon kind="chevron"/></button>}</div>
      </fieldset>
    </form>}
    {!adding&&error&&<p className="portfolio-error" role="alert">{error}</p>}
  </div>;
}
