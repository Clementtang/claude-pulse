---
name: pulse-curate
description: Use when the user asks for Claude Pulse, latest Anthropic/Claude news, or recent updates. Supports interactive mode (default — presents candidates for review) and auto mode (--auto flag or non-TTY stdin — applies default rules and commits without confirmation). Suitable for LaunchAgent scheduling and cloud routine fallback.
---

# Pulse Curate

Anthropic / Claude 動態追蹤。搜尋最新消息，比對已知項目，只報告新動態，並發佈至 `https://claude-pulse.chatbot.tw/`。

## 模式判斷

- **Interactive mode**（預設）：呈現候選清單給使用者拍板「全收 / 拆 / 合 / 挑」，確認後才寫入
- **Auto mode**：套用預設規則自動決定，寫入 → commit + push → macOS notification

切換 trigger：

- `/pulse-curate --auto` 明示
- `claude -p "/pulse-curate"` 非互動 print mode（LaunchAgent / cron）
- stdin 非 TTY

## 相關檔案

| 用途              | 路徑                                                                                       |
| ----------------- | ------------------------------------------------------------------------------------------ |
| Pulse Log         | `~/claude-pulse/claude_pulse_log.md`（repo 內，權威資料源）                                |
| 4 locale 翻譯     | `~/claude-pulse/site/src/i18n/summaries-{en,zh-CN,ja,ko}.json`                             |
| 本地 fetcher 候選 | `~/claude-pulse/data/candidates.json`                                                      |
| Pending updates   | `~/claude-pulse/data/pending_log_updates.json`                                             |
| Astro 站          | `~/claude-pulse/site/`                                                                     |
| Deploy            | push to `main` → GitHub Actions → CF Pages + GH Pages redirect                             |
| Auto mode log     | `~/.claude/logs/pulse-curate-out.log` / `pulse-curate-err.log`                             |
| Firecrawl         | CLI `/opt/homebrew/bin/firecrawl`，認證用已存 credentials（`firecrawl --status` 可查額度） |

## 分類

| category      | 說明                         |
| ------------- | ---------------------------- |
| `claude-code` | Claude Code CLI 更新         |
| `platform`    | Claude Platform / API / 模型 |
| `research`    | 安全研究、alignment、論文    |
| `industry`    | 產業動態、競爭、法律         |
| `enterprise`  | 企業功能、定價、合作         |

**依來源決定分類（2026-09-21 起）**：第三方媒體、部落格、電子報的條目一律標 `industry`，不看主題；上表的主題分類只適用官方來源（anthropic.com、claude.com、github.com、status.claude.com、官方 X 帳號）。例如 TechCrunch 報導 Claude Code 新功能、媒體報導服務中斷、Bloomberg 報導 IPO 傳聞，都標 `industry`。這條規則配合「同事件多源拆兩筆」：官方那筆按主題分類，媒體那筆標 `industry`。舊列不回溯修正，因為改 category 會改到 `summaries-*.json` 的 key。

## Log Schema v2

```
| date | time | category | summary | source | url |
```

- `date`：YYYY-MM-DD（事件發布或解除日期）
- `time`：HH:MM UTC（24h；無法確定用 `08:00` 預設）
- `category`：上表之一
- `summary`：繁體中文（台灣用語），資訊密度高，技術細節完整
- `source`：來源網域（如 `github.com`、`anthropic.com`、`bloomberg.com`、`finance.yahoo.com`）
- `url`：完整 URL（不能只填首頁）

## 流程

### 步驟 0：處理 pending incident updates

讀 `data/pending_log_updates.json`。若不存在或為空陣列直接跳到步驟 1。

對每筆 update：

- grep `claude_pulse_log.md` 找同 URL 的 in-progress 條目（通常含「進行中」字樣），用解除時間 / 總時長 / 影響範圍更新 summary
- 若 log 沒對應條目（incident started=resolved 同時間），WebFetch URL 取 timeline 後新增一筆 entry（同步 4 locale）
- 同步更新 `summaries-{en,zh-CN,ja,ko}.json` 對應 key
- 處理完從 pending 移除

全部處理完進入步驟 1。

### 步驟 1：讀 log 並取 baseline

- Read `claude_pulse_log.md`
- 記下表格最新日期作為搜尋起點
- 預先 grep 既有 URL set（去重用）：`grep -oE 'https://[^|]+' claude_pulse_log.md | sort -u`

### 步驟 2：讀本地 fetcher candidates

- Read `data/candidates.json`
- 取 `published_at` 在最近 14 天內、且 URL 不在步驟 1 既有 URL set 的項目。不要用「log 最新日期」當下限：別輪先收了較新的事件，較早發布的候選就會永遠被濾掉（2026-11 v2.1.319–322 因此擱置一週）
- 依 source 分類：github.com（release）、status.claude.com（incident）、anthropic.com（sitemap）、x.com（@ClaudeDevs / @AnthropicAI / @claudeai 貼文，經 Nitter RSS）

**補位責任：** 若 `data/candidates.json` 不存在（cloud routine 一律如此，`data/` 不進 git）或 mtime > 6h（fetcher 可能未跑），fallback 自抓 atom：

- `https://github.com/anthropics/claude-code/releases.atom`
- `https://status.claude.com/history.atom`
- `https://www.anthropic.com/sitemap.xml`

寫入完成後在 stderr log 記錄「fetcher 異常 — 自抓補位 X 筆」供使用者事後檢視。

### 步驟 3：平行 WebSearch（T2 媒體 + engineering blog + X）

**下列 11 組查詢（四層 10 組＋具名公司 1 組）每輪全部執行，不因 candidates 為空或前幾組結果稀少而提前收工。** 這是硬下限。搜尋結果薄正是漏收的高風險時段，此時更要跑完。2026-10-12 改用 Sonnet 5.5 的首輪只跑 3 組就判定「沒有新動態」（Opus 時期每輪 8–10 組），所以下限必須可稽核：步驟 9 的摘要行要寫 `searches=<實際執行組數>`，報告要逐組列出查詢詞與結果中可用的新事件數。未滿 11 組不得輸出「沒有新動態」，應先補跑。

**搜尋模式（2026-11-30 起，12-08 定案保留）：** 標 `[extended]` 的三組用 `mode: "extended"`，其餘用 `"standard"`。同一查詢實測，standard 多回 2025、2026-02 的舊文與 tag 頁，extended 回當月新聞。W49 實驗週本機新增的 12 列 industry 有 11 列的網址只出現在 extended 結果。費用與 standard 相同（Console 實測每次約 $0.01）。追加搜尋一律用 standard。逐組查詢清單要標出每組用的模式。

**第一層 — 官方來源**

- `Anthropic Claude news [month] [year]` `[extended]`
- `Claude Code latest version [month] [year]`
- `Anthropic announcements [recent dates] [year]`

**第二層 — 科技媒體**

- `Anthropic Claude site:techcrunch.com OR site:9to5mac.com OR site:theverge.com [month] [year]`
- `Anthropic Claude site:fortune.com OR site:bloomberg.com OR site:reuters.com [month] [year]` `[extended]`
- `Anthropic Claude site:axios.com OR site:wsj.com OR site:cnbc.com [month] [year]`

**第三層 — 市場與社群**

- `Anthropic Claude controversy OR backlash OR outage OR stock [recent dates] [year]`
- `site:anthropic.com/engineering [month] [year]`

**第四層 — 人事與員工動態**（2026-11-05 起）

- `Anthropic leaves OR departs OR joins OR hires OR resigns [month] [year]` `[extended]`
- `"Boris Cherny" OR "Mike Krieger" OR "Claude Code team" Anthropic [recent dates] [year]`

**為何要這一層：** 員工離職、跳槽、重要招募多半由當事人先在 X 個人帳號宣布，Anthropic 官方不發文。`x_accounts` collector 自 2026-08-24 Nitter 鏡像下線後每輪 0 筆，第一至三層的泛用查詢又只回 SEO 站與舊聞，於是 Thariq Shihipar（10-24 離職）與 Cat Wu（11-05 宣布加入 OpenAI）兩則都連續漏收十多天，直到使用者發現才補。人事查詢第一頁就命中，泛用查詢完全沒出現。命中後的 X 貼文用 `https://api.fxtwitter.com/<handle>/status/<id>` 以 WebFetch 驗證（取 `created_at` 當 time），log 的 `url` 填原始 `x.com` 網址。人事新聞依來源規則標 `industry`。

**具名公司觸發詞**（補通用搜尋詞抓不到的）：

- `Anthropic [Akamai OR EPAM OR Microsoft OR Google OR SpaceX OR JPMorgan OR Amazon OR Salesforce] [month] [year]`

**夥伴主場發布的盲點：** 重大合作常由**對方**發布、Anthropic 官方當天不發文，fetcher 的來源清單（github／status／anthropic.com sitemap／x.com）完全抓不到。2026-08-26 的 Claudeforce 就是這樣漏收：當天 log 收了七筆卻獨缺當日最大的企業新聞。深度合作夥伴（Salesforce、Slack、Cognizant、Millennium 等）出現在近期 log 時，該輪應主動以具名觸發詞補搜一次。

視結果追加搜尋（產品細節、產業動態、GitHub issues 社群反應）。

### 步驟 4：URL 驗證與 fallback

每筆候選確認：

1. HTTP 200
2. 頁面內容與 summary 相符（標題 / 日期 / 關鍵數字）
3. URL 是完整文章 URL 不是首頁

**Fallback 順序**（逐階往下，成功即停）：

1. **WebFetch 直連**
2. 失敗 (403/429) → **Firecrawl scrape**（見下）
3. 仍失敗 → **Chrome MCP**（`mcp__claude-in-chrome__navigate` + `get_page_text`）——**僅限互動模式**，auto mode 直接跳第 4 階
4. 仍失敗 → **找鏡像**（見下「鏡像來源優先序」）
5. 仍失敗 → 該筆 BLOCK，log 記錄（互動 session 可再補查）

**Auto mode 禁用 Chrome（硬規則）：** 無人值守 session 不得呼叫任何 Chrome 類工具（`mcp__claude-in-chrome__*` 與 `mcp__chrome-devtools__*` 全部在內），包括 `new_page`／`navigate`／`tabs_create_mcp`。理由：排程一週跑 39 次，每輪留下的 x.com 等重量級分頁無人清理，已造成主力機 Chrome 記憶體耗盡卡死；且無人值守下 `new_page` 曾空轉 1800 秒才逾時，拖垮整輪。拿不到就走鏡像或 BLOCK，寧缺勿濫。

**互動模式用完必關：** 經 Chrome MCP 開的分頁，取完內容後立即以 `tabs_close_mcp`（或 `close_page`）關閉，一輪結束時不得留下任何本流程開的分頁。

**鏡像來源優先序**（第 4 階；找到能回 200 且內容相符者即停）：

1. **公司 IR 網站** — 上市公司的新聞稿在 `investor.<公司網域>` 幾乎必有一份，且**通常不設 WAF**。主站 403 時第一個試這裡，網址型態如 `https://investor.salesforce.com/news/news-details/<year>/<slug>/default.aspx`。2026-08-26 Salesforce×Anthropic 的 Claudeforce 公告即為實例：`salesforce.com` 主站與 CNBC、Salesforce Ben 全部 403、Firecrawl 額度用盡，只有 IR 鏡像取得全文，且內容比二手報導完整（多出 AIforce、Atlas Reasoning Engine、Bedrock Trust Boundary 等原始細節）
2. **財經入口鏡像** — `finance.yahoo.com`、`investing.com`（Bloomberg／Reuters 等主流媒體的既有備援路徑）
3. **新聞稿通路** — `prnewswire.com`、`businesswire.com`、`globenewswire.com`

**注意 `http://` 要改寫成 `https://`**：IR 網站常以 http 對外給連結，但 `validate-log.mjs` 會擋非 https 的 url 欄位（build 失敗）。寫入前先確認 https 版本同樣回 200 且是同一篇。

**Firecrawl 呼叫方式**（用 CLI，**不要用 curl**：`Bash(curl *)` 在 user settings 的 deny 清單裡，會被硬擋）：

```bash
firecrawl scrape --format markdown --only-main-content "<URL>"
```

單一 format 直接輸出內容本身。認證走 CLI 已存的 credentials，不需要環境變數。

**降級規則：** CLI 不存在、認證失效、credits 用盡、或非零退出，一律**靜默進入第 3 階**，不得中斷整個 curate 流程。Firecrawl 是選用的加速層，它掛掉時管線行為要跟加入前一致。

**副作用注意：** `firecrawl scrape` 會在 cwd 建 `.firecrawl/` 快取目錄（已加入 `.gitignore`）。步驟 8 的 `git add` 只列舉特定路徑，不受影響。

**為何排在 Chrome MCP 之前：** Firecrawl 不佔本機記憶體、無人值守可靠，且只在 WebFetch 已經失敗時才消耗 credits。Chrome MCP 每次會在主力機開分頁，資源成本最高，留作最後手段。

**階層計數（供 Firecrawl 用量與 fallback 分布量測）：** 過程中在心裡累計每一階成功了幾筆，**於步驟 9 的摘要行輸出 `tiers=` 欄位**（格式見步驟 9）。

不要寫成 stderr 的散落行：本管線的 stderr 從未被使用（`pulse-curate-err.log` 長期為 0 bytes），所有輸出都進 `pulse-curate-out.log`，而步驟 9 的摘要行是唯一每輪必寫、格式固定的通道。

### 步驟 5：去重 + 篩選

跟既有 URL set 比對，剃除重複。剩下為新動態候選。

**幾類必須排除（fetcher 職責，避免 routine 寫不存在的版本）：**

- `source = github.com` 且 URL 含 `/releases/tag/` → 已由步驟 2 從 candidates 取得，**步驟 3 不主動搜尋未公布版本**
- 模糊不清的 release / version：不寫
- 無可驗證 URL：不寫

無新動態 → 跳到步驟 9（無 commit）。

### 步驟 6：呈現候選（Interactive only）

依分類列出候選，每筆含日期、來源、簡述、URL。詢問使用者：

- 全收 / 挑 / 跳過
- 同事件多源是否拆兩筆
- 多筆同 (date, category, source) 是否要再拆

使用者拍板後進入步驟 7。

### 步驟 6'：套用 default rules（Auto only）

1. **全收原則**：所有通過 URL 驗證的候選預設全收（同事件的後續媒體報導例外，見下一條）
2. **同事件多源拆兩筆**：T1 官方（anthropic.com）+ T2 媒體拆兩筆 entries。**媒體那筆只有一筆**：log 裡已有該事件的媒體列時，新報導併進那一列（改寫摘要補上新事實、新來源名稱，key 與 URL 不動，4 語系同步更新），不新增列。只有新報導帶出獨立的新事件（例如政府另發命令、另一起事故）才另開一列。2026-10-12 費城假命案線索事件曾逐家累積到 13 列，事後手動併為一筆（commit 98842b8）
3. **多筆同 base key**：自動計算 `#N` suffix（見步驟 7）
4. **URL 驗證失敗**：經過全部 fallback 仍失敗才 skip

### 步驟 7：寫入（Interactive + Auto 共通）

**a. 預計算 `#N` suffix**（避免 collision dedup bug — 參考 `memory/feedback_batch_write_n_suffix.md`）：

```python
from collections import Counter
seen = Counter()
for e in entries:  # entries 按 log file order（新→舊）排序
    base = f"{e['date']}|{e['category']}|{e['source']}"
    seen[base] += 1
    e['key'] = base if seen[base] == 1 else f"{base}#{seen[base]}"
```

**b. 寫 `claude_pulse_log.md`**：在表格 header + 分隔線後插入新 rows，按日期降序。

**c. 寫 4 locale JSON**：對每筆 entry 寫入 `summaries-{en,zh-CN,ja,ko}.json`，用步驟 a 的 `e['key']`，**新 entries 插在 OrderedDict 最前**（與 log file 順序對齊）。

**翻譯規則：**

- 保留版號、產品名、API、env var、URL、英文專有名詞
- zh-CN 用大陸用語（軟體→软件、檔案→文件、資料→数据、網路→网络、預設→默认、用戶→用户）
- ja 用中立禮體（する形結尾），技術術語保留英文/カタカナ
- ko 用書面語（ㅂ니다 風格或中立禮體）
- 每句結尾加標點（zh-CN 「。」、ja 「。」、ko 「.」、en 「.」）
- 保持 zh-TW 源文風格：簡潔、資訊密度高、技術細節完整

### 步驟 8：Commit + Push

```bash
cd ~/claude-pulse
git add claude_pulse_log.md site/src/i18n/
git commit -m "pulse: add N items YYYY-MM-DD..YYYY-MM-DD (短分類描述)"
# 推送前先 rebase 拉取遠端最新，避免與並行執行（LaunchAgent auto + 手動 /claude-pulse 同時段跑）撞車造成 non-fast-forward
git -c credential.helper='!gh auth git-credential' pull --rebase https://github.com/Clementtang/claude-pulse.git main
# Push 用 gh token over HTTPS — 不依賴 1Password SSH agent，auto mode 無人值守可靠
git -c credential.helper='!gh auth git-credential' push https://github.com/Clementtang/claude-pulse.git main
```

GitHub Actions ~1 分鐘觸發 CF Pages + GH Pages redirect deploy。

**並行撞車（concurrent run）處理：** 若 `pull --rebase` 在 `claude_pulse_log.md` 或 `site/src/i18n/*.json` 出現衝突，代表另一執行（多為並行的 LaunchAgent auto 與手動執行）已收錄重疊事件。處理原則：**去掉與遠端重複者（同 URL / 同 `{date}|{category}|{source}` key），僅保留己方獨有項目**。auto mode 無法互動解衝突，應 `git rebase --abort && git reset --hard origin/main`，再把本次「己方獨有且遠端沒有」的項目重新套用後 commit + push（或直接跳過本次，下次自動補抓）；互動模式則手動解衝突。注意重算 i18n 的 `#N` suffix：parser 由 log 上而下計數，首次出現無 suffix、第二次 `#2`、依此類推。

**為何 push 不用 `git push origin main`（SSH remote）：** auto mode 由 LaunchAgent 無人值守觸發，若 1Password vault 鎖住，SSH agent 內的金鑰不可用 → SSH push 失敗、commit 卡在本地。改走 `gh` token（存於 macOS keyring，不受 1Password 鎖影響）over HTTPS 可穩定無人值守。commit 簽章已由 repo-local `commit.gpgsign=false` 關閉（互動開發仍走 global config 簽章），因此 `git commit` 不需 `--no-gpg-sign`。互動模式手動跑也可直接用此指令，或正常 `git push origin main`。

### 步驟 9：完成處理

**Interactive mode**：直接報告新增項目（依分類）。

**Auto mode**：

1. **輸出**一行結構化摘要當作回應文字（**不要** `>> file` 重定向）。格式：
   `[YYYY-MM-DDThh:mm:ssZ] pulse-curate auto: +N items YYYY-MM-DD — commit <hash> <commit-url> | tiers=1:<n>,2:<n>,3:<n>,4:<n>,blocked:<n> | searches=<n>`
   接著輸出依分類的自然語言報告，並附步驟 3 的逐組查詢清單（查詢詞 → 可用新事件數）。
   - **`searches=` 每輪必寫**：步驟 3 實際執行的 WebSearch 組數（含追加搜尋）。低於 11 代表該輪違反步驟 3 的硬下限。
   - LaunchAgent plist 的 `StandardOutPath` 已把 `claude -p` 的 stdout 全部重定向進 `~/.claude/logs/pulse-curate-out.log`，所以「輸出為文字」自然落入 log，無須也不要自己 `echo >> file`（會撞 `~/.claude/` 敏感路徑寫入權限）。
   - **`tiers=` 欄位每輪必寫，即使全部為 0**：數字是步驟 4 各階層「成功取得內容」的候選筆數（`blocked` 是四階全失敗者）。這是判斷 Firecrawl 值不值得、以及 Chrome MCP 還被依賴多深的唯一資料來源，漏寫等於該輪資料遺失。欄位固定五個、順序固定，不要改寫成自然語言。
2. macOS notification：
   - 若 `terminal-notifier` 已安裝：
     ```bash
     terminal-notifier -title "Pulse" -message "+N 筆 YYYY-MM-DD" \
       -open "https://github.com/Clementtang/claude-pulse/commit/$(git rev-parse HEAD)"
     ```
   - 否則用 osascript（無 click action）：
     ```bash
     osascript -e 'display notification "+N 筆" with title "Pulse" subtitle "YYYY-MM-DD"'
     ```
3. 無新動態：輸出一行 `[YYYY-MM-DDThh:mm:ssZ] pulse-curate auto: 沒有新動態 | tiers=1:<n>,2:<n>,3:<n>,4:<n>,blocked:<n> | searches=<n>` 當回應文字，後附逐組查詢清單，**不發 notification**（避免 noise），exit 0。這一輪若完全沒做 URL 驗證，五個數字全填 0

## 編輯原則

- **T1 官方優先**：anthropic.com/engineering > anthropic.com/news > claude.com/blog > github.com/anthropics > 媒體 > 社群
- **同事件可拆兩筆**：官方公告先、Bloomberg / 媒體解析後；後續跟進的媒體併進既有媒體列（見步驟 6' 第 2 條）。事後合併多列時，沿用首報那列的 key 與 URL，其餘列與 4 語系 key 一併刪除
- **寧缺勿濫**：今天沒可驗證新動態 → 「沒有新動態」 → 跳過 commit。不為了「有產出」而寫推測
- **log 是 retrospective — 不寫未來日期**：每筆 entry 的 `date` 必須 ≤ 今天（系統 `date` 命令的當前日期）。對「未來事件公告」（例如尚未舉辦的大會、即將推出的功能）：
  - 若用「公告日」可考據 → 用公告日入 log，summary 描述「將於 YYYY-MM-DD 舉辦/上線」
  - 若公告日不明確 → **不入 log**，等事件實際發生後 retrospective curate（live-blog / recap / changelog）
  - 違反會把未來日期排在 log 頂端，視覺上誤導為「最新已發生」
  - **creator / 官方團隊的功能預告**（如 Boris Cherny 於 X 預告下一版 Claude Code 功能、@ClaudeDevs 預告即將上線）→ **收錄**，`date` = 發文當日，summary 描述「預告」「將推出」；**不要**用功能實際上線日。例：5/20 發文預告 5/24 上線 → 入 log 於 5/20。此類不受「未公布的 GitHub release version 一律不寫」鐵律限制 — 該鐵律針對「未經考據的版本號」，可考據的功能預告貼文不在其內

## 反幻覺鐵律

- **唯一來源 of truth**：每條 entry 的內容與 URL 必須來自這次 session 的某個 WebFetch / Firecrawl / WebSearch / Chrome MCP 結果
- **不要推測**：不「推斷」最近可能發生什麼。只寫看到的
- **寫入前必須取得 URL 200 + 內容佐證**（步驟 4 任一階皆可），失敗則往下一階；fallback 全失敗則 BLOCK
- 未公布的 GitHub release version 一律不寫（曾踩坑，連續 3 天寫不存在的 v2.1.120）

## 繁中用語規則（zh-TW）

| 類別                    | 規則                                          |
| ----------------------- | --------------------------------------------- |
| 美國總統 Trump          | 「美國總統川普」                              |
| Department of War (DoW) | 「戰爭部」（不是國防部）                      |
| Pentagon                | 「五角大廈」                                  |
| 公司高層                | 補 title：「Anthropic 創辦人暨執行長 Amodei」 |
| 模型名稱                | 補性質：「Mythos 模型」、「Opus 4.7 模型」    |
| hang                    | 「卡住無回應」（不要用「掛起」）              |
| crash                   | 「當機」或「崩潰」                            |
| timeout                 | 「逾時」                                      |
| fallback                | 「備援」                                      |
| deprecated              | 「棄用」                                      |

避免中國大陸用語：信息→資訊、視頻→影片、用戶→使用者、軟件→軟體、默認→預設、文件（指 file）→檔案、在線→線上、質量→品質、激活→啟用、登錄→登入、賬號→帳號、通過→透過

**標點：**

- 中文句末用全形「，。」
- 中英文之間加半形空格（例：`Claude Code 2.1.97 — 修復...`）
- 「—」用 em dash（U+2014）

## Gotchas

1. **批次寫多筆同 (date, category, source) 必須先計算 #N suffix** — Python dict 第二次相同 key 會 skip；用 `Counter` 預算（見步驟 7a）
2. **Bloomberg 等主流媒體 403** — 必走 fallback 順序：WebFetch → Firecrawl →（互動模式才有）Chrome MCP → 鏡像。**不要跳階**直接開 Chrome，那是最貴的一階；auto mode 依步驟 4 的硬規則完全不碰 Chrome。**企業公告類的 403 先試公司 IR 網站**，命中率高於財經入口鏡像
3. **同 base key 順序**：log file 是日期降序，新 entry 在最頂，所以 base key 給「最新時間」的那筆，舊條目升 #2
4. **未公布的 GitHub release**：candidates.json 或步驟 2 自抓的 releases.atom 都沒列的版本不寫，即使 WebSearch 看到 tag 也不能信
5. **commit-only-when-something-to-write**：無新動態時跳過 commit，不寫空 commit
6. **summary 內的 `|` 必須跳脫為 `\|`** — 未跳脫會把 markdown 表格欄位切歪（source 位移進 url 欄，網站渲染出相對連結 `/github.com` 之類的壞頁）。build 前的 `site/scripts/validate-log.mjs` 會擋下這類列（含 url 非 https、category 不在 enum、未來日期），本地可先跑 `cd site && node scripts/validate-log.mjs` 自查
7. **X 帳號掃描預設用 search URL、profile timeline 當備援** — `x.com/<handle>` 的 timeline 常因 lazy-load / anti-bot 卡住不渲染（articles = 0、body 只有 profile header）。改用 `https://x.com/search?q=from%3A<handle>%20since%3A<YYYY-MM-DD>&src=typed_query&f=live` 直接命中搜尋結果頁，是另一條 render path、穩定許多。掃帳號預設順序：search URL → profile timeline → 放棄這輪 X scan 並告知使用者
8. **X 貼文主要由 fetcher 的 `x_accounts` collector 供給（2026-07-17 起）** — 走 Nitter RSS 鏡像，`data/candidates.json` 內 `source = x.com` 的項目即是。collector 只收 top-level 貼文，**thread 內文與轉推會被濾掉**，所以候選只有串頭；要寫 summary 需 WebFetch 該 URL 讀完整串。若某輪 log 出現 `all mirrors failed for @<handle>` 代表 Nitter 全掛，該輪 X 覆蓋不完整，需互動補掃
9. **X 搜尋頁的 `get_page_text` 一次只回傳一個 `<article>`** — 讀到一則**不等於**只有一則。連續呼叫可取得後續貼文；要斷言「官方沒發布過某公告」，單則樣本不構成證據。空結果會明確渲染成 `No results for "<query>"`，那才是真的沒有。2026-07-16 曾因此誤告使用者「官方沒發布 rate limit 重置」，實際上有且瀏覽數 230 萬
10. **判定「無此公告」前先 grep log** — 同類事件常有前例可佐證模式（rate limit 重置 2026-07-09 已發生過一次，log 早有紀錄）。log 本身就是最便宜的查證來源
11. **寫入前重跑一次 URL 去重，不能只靠步驟 1 的 baseline** — LaunchAgent auto 每週 39 次，互動 session 期間極可能有一輪落地。2026-07-17 就發生：互動查證期間 auto 收了同一筆 `/code-review` 公告，依開場 baseline 寫入即產生重複列（validate-log 不擋重複 URL，parser 會給兩列不同 `#N` key）。長時間 session 在寫入前重跑 `grep -c "<status-id>" claude_pulse_log.md`
12. **auto 只拿得到 X 串頭，thread 內文要自己補** — 2026-07-17 auto 據串頭寫 `/code-review` effort levels，漏掉 `ultra` 等級與各等級策略差異。互動時見到 `source = x.com` 的候選，先 WebFetch 或讀 Nitter RSS（回覆在 feed 中是獨立 item，比開瀏覽器便宜）確認是否為 thread 再落筆
13. **硬付費牆獨家可請使用者以 Grok 雲端瀏覽器取原文（互動模式限定，非標準階層）** — ft.com、wsj.com 這類付費牆換一台機器渲染同樣讀不到，鏡像常只剩標題與轉述。使用者的 Grok Bot 有雲端瀏覽器，**可手動登入並保留 session（實測可行，但 session 會過期，每次用前先確認）**。使用時機限「重要且只有付費牆有的獨家」，實測約每月一兩次；不要為了常規條目動用，WebFetch → Firecrawl → 鏡像三階已接住 98.6% 的情況（1237 列中僅 17 列碰到付費牆或 403，且全數經鏡像出貨）。兩個硬性條件：(a) **要求回傳頁面逐字內容或原文引述，不收 Grok 自己的摘要** — 二手摘要無法核對引述是否走樣，違反反幻覺鐵律；(b) **log 的 `url` 欄位仍須填公開回 200 的鏡像**，付費牆原文只用來補事實密度，summary 註明「<domain> 原文付費牆」。auto mode 用不到此階（無人值守無法登入），`tiers=` 不另計數。
