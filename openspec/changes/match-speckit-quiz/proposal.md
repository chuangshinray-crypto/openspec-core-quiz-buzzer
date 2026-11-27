## Why

兩組需交付一致的課堂搶答功能。現有 Flask 版已可在同機執行基本搶答，但尚未涵蓋 SpecKit 001–006 定義的畫面流程、老師身分、題組、活動管理、依序判定及整輪結果。

## What Changes

- 以附件 001–006 的功能需求與驗收情境定義對齊目標，保留來源編號。
- 逐步以 Google 帳號登入、自選組別、表頭辨識、老師依序判定及活動結束後寫回取代對應的現有行為。
- 使用附件中的單題與題組學習單格式作驗收，並驗證列、欄移動後仍能辨識位置。

## Capabilities

### New Capabilities

- `ui-prototype`：角色入口、老師與學生的頁面流程與可重現的模擬。
- `teacher-login`：老師 Google 登入、憑證更新與 Google API 授權。
- `guided-notes-import`：線上工作表選取、表頭與題組辨識。
- `buzzer-session`：活動設定、選組、階段同步與連線恢復。
- `buzz-submission`：整組送出、伺服器排序、老師判定與送答期間的隱私。
- `results-export`：逐題和整輪結果、寫回預覽與批次寫入原工作表。

### Modified Capabilities

無已歸檔的主規格需要修改。現有 `core-quiz-buzzer` 記錄目前實作基線，本變更定義對齊後的行為。

## Impact

涉及 `vibe_quiz` 的 HTTP 路由、認證、SSE、活動狀態、Sheets 介接、前端與驗收測試。Google 登入及檔案挑選需另外配置 OAuth 用戶端及 Picker。
