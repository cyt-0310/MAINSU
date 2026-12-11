import { Fragment, useEffect, useState, type ReactNode } from "react";
import { workspaceRequest } from "./workspace";

type Target = "dashboard" | "profile" | "upload" | "prepare" | "history" | "plans" | "settings";

export type Audience = "all" | "free" | "paid" | "admin";
export type GuideSection = { id: string; title: string; summary: string; body: string; audience: Audience };
export type GuideFaq = { q: string; a: string; audience: Audience };
export type GuideContent = { sections: GuideSection[]; faqs: GuideFaq[] };
type GuideResponse = { content: GuideContent | null; updatedAt: string | null; updatedBy: string | null };

const audienceText: Record<Audience, string> = { all: "所有人", free: "免費版", paid: "付費版", admin: "管理者" };

// Built-in sections keep their shortcut buttons; sections an administrator adds have none.
const shortcuts: Record<string, [Target, string]> = {
  free: ["dashboard", "前往總覽"],
  schools: ["profile", "前往申請校系"],
  portfolio: ["upload", "前往備審資料"],
  interview: ["prepare", "前往面試準備"],
  report: ["history", "前往面試紀錄"],
  history: ["history", "前往面試紀錄"],
  points: ["plans", "前往購買方案"],
  account: ["settings", "前往帳號設定"],
};

export const defaultGuide: GuideContent = {
  sections: [
    {
      id: "free", title: "免費版總覽", audience: "free",
      summary: "在總覽查看常見題庫狀態與付費版功能。",
      body: `- **常見題庫練習**：在總覽的「常見題庫練習」按「開始練習」，選擇校系與作答方式後，系統會先請你自我介紹，再依科系抽 3 題常見題庫。自我介紹和常見題都只依回答中的關鍵字追問，自介最多 1 次、常見題每題最多 2 次。全場以 15 分鐘為基準，剩餘不足 60 秒時停止出題。已提出的最後一題可用足單題作答時間。
- 免費版每天可以練習 **3 次**（台灣時間每天 0 點重新計算）；不扣點，也不需要上傳備審。
- 自我介紹是固定開場。常見題和關鍵字追問會優先避開最近幾場已問過的內容。
- 關鍵字追問會用課堂、社團或日常生活的情境，一次問一個重點。
- 免費版報告可回看作答，每道主問題與追問各有一則簡短建議。完整度、相關度和分數趨勢是付費版功能。
- 在「面試紀錄」的題庫練習頁可切換「免費版」與「付費版」。紀錄依開始練習時的方案分類。升級後，免費期間的紀錄仍是簡短建議。切回免費版後，仍可在「付費版」查看當時的詳細報告與成長趨勢。
- 上傳備審、依備審出題的完整面試屬於付費版功能，可到「購買方案」查看。`,
    },
    {
      id: "start", title: "快速開始", audience: "paid",
      summary: "第一次使用，照這 4 步就能完成一場個人化模擬面試。",
      body: `1. **填寫姓名** 到「帳號設定」填寫姓名或暱稱。沒有填寫姓名無法開始面試。
2. **新增申請校系** 到「申請校系」選擇想申請的學校與科系，最多 6 組。
3. **上傳備審資料** 到「備審資料」為校系上傳 PDF，等待系統分析完成（狀態顯示「分析完成」）。
4. **開始模擬面試** 在「總覽」按「開始新的模擬面試」，選擇校系與作答方式。語音面試須先完成麥克風測試。`,
    },
    {
      id: "schools", title: "申請校系", audience: "all",
      summary: "設定你要準備的學校與科系，面試題目會依校系出題。",
      body: `- 從清單搜尋並選擇學校與科系，最多可儲存 **6 組**。
- 儲存後可調整志願順序。尚未綁定備審的校系可以直接刪除；已綁定備審的校系可到「備審資料」處理。
- 校系資料會同步到你的帳號，換電腦登入也看得到。`,
    },
    {
      id: "portfolio", title: "備審資料", audience: "paid",
      summary: "上傳備審 PDF，系統會讀取內容並產生與你經歷相關的面試題目。",
      body: `## 上傳規則
- 每個校系各自上傳 **1 份學習歷程自述**。已上傳的自述不會出現在文件選單。
- 多元表現（最多 **60 份**）、課程學習成果（最多 **18 份**）與其他備審（最多 **18 份**）可先上傳到個人文件庫，再由各校系選用。
- 已提交的校系可在各類區塊補勾選多元表現、課程學習成果和其他備審文件。送出後，系統會重新分析這組備審。
- 每份檔案須為 **PDF**，大小上限 **5 MB**，不能加密。
## 分析狀態
- **等待分析／讀取文件中／分析中**：系統正在處理，一份 PDF 可能需要數分鐘，頁面會自動更新。
- **分析完成**：可以開始個人化面試。
- **待重試**：分析沒有完成，按「重新分析原檔」即可再試一次，不用重新上傳。
- 系統提示找不到可用的學習事件時，請確認是否上傳了正確校系的備審 PDF。若要換檔，請先刪除這組備審。
## 刪除備審
- 可刪除校系的學習歷程自述，也可將該校系一併移除。個人文件庫及其他校系的資料會保留。
- 每個帳號有 **3 次自助刪除**，各校系共用。確認後，只有刪除成功才會扣除一次。
- 用完自助次數後，按 **「申請刪除」** 並填寫原因。管理員完成刪除後，系統會彈出通知。
- 刪除成功後可重新上傳該校系的備審。若刪除失敗，原資料會保留，該校系仍不能重傳。`,
    },
    {
      id: "interview", title: "模擬面試", audience: "paid",
      summary: "選擇校系與作答方式，系統會依你的回答即時追問。",
      body: `## 作答方式
- **語音面試**：用說的回答，提供整體評估與口語分析（語速、贅字、停頓）。開始前須完成麥克風測試。
- **文字面試**：用打字回答。依完整度、相關度與適用的備審一致性計算總分。
## 麥克風測試與攝影機預覽
- 按「測試麥克風」並說一句話，看到辨識結果後即可完成測試。
- 語音面試時可在「我的攝影機」開啟本機預覽。攝影機可保持關閉，仍可照常作答。
## 面試流程
- 全場以 **20 分鐘**為基準，主問題與追問合計最多 **15 題**。
- 依序進行：**自我介紹 → 2 個備審主題 → 2 題常見題庫**（常見題庫依科系出題，著重未來展望與職涯規劃）。自介最多追問 1 次，備審主題與常見題庫每題最多追問 2 次。全場共用 1 次重述機會，重述不另計題數。
- 回答只有 1～2 個字，或只是在確認麥克風（例如「聽得到嗎？」）時，系統會請你重新回答。
- 自介及其追問每題 **90 秒**，學習歷程每題 **120 秒**。可按「結束作答」送出，時間到會自動送出目前的回答。
- 全場基準時間剩餘不足 60 秒時停止出題。已提出的最後一題可用足單題時限。
- 分析失敗時可按「重試原回答分析」。若要中途離開，可按「保存並離開」，回到總覽續接。
## 小提醒
- 每開始一場新的面試會使用 **1 點**；接續未完成的面試不扣點。
- 所選校系的備審須顯示「分析完成」，才可以開始新的面試。`,
    },
    {
      id: "practice", title: "題庫練習", audience: "paid",
      summary: "不需要備審、不扣點，針對常見面試題練習。",
      body: `- 在總覽按「純題庫練習」，或在「面試紀錄」切到「題庫練習」後按「開始付費版題庫練習」。
- 先**自我介紹**（90 秒，最多追問 1 次），再依你選擇的校系抽 **3 題常見題庫**（第一題著重未來展望或職涯規劃），每題 120 秒、最多追問 2 次。
- 付費版**不限次數、不扣點**，全場以 **15 分鐘**為基準。剩餘不足 60 秒時停止出題，已提出的最後一題可用足單題作答時間。
- 題庫練習報告列出整場與各題的完整度、相關度，以及每一輪問答的改善建議。作答主題預設折疊，展開後可查看主問題、追問和回答。
- 到「面試紀錄」的「題庫練習」頁選擇「付費版」，即可查看付費期間的題庫紀錄及兩項分數的歷史成長趨勢。選「免費版」可回看免費期間的紀錄。`,
    },
    {
      id: "report", title: "面試報告與紀錄", audience: "paid",
      summary: "完成個人化面試後，可在「面試紀錄」回顧分析報告。",
      body: `- 報告包含總分、黃金圈分析與建議、各項指標分數、逐題回答與改善建議。
- **總分 = 自我介紹 10% ＋ 兩個備審主題各 25% ＋ 兩題常見題庫各 20%**，報告的「各主題得分」會列出每個主題的分數。
- 自我介紹與備審主題：語音版為完整度 45%、相關度 25%、備審一致性 20%、口語表達 10%；文字版依前三項按比例計分。
- 常見題庫沒有對應的備審，不計一致性：語音版為相關度 40%、完整度 40%、口語表達 20%；文字版為相關度 50%、完整度 50%。
- 缺少適用分數時，其餘部分按比例重算。
- 展開「動態追問與作答分析」，可查看追問原因、完整度細項、主要與輔助缺口，以及下次重答的建議。
- 「下次面試練習重點」會整理優先練習的項目，並附上可套用的作答句型。
- 完整度細項以 0、0.25、0.5、0.75、1 計分。不適用細項排除於平均與缺口排序。
- 備審一致性按主題各自從 100 分起算。確認的細節、成果、角色差異分別扣 7.5、15、30 分，總覽顯示可評分主題的平均。待核對項目不扣分，缺少可比對資料時顯示「不適用」。
- 面試結束後 AI 需要一點時間逐題評分，完成前總分會顯示「—」；若評分失敗，可按「重試評分」。
- 「歷史成長趨勢」會顯示單場的各項得分，有多場紀錄時可比較同一作答方式的分數變化。
- 練習評分僅供參考。`,
    },
    {
      id: "history", title: "面試紀錄", audience: "free",
      summary: "在「面試紀錄」查看帳號已保存的作答紀錄。",
      body: "先選擇要看的題庫練習版本，再從清單開啟一場報告。主題預設折疊，點開後可回看題目、回答和逐題建議。方案未記錄的場次列在「舊版」。",
    },
    {
      id: "points", title: "點數與方案", audience: "paid",
      summary: "在「購買方案」查看目前方案與剩餘點數。",
      body: `- 付費版每**開始一場新的個人化模擬面試**會自動扣 **1 點**。
- 接續之前中斷、尚未完成的面試**不會再扣點**。
- 點數不足時無法開始新的模擬面試；面試準備頁會顯示本場是否扣點與剩餘點數。
- 管理者為你加點或扣點時，通知鈴鐺會顯示調整的點數與原因。
- 點數用完時會詢問你是否續購：選「要」會維持付費版並通知管理者加點；選「不用了」會切換回免費版。你的面試紀錄與報告都會保留，之後再加點就會自動恢復付費版。`,
    },
    {
      id: "notifications", title: "通知鈴鐺", audience: "all",
      summary: "右上角的鈴鐺會告訴你帳號的重要變動。",
      body: `- 有新通知時，鈴鐺會顯示紅色數字。
- 點開鈴鐺即可查看，點選通知會直接跳到相關頁面。
- 目前會通知：點數調整、備審刪除申請的審核結果。`,
    },
    {
      id: "account", title: "帳號設定與登出", audience: "all",
      summary: "修改姓名或暱稱、登出帳號。",
      body: `- 電子郵件是帳號識別資料，不能變更。
- 所有資料都存在雲端，換電腦登入同一個帳號，看到的內容都一樣。
- 在共用電腦上使用完畢，請記得按左下角的登出。`,
    },
    {
      id: "admin", title: "管理者功能", audience: "admin",
      summary: "只有管理者看得到這一段。管理者帳號沒有面試功能，左側欄只有管理用的頁面。",
      body: `- **使用者與點數**：搜尋使用者後按「管理」，可加點或扣點（需填原因），對方會收到通知，紀錄會保留。也可以設定或移除其他人的管理者身分（不能移除自己的）。
- **刪除備審**：在使用者頁面的「備審資料」直接刪除某個校系的備審（需填原因，不扣使用者的自助刪除次數）；或在「備審刪除申請」審核使用者送出的申請。「不同意」時必須填寫說明，刪除後無法復原。
- **方案內容**：修改首頁與「購買方案」頁顯示的點數方案（名稱、點數、贈點、價格、說明）與方案特色，按「儲存」後立即更新。目前沒有線上付款，使用者購買後仍由管理者手動加點。
- **編輯使用說明**：在「使用說明」修改段落與常見問題，按「儲存」後所有使用者立即看到新內容。可選擇每段給哪種帳號看，也可以「還原預設內容」。
- 有人送出刪除申請時，所有管理者的通知鈴鐺都會收到提醒，點選即可直接前往審核。`,
    },
    {
      id: "planned", title: "規劃中的功能", audience: "all",
      summary: "以下功能尚在規劃中，開放後會更新使用說明。",
      body: `- **新手導覽**：首次登入時引導學生設定校系、找到練習入口，並查看如何上傳備審及閱讀報告。
- **面部行為分析**：規劃在學生同意後記錄視線與頭部姿勢等行為。現階段付費版語音面試可開啟本機攝影機預覽。
- **線上付款**：規劃串接付款、付款成功後自動入點，以及開立電子發票。目前由管理者手動加點。
- **異常中斷退點**：規劃在系統異常造成中斷、且該場未產出報告時，自動返還已扣點數，並留下退點紀錄。
- **更多學群與校系題庫**：擴充各學群的常見題庫與校系評分規準，讓練習更貼近申請目標。
- **電子郵件重設密碼**：規劃透過註冊信箱重設密碼。目前忘記密碼可聯絡管理者。
- **題庫與評分管理**：規劃新增管理介面，讓管理者維護題庫、校系評分規準、評分門檻與權重，以及相關度校準資料。`,
    },
  ],
  faqs: [
    { audience: "paid", q: "上傳 PDF 時出現「無法開啟」？", a: "請確認檔案是 PDF、沒有加密或損毀，且大小在 5 MB 以內。掃描檔請確認文字清晰可辨識。" },
    { audience: "paid", q: "備審一直顯示分析中？", a: "PDF 可能需要數分鐘處理。若狀態變成「待重試」，可按「重新分析原檔」。" },
    { audience: "paid", q: "上傳錯檔案或想更新備審？", a: "每個帳號可自助刪除 3 次，各校系共用。用完後可填寫原因向管理員申請，刪除成功後就能重新上傳。" },
    { audience: "paid", q: "語音面試麥克風沒有反應？", a: "請確認瀏覽器已允許麥克風權限，並在面試準備頁按「測試麥克風」說一句話。建議使用電腦版 Chrome 或 Edge。" },
    { audience: "paid", q: "面試中斷了怎麼辦？", a: "作答紀錄會自動保存。回到總覽頁，按「接續上次面試」即可繼續作答。" },
    { audience: "paid", q: "為什麼「開始模擬面試」按鈕按不了？", a: "請確認已選擇校系與作答方式（語音面試須通過麥克風測試）、備審已分析完成，且剩餘點數至少 1 點。點數不足時請到「購買方案」查看，或聯絡管理者。" },
    { audience: "paid", q: "為什麼報告沒有總分？", a: "語音與文字面試都會在 AI 逐題評分完成後計算總分。評分失敗時可按「重試評分」。" },
    { audience: "free", q: "免費版可以上傳備審嗎？", a: "上傳備審資料為付費版功能。可到「購買方案」查看方案內容。" },
    { audience: "free", q: "為什麼不能開始題庫練習？", a: "每日 3 次題庫練習用完後，總覽會顯示「今天的練習次數已用完」。開始前也需要先選定一組申請校系與作答方式。" },
  ],
};

// ---------- rendering the simple text format ----------
// "## 標題" → subheading, "- 項目" → bullet, "1. **步驟** 說明" → step card, other lines → paragraph,
// "**粗體**" → bold. Text is rendered as React text, never as HTML.

function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") && part.length > 4 ? <b key={i}>{part.slice(2, -2)}</b> : part);
}

type ListBlock = { kind: "ul" | "ol"; items: string[] };

function GuideText({ text }: { text: string }) {
  const blocks: ReactNode[] = [];
  const pending: { list: ListBlock | null } = { list: null };
  const flush = () => {
    const list = pending.list;
    if (!list) return;
    const key = blocks.length;
    blocks.push(list.kind === "ul"
      ? <ul key={key}>{list.items.map((item, i) => <li key={i}>{inline(item)}</li>)}</ul>
      : <ol key={key} className="guide-steps">{list.items.map((item, i) => {
          const step = /^\*\*(.+?)\*\*\s*(.*)$/.exec(item);
          return <li key={i}>{step ? <><strong>{step[1]}</strong><span>{inline(step[2])}</span></> : <span>{inline(item)}</span>}</li>;
        })}</ol>);
    pending.list = null;
  };
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    const match = /^[-•]\s+(.*)$/.exec(line) ?? /^\d+[.、]\s*(.*)$/.exec(line);
    if (match) {
      const kind = /^[-•]/.test(line) ? "ul" : "ol";
      if (pending.list?.kind !== kind) flush();
      pending.list ??= { kind, items: [] };
      pending.list.items.push(match[1]);
      continue;
    }
    flush();
    if (!line) continue;
    if (line.startsWith("## ")) blocks.push(<h4 key={blocks.length}>{inline(line.slice(3))}</h4>);
    else blocks.push(<p key={blocks.length}>{inline(line)}</p>);
  }
  flush();
  return <>{blocks}</>;
}

function visibleFor(audience: Audience, view: "free" | "paid" | "admin") {
  return audience === "all" || audience === view;
}

const planComparisonRows = [
  ["題庫練習", "每天 3 次", "不限次數，免扣點", "兩版每場都以 15 分鐘為基準，先自我介紹，再練 3 題校系常見題。最後一題可用足單題作答時間。"],
  ["個人化面試", "未開放", "1 點練一場完整面試", "完整面試以 20 分鐘為基準，包含自我介紹、2 個備審主題、2 題校系常見題。接續同一場不再扣點。"],
  ["追問方式", "自我介紹和常見題都只依回答中的關鍵字追問", "依回答內容動態追問", "完整面試也會參考備審經歷，追問你的做法、理由或成果。"],
  ["作答方式", "語音或文字", "語音或文字，可開啟本機攝影機預覽", "兩版語音作答前都會先測試麥克風。"],
  ["題庫練習報告", "主問題與追問各有一則簡短建議", "整場與逐題的完整度、相關度，另有逐輪建議與分數趨勢", "紀錄依練習當時的方案分類，方案切換後仍可查看原有報告。"],
  ["個人化面試報告", "未開放", "總分、黃金圈分析、各主題得分與改善建議", "包含備審一致性、追問原因及黃金圈作答建議。完整語音面試可查看語速、停頓和填充詞。"],
  ["成長趨勢", "可查看題庫練習紀錄", "可比較題庫練習和完整面試的歷次得分", "兩類趨勢分開顯示，可篩選作答方式及申請校系。"],
  ["申請校系", "最多 6 組", "最多 6 組", "兩版都能設定申請校系，並在面試前選擇本場練習目標。"],
  ["校系備審與文件庫", "未開放", "各校系獨立上傳自述，選填文件可共用", "PDF 每份上限 5 MB。上傳後可查看分析進度，分析失敗時可用原檔重試。"],
  ["備審刪除與審核", "未開放", "每帳號有 3 次自主刪除額度", "刪除已綁定備審的校系或學習歷程自述時使用這個額度。額度用完後可向管理者申請。"],
  ["中斷後接續", "可接續未完成的題庫練習", "可接續未完成的題庫或完整面試", "接續同一場，不額外扣除練習次數或點數。"],
] as const;

function PlanComparison({ number, onPlans }: { number: number; onPlans?: () => void }) {
  return <section id="guide-plan-comparison" className="card guide-section guide-plan-section">
    <header>
      <span className="guide-number">{number}</span>
      <div><h2>免費版與付費版功能比較</h2><p>先熟悉校系常見題，準備好備審後，再練一場針對你經歷的面試。</p></div>
    </header>
    <div className="guide-plan-hero">
      <div>
        <strong>用 1 點，練一場依你備審出題的面試</strong>
        <p>練習回答教授可能會追問的細節。從報告找出哪段經歷還沒說清楚，以及下次怎麼補強。</p>
      </div>
      {onPlans && <button type="button" className="btn btn-primary" onClick={onPlans}>查看點數方案 <span aria-hidden="true">→</span></button>}
    </div>
    <table className="guide-plan-table">
      <thead><tr><th scope="col">功能</th><th scope="col">免費版</th><th scope="col">付費版</th></tr></thead>
      {planComparisonRows.map(([label, free, paid, detail]) => <tbody key={label}>
        <tr><th scope="row" rowSpan={2}>{label}</th><td>{free}</td><td>{paid}</td></tr>
        <tr className="guide-plan-detail"><td colSpan={2}>{detail}</td></tr>
      </tbody>)}
    </table>
  </section>;
}

function GuideView({ content, view, onNavigate }: {
  content: GuideContent; view: "free" | "paid" | "admin"; onNavigate?: (page: Target) => void;
}) {
  const showComparison = view !== "admin";
  const shown = content.sections.filter(s => visibleFor(s.audience, view));
  const pointsIndex = shown.findIndex(s => s.id === "points");
  const historyIndex = shown.findIndex(s => s.id === "history");
  const comparisonAfter = pointsIndex >= 0 ? pointsIndex : historyIndex >= 0 ? historyIndex : shown.length - 1;
  const sectionNumber = (index: number) => index + (showComparison && index > comparisonAfter ? 2 : 1);
  const faqs = content.faqs.filter(f => visibleFor(f.audience, view));
  const [open, setOpen] = useState<number | null>(null);
  const jump = (id: string) => document.getElementById(`guide-${id}`)?.scrollIntoView({ behavior: "smooth", block: "start" });

  return (
    <div className="guide">
      <nav className="card guide-toc" aria-label="使用說明目錄">
        <strong>目錄</strong>
        {shown.map((s, i) => <Fragment key={s.id}>
          <button type="button" onClick={() => jump(s.id)}><span>{sectionNumber(i)}</span>{s.title}</button>
          {showComparison && i === comparisonAfter && <button type="button" onClick={() => jump("plan-comparison")}><span>{i + 2}</span>免費版與付費版比較</button>}
        </Fragment>)}
        {!!faqs.length && <button type="button" onClick={() => jump("faq")}><span>?</span>常見問題</button>}
      </nav>
      <div className="guide-body">
        {shown.map((s, i) => {
          const go = onNavigate && shortcuts[s.id];
          return (
            <Fragment key={s.id}>
            <section id={`guide-${s.id}`} className={`card guide-section ${s.audience === "admin" ? "admin" : ""}`}>
              <header>
                <span className="guide-number">{sectionNumber(i)}</span>
                <div><h2>{s.title}</h2>{s.summary && <p>{s.summary}</p>}</div>
                {go && <button type="button" className="btn btn-secondary guide-go" onClick={() => onNavigate(go[0])}>{go[1]} →</button>}
              </header>
              {s.body && <div className="guide-content"><GuideText text={s.body} /></div>}
            </section>
            {showComparison && i === comparisonAfter && <PlanComparison number={i + 2} onPlans={onNavigate && (() => onNavigate("plans"))} />}
            </Fragment>
          );
        })}
        {!!faqs.length && (
          <section id="guide-faq" className="card guide-section">
            <header><span className="guide-number">?</span><div><h2>常見問題</h2><p>遇到問題時，先看看這裡。</p></div></header>
            <div className="guide-faq">
              {faqs.map(({ q, a }, i) => (
                <div key={i} className={open === i ? "open" : ""}>
                  <button type="button" aria-expanded={open === i} onClick={() => setOpen(open === i ? null : i)}>{q}<span aria-hidden="true">{open === i ? "−" : "+"}</span></button>
                  {open === i && <p>{a}</p>}
                </div>
              ))}
            </div>
            <p className="guide-contact">還有其他問題？請聯絡管理者協助。</p>
          </section>
        )}
      </div>
    </div>
  );
}

function useGuide() {
  const [data, setData] = useState<GuideResponse | null>(null);
  const [error, setError] = useState("");
  async function load() {
    try {
      setData(await workspaceRequest<GuideResponse>("/api/guide"));
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  }
  useEffect(() => { void load(); }, []);
  return { data, setData, error, reload: load };
}

export function UserGuide({ isPaid, onNavigate }: { isPaid: boolean; onNavigate: (page: Target) => void }) {
  const { data, error } = useGuide();
  // If the saved guide cannot be loaded, show the built-in one rather than nothing.
  if (!data && !error) return <div className="card"><p>載入中……</p></div>;
  return <GuideView content={data?.content ?? defaultGuide} view={isPaid ? "paid" : "free"} onNavigate={onNavigate} />;
}

// ---------- administrator editor ----------

const newId = () => `custom-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
const date = (value: string | null) => value ? new Date(value).toLocaleString("zh-TW", { dateStyle: "medium", timeStyle: "short" }) : "";

function AudienceSelect({ value, onChange }: { value: Audience; onChange: (value: Audience) => void }) {
  return (
    <select value={value} onChange={e => onChange(e.target.value as Audience)} aria-label="顯示給">
      {(Object.keys(audienceText) as Audience[]).map(a => <option key={a} value={a}>顯示給：{audienceText[a]}</option>)}
    </select>
  );
}

export function GuideEditor({ accountId }: { accountId: string }) {
  const { data, setData, error } = useGuide();
  const [draft, setDraft] = useState<GuideContent | null>(null);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ text: string; ok: boolean }>();
  const [preview, setPreview] = useState<"edit" | "free" | "paid" | "admin">("edit");

  useEffect(() => {
    if (data && !dirty) setDraft(structuredClone(data.content ?? defaultGuide));
  }, [data]);
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  if (error && !data) return <div className="card admin-card"><p role="alert" className="admin-error">{error}</p></div>;
  if (!draft || !data) return <div className="card admin-card"><p>載入中……</p></div>;

  const change = (next: GuideContent) => { setDraft(next); setDirty(true); setMessage(undefined); };
  const setSection = (i: number, patch: Partial<GuideSection>) =>
    change({ ...draft, sections: draft.sections.map((s, n) => n === i ? { ...s, ...patch } : s) });
  const setFaq = (i: number, patch: Partial<GuideFaq>) =>
    change({ ...draft, faqs: draft.faqs.map((f, n) => n === i ? { ...f, ...patch } : f) });
  function move<T>(items: T[], i: number, by: -1 | 1) {
    const next = [...items];
    const j = i + by;
    if (j < 0 || j >= next.length) return items;
    [next[i], next[j]] = [next[j], next[i]];
    return next;
  }

  async function save() {
    setBusy(true);
    setMessage(undefined);
    try {
      const saved = await workspaceRequest<GuideResponse>("/api/admin/guide", "PUT", draft, accountId);
      setDirty(false);
      setData(saved);
      setMessage({ text: "已儲存，所有使用者現在都會看到新的使用說明。", ok: true });
    } catch (e) {
      setMessage({ text: (e as Error).message, ok: false });
    } finally {
      setBusy(false);
    }
  }
  async function reset() {
    if (!window.confirm("確定要還原成系統預設的使用說明？目前儲存的內容會被刪除。")) return;
    setBusy(true);
    try {
      const saved = await workspaceRequest<GuideResponse>("/api/admin/guide", "DELETE", undefined, accountId);
      setDirty(false);
      setData(saved);
      setDraft(structuredClone(defaultGuide));
      setMessage({ text: "已還原成預設內容。", ok: true });
    } catch (e) {
      setMessage({ text: (e as Error).message, ok: false });
    } finally {
      setBusy(false);
    }
  }
  function discard() {
    if (!window.confirm("放棄尚未儲存的修改？")) return;
    setDraft(structuredClone(data!.content ?? defaultGuide));
    setDirty(false);
    setMessage(undefined);
  }

  return (
    <>
      <div className="card admin-card guide-editor-bar">
        <div>
          <strong>{data.content ? `目前使用自訂內容 · ${data.updatedBy ?? "管理者"} 於 ${date(data.updatedAt)} 更新` : "目前使用系統預設內容"}</strong>
          <small>{dirty ? "有尚未儲存的修改。" : "修改後按「儲存」，所有使用者會立即看到。"}</small>
        </div>
        <select value={preview} onChange={e => setPreview(e.target.value as typeof preview)} aria-label="編輯或預覽">
          <option value="edit">編輯模式</option>
          <option value="free">預覽：免費版使用者</option>
          <option value="paid">預覽：付費版使用者</option>
          <option value="admin">預覽：管理者</option>
        </select>
        <button className="btn btn-primary" disabled={busy || !dirty} onClick={() => void save()}>{busy ? "處理中…" : "儲存"}</button>
        <button className="btn btn-secondary" disabled={busy || !dirty} onClick={discard}>放棄修改</button>
        <button className="btn btn-ghost" disabled={busy || !data.content} onClick={() => void reset()}>還原預設內容</button>
        {message && <p role="status" className={message.ok ? "admin-message ok" : "admin-message admin-error"}>{message.text}</p>}
      </div>

      {preview !== "edit" ? <GuideView content={draft} view={preview} /> : (
        <>
          <div className="card admin-card guide-format-help">
            <strong>內容格式</strong>
            <span><code>## 小標題</code>　<code>- 項目</code>　<code>1. **步驟名稱** 說明</code>　<code>**粗體**</code>　其他文字會顯示成一般段落。</span>
          </div>
          {draft.sections.map((s, i) => (
            <div key={s.id} className="card admin-card guide-edit-section">
              <div className="guide-edit-head">
                <span className="guide-number">{i + 1}</span>
                <input value={s.title} maxLength={60} placeholder="段落標題" onChange={e => setSection(i, { title: e.target.value })} aria-label="段落標題" />
                <AudienceSelect value={s.audience} onChange={audience => setSection(i, { audience })} />
                <button className="btn btn-ghost" disabled={i === 0} onClick={() => change({ ...draft, sections: move(draft.sections, i, -1) })} aria-label="上移">↑</button>
                <button className="btn btn-ghost" disabled={i === draft.sections.length - 1} onClick={() => change({ ...draft, sections: move(draft.sections, i, 1) })} aria-label="下移">↓</button>
                <button className="btn btn-ghost" onClick={() => { if (window.confirm(`刪除「${s.title || "未命名段落"}」？`)) change({ ...draft, sections: draft.sections.filter((_, n) => n !== i) }); }}>刪除</button>
              </div>
              <input value={s.summary} maxLength={200} placeholder="一句話摘要（選填）" onChange={e => setSection(i, { summary: e.target.value })} aria-label="摘要" />
              <textarea value={s.body} maxLength={6000} rows={Math.min(18, Math.max(4, s.body.split("\n").length + 1))} placeholder="內容" onChange={e => setSection(i, { body: e.target.value })} aria-label="內容" />
            </div>
          ))}
          <button className="btn btn-secondary guide-add" onClick={() => change({ ...draft, sections: [...draft.sections, { id: newId(), title: "", summary: "", body: "", audience: "all" }] })}>＋ 新增段落</button>

          <div className="card admin-card">
            <h2>常見問題<small>{draft.faqs.length} 題</small></h2>
            {draft.faqs.map((f, i) => (
              <div key={i} className="guide-edit-faq">
                <div className="guide-edit-head">
                  <input value={f.q} maxLength={120} placeholder="問題" onChange={e => setFaq(i, { q: e.target.value })} aria-label="問題" />
                  <AudienceSelect value={f.audience} onChange={audience => setFaq(i, { audience })} />
                  <button className="btn btn-ghost" disabled={i === 0} onClick={() => change({ ...draft, faqs: move(draft.faqs, i, -1) })} aria-label="上移">↑</button>
                  <button className="btn btn-ghost" disabled={i === draft.faqs.length - 1} onClick={() => change({ ...draft, faqs: move(draft.faqs, i, 1) })} aria-label="下移">↓</button>
                  <button className="btn btn-ghost" onClick={() => change({ ...draft, faqs: draft.faqs.filter((_, n) => n !== i) })}>刪除</button>
                </div>
                <textarea value={f.a} maxLength={1000} rows={2} placeholder="回答" onChange={e => setFaq(i, { a: e.target.value })} aria-label="回答" />
              </div>
            ))}
            <button className="btn btn-secondary" onClick={() => change({ ...draft, faqs: [...draft.faqs, { q: "", a: "", audience: "all" }] })}>＋ 新增常見問題</button>
          </div>
        </>
      )}
    </>
  );
}
