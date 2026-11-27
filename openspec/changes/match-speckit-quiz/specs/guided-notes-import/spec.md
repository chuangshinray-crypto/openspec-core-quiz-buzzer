## ADDED Requirements

### Requirement: 匯入學習單

系統 SHALL 提供「匯入學習單」的功能，並符合下列功能規則、驗收情境及成功標準。需求編號對應 SpecKit `003-guided-notes-import/spec.md`。

#### Scenario: 功能規則

- **WHEN** 系統執行本能力所涵蓋的操作
- **THEN** 系統遵守以下規則

**Functional Requirements**

**挑選與讀取**

- **REQ-IMP-01**（R2、助教補充 10/21、001 D3）：`pickSpreadsheet()` MUST 開啟 Google 的檔案選擇器，只列出老師雲端硬碟中的 Google 試算表；老師挑選後 MUST 回傳該試算表的 `Spreadsheet`（`id`、`title`、`editable`、`worksheets`、`selectedWorksheet`）。老師關閉選擇器時 MUST 回傳 `null`，不呼叫伺服器。系統 MUST 直接讀取線上的試算表，不要求老師下載或上傳檔案。
- **REQ-IMP-02**（R2、助教補充 10/21）：讀取試算表 MUST 使用 002 取得的老師 Google 授權；003 的伺服器 API MUST 只接受已登入的老師（002 的 `requireTeacher`），沒有老師憑證或憑證失效時不讀取任何試算表。003 不另外取得、保存或解除 Google 授權；學生不需要 Google 帳號。
- **REQ-IMP-03**（R2）：`Spreadsheet.worksheets` MUST 依試算表中的順序列出所有工作表名稱；`selectedWorksheet` MUST 是第一個找得到表頭列（REQ-IMP-04）的工作表，都找不到時為第一個工作表。`readWorksheet(spreadsheetId, worksheet)` MUST 讀取指定名稱的工作表，切換工作表與「重新讀取」都經由它。

**解析規則**

- **REQ-IMP-04**（R2、原則 IV）：系統 MUST 在執行期找出表頭列：由上往下第一個同時含有題號欄表頭與作答欄表頭的列。比對前去除儲存格文字前後的空白（含全形空白），之後必須與下列寫法之一完全相同：題號欄「題號／編號／題次」、作答欄「作答／答案／回答」、題目欄「題目／問題／題幹」。同一列有題目欄表頭時記為題目欄，可以沒有。表頭儲存格是合併儲存格時，欄位取合併範圍最左欄。系統 MUST NOT 預設任何固定的列、欄或儲存格位置，也不提供手動指定欄位。
- **REQ-IMP-05**（原則 IV、VII、001 D2）：選定的工作表找不到表頭列時，`readWorksheet` MUST 回傳 `ImportError`：`code` 為 `NO_HEADER`；`reason` 說明在哪個工作表找不到同時寫著題號欄與作答欄表頭的列，所以沒有匯入任何題目；`foundHeaders` 為工作表由上往下第一個有 2 個以上非空白儲存格的列中、由左到右的文字（沒有時為空清單）；`acceptedHeaders` 為三種欄位各接受的寫法（例如「題號欄：題號、編號、題次」「作答欄：作答、答案、回答」「題目欄（可以沒有）：題目、問題、題幹」）；`fixSteps` 說明把表頭改成其中一種寫法後按「重新讀取」。系統 MUST NOT 猜測欄位位置。
- **REQ-IMP-06**（R2.1）：表頭列以下，題號欄中每一個正整數儲存格代表一題。數字 1、1.0 與文字「1」（含全形數字）都是題號 1；0、負數、小數與其他文字不是題號，該列略過。題號 MUST 不重複、由上到下嚴格遞增，可以跳號；題數 MUST 介於 1 到 200。辨識出的題數 MUST 等於學習單上的題號數量，`questions` 依題號由小到大排列。
- **REQ-IMP-07**（R2.2）：系統 MUST NOT 要求題目敘述。有題目欄時：單題的 `text` 為該列題目欄的文字；題組的 `text` 依小題順序，把每個小題那一列的題目欄文字用換行連接，每行前面加上該小題的標記（沒有標記時用「（n）」，n 為小題順序）。題目欄儲存格是合併儲存格時讀左上角。沒有題目欄、或文字都是空白時，該題沒有 `text`，只以題號表示。
- **REQ-IMP-08**（E1）：題號儲存格位於跨多列的合併範圍時，該題 MUST 判定為題組（`type` 為 `GROUP`），合併範圍內每一列在作答欄的儲存格各為一個小題的填空格；沒有跨列合併的題號為單題（`SINGLE`），只有一個小題。是否為題組只依題號儲存格的合併範圍判定，不依填空格內的標記判定。
- **REQ-IMP-09**（E1、R5.1 的前提）：填空格文字開頭若有小題標記（全形「（n）」、半形「(n)」或全半形混用），伺服器 MUST 原樣記為該填空格的標記，存在 `ImportStore`（REQ-IMP-15），供 006 寫回時保留在答案前面；沒有標記時標記為空字串。標記不放進 001 的 `SubQuestion`，前端收不到。填空格中標記以外的文字 MUST NOT 影響匯入，系統也不提醒舊答案。
- **REQ-IMP-10**（R5.1 的前提、原則 IV）：每個小題 MUST 記錄填空格位置（A1 表示法，例如「G5」）與小題順序（`index`，從 1 起算）。作答欄儲存格是合併儲存格時，填空格是合併範圍的左上角；該儲存格屬於從上一列開始的合併範圍時，這一列不是獨立的填空格，不算小題。這些位置是解析的結果，不是預設值。
- **REQ-IMP-11**（R5 的前提）：`Spreadsheet.editable` MUST 反映目前老師的 Google 帳號能否編輯這份試算表。只有檢視權限時照常匯入，`editable` 為 false，不另外回傳警告。

**錯誤與狀態**

- **REQ-IMP-12**（原則 VII）：下列情況 `readWorksheet` MUST 回傳 `ImportError`，`reason` 指出原因（可以指出位置時附上工作表、列與題號），`fixSteps` 列出老師能自己做的修正步驟，`foundHeaders`、`acceptedHeaders` 為空清單；這些錯誤與 `NO_HEADER` 一樣顯示在 001 的找不到表頭頁（T-ImportError）：

  | `code` | 情況 |
  | --- | --- |
  | `NO_QUESTIONS` | 表頭列以下沒有任何題號 |
  | `INVALID_NUMBERING` | 題號重複，或沒有由上到下遞增 |
  | `TOO_MANY_QUESTIONS` | 超過 200 題 |
  | `NO_BLANK` | 某一題沒有任何獨立的填空格（REQ-IMP-10） |
  | `NO_ACCESS` | 目前老師的 Google 帳號讀不到這份試算表 |
  | `NO_WORKSHEET` | 試算表中沒有指定名稱的工作表 |

- **REQ-IMP-13**（原則 VII）：連不上伺服器、伺服器 15 秒內連不上 Google、老師憑證或 Google 授權失效，以及其他非預期的失敗，`pickSpreadsheet`、`readWorksheet` MUST 以 `UnexpectedError` reject，`message` 說明原因與下一步（例如「連不上 Google，請稍後再試」「Google 授權已失效，請回首頁重新登入」「老師登入已失效，請回首頁重新登入」；與 002 的訊息一致）。`pickSpreadsheet` 在挑選後讀不到試算表的基本資料時（`pickSpreadsheet` 不能回傳 `ImportError`），也以 `UnexpectedError` reject，`message` 說明重新挑選。
- **REQ-IMP-14**（001 D2、D3）：`readWorksheet` 回傳 `ImportError` 或 reject、`pickSpreadsheet` 回傳 `null` 或 reject 時，`ImportStore` 的內容 MUST 保持不變。
- **REQ-IMP-15**（R2、R5.1 的前提、001 確認匯入沒有介面呼叫）：每次 `readWorksheet` 成功時，伺服器 MUST 以這次的 `ImportSuccess` 與這次讀到的填空格標記（以 `blankCell` 對應標記，每個填空格都有一筆）一起取代 `ImportStore` 的內容；`ImportStore.latest()` MUST 回傳最近一次成功的 `ImportSuccess`、`ImportStore.latestMarkers()` 回傳同一次的標記，從未成功時兩者都回傳 `null`。結果只存在伺服器記憶體，伺服器重新啟動後為 `null`。004 與 006 只能讀取，不得修改。
- **REQ-IMP-16**（R2）：`ImportSuccess` MUST 包含：`spreadsheet`（`selectedWorksheet` 為這次讀取的工作表）、`headerRow`（表頭所在列，從 1 起算）、`headerColumns`（依「題號欄、題目欄（有才列）、作答欄」順序的欄字母，例如 `["B", "C", "G"]`）與 `questions`，足以讓 T-Import 顯示 001 FR-021 列出的內容。
- **REQ-IMP-17**（R2）：匯入 MUST 只讀取試算表，不修改任何儲存格；寫回是 006 的工作。

**Key Entities**

本子功能不新增前端實體，使用 001 `data-model.md` 的實體；欄位的意義由本子功能定義如下。

- **Spreadsheet**（學習單）：`id`（Google 試算表 ID）、`title`、`editable`（REQ-IMP-11）、`worksheets`（REQ-IMP-03）、`selectedWorksheet`。
- **Question**（題目）：`number`（題號）、`type`（`SINGLE`／`GROUP`，REQ-IMP-08）、`text`（可以沒有，REQ-IMP-07）、`subQuestions`。
- **SubQuestion**（小題）：`index`（從 1 起算）、`blankCell`（A1 表示法，REQ-IMP-10）。
- **ImportSuccess**（辨識結果）：見 REQ-IMP-16。
- **ImportError**（辨識錯誤）：`code`（REQ-IMP-05、REQ-IMP-12 的代碼之一）、`reason`、`foundHeaders`、`acceptedHeaders`、`fixSteps`。
- **ImportStore**（伺服器）：最近一次成功的 `ImportSuccess` 與每個填空格的小題標記，提供 `latest()` 給 004、006，`latestMarkers()` 給 006（REQ-IMP-09、REQ-IMP-15）。

#### Scenario: 從自己的 Google 試算表匯入單題學習單（AC-01）

- **GIVEN** 老師的雲端硬碟有單題範本的副本（6 題）
- **WHEN** 老師在檔案選擇器挑選它
- **THEN** 確認辨識結果頁顯示試算表標題、「可編輯」、表頭在第 4 列（題號 B 欄、題目 C 欄、作答 G 欄）、6 題、0 個題組、6 個填空格，題號 1–6 的填空格依序為 G5、G7、G9、G11、G13、G15。

#### Scenario: 從自己的 Google 試算表匯入單題學習單（AC-02）

- **GIVEN** AC-01 讀取成功
- **WHEN** 004 或 006 呼叫 `ImportStore.latest()`
- **THEN** 取得與畫面相同的結果（試算表、工作表、題目與填空格）。

#### Scenario: 從自己的 Google 試算表匯入單題學習單（AC-03）

- **GIVEN** 一份與範本結構相同、但表頭移到第 7 列、題號在 D 欄、題與題之間空兩列的試算表
- **WHEN** 匯入
- **THEN** 正確辨識所有題號與填空格，不需要修改程式。

#### Scenario: 從自己的 Google 試算表匯入單題學習單（AC-04）

- **GIVEN** 一份沒有題目欄的學習單
- **WHEN** 匯入
- **THEN** 照常匯入，每題只有題號，沒有題目敘述；學習單有題目欄時，每題帶有該列題目欄的文字。

#### Scenario: 從自己的 Google 試算表匯入單題學習單（AC-05）

- **GIVEN** 試算表有「說明」「學習單」兩個工作表，只有「學習單」有表頭
- **WHEN** 老師挑選它
- **THEN** 工作表清單依試算表順序列出兩個名稱，預設讀取「學習單」。

#### Scenario: 從自己的 Google 試算表匯入單題學習單（AC-06）

- **GIVEN** 確認辨識結果頁顯示「學習單」的結果
- **WHEN** 老師切換到另一個工作表
- **THEN** 系統讀取該工作表；成功時畫面與 `ImportStore.latest()` 都換成新工作表的結果。

#### Scenario: 從自己的 Google 試算表匯入單題學習單（AC-07）

- **GIVEN** 老師對挑選的試算表只有檢視權限
- **WHEN** 匯入
- **THEN** 照常顯示辨識結果，`editable` 為 false（頁面顯示「僅檢視」），沒有其他警告。

#### Scenario: 從自己的 Google 試算表匯入單題學習單（AC-08）

- **GIVEN** 一份表頭寫「編號」「答案」的學習單
- **WHEN** 匯入
- **THEN** 自動找到題號欄與作答欄。

#### Scenario: 從自己的 Google 試算表匯入單題學習單（AC-09）

- **GIVEN** 題號依序為 1、2、4 的學習單
- **WHEN** 匯入
- **THEN** 顯示 3 題，題號為 1、2、4。

#### Scenario: 從自己的 Google 試算表匯入單題學習單（AC-10）

- **GIVEN** 匯入前後
- **WHEN** 比對試算表
- **THEN** 試算表的任何儲存格都沒有被修改。

#### Scenario: 匯入含題組的學習單（AC-11）

- **GIVEN** 題組範本（題號 1 的 B5:B6、題號 2 的 B8:B9 跨兩列合併，題號 3、4 為單題）
- **WHEN** 匯入
- **THEN** 顯示 4 題、2 個題組、6 個填空格；第 1 題為題組・2 小題（G5、G6），第 2 題為題組・2 小題（G8、G9），第 3 題 G11、第 4 題 G13。

#### Scenario: 匯入含題組的學習單（AC-12）

- **GIVEN** 小題的填空格內有「（1）」「（2）」
- **WHEN** 匯入
- **THEN** `ImportStore.latestMarkers()` 中 G5 對應「（1）」、G6 對應「（2）」，006 寫回時可保留在答案前面；前端收到的 `SubQuestion` 只有 `index`、`blankCell`。

#### Scenario: 匯入含題組的學習單（AC-13）

- **GIVEN** 某個題號儲存格跨 3 列合併
- **WHEN** 匯入
- **THEN** 該題組有 3 個小題（小題數不固定）。

#### Scenario: 匯入含題組的學習單（AC-14）

- **GIVEN** 某個單題的填空格內有人工加上的「（1）」
- **WHEN** 匯入
- **THEN** 仍依題號儲存格沒有跨列合併判定為單題。

#### Scenario: 匯入含題組的學習單（AC-15）

- **GIVEN** 題組範本
- **WHEN** 匯入
- **THEN** 第 1 題的題目敘述為兩行：「（1）」接 C5 的文字、「（2）」接 C6 的文字。

#### Scenario: 學習單有問題或連線失敗時清楚處理（AC-16）

- **GIVEN** 老師開啟了檔案選擇器
- **WHEN** 沒有挑選就關閉
- **THEN** `pickSpreadsheet()` 回傳 `null`，頁面留在原處，原本的辨識結果與 `ImportStore.latest()` 不變（D3）。

#### Scenario: 學習單有問題或連線失敗時清楚處理（AC-17）

- **GIVEN** 工作表的表頭寫「No.」「內容」「學生填寫」
- **WHEN** 匯入
- **THEN** 回傳 `ImportError`：`code` 為 `NO_HEADER`，`foundHeaders` 為「No.」「內容」「學生填寫」，`acceptedHeaders` 列出題號欄、作答欄、題目欄各接受的寫法，`fixSteps` 說明怎麼改表頭後按「重新讀取」；找不到表頭頁（T-ImportError）顯示這些內容。

#### Scenario: 學習單有問題或連線失敗時清楚處理（AC-18）

- **GIVEN** `ImportStore` 已有一份成功的結果
- **WHEN** 新的讀取回傳任何 `ImportError`
- **THEN** `ImportStore.latest()` 仍是原本那一份（D2）。

#### Scenario: 學習單有問題或連線失敗時清楚處理（AC-19）

- **GIVEN** 題號重複，或沒有由上到下遞增（例如題號 3 出現在題號 2 的上方）
- **WHEN** 匯入
- **THEN** 回傳 `INVALID_NUMBERING`，`reason` 指出有問題的題號與所在列。

#### Scenario: 學習單有問題或連線失敗時清楚處理（AC-20）

- **GIVEN** 表頭以下沒有任何題號
- **WHEN** 匯入
- **THEN** 回傳 `NO_QUESTIONS`。

#### Scenario: 學習單有問題或連線失敗時清楚處理（AC-21）

- **GIVEN** 學習單有 201 題
- **WHEN** 匯入
- **THEN** 回傳 `TOO_MANY_QUESTIONS`，`reason` 說明上限是 200 題。

#### Scenario: 學習單有問題或連線失敗時清楚處理（AC-22）

- **GIVEN** 某題的作答欄儲存格被合併進上一題的填空格
- **WHEN** 匯入
- **THEN** 回傳 `NO_BLANK`，`reason` 指出題號與所在列。

#### Scenario: 學習單有問題或連線失敗時清楚處理（AC-23）

- **GIVEN** 老師已不能讀取這份試算表（例如檔案被刪除或權限被移除）
- **WHEN** 在找不到表頭頁按「重新讀取」
- **THEN** 回傳 `NO_ACCESS`，`fixSteps` 說明用「重新挑選」從雲端硬碟再挑一次。

#### Scenario: 學習單有問題或連線失敗時清楚處理（AC-24）

- **GIVEN** 挑選後、讀取前，老師把工作表改名
- **WHEN** 讀取原本的工作表名稱
- **THEN** 回傳 `NO_WORKSHEET`，`fixSteps` 說明重新挑選。

#### Scenario: 學習單有問題或連線失敗時清楚處理（AC-25）

- **GIVEN** 系統連不上 Google（斷網或 Google 沒有回應）
- **WHEN** 挑選或讀取
- **THEN** 15 秒內以 `UnexpectedError`（「連不上 Google，請稍後再試」；Picker 載入不了時為「無法載入 Google 檔案選擇器，請確認網路連線」）結束，頁面留在原處並在共通錯誤訊息區顯示；`ImportStore` 不變。

#### Scenario: 學習單有問題或連線失敗時清楚處理（AC-26）

- **GIVEN** 一個沒有老師憑證或憑證已失效的請求
- **WHEN** 呼叫 003 的任何伺服器 API
- **THEN** 伺服器拒絕（由 002 的 `requireTeacher` 判斷），不讀取任何試算表；前端以 `UnexpectedError` 顯示請老師重新登入。

#### Scenario: 衡量成功標準

- **WHEN** 執行本能力的驗收
- **THEN** 結果符合以下指標

**Measurable Outcomes**

- **SC-001**：兩份作業範本的副本匯入後，題數、題號、題型與填空格位置 100% 正確（單題範本 6 題；題組範本 4 題，其中 2 個題組、各 2 小題）。
- **SC-002**：把範本的表頭、題號欄、作答欄移到其他位置、改用同義詞表頭、增減間隔列所得的至少 3 份變形試算表，不修改程式就全部正確匯入。
- **SC-003**：REQ-IMP-05 與 REQ-IMP-12 的 7 種 `ImportError` 都有指出原因的 `reason` 與至少一條 `fixSteps`，老師不看程式就能自行修正。
- **SC-004**：200 題以內的試算表，網路正常時，從在檔案選擇器挑選完成到看到辨識結果在 5 秒內完成。
- **SC-005**：任何失敗或取消之後，`ImportStore.latest()` 與失敗前相同的比例為 100%。
- **SC-006**：連不上 Google 時，100% 在 15 秒內結束並顯示錯誤，不會一直停在讀取中。
