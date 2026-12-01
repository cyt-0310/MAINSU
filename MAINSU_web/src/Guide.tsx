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
        <li><strong>開始模擬面試</strong><span>在「總覽」按「開始新的模擬面試」，選擇校系與作答方式。語音面試須先完成麥克風測試。</span></li>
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
          <li>系統提示找不到可用的學習事件時，請確認是否上傳了正確校系的備審 PDF。若要換檔，請先刪除這組備審。</li>
        </ul>
        <h4>刪除備審</h4>
        <ul>
          <li>選擇要刪除的校系，確認剩餘自助刪除次數及刪除範圍。</li>
          <li>每個帳號有 <b>3 次自助刪除</b>，各校系共用。確認後，只有刪除成功才會扣除一次。</li>
          <li>用完自助次數後，按 <b>「申請刪除」</b> 並填寫原因。管理員完成刪除後，系統會彈出通知。</li>
          <li>刪除成功後可重新上傳該校系的備審。若刪除失敗，原資料會保留，該校系仍不能重傳。</li>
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
          <div><strong>文字面試</strong><p>用打字回答。依完整度、相關度與適用的備審一致性計算總分及等第。</p></div>
        </div>
        <h4>語音設備與攝影機</h4>
        <ul>
          <li>按「測試麥克風」並說一句話，看到辨識結果後即可完成測試。</li>
          <li>攝影機預設關閉。在「面部行為分析」選擇啟用並勾選同意後，可檢查攝影機、位置和光線。攝影機畫面只在本機顯示，影像不會上傳或保存。</li>
          <li>若無法開啟攝影機，可略過並照常語音作答。目前可檢查攝影機畫面，面部行為偵測尚未開放。</li>
        </ul>
        <h4>面試流程</h4>
        <ul>
          <li>全場以 <b>20 分鐘</b>為基準，主問題與追問合計最多 <b>15 題</b>。</li>
          <li>先自我介紹，再進行 <b>1～2 個學習歷程主題</b>。自介最多追問 1 次，每個學習歷程主題最多追問 2 次。全場共用 1 次重述機會，重述不另計題數。</li>
          <li>自介及其追問每題 <b>90 秒</b>，學習歷程每題 <b>120 秒</b>。可按「結束作答」送出，時間到會自動送出目前的回答。</li>
          <li>全場基準時間剩餘不足 60 秒時停止出題。已提出的最後一題可用足單題時限。</li>
          <li>分析失敗時可按「重試原回答分析」。若要中途離開，可按「保存並離開」，回到總覽續接。</li>
        </ul>
        <h4>小提醒</h4>
        <ul>
          <li>每開始一場新的面試會使用 <b>1 點</b>；接續未完成的面試不扣點。</li>
          <li>所選校系的備審須顯示「分析完成」，才可以開始新的面試。</li>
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
        <li>語音版基礎權重為完整度 45%、相關度 25%、一致性 20%、口語表達 10%。文字版依前三項按比例計分。缺少適用分數時，其餘指標按比例重算。</li>
        <li>展開「動態追問與作答分析」，可查看追問原因、完整度細項、主要與輔助缺口，以及下次重答的建議。</li>
        <li>完整度細項以 0、0.25、0.5、0.75、1 計分。不適用細項排除於平均與缺口排序。</li>
        <li>「整場備審一致性」從 100 分起算，依已確認的差異扣分。待核對項目不扣分，缺少可比對資料時顯示「不適用」。</li>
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
        <li>每<b>開始一場新的個人化模擬面試</b>會自動扣 <b>1 點</b>。</li>
        <li>接續之前中斷、尚未完成的面試<b>不會再扣點</b>。</li>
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
  ["上傳錯檔案或想更新備審？", "每個帳號可自助刪除 3 次，各校系共用。用完後可填寫原因向管理員申請，刪除成功後就能重新上傳。"],
  ["語音面試麥克風沒有反應？", "請確認瀏覽器已允許麥克風權限，並在面試準備頁按「測試麥克風」說一句話。建議使用電腦版 Chrome 或 Edge。"],
  ["攝影機無法開啟，還能面試嗎？", "可以。選擇略過面部分析並完成麥克風測試，就能照常語音面試。"],
  ["面試中斷了怎麼辦？", "作答紀錄會自動保存。回到總覽頁，就能從「繼續面試」接著作答。"],
  ["為什麼「開始模擬面試」按鈕按不了？", "請確認已選擇校系與作答方式（語音面試須通過麥克風測試）、備審已分析完成，且剩餘點數至少 1 點。點數不足時請到「購買方案」查看，或聯絡管理者。"],
  ["忘記密碼怎麼辦？", "在登入頁點選「忘記密碼」，輸入註冊時的電子郵件，依信中的指示重設密碼。（此功能即將開放，開放前請聯絡管理者協助。）"],
  ["為什麼報告沒有總分？", "語音與文字面試都會在 AI 逐題評分完成後計算總分。評分失敗時可按「重試評分」。"],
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
