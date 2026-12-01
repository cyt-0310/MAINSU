import { useState, type ReactNode } from "react";

type Target = "dashboard" | "profile" | "upload" | "prepare" | "history" | "plans" | "settings" | "admin";

type Section = { id: string; title: string; summary: string; go?: [Target, string]; body: ReactNode; adminOnly?: boolean };

const sections: Section[] = [
  {
    id: "start",
    title: "快速開始",
    summary: "第一次使用，照這 4 步就能完成一場個人化模擬面試。",
    body: (
      <ol className="guide-steps">
        <li><strong>填寫姓名</strong><span>到「帳號設定」填寫姓名或暱稱。沒有填寫姓名無法開始面試。</span></li>
        <li><strong>新增申請校系</strong><span>到「申請校系」選擇想申請的學校與科系，最多 6 組。</span></li>
        <li><strong>上傳備審資料</strong><span>到「備審資料」為校系上傳 PDF，等待系統分析完成（狀態顯示「分析完成」）。</span></li>
        <li><strong>開始模擬面試</strong><span>在「總覽」按「開始新的模擬面試」，選擇校系與作答方式後開始。</span></li>
      </ol>
    ),
  },
  {
    id: "schools",
    title: "申請校系",
    summary: "設定你要準備的學校與科系，面試題目會依校系出題。",
    go: ["profile", "前往申請校系"],
    body: (
      <ul>
        <li>從清單搜尋並選擇學校與科系，最多可儲存 <b>6 組</b>。</li>
        <li>總覽頁會顯示目前的申請目標，可隨時切換。</li>
        <li>校系資料會同步到你的帳號，換電腦登入也看得到。</li>
      </ul>
    ),
  },
  {
    id: "portfolio",
    title: "備審資料",
    summary: "上傳備審 PDF，系統會讀取內容並產生與你經歷相關的面試題目。",
    go: ["upload", "前往備審資料"],
    body: (
      <>
        <h4>上傳規則</h4>
        <ul>
          <li><b>學習歷程自述</b>：必傳，1 份。</li>
          <li><b>多元表現</b>：選傳，最多 10 份。</li>
          <li><b>課程學習成果</b>：選傳，最多 3 份。</li>
          <li>每份檔案須為 <b>PDF</b>，大小上限 <b>5 MB</b>，不能加密。</li>
          <li>同一個校系只能提交一次；其他校系可以直接選用已上傳過的檔案。</li>
        </ul>
        <h4>分析狀態</h4>
        <ul>
          <li><b>等待分析／讀取文件中／分析中</b>：系統正在處理，一份 PDF 可能需要數分鐘，頁面會自動更新。</li>
          <li><b>分析完成</b>：可以開始個人化面試。</li>
          <li><b>待重試</b>：分析沒有完成，按「重新分析原檔」即可再試一次，不用重新上傳。</li>
        </ul>
        <h4>申請刪除備審</h4>
        <ul>
          <li>在備審右上角按 <b>「申請刪除」</b>，填寫原因後送出（原因必填）。</li>
          <li>申請會交由管理者審核，審核期間顯示「刪除審核中」。</li>
          <li>審核結果（同意或不同意）都會出現在右上角的 <b>通知鈴鐺</b>。</li>
          <li>同意後，這個校系的備審檔案與分析資料會被刪除，之後可以重新上傳。</li>
          <li>每個帳號最多可刪除 <b>3 次</b>備審（以管理者同意的次數計算），達到上限後就不能再申請刪除。</li>
        </ul>
      </>
    ),
  },
  {
    id: "interview",
    title: "模擬面試",
    summary: "選擇校系與作答方式，系統會依你的回答即時追問。",
    go: ["prepare", "前往面試準備"],
    body: (
      <>
        <h4>作答方式</h4>
        <div className="guide-compare">
          <div><strong>語音面試</strong><p>用說的回答，提供整體評估與口語分析（語速、贅字、停頓）。開始前須完成麥克風測試。</p></div>
          <div><strong>文字面試</strong><p>用打字回答，提供完整度、相關度、一致性與改善建議，不提供口語評分。</p></div>
        </div>
        <h4>面試流程</h4>
        <ul>
          <li>全程約 <b>10～20 分鐘</b>，最多 <b>15 題</b>（含主問題與追問）。</li>
          <li>共 2～3 個主題，每個主題 1 題主問題，最多追問 2 次。</li>
          <li>自我介紹作答時間 <b>90 秒</b>，其他題目 <b>2 分鐘</b>；時間到會自動送出目前的回答。</li>
          <li>文字作答：按 <kbd>Enter</kbd> 送出，<kbd>Shift</kbd> + <kbd>Enter</kbd> 換行。</li>
          <li>中途離開的面試會保留，可以在總覽頁「繼續面試」。</li>
        </ul>
        <h4>小提醒</h4>
        <ul>
          <li>每開始一場新的面試會使用 <b>1 點</b>；接續未完成的面試不扣點。</li>
          <li>備審還在分析中或分析失敗時，無法開始個人化面試。</li>
          <li>沒有上傳備審也可以面試，但只會問自我介紹與校系常見問題。</li>
          <li>不想準備備審，可以先用總覽頁的 <b>「快速基礎練習」</b> 熟悉作答。</li>
          <li>攝影機不是必要的；語音只用於模擬與分析，原始音訊不會永久保存。</li>
        </ul>
      </>
    ),
  },
  {
    id: "report",
    title: "面試報告與紀錄",
    summary: "每場面試結束後都會產生分析報告，可在「面試紀錄」回顧。",
    go: ["history", "前往面試紀錄"],
    body: (
      <ul>
        <li>報告包含總分與等第（A～E）、各項指標分數、逐題回答與改善建議。</li>
        <li>主要指標：<b>回答完整度</b>、<b>回答相關度</b>、<b>備審一致性</b>；語音面試另有 <b>口語表達</b>。</li>
        <li>面試結束後 AI 需要一點時間逐題評分，完成前總分會顯示「—」；若評分失敗，可按「重試評分」。</li>
        <li>「歷史成長趨勢」可以比較同一作答方式的歷次分數。</li>
        <li>練習評分僅供參考。</li>
      </ul>
    ),
  },
  {
    id: "points",
    title: "點數與方案",
    summary: "在「購買方案」查看目前方案與剩餘點數。",
    go: ["plans", "前往購買方案"],
    body: (
      <ul>
        <li>每<b>開始一場新的模擬面試</b>會自動扣 <b>1 點</b>（附備審或不附備審都一樣）。</li>
        <li>接續之前中斷、尚未完成的面試<b>不會再扣點</b>。</li>
        <li>總覽頁的「快速基礎練習」是免費的，不扣點。</li>
        <li>點數不足時無法開始新的模擬面試；面試準備頁會顯示本場是否扣點與剩餘點數。</li>
        <li>管理者為你加點或扣點時，通知鈴鐺會顯示調整的點數與原因。</li>
      </ul>
    ),
  },
  {
    id: "notifications",
    title: "通知鈴鐺",
    summary: "右上角的鈴鐺會告訴你帳號的重要變動。",
    body: (
      <ul>
        <li>有新通知時，鈴鐺會顯示紅色數字。</li>
        <li>點開鈴鐺即可查看，點選通知會直接跳到相關頁面。</li>
        <li>目前會通知：點數調整、備審刪除申請的審核結果。</li>
      </ul>
    ),
  },
  {
    id: "account",
    title: "帳號設定與登出",
    summary: "修改姓名或暱稱、登出帳號。",
    go: ["settings", "前往帳號設定"],
    body: (
      <ul>
        <li>電子郵件是帳號識別資料，不能變更。</li>
        <li>所有資料都存在雲端，換電腦登入同一個帳號，看到的內容都一樣。</li>
        <li>在共用電腦上使用完畢，請記得按左下角的登出。</li>
      </ul>
    ),
  },
  {
    id: "admin",
    title: "管理者功能",
    summary: "只有管理者看得到這一段與「管理後台」。",
    go: ["admin", "前往管理後台"],
    adminOnly: true,
    body: (
      <ul>
        <li><b>使用者</b>：點選使用者的「管理」，可查看他的資料、每場面試的逐題回答與完整報告（唯讀）。</li>
        <li><b>點數</b>：在使用者頁面填寫點數與原因後按「加點」或「扣點」，對方會收到通知，紀錄會保留。</li>
        <li><b>備審刪除申請</b>：在「備審刪除申請」分頁審核。「不同意」時必須填寫說明；「同意」後資料會被刪除且無法復原。</li>
        <li>有人送出刪除申請時，所有管理者的通知鈴鐺都會收到提醒，點選即可直接前往審核。</li>
        <li>可在使用者頁面設定或移除其他人的管理者身分（不能移除自己的）。</li>
      </ul>
    ),
  },
];

const faqs: [string, ReactNode][] = [
  ["上傳 PDF 時出現「無法開啟」？", "請確認檔案是 PDF、沒有加密或損毀，且大小在 5 MB 以內。掃描檔請確認文字清晰可辨識。"],
  ["備審一直顯示分析中？", "一份 PDF 可能需要數分鐘。如果超過 15 分鐘仍沒有進度，系統會顯示「待重試」，按「重新分析原檔」即可。"],
  ["上傳錯檔案或想更新備審？", "同一校系只能提交一次。請在該份備審按「申請刪除」並填寫原因，管理者同意後即可重新上傳。每個帳號最多可刪除 3 次，請在上傳前確認檔案正確。"],
  ["語音面試麥克風沒有反應？", "請確認瀏覽器已允許麥克風權限，並在面試準備頁按「測試麥克風」說一句話。建議使用電腦版 Chrome 或 Edge。"],
  ["面試中斷了怎麼辦？", "作答紀錄會自動保存。回到總覽頁，就能從「繼續面試」接著作答。"],
  ["為什麼「開始模擬面試」按鈕按不了？", "請確認已選擇校系與作答方式（語音面試須通過麥克風測試）、備審已分析完成，且剩餘點數至少 1 點。點數不足時請到「購買方案」查看，或聯絡管理者。"],
  ["忘記密碼怎麼辦？", "在登入頁點選「忘記密碼」，輸入註冊時的電子郵件，依信中的指示重設密碼。（此功能即將開放，開放前請聯絡管理者協助。）"],
  ["為什麼報告沒有總分？", "AI 逐題評分完成後才會計算總分；文字面試與基礎練習的報告呈現方式也不同。評分失敗時可按「重試評分」。"],
];

export function UserGuide({ isAdmin, onNavigate }: { isAdmin: boolean; onNavigate: (page: Target) => void }) {
  const shown = sections.filter(s => isAdmin || !s.adminOnly);
  const [open, setOpen] = useState<string | null>(null);
  const jump = (id: string) => document.getElementById(`guide-${id}`)?.scrollIntoView({ behavior: "smooth", block: "start" });

  return (
    <div className="guide">
      <nav className="card guide-toc" aria-label="使用說明目錄">
        <strong>目錄</strong>
        {shown.map((s, i) => <button key={s.id} type="button" onClick={() => jump(s.id)}><span>{i + 1}</span>{s.title}</button>)}
        <button type="button" onClick={() => jump("faq")}><span>?</span>常見問題</button>
      </nav>
      <div className="guide-body">
        {shown.map((s, i) => (
          <section key={s.id} id={`guide-${s.id}`} className={`card guide-section ${s.adminOnly ? "admin" : ""}`}>
            <header>
              <span className="guide-number">{i + 1}</span>
              <div><h2>{s.title}</h2><p>{s.summary}</p></div>
              {s.go && <button type="button" className="btn btn-secondary guide-go" onClick={() => onNavigate(s.go![0])}>{s.go[1]} →</button>}
            </header>
            <div className="guide-content">{s.body}</div>
          </section>
        ))}
        <section id="guide-faq" className="card guide-section">
          <header><span className="guide-number">?</span><div><h2>常見問題</h2><p>遇到問題時，先看看這裡。</p></div></header>
          <div className="guide-faq">
            {faqs.map(([q, a]) => (
              <div key={q} className={open === q ? "open" : ""}>
                <button type="button" aria-expanded={open === q} onClick={() => setOpen(open === q ? null : q)}>{q}<span aria-hidden="true">{open === q ? "−" : "+"}</span></button>
                {open === q && <p>{a}</p>}
              </div>
            ))}
          </div>
          <p className="guide-contact">還有其他問題？請聯絡管理者協助。</p>
        </section>
      </div>
    </div>
  );
}
