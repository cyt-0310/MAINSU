# MAINSU：備審個人化模擬面試（前端＋後端）

| 資料夾 | 內容 |
|---|---|
| `MAINSU_web/` | 前端：React + Vite + Tailwind 網站 |
| `github-share/` | **後端（目前使用的版本）**：Python 3.12，PDF 解析、RAG、題庫、Gemini 評分與追問。`start-backend.ps1` 執行的就是這一份 |
| `github-share/integration_review/integrated/api_server.py` | 串接前後端的 HTTP API（Starlette） |
| `MAINSU-upload/github-share/` | 舊版後端副本，**不要改這裡**。目前只用到其中的 `web_data/`（本機快取） |

> 修改後端請改 `github-share/`。`MAINSU-upload/github-share/` 裡的程式沒有管理後台、通知等新功能。

## 在新電腦上安裝與啟動（Windows）

### 1. 需要的軟體

- Python 3.12
- Node.js LTS（含 npm）

### 2. 一次性設定（存在 Windows 使用者環境變數，不要放進專案）

```powershell
# Neon 資料庫連線字串：所有人要用同一個，請向管理者私下索取，不要貼到 GitHub 或群組
[Environment]::SetEnvironmentVariable('NEON_DATABASE_URL', '<連線字串>', 'User')

# Gemini 金鑰：AI 分析與評分使用，每個人可以用自己的
[Environment]::SetEnvironmentVariable('GEMINI_API_KEY', '<金鑰>', 'User')
```

設定後請**重新開啟 PowerShell**。

### 3. 啟動

在 `MAINSU-main` 資料夾執行：

```powershell
powershell -ExecutionPolicy Bypass -File .\start-all.ps1
```

會開兩個視窗（後端 http://127.0.0.1:8000、前端 http://127.0.0.1:8445），約 15 秒後自動打開網頁。要停止時關掉那兩個視窗。

- 第一次執行會建立 `.venv` 並安裝套件（PDF 解析套件較大，需要幾分鐘）。
- 後端啟動時會檢查 Neon 連線與資料表，出現 `Neon connection and MAINSU tables verified.` 代表連線成功。
- 也可以分開啟動：`start-backend.ps1`（後端）、`start-frontend.ps1`（前端）。

> **沒有設定 `NEON_DATABASE_URL` 時**，後端會以單機模式執行，資料只存在本機；管理後台、通知、備審刪除申請與面試扣點都無法使用。

## 功能總覽

| 功能 | 說明 |
|---|---|
| 帳號 | 註冊、登入、修改姓名。密碼以 PBKDF2 雜湊儲存（舊版的 scrypt 雜湊在第一次登入成功時自動轉換） |
| 申請校系 | 每個帳號最多 6 組 |
| 備審資料 | 上傳 PDF（學習歷程自述必傳 1 份、多元表現最多 10 份、課程學習成果最多 3 份，每份 ≤ 5 MB），背景解析並產生題庫 |
| 完整面試 | 依序為 **自我介紹 → 2 個備審主題 → 2 題常見題庫**（新開的面試必須剛好 1＋2＋2）。備審主題由 AI 從備審內文挑出具體經歷（須附備審原文，程式驗證後才採用）。語音或文字作答，依回答完整度動態追問，最多 15 題、20 分鐘 |
| 題庫練習 | **自我介紹＋3 題常見題庫**，不需要備審、不扣點。免費版每天 3 次（台灣時間，放棄也算一次，記錄在 `practice_starts`），付費版不限。不打總分：付費版報告顯示每題相關度、完整度與建議，免費版只有簡短建議 |
| 常見題庫 | 題目存在 `question_bank`（資管系 36 題，以未來展望與職涯規劃為主），資料庫沒有題目時從 `interview_gap_detection/config/common_questions.json` 匯入一次。每場第一題一定是未來展望或職涯規劃，並避開最近問過的題目。沒有題庫的科系使用通用題 |
| 面試報告 | 總分 = 自我介紹 10% ＋ 每個備審主題 25% ＋ 每題常見題庫 20%。自我介紹與備審主題為完整度 45%、相關度 25%、一致性 20%、口語 10%；常見題庫為相關度 40%、完整度 40%、口語 20%（文字版各自按比例），不計一致性。報告列出各主題得分與逐題建議 |
| 方案切換 | 管理者為免費版帳號**加點會自動切換成付費版**。付費版點數用完時會跳出詢問：「要續購」維持付費版並通知管理者加點（`users.topup_requested_at`）；「不用了」切回免費版。面試紀錄、報告與備審都會保留 |
| 點數 | **每開始一場新的個人化面試扣 1 點**。接續未完成的面試不扣點。開始前須完成備審分析 |
| 未完成的面試 | 「開始新的模擬面試」一定開新的一場（請求帶一次性編號，重送不會重複扣點）；舊的保留在總覽可接續。可「放棄這場面試」：確認後刪除該場所有紀錄，扣的點不退（`point_transactions` 保留）。付費版點數歸零、且沒有未完成的完整面試時，詢問是否續購 |
| 備審刪除 | 每個帳號共用 **3 次自助刪除**，成功才扣除次數。額度用完後可填寫原因向管理員申請 |
| 通知鈴鐺 | 點數調整、刪除申請、審核結果都會通知；點選通知會跳到相關頁面 |
| 使用說明 | 左側欄「使用說明」，給一般使用者看的操作說明與常見問題 |
| 管理後台 | 只有管理者看得到，見下方 |

## 管理者

管理者身分存在資料庫 `users.is_admin`，換任何電腦登入都一樣。管理者帳號**沒有面試、上傳備審、申請校系與購買方案**（後端也會拒絕管理者開始面試或上傳備審），登入後直接進入管理頁面，左側欄只有：

- **使用者與點數**：搜尋使用者後按「管理」。可加點或扣點（需填原因），對方會收到通知，所有異動記錄在 `point_transactions`。使用者頁面的「備審資料」可**直接刪除**某個校系的備審（需填原因、會通知使用者、不扣使用者的自助刪除次數）。也能查看該使用者的面試紀錄（唯讀），以及設定或移除他人的管理者身分（不能移除自己的）。
- **備審刪除申請**：查看原因後執行刪除，或填寫說明退回。刪除成功後會彈出通知，該校系可重新上傳。刪除範圍包含 PDF、解析結果、結構化事件、候選技能及 RAG 檢索資料。其他校系共用的內容會保留供該校系使用。
- **方案內容**：編輯首頁與「購買方案」頁的點數方案（名稱、點數、贈點、價格、說明）、方案標題與特色，儲存在 `site_content`（key `plans`）。每場面試扣 1 點是後端規則，不在這裡設定。
- **使用說明**：編輯所有使用者看到的使用說明與常見問題。每一段可設定顯示給所有人／免費版／付費版／管理者，可新增、刪除、排序，並可預覽不同帳號看到的樣子。儲存在 Neon 的 `site_content` 資料表；按「還原預設內容」會刪除該筆資料，改回程式內建的預設內容。

新增第一位管理者請直接在 Neon 執行：

```sql
UPDATE public.users SET is_admin = true WHERE email = '<電子郵件>';
```

## 資料存放（Neon 資料庫）

所有資料都以 Neon 為準，任何一台電腦連到同一個 `NEON_DATABASE_URL`、登入同一個帳號，看到的內容都一樣。

| 資料 | 資料表 |
|---|---|
| 帳號、點數餘額、管理者、已刪除備審次數 | `users`（`point_balance`、`is_admin`、`portfolio_self_delete_count`） |
| 登入狀態（30 天，瀏覽器只拿到 HttpOnly cookie，資料庫存 SHA-256） | `web_login_sessions` |
| 申請校系 | `applications`、`departments` |
| 備審 PDF、解析結果、題庫與檢索資料（JSON 以 gzip 壓縮） | `web_portfolio_files`；分析結果另存 `portfolios`、`documents`、`events`、`retrieval_chunks` 等 |
| 面試過程與報告 | `interview_sessions`、`interview_questions`、`answers`、`reports` 等 |
| 點數異動（管理者調整、面試扣點） | `point_transactions` |
| 常見題庫題目、題庫練習開始紀錄 | `question_bank`、`practice_starts` |
| 通知鈴鐺 | `user_notifications` |
| 備審刪除 | 自助刪除、管理員申請及管理員直接刪除都記錄在 `web_portfolio_deletion_requests`，網站通知記錄在 `user_notifications` |
| 使用說明、方案內容（管理者編輯的內容） | `site_content`（key `user_guide`、`plans`） |

- 新增的資料表與欄位定義在 `github-share/integration_review/integrated/postgres_schema.sql`。使用同一個 Neon 時不需要另外執行；後端第一次用到時也會自動建立通知與刪除申請的資料表。
- `MAINSU-upload/github-share/web_data/` 只是本機快取，可以整個刪掉，需要時會自動從資料庫取回。
- 備審分析在上傳的那台電腦執行，每分鐘回報一次進度；其他電腦超過 15 分鐘沒收到進度才會顯示「分析已中斷」。
- Neon 免費版有 0.5 GB 空間。
- 不要提交金鑰、真實備審或問答紀錄；`web_data/` 和 `outputs/` 都已列入 `.gitignore`。

## API 一覽

除了 `/api/health`、`GET /api/plans` 與 `/api/account/*`，所有 API 都需要登入（未登入回 401）。

| 方法 | 路徑 | 說明 |
|---|---|---|
| GET | `/api/health` | 服務狀態與資料儲存方式 |
| POST | `/api/account/register` | `{name, email, password}` 註冊並登入 |
| POST | `/api/account/login` | `{email, password}` 登入 |
| POST | `/api/account/logout` | 登出 |
| GET／PATCH | `/api/account/me` | 目前使用者（含點數、是否為管理者）／修改 `{name}` 或 `{targets}` |
| GET／POST | `/api/portfolios` | 列出備審／上傳新校系備審（multipart） |
| POST | `/api/portfolios/{id}/retry` | 重新分析原檔 |
| GET | `/api/portfolios/{id}/files/{fileId}` | 下載備審 PDF |
| GET／POST | `/api/portfolio-deletions` | 自己的刪除申請與剩餘次數／送出 `{portfolio, reason}` |
| POST | `/api/voice-interviews` | 開始（或接續）面試；`{new: true, requestId}` 一定開新的一場並扣 1 點，加上 `practice: true` 為題庫練習（不扣點） |
| GET／POST | `/api/voice-interviews/{sid}` | 面試狀態／送出回答 |
| POST | `/api/voice-interviews/{sid}/review` | 產生逐題 AI 評分 |
| GET | `/api/voice-interviews/{sid}/progress` | 評分進度 |
| GET | `/api/voice-interviews/active` | 未完成的面試 |
| POST | `/api/voice-interviews/{sid}/abandon` | 放棄未完成的面試（刪除紀錄，不退點） |
| GET | `/api/practice-quota` | 題庫練習今日次數 `{limit, used, remaining}`（付費版 `limit` 為 `null`） |
| GET | `/api/voice-interviews/history` | 已完成的面試報告 |
| POST | `/api/voice-interviews/free-report` | 儲存快速基礎練習的紀錄 |
| GET | `/api/notifications` | 通知與未讀數 |
| POST | `/api/notifications/read` | 全部標為已讀 |
| POST | `/api/plan-renewal` | 點數用完時的選擇 `{renew}`：`true` 續購（維持付費版）、`false` 切回免費版 |
| GET | `/api/guide` | 使用說明內容（`content` 為 `null` 時使用內建預設） |
| GET | `/api/plans` | 方案內容，不需登入（`content` 為 `null` 時使用內建預設） |

管理者專用（非管理者回 403）：

| 方法 | 路徑 | 說明 |
|---|---|---|
| GET | `/api/admin/users` | 所有使用者與統計 |
| GET | `/api/admin/users/{uid}/interviews` | 使用者的面試紀錄 |
| GET／POST | `/api/admin/users/{uid}/points` | 點數紀錄／調整 `{delta, reason}` |
| POST | `/api/admin/users/{uid}/role` | 設定管理者 `{isAdmin}` |
| GET／POST | `/api/admin/users/{uid}/portfolios` | 使用者的備審列表／直接刪除 `{portfolio, submittedAt, reason}` |
| PUT／DELETE | `/api/admin/guide` | 儲存使用說明 `{sections, faqs}`／還原預設 |
| PUT／DELETE | `/api/admin/plans` | 儲存方案 `{title, subtitle, description, packages, features}`／還原預設 |
| GET | `/api/admin/deletions` | 所有刪除申請 |
| POST | `/api/admin/deletions/{rid}` | 審核 `{approve, note}` |

## 尚未完成

- 忘記密碼／重設密碼（使用說明已預先寫入，標示「即將開放」）。
- 購買方案的線上付款；方案內容可由管理者編輯，但點數仍由管理者手動調整。
- 刪除帳號。
- 面部行為分析（介面保留欄位，顯示「未評估」）。
