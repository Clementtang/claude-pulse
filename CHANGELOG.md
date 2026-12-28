# Changelog

本專案的使用者可見與維運相關變更紀錄。格式大致依 [Keep a Changelog](https://keepachangelog.com/)。  
更早的架構演進見 [`docs/history.md`](docs/history.md)；決策 snapshot 見 [`docs/plans/`](docs/plans/)。

## [Unreleased]

### Removed

- 排程 curate 不再使用 Firecrawl。12-15 至 12-28 的 78 輪只靠它多收 2 則，多數呼叫因額度用完而失敗。讀不到的網頁改找鏡像來源；互動模式照舊
- 停用 fetcher 的 X 收集器。Nitter 鏡像 2026-08-24 全數下線後每輪都是 0 筆，錯誤訊息還會蓋過真正的問題；程式與測試保留，有新來源時可恢復

### Security

- 排程改為執行 `~/.local/share/claude-pulse/current` 的已審閱副本，不再直接執行會自動跟上 `main` 的工作資料夾。更新用 `scripts/update_runner.py`，看過差異才安裝；發布前的檢查也改用副本裡的 `validate-log.mjs`
- 更新 Astro、Vite、sharp 等網站套件與 fetcher 的 anyio、certifi、idna，修補已公開漏洞。`svgo` 帶進的 `css-what`、`domutils` 上游尚未跟進，只在建置時處理自己的檔案
- 排程 curate 改由 `curate/run.py` 執行。AI 在 macOS 沙箱裡編輯一次性副本，讀不到家目錄，也碰不到 git 與 token；commit 與 push 由腳本檢查後執行
- 內嵌 JSON 改用 `inlineJson()` 跳脫 `<`。先前摘要若含 `</script>`，會在網站上被當成 HTML 執行

## [2026-08-02] — Site 效能與結構（週 archive、Astro 7）

### Added

- 月內週 archive：`/archive/YYYY-MM/` 為月份索引；條目在 `/archive/YYYY-MM/wN/`（display 日 1–7 → w1 …）
- 舊月頁 `#anchor` client redirect 至對應週頁
- RSS permalink 改指週頁（guid 一次性變更）
- Archive 週頁分類篩選（與關鍵字搜尋 AND）
- `site` 單元測試：`npm test`（week 分桶 helpers）
- 共用樣式：`styles/archive-chrome.css`、Base 內 filter / search chrome
- `_headers`：`/_astro/*` immutable 長快取

### Changed

- 首頁 SSR 視窗 30 天 → 14 天；JSON-LD 截斷前 20 筆
- Home / Archive client 腳本外掛為 hashed `/_astro/*.js`（`assetsInlineLimit: 0`）
- Locale-scoped Google Fonts（每頁只載當前 CJK face）
- Timeline 移除入場動畫；卡片 `content-visibility: auto`
- Source 連結圖示 emoji → SVG
- Astro 6.1 → 6.4 → **7.1.6**；`sharp` 0.35（`npm audit` 清零）
- 根 README 架構圖與 archive 路由說明

### Fixed

- 文件對齊：improvement-proposals 標 P1–P8 已出貨；architecture.md 標為歷史研究稿

### Chore

- `.mcp.json` 加入 `.gitignore`（本機 MCP 覆寫不進 repo）

## [2026-07-20] — SEO 方向收線

### Changed

- 停止為 Google 曝光加碼；P3 / P7 kill gate 撤銷
- 詳見 `docs/improvement-proposals-2026-07.md` 文末〈SEO 方向收線〉

## [2026-07-10] — P1 / P3 出貨

### Added

- Build-time log 驗證（`site/scripts/validate-log.mjs`）
- 月度 archive 頁 + per-item anchor + ItemList/NewsArticle JSON-LD（後於 2026-08 再拆週）

### Fixed

- 壞 log 列與 i18n 對齊問題（見 improvement-proposals P1 記錄）

## [2026-07] — P2 / P4–P6 / P8（摘要）

### Added

- Bing / IndexNow 推送與驗證
- 站內關鍵字搜尋（Home + Archive）
- Coverage report 排程（watchdog）
- Candidates / incident_tracking 瘦身（fetcher prune）

### Fixed

- RSS：最近 50 筆、真實 UTC 時間、穩定 archive permalink（後改週路徑）
