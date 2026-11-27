"use strict";

// Local fixture state is reset when the prototype reloads.
const sheets = [
  {name: "題組＋單題範本", editable: true, blanks: [["G5", "G6"], ["G8", "G9"], ["G11"], ["G13"]]},
  {name: "單題範本", editable: false, blanks: [["G5"], ["G7"], ["G9"], ["G11"], ["G13"], ["G15"]]},
  {name: "表頭錯誤範例"},
];
const screen = document.querySelector("#screen");
const dialog = document.querySelector("#dialog");
const message = document.querySelector("#message");
const simulation = document.querySelector("#simulation");
let page = location.hash === "#student" ? "join" : "home";
let sheet;
let groups = 6;
let group = 0;
let groupDraft = 6;
let editing = false;
let studentStep = 0;
let studentAnswers = [];
let studentResults = [];
let studentRejected = false;
let question = 0;
let teacherResults = [];
let submissions = [];
let injectedError;

function element(tag, text, parent = screen) {
  const item = document.createElement(tag);
  if (text !== undefined) item.textContent = text;
  parent.append(item);
  return item;
}

function button(label, handler, parent = screen) {
  const node = element("button", label, parent);
  node.type = "button";
  node.addEventListener("click", handler);
  return node;
}

function tell(text = "") {
  message.textContent = text;
  message.hidden = !text;
}

function go(next) {
  page = next;
  injectedError = undefined;
  tell();
  render();
}

function invoke(handler) {
  const error = injectedError;
  injectedError = undefined;
  tell();
  if (error) {
    dialog.close();
    if (error === "模擬：驗證失敗") {
      const fieldError = screen.querySelector(".field-error");
      if (fieldError) fieldError.textContent = error;
    } else tell(error);
    return;
  }
  const fieldError = screen.querySelector(".field-error");
  if (fieldError) fieldError.textContent = "";
  handler();
}

function popup(title, description, choices, cancel = "取消", onCancel = () => {}) {
  dialog.replaceChildren();
  element("h2", title, dialog);
  if (description) element("p", description, dialog);
  for (const [label, handler] of choices) {
    button(label, () => {
      dialog.close();
      handler();
    }, dialog);
  }
  button(cancel, () => { dialog.close(); onCancel(); }, dialog);
  dialog.oncancel = onCancel;
  dialog.showModal();
}

function readSheet(selected) {
  sheet = selected;
  go(sheet.blanks ? "preview" : "header-error");
}

function chooseSheet() {
  invoke(() => popup("挑選學習單", "", sheets.map((item) => [item.name, () => readSheet(item)])));
}

function openQuestion(index) {
  question = index;
  submissions = index === 2 ? [] : [1, 2].map((number) => ({
    number,
    answers: sheet.blanks[index].map((_, part) => `第 ${number} 組答案 ${part + 1}`),
    seconds: number * 1.2,
    status: "待判定",
  }));
  go("live");
}

function closeQuestion(winner) {
  for (const entry of submissions) {
    if (entry.status === "待判定") entry.status = "未判定";
  }
  teacherResults[question] = {winner, entries: submissions};
  go(question + 1 === sheet.blanks.length ? "results" : "question-end");
}

function studentPhase() {
  if (studentStep === 0) return "目前沒有活動";
  if (studentStep === 1) return "準備中";
  if (studentStep >= 9) return "已結束";
  return studentStep % 2 === 0 ? "搶答中" : "本題已結束";
}

function advanceStudent(accept = false) {
  if (studentStep >= 9) return;
  if (studentStep >= 2 && studentStep % 2 === 0) {
    const entry = studentAnswers.length ? {
      number: group, answers: studentAnswers, seconds: 1.2,
      status: accept ? "已接受" : studentRejected ? "不接受" : "未判定",
    } : null;
    studentResults[(studentStep - 2) / 2] = {
      winner: accept ? entry : null,
      entries: entry ? [entry] : [],
    };
  }
  studentStep += 1;
  if (!group || ["home", "join"].includes(page)) {
    render();
    return;
  }
  if (studentStep === 1) go("wait");
  else if (studentStep >= 9) go("all");
  else if (studentStep % 2 === 0) {
    studentRejected = false;
    studentAnswers = [];
    go("answer");
  } else go("student-end");
}

function resultLine(index, result) {
  const winner = result?.winner;
  return `第 ${index + 1} 題 · ${winner
    ? `第 ${winner.number} 組搶答成功：${winner.answers.join("、")}`
    : result?.entries.length ? "沒有組別搶答成功" : "沒有組別送出"} · ${result?.entries.length || 0} 組送出`;
}

function showResults(results) {
  results.forEach((result, index) => {
    element("h2", resultLine(index, result));
    result.entries.forEach((entry, rank) => {
      const delay = (entry.seconds - result.entries[0].seconds).toFixed(2);
      element("p", `#${rank + 1} 第 ${entry.number} 組 · ${entry.answers.join("、")} · ${entry.status} · 晚 ${delay} 秒`);
    });
  });
}

function renderTeacher() {
  if (page === "login") {
    element("h1", "老師登入");
    button("用 Google 登入", () => invoke(() => popup("選擇 Google 帳號", "", [
      ["模擬老師帳號", () => go("pick")],
    ], "取消", () => tell("已取消登入"))));
    button("返回首頁", () => go("home"));
  } else if (page === "pick") {
    element("h1", "挑選學習單");
    element("p", "模擬老師帳號 · teacher@example.invalid");
    button("從 Google 雲端硬碟挑選", chooseSheet);
    button("取消", () => go("home"));
  } else if (page === "preview") {
    const grouped = sheet.blanks.filter((cells) => cells.length > 1).length;
    element("h1", "確認辨識結果");
    element("h2", sheet.name);
    element("p", `${sheet.editable ? "可編輯" : "僅檢視"} · 表頭第 4 列（題號 B、題目 C、作答 G）`);
    const worksheet = element("select");
    worksheet.setAttribute("aria-label", "工作表");
    worksheet.add(new Option("學習單"));
    element("p", `${sheet.blanks.length} 題 · ${grouped} 個題組 · ${sheet.blanks.flat().length} 個填空格`);
    sheet.blanks.forEach((cells, index) => element("p", `第 ${index + 1} 題 · ${cells.length > 1 ? `題組・${cells.length} 小題` : "單題"} · ${cells.join("、")}`));
    button("確認匯入，下一步", () => {
      editing = false;
      groupDraft = groups;
      go("setup");
    });
    button("取消", () => go("pick"));
  } else if (page === "header-error") {
    element("h1", "找不到表頭");
    element("p", "目前表頭為 No.、內容、學生填寫。請將題號欄改為「題號」，作答欄改為「作答」，再重新讀取。");
    button("重新讀取", () => invoke(() => readSheet(sheets[0])));
    button("重新挑選", chooseSheet);
    button("取消", () => go("pick"));
  } else if (page === "setup") {
    element("h1", "活動設定");
    element("p", `${sheet.blanks.length} 題 · ${groupDraft} 組`);
    const minus = button("−", () => { groupDraft -= 1; render(); });
    minus.disabled = groupDraft <= 2;
    const plus = button("+", () => { groupDraft += 1; render(); });
    plus.disabled = groupDraft >= 20;
    element("p", Array.from({length: groupDraft}, (_, index) => `第 ${index + 1} 組`).join("、"));
    element("p", "").className = "field-error";
    element("p", "老師依送出順序判定。第一個被接受的組別搶答成功。每組每題只能送出一次。");
    button(editing ? "儲存設定" : "建立活動", () => invoke(() => {
      groups = groupDraft;
      if (!editing) teacherResults = [];
      go("lobby");
    }));
    button(editing ? "取消" : "上一步", () => go(editing ? "lobby" : "preview"));
  } else if (page === "lobby") {
    element("h1", "控制台・準備中");
    element("p", Array.from({length: groups}, (_, index) => `第 ${index + 1} 組 ${index % 3} 人`).join("、"));
    element("p", sheet.blanks.map((cells, index) => `第 ${index + 1} 題（${cells.length > 1 ? "題組" : "單題"}）`).join("、"));
    button("修改設定", () => { editing = true; groupDraft = groups; go("setup"); });
    button("開放第 1 題", () => invoke(() => openQuestion(0)));
  } else if (page === "live") {
    element("h1", `控制台・搶答中（第 ${question + 1} 題）`);
    element("p", `${submissions.length} 組已送出 · ${groups - submissions.length} 組尚未送出`);
    element("p", `${teacherResults.length} 題已結束 · 本題${sheet.blanks[question].length > 1 ? "為題組" : "為單題"}`);
    const pending = submissions.find((entry) => entry.status === "待判定");
    submissions.forEach((entry, rank) => {
      const row = element("p", `#${rank + 1} 第 ${entry.number} 組 · ${entry.answers.join("、")} · ${entry.seconds} 秒 · ${entry.status} `);
      button("接受", () => invoke(() => { entry.status = "已接受"; closeQuestion(entry); }), row).disabled = entry !== pending;
      button("不接受", () => invoke(() => { entry.status = "不接受"; render(); }), row).disabled = entry !== pending;
    });
    const endNote = question + 1 === sheet.blanks.length ? "結束後將進入結果頁。" : "";
    button("結束這一題", () => popup("結束這一題", `${submissions.length} 組已送出，${groups - submissions.length} 組尚未送出。${endNote}`, [
      ["結束並公布結果", () => invoke(() => closeQuestion(null))],
    ], "繼續作答"));
  } else if (page === "question-end") {
    element("h1", "控制台・本題已結束");
    element("p", resultLine(question, teacherResults[question]));
    button(`開放第 ${question + 2} 題`, () => invoke(() => openQuestion(question + 1)));
  } else if (page === "results") {
    element("h1", "結果與寫回");
    showResults(teacherResults);
    for (let number = 1; number <= groups; number++) {
      element("p", `第 ${number} 組搶到 ${teacherResults.filter((result) => result.winner?.number === number).length} 題`);
    }
    const preview = teacherResults.flatMap((result, index) =>
      result.winner ? sheet.blanks[index].map((cell, part) => `${cell}：${result.winner.answers[part]}`) : []);
    element("p", preview.join("、") || "沒有可寫回的答案。");
    button("寫回 Google Sheets", () => popup("確認寫回", `${sheet.name} · 學習單 · ${preview.length} 格。這些填空格原本的內容會被覆蓋，寫回前會先建立備份工作表。`, [
      ["寫回", () => invoke(() => tell(sheet.editable ? `寫回成功，共 ${preview.length} 格` : "沒有編輯權限，無法寫回"))],
    ]));
  }
}

function renderStudent() {
  const index = Math.min(3, Math.max(0, Math.floor((studentStep - 2) / 2)));
  if (page === "join") {
    element("h1", "選擇組別");
    if (studentStep > 0 && studentStep < 9) {
      const select = element("select");
      select.setAttribute("aria-label", "組別");
      select.add(new Option("請選擇組別", ""));
      for (let number = 1; number <= 6; number++) {
        select.add(new Option(`第 ${number} 組（${number % 3} 人）`, number));
      }
      select.value = group || "";
      const join = button("加入組別", () => invoke(() => {
        group = Number(select.value);
        go(studentStep === 1 ? "wait" : studentStep % 2 === 0 ? "answer" : "student-end");
      }));
      function label() {
        join.disabled = !select.value;
        join.textContent = select.value ? `加入第 ${select.value} 組` : "加入組別";
      }
      select.addEventListener("change", label);
      label();
    } else element("p", "目前沒有活動，請等老師建立活動");
    button("返回首頁", () => go("home"));
  } else {
    element("p", `第 ${group} 組 · ${studentPhase()}`);
    if (page === "wait") {
      element("h1", "等待老師開放");
      button("選錯組別？重新選擇", () => invoke(() => go("join")));
    } else if (page === "answer") {
      element("h1", `第 ${index + 1} 題／共 4 題`);
      const fields = sheets[0].blanks[index].map((_, part) => {
        const label = element("label", `第 ${part + 1} 小題`);
        const field = element("textarea", undefined, label);
        if (part === 0) element("p", "").className = "field-error";
        return field;
      });
      button("整組送出", () => invoke(() => {
        studentAnswers = fields.map((field) => field.value);
        go("submitted");
      }));
    } else if (page === "submitted") {
      element("h1", studentRejected ? "老師沒有接受本組的答案" : "等待老師判定");
      element("p", studentAnswers.join("、"));
    } else if (page === "student-end") {
      element("h1", "本題結果");
      element("p", resultLine(index, studentResults[index]));
    } else if (page === "all") {
      element("h1", "全部結果");
      showResults(studentResults);
    }
  }
}

function render() {
  screen.replaceChildren();
  simulation.replaceChildren();
  const teacher = ["login", "pick", "preview", "header-error", "setup", "lobby", "live", "question-end", "results"].includes(page);
  const brand = document.querySelector("#brand");
  brand.replaceChildren();
  if (teacher) {
    const home = element("a", "搶答板", brand);
    home.href = "/prototype/";
    home.addEventListener("click", (event) => { event.preventDefault(); go("home"); });
  } else brand.textContent = "搶答板";
  if (page === "home") {
    element("h1", "課堂搶答");
    element("p", studentStep ? `${studentPhase()} · 4 題 · 6 組` : studentPhase());
    button("我是老師", () => go("login"));
    button("我是學生", () => go("join"));
  } else if (teacher) renderTeacher();
  else renderStudent();
  if (["home", "join", "wait", "answer", "submitted", "student-end"].includes(page)) {
    button("模擬：推進到下一個階段", () => advanceStudent(), simulation);
  }
  if (page === "answer") {
    button("模擬：同組組員送出", () => {
      const index = (studentStep - 2) / 2;
      studentAnswers = sheets[0].blanks[index].map((_, part) => `組員答案 ${part + 1}`);
      go("submitted");
    }, simulation);
  }
  if (page === "submitted" && !studentRejected) {
    button("模擬：接受", () => advanceStudent(true), simulation);
    button("模擬：不接受", () => { studentRejected = true; render(); }, simulation);
  }
  if (["setup", "answer"].includes(page)) {
    button("模擬：驗證失敗", () => { injectedError = "模擬：驗證失敗"; }, simulation);
  }
  if ((teacher && page !== "preview") || ["join", "wait", "answer"].includes(page)) {
    button("模擬：非預期錯誤", () => { injectedError = "模擬：連不上伺服器"; }, simulation);
  }
}

history.replaceState(null, "", location.pathname);
history.pushState(null, "", location.pathname);
window.addEventListener("popstate", () => {
  history.pushState(null, "", location.pathname);
  if (dialog.open) dialog.close();
  else {
    const previous = {login: "home", join: "home", pick: "home", preview: "pick", setup: editing ? "lobby" : "preview"};
    if (previous[page]) go(previous[page]);
  }
});
render();
