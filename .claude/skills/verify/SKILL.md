---
name: verify
description: 端到端確認 Claude Pulse 的程式改動真的可用：測試、本機瀏覽器操作、部署後的正式站。修改 site/、fetcher/ 或 curate/ 的程式之後、宣稱完成或開 PR 之前使用；合併到 main 之後也要用它確認上線。整理新聞（pulse-curate，含 auto mode）不適用。
---

# 驗證 Claude Pulse

依改動範圍選步驟，最後回報每一步的實際結果。沒跑的步驟要明說，不要用「應該沒問題」代替。

| 改動                                    | 要跑的步驟 |
| --------------------------------------- | ---------- |
| 只有文件                                | 不需要驗證 |
| 只有新聞內容（log、`summaries-*.json`） | 1          |
| 網站 `site/`                            | 1、4       |
| 收集器 `fetcher/`                       | 2          |
| 排程 `curate/`、`scripts/` 或 pulse-curate skill | 3          |
| 已合併到 main                           | 5          |

在 `~/claude-pulse` 以外的 worktree 改程式。排程的程式在 `~/.local/share/claude-pulse/current`，但新聞資料與 git 紀錄仍用那個資料夾，切換分支會讓它停止更新。

改動 `curate/`、`fetcher/`、排程、部署或頁面輸出時，先對照 `docs/threat-model.md` 的「不能破壞的規則」。

## 1. 網站檢查

Node 要 22.12 以上：

```bash
cd site
npm ci
npm test
npm run build
```

`npm run build` 會先檢查 log 的欄位、網址、分類與四種語言的翻譯是否齊全，有缺就失敗。

## 2. 收集器

```bash
cd fetcher
uv run --extra dev pytest -q
uv run python -m src.main
uv run python -m src.health_check
```

- 後兩行會連真實來源，資料寫進目前 worktree 的 `data/`，不影響排程。不要在 `~/claude-pulse` 執行，會動到排程的進度紀錄
- `src.main` 的每個來源都要有 `returned N items`，且 N 大於 0，最後出現 `Run complete`。新 worktree 沒有進度紀錄，所以全部算新項目是正常的
- `health_check` 有異常時會跳 macOS 通知。每個來源都要是 `OK`
- 新增或停用收集器時，`health_check.py` 的 `PRODUCTIVITY_THRESHOLD` 與 `RETIRED` 要一起改，否則會漏報或每 2 小時誤報

## 3. 排程

```bash
python3 -m unittest discover -s curate
python3 -m unittest discover -s scripts
```

單元測試用假的 AI，不測沙箱與提示詞。改到這些部分時，還要完整試跑一輪：

```bash
sh with-op.sh python3 curate/run.py --dry-run
```

它會真的呼叫 AI，需要幾分鐘並花費額度，**執行前先問使用者**。它也有兩個限制：

- 固定以 `origin/main` 的內容當工作副本，所以分支上改過的 `SKILL.md` 不會被測到，只測得到 `run.py`
- `with-op.sh` 需要的 `op.env` 不進版控，worktree 裡沒有。無法執行時照實回報，不要改用其他方式取得金鑰

## 4. 在瀏覽器實際操作

先完成第 1 步，再從 `site/` 在背景啟動，用完要停掉：

```bash
npx astro preview --port 4321
```

開 `http://localhost:4321/zh-TW/`（根目錄 `/` 是英文版，第一次造訪會依瀏覽器語言轉頁），至少做完：

1. 切換分類與 7 天／14 天，條目數會跟著變
2. 搜尋一個看得到的詞，再搜尋不存在的詞，畫面要有對應結果
3. 從「彙整」進到月份，再進到某一週，條目連結會停在正確的位置
4. 切換五種語言，介面與摘要都有翻譯
5. 改到版面時，用手機寬度（390px）再看一次
6. console 沒有新的錯誤

## 5. 確認正式站

合併後 Cloudflare Pages 部署主站，GitHub Actions 只部署舊網址的轉址頁。

```bash
git fetch origin
gh api 'repos/{owner}/{repo}/commits/main/check-runs' --jq '.check_runs[] | [.name, .status, .conclusion] | @tsv'
node .claude/skills/verify/check-production.mjs
```

1. `Cloudflare Pages` 要是 `completed success`
2. 腳本要全部 PASS。它拿 `origin/main` 最新一筆新聞比對線上內容，剛合併時可能還沒部署完，等一分鐘再跑
3. 腳本通過不代表這次改的功能已上線。改到網站時，用瀏覽器打開 https://claude-pulse.chatbot.tw/zh-TW/ 確認看得到
4. 改到 `fetcher/` 或 `curate/` 時，部署不等於生效：排程執行的是已安裝的副本。請使用者執行 `python3 ~/.local/share/claude-pulse/current/scripts/update_runner.py`，看過差異後同意安裝，不要代替使用者同意。等下一輪後看 `~/.claude/logs/pulse-fetcher-err.log` 或 `pulse-curate-out.log`（前者雖然叫 err，內容是一般紀錄）
