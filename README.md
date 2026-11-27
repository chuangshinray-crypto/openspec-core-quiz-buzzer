# vibe-quiz｜課堂搶答

在同一台電腦開啟老師與學生分頁，即時同步題號與階段。老師依伺服器受理順序判定各組答案，第一個被接受的組別得勝。活動結束後可把得勝答案寫回原 Guided Notes。

## 準備與啟動

需要 Python 3.11 以上。以下是 Windows PowerShell 指令。

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m vibe_quiz
```

離線模式會要求設定此次老師通行碼，輸入時不會顯示。開啟 `http://127.0.0.1:8000/` 選擇身分，或進入 `/prototype/` 走完固定的模擬流程。需要其他連接埠時可加上 `--port 8080`。服務僅監聽本機，重啟會清除活動、登入狀態與離線合成表的變更。

## 離線展示

以「題組＋單題｜老師判定」展示完整流程。老師勾選「建立可自選組別的活動」，匯入後設定 2–20 組並建立活動。學生從首頁選「我是學生」，各分頁自行選組。同組可有多位學生，任一組員送出後，全組一起進入等待判定。老師依序判定，整輪結束後可預覽、確認寫回並檢查備份。

原有兩份附註式範本也可獨立展示。

1. 老師登入後，選擇「範本 A」或「範本 B」，依序按「讀取工作表」與「匯入題目」。兩份人工範本各三題，填空位置不同。
2. 設定至少 2 組並按「建立活動」。另外開啟兩個 `http://127.0.0.1:8000/student/` 分頁，分別選擇並加入第 1 組和第 2 組。
3. 老師按「開始搶答」。兩組各輸入並送出答案。每組每題保留第一筆有效答案，服務端依受理順序判定勝組。搶答中各組只看到自己的送答確認。
4. 老師按「結束搶答」。三個視窗都會看到勝組與得勝答案。若無有效答案，顯示「無勝組」。按「下一題」進入等待中。
5. 老師按「預覽寫回」，核對題號、目前儲存格位置及答案，再按「確認寫回原表」。合成模式中的寫回結果會留在當前服務的合成工作表。再次預覽會標出已寫入相同答案的格子。重啟服務後可換另一份範本重跑整套流程。

## 使用 Google Sheets

### 題組與老師判定

離線展示可改選「題組＋單題｜老師判定」。有表頭的線上學習單也會使用同一套流程。表頭須包含「題號」和「作答」，可加「題目」。題號採正整數遞增，題組以跨列合併的題號格表示，每列作答欄對應一個小題。

各組完整送出後，老師可依序接受或拒絕。接受即公布該題結果。結束最後一題後，老師可預覽並確認寫回。系統會核對原位置，在同一份試算表建立備份，並以純文字寫入得勝答案。移動填空格後需重新匯入並重新進行活動。

### Google OAuth 和檔案選擇器

1. 在同一個 Google Cloud 專案啟用 Google Sheets API、Google Drive API 與 Google Picker API。建立「網頁應用程式」OAuth 用戶端，將 `http://127.0.0.1:8000` 設為授權的 JavaScript 來源，並將 `http://127.0.0.1:8000/teacher/google/callback` 設為授權的重新導向 URI。若換用連接埠，兩處都要對應調整。測試中的 OAuth 應用須將登入帳號加入測試使用者。 [Google OAuth 設定](https://developers.google.com/identity/protocols/oauth2/web-server)
2. 在啟動服務的環境中設定 `GOOGLE_CLIENT_ID`、`GOOGLE_CLIENT_SECRET`、`GOOGLE_API_KEY`、`GOOGLE_APP_ID`。APP ID 為 Google Cloud 專案編號。限制 Picker API 金鑰的允許來源與 API 範圍。用戶端密鑰留在本機環境，避免放進專案或對話。 [Google Picker 設定](https://developers.google.com/workspace/drive/picker/guides/web-picker)
3. 在專案根目錄開啟 PowerShell，執行下列指令。環境變數和啟動指令要在同一個 PowerShell 視窗執行。如果離線服務仍占用 8000 埠，先在離線服務的視窗按 `Ctrl+C`。

   ```powershell
   $env:GOOGLE_CLIENT_ID = Read-Host 'OAuth Client ID'
   $secret = Read-Host 'OAuth Client Secret' -AsSecureString
   $env:GOOGLE_CLIENT_SECRET = [System.Net.NetworkCredential]::new('', $secret).Password
   Remove-Variable secret
   $pickerKey = Read-Host 'Picker API Key' -AsSecureString
   $env:GOOGLE_API_KEY = [System.Net.NetworkCredential]::new('', $pickerKey).Password
   Remove-Variable pickerKey
   $env:GOOGLE_APP_ID = Read-Host 'Google Cloud 專案編號'

   .\.venv\Scripts\python.exe -m vibe_quiz --mode google
   ```

   保持 PowerShell 視窗開著。前往 `http://127.0.0.1:8000/teacher/`，點「用 Google 登入」，同意檔案存取權限，再按「從 Google 雲端硬碟挑選」選擇測試學習單。寫回需要所選帳號具編輯權限。
4. 匯入後核對題數與填空位置，設定組數並建立活動。答完最後一題後先預覽，再確認寫回。送出後若出現逾時，先檢查原表與備份，再重新預覽。 [Google Sheets 批次更新文件](https://developers.google.com/workspace/sheets/api/reference/rest/v4/spreadsheets/batchUpdate)

## 執行測試

```powershell
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m playwright install chromium
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

也可設定 `$env:VIBE_QUIZ_BROWSER_CHANNEL = 'msedge'` 或 `'chrome'` 使用已安裝的瀏覽器。整套測試包含服務邏輯、HTTP 與 SSE、Google Sheets 轉接層（模擬外部回應），以及兩份合成表的三視窗瀏覽器驗收。測試不需要 Google 帳號、真實 Sheets 或憑證。

## OpenSpec 規格

[`match-speckit-quiz`](openspec/changes/match-speckit-quiz/proposal.md) 收錄 SpecKit 001–006 的功能規則與驗收情境。`openspec status --change match-speckit-quiz` 可查看文件狀態，[實作清單](openspec/changes/match-speckit-quiz/tasks.md) 記錄程式與驗收進度。
