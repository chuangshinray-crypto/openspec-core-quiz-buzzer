"use strict";

const byId = (id) => document.getElementById(id);
const role = location.pathname.split("/")[1];
const isTeacher = role === "teacher";
const isStudent = role === "student";
const roleName = isTeacher ? "老師控制台" : "學生";
const phases = {waiting: "等待中", open: "搶答中", closed: "已結束"};
let state;
let stream;
let connected = false;
let busy = false;
let selectedBook;
let preview;
let pendingSubmission;
let googleLogin = false;
let pickerLibrary;
let prepared = false;

function authorizationHeaders() {
  const key = isTeacher ? "quiz-teacher-token" : isStudent ? "quiz-student-token" : null;
  const token = key ? sessionStorage.getItem(key) : null;
  return token ? {Authorization: `Bearer ${token}`} : {};
}

function show(id, visible) {
  byId(id).hidden = !visible;
}

function notice(message, error = false) {
  const element = byId("notice");
  element.textContent = message;
  element.dataset.error = error;
  show("notice", Boolean(message));
}

async function request(path, data) {
  let response;
  try {
    const headers = authorizationHeaders();
    const options = data === undefined ? {headers} : {
      method: "POST", headers: {...headers, "Content-Type": "application/json"}, body: JSON.stringify(data),
    };
    response = await fetch(`/${role}/${path}`, options);
  } catch {
    throw new Error("無法連線至本機服務，請確認服務仍在執行。");
  }
  const result = await response.json();
  if (!response.ok) {
    const hints = result.code === "NO_HEADER"
      ? ` 目前表頭：${result.foundHeaders.join("、") || "（未找到）"}。可用欄名：${result.acceptedHeaders.join("、")}。`
      : result.fixSteps ? ` ${result.fixSteps}` : "";
    const error = new Error((result.error || "操作失敗，請重試。") + hints);
    error.status = response.status;
    throw error;
  }
  return result;
}

function action(step, data = {}) {
  return request("action", {action: step, ...data});
}

function renderList(id, values) {
  byId(id).replaceChildren(...values.map((value) => {
    const item = document.createElement("li");
    item.textContent = value;
    return item;
  }));
}

function controls() {
  if (!state) return;
  const available = connected && !busy;
  byId("start").disabled = !available || !state.question || state.phase !== "waiting";
  byId("close").disabled = !available || state.phase !== "open";
  byId("next").disabled = !available || state.phase !== "closed" || !state.has_next;
  byId("submit").querySelector("button").disabled = !available || state.submitted;
  byId("preview").disabled = !available || Boolean(state.question_detail && !state.finished);
  byId("write").disabled = !available || !preview;
}

function clearPreview() {
  preview = null;
  byId("preview-title").textContent = "";
  renderList("preview-items", []);
  controls();
}

function render(data) {
  if (state?.version && data.version && data.version <= state.version) return;
  if (state?.round !== data.round) {
    pendingSubmission = undefined;
    byId("answer").value = "";
    byId("answer").maxLength = data.question_detail ? 200 : 5000;
    byId("submit").querySelector("button").textContent = data.question_detail ? "整組送出" : "送出答案";
    const fields = byId("extra-answers");
    fields.replaceChildren();
    for (let index = 2; index <= (data.question_detail?.blanks || 1); index++) {
      const label = document.createElement("label");
      const input = document.createElement("textarea");
      input.id = `answer-${index}`;
      input.maxLength = 200;
      label.htmlFor = input.id;
      label.textContent = `第 ${index} 小題`;
      fields.append(label, input);
    }
  }
  if (state && JSON.stringify(state.results) !== JSON.stringify(data.results)) clearPreview();
  state = data;
  if (isStudent) {
    byId("role-label").textContent = `第 ${state.role} 組`;
    show("switch-group", state.phase === "waiting");
  }
  byId("phase").dataset.phase = state.phase;
  byId("phase").textContent = phases[state.phase];
  byId("question").textContent = state.question || "等待匯入題目";
  byId("question-text").textContent = state.question_detail?.text || "";
  show("submit", !isTeacher && state.phase === "open" && !state.submitted);
  show("submitted", !isTeacher && state.submitted);
  const own = state.own_submission;
  byId("submitted").textContent = own
    ? `${own.rejected ? "老師沒有接受本組的答案" : state.phase === "open" ? "等待老師判定" : "本組答案"}｜${own.answers.join("、")}`
    : "本組已送答。";
  show("no-results", !state.results.length);
  renderList("results", state.results.flatMap(({question, winner, answer, count, submissions, ownAnswer}) => {
    const summary = winner
      ? `${question}｜${winner} 組得勝 · ${Array.isArray(answer) ? answer.join("、") : answer}`
      : `${question}｜無勝組`;
    return [count === undefined ? summary : `${summary} · ${count} 組送出`,
      ...(ownAnswer ? [`${question} · 本組答案：${ownAnswer.join("、")}`] : []),
      ...(submissions || []).map((entry) => {
        const lag = (entry.behindFirstMs / 1000).toFixed(2);
        return `${question} · ${submissionText(entry)}${entry.rank > 1 ? ` · 比第一筆晚 ${lag} 秒` : ""}`;
      })];
  }));
  const scores = new Map();
  for (const {winner} of state.results) {
    if (winner) scores.set(winner, (scores.get(winner) || 0) + 1);
  }
  const scoreboard = isStudent && state.finished
    ? [`本組搶到 ${scores.get(state.role) || 0} 題`]
    : state.question_detail && isTeacher
      ? (state.activity?.groups || []).map((_, index) =>
        `第 ${index + 1} 組搶到 ${scores.get(String(index + 1)) || 0} 題`)
      : [];
  renderList("scores", scoreboard);
  if (isTeacher) {
    const questions = state.questions;
    byId("questions").textContent = questions.length
      ? `共 ${questions.length} 題 · ${questions.join("、")}` : "尚未匯入。";
    renderSubmissions();
    renderList("group-members", (state.activity?.groups || []).map((total, index) => `第 ${index + 1} 組 · ${total} 人`));
    if (state.activity && !prepared) {
      show("group-setup", state.phase === "waiting");
      byId("configure-activity").textContent = "儲存設定";
    }
  }
  controls();
}

const judgementLabels = {pending: "待判定", accepted: "已接受", rejected: "不接受", unjudged: "未判定"};

function submissionText(entry) {
  return `#${entry.rank} · ${entry.group} 組 · ${entry.answers.join("、")} · ${(entry.elapsed / 1000).toFixed(2)} 秒 · ${judgementLabels[entry.status]}`;
}

function renderSubmissions() {
  const round = state.round;
  const submissions = state.phase === "open" ? state.submissions || [] : [];
  const pending = submissions.find((item) => item.status === "pending");
  byId("submissions").replaceChildren(...submissions.map((entry) => {
    const row = document.createElement("li");
    row.textContent = submissionText(entry);
    if (entry === pending) {
      for (const [accept, label] of [[true, "接受"], [false, "不接受"]]) {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = label;
        button.addEventListener("click", async () => {
          try {
            await action("judge", {round, group: entry.group, accept});
          } catch (error) {
            notice(error.message, true);
          }
        });
        row.append(" ", button);
      }
    }
    return row;
  }));
}

function connection(active) {
  connected = active;
  byId("connection").textContent = active ? "已同步" : "正在重新連線";
  controls();
}

async function connect() {
  const initial = await request("state");
  if (isTeacher) {
    const demo = initial.mode === "demo";
    show("demo-book", demo);
    show("google-book", !demo && !googleLogin);
    show("catalog", !googleLogin);
    show("google-picker", googleLogin);
    show("google-account", Boolean(initial.account));
    byId("google-account").textContent = initial.account?.email || "";
    byId("book-label").textContent = demo ? "合成範本" : "Google 試算表";
    byId("book-label").htmlFor = demo ? "demo-book" : "google-book";
  }
  show("login-panel", false);
  show("join-panel", false);
  show("workspace", true);
  show("teacher-tools", isTeacher);
  show("controls", isTeacher);
  render(initial);
  observe();
}

function observe(publicActivity = false) {
  stream?.close();
  const socketRole = publicActivity ? "student" : role;
  const socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/${socketRole}/socket`);
  stream = socket;
  socket.onopen = () => socket.send(publicActivity ? "" : (authorizationHeaders().Authorization || "").slice(7));
  socket.onmessage = (event) => {
    if (stream !== socket) return;
    const payload = JSON.parse(event.data);
    if (publicActivity) renderGroups(payload);
    else {
      render(payload);
      connection(true);
    }
  };
  socket.onclose = async () => {
    if (stream !== socket) return;
    connection(false);
    if (!publicActivity) {
      try {
        await request("state");
      } catch (error) {
        if (error.status === 401) {
          if (isStudent) {
            sessionStorage.removeItem("quiz-student-token");
            return showJoin();
          }
          sessionStorage.removeItem("quiz-teacher-token");
          show("workspace", false);
          show("login-panel", true);
          notice(error.message, true);
          return;
        }
      }
    }
    setTimeout(() => { if (stream === socket) observe(publicActivity); }, 800);
  };
}

function renderGroups(activity) {
  if (!role) {
    byId("landing-activity").textContent = activity.groups.length
      ? `${activity.finished ? "已結束" : phases[activity.phase]} · ${activity.total} 題 · ${activity.groups.length} 組`
      : "目前沒有活動";
    return;
  }
  const select = byId("join-group");
  const current = select.value || sessionStorage.getItem("quiz-student-group") || "";
  select.replaceChildren(new Option("請選擇組別", ""), ...activity.groups.map(
    (total, index) => new Option(`第 ${index + 1} 組（${total} 人）`, index + 1)
  ));
  select.value = current;
  updateJoinButton();
  show("join-activity", Boolean(activity.groups.length) && !activity.finished);
  byId("join-status").textContent = activity.groups.length
    ? `${activity.finished ? "已結束" : phases[activity.phase]} · ${activity.total} 題`
    : "目前沒有活動，請等老師建立活動";
}

function updateJoinButton() {
  const group = byId("join-group").value;
  const button = byId("join-button");
  button.disabled = !group;
  button.textContent = group ? `加入第 ${group} 組` : "加入組別";
}

function showJoin() {
  show("workspace", false);
  show("join-panel", true);
  show("home-link", true);
  observe(true);
}

function setupStudent() {
  handle("join-activity", "submit", async () => {
    const joined = await request("join", {group: Number(byId("join-group").value)});
    sessionStorage.setItem("quiz-student-token", joined.token);
    sessionStorage.setItem("quiz-student-group", joined.group);
    state = undefined;
    await connect();
    show("home-link", false);
  });
  byId("join-group").addEventListener("change", updateJoinButton);
  byId("switch-group").addEventListener("click", showJoin);
  byId("refresh-groups").addEventListener("click", () => observe(true));
}

function restoreStudent() {
  setupStudent();
  if (!authorizationHeaders().Authorization) {
    showJoin();
  } else {
    connect().then(() => show("home-link", false)).catch(() => {
      sessionStorage.removeItem("quiz-student-token");
      showJoin();
    });
  }
}

async function signInToGoogle() {
  const popup = window.open("about:blank", "quiz-google-login", "popup,width=560,height=680");
  if (!popup) throw new Error("瀏覽器擋住了 Google 登入視窗，請允許彈出視窗後再試。");
  try {
    const {state, claim, url} = await request("google/start", {});
    popup.location.replace(url);
    while (!popup.closed) {
      await new Promise((resolve) => setTimeout(resolve, 750));
      const result = await request("google/claim", {state, claim});
      if (result.pending) continue;
      if (result.error) throw new Error(result.error);
      sessionStorage.setItem("quiz-teacher-token", result.token);
      await connect();
      return;
    }
    throw new Error("已取消登入。");
  } finally {
    popup.close();
  }
}

function loadPicker() {
  if (!pickerLibrary) {
    pickerLibrary = new Promise((resolve, reject) => {
      const fail = () => reject(new Error("無法載入 Google 檔案選擇器，請確認網路連線。"));
      const script = document.createElement("script");
      script.src = "https://apis.google.com/js/api.js";
      const timer = setTimeout(fail, 15000);
      script.onerror = () => { clearTimeout(timer); fail(); };
      script.onload = () => window.gapi.load("picker", {
        callback: () => { clearTimeout(timer); resolve(window.google.picker); },
        onerror: () => { clearTimeout(timer); fail(); },
      });
      document.head.append(script);
    }).catch((error) => {
      pickerLibrary = undefined;
      throw error;
    });
  }
  return pickerLibrary;
}

async function chooseGoogleSheet() {
  const [picker, config] = await Promise.all([loadPicker(), request("picker-token", {})]);
  const book = await new Promise((resolve) => {
    const view = new picker.DocsView(picker.ViewId.SPREADSHEETS);
    new picker.PickerBuilder().addView(view)
      .setOAuthToken(config.accessToken).setDeveloperKey(config.apiKey).setAppId(config.appId)
      .setOrigin(location.origin).setCallback((result) => {
        if (result.action === picker.Action.PICKED) resolve(result.docs[0].id);
        else if (result.action === picker.Action.CANCEL) resolve(null);
      }).build().setVisible(true);
  });
  if (book) await loadCatalog(book, true);
}

async function loadCatalog(book, guided = false) {
  const result = await action("catalog", {book, guided});
  if (!result.sheets.length) throw new Error("找不到可匯入的工作表。");
  selectedBook = book;
  byId("sheet").replaceChildren(...result.sheets.map(({title, id}) => new Option(title, id)));
  if (result.defaultSheet !== undefined) byId("sheet").value = result.defaultSheet;
  show("import", true);
}

function handle(id, eventType, task) {
  byId(id).addEventListener(eventType, async (event) => {
    event.preventDefault();
    if (busy) return;
    busy = true;
    controls();
    notice("");
    try {
      await task();
    } catch (error) {
      notice(error.message, true);
    } finally {
      busy = false;
      controls();
    }
  });
}

function setupTeacher() {
  for (const step of ["start", "close", "next"]) {
    handle(step, "click", () => {
      if (step === "close" && state.question_detail &&
          !window.confirm(`已有 ${state.submissions.length} 組送出。要結束並公布結果嗎？`)) return;
      return action(step, {round: state.round});
    });
  }
  for (const id of ["demo-book", "google-book"]) {
    byId(id).addEventListener("input", () => {
      selectedBook = undefined;
      show("import", false);
    });
  }
  handle("catalog", "submit", async () => {
    const book = byId("demo-book").hidden ? byId("google-book").value : byId("demo-book").value;
    show("import", false);
    await loadCatalog(book);
  });
  handle("google-picker", "click", chooseGoogleSheet);
  handle("import", "submit", async () => {
    const result = await action("import", {book: selectedBook, sheet: Number(byId("sheet").value), prepare: true});
    prepared = true;
    byId("configure-activity").textContent = "建立活動";
    show("group-setup", true);
    clearPreview();
    renderList("import-details", (result.details || []).map(({question, cells}) =>
      `第 ${question} 題 · ${cells.join("、")}`
    ));
    const details = result.header
      ? ` 表頭第 ${result.header.row} 列 · ${result.header.columns.join("、")} 欄 · ${result.editable ? "可編輯" : "僅檢視"}。`
      : "";
    notice(`已匯入「${result.title}」，請核對 ${result.questions.length} 題。${details}`);
  });
  handle("group-setup", "submit", async () => {
    await action("configure", {groups: Number(byId("group-count").value), create: prepared});
    prepared = false;
    byId("configure-activity").textContent = "儲存設定";
  });
  handle("preview", "click", async () => {
    clearPreview();
    const result = await action("preview");
    preview = result.preview;
    byId("preview-title").textContent = result.title || result.message;
    renderList("preview-items", result.items.map(({question, cell, answer, same}) =>
      `${question} · ${cell}｜${same ? "已相同" : "待寫入"} · ${answer}`
    ));
  });
  handle("write", "click", async () => {
    if (state.question_detail &&
        !window.confirm("這些填空格原本的內容會被覆蓋，寫回前會先建立備份工作表。")) return;
    const selected = preview;
    clearPreview();
    const result = await action("write", {preview: selected});
    notice(result.message);
    byId("preview-title").textContent = result.title || "";
    renderList("preview-items", result.items.map(({question, cell, answer}) =>
      `${question} · ${cell}｜${answer}`
    ));
  });
}

async function setup() {
  if (!role) {
    show("landing", true);
    observe(true);
    return;
  }
  document.title = `${roleName}｜vibe-quiz`;
  byId("role-label").textContent = roleName;
  byId("login-title").textContent = roleName;
  if (isStudent) restoreStudent();
  if (isTeacher) {
    setupTeacher();
    try {
      googleLogin = (await request("login-options")).google;
    } catch (error) {
      notice(error.message, true);
    }
    show("google-login", googleLogin);
    show("login", !googleLogin);
    handle("google-login", "click", signInToGoogle);
  }
  handle("login", "submit", async () => {
    const {value} = byId("code");
    byId("code").value = "";
    await request("login", {code: value});
    await connect();
  });
  handle("submit", "submit", async () => {
    const answer = state.question_detail
      ? [...byId("submit").querySelectorAll("textarea")].map((field) => field.value.trim())
      : byId("answer").value;
    const submission = {round: state.round, answer};
    if (state.question_detail) {
      const signature = JSON.stringify(submission);
      if (pendingSubmission?.signature !== signature) {
        pendingSubmission = {signature, id: crypto.randomUUID()};
      }
      submission.submission_id = pendingSubmission.id;
    }
    await action("submit", submission);
    notice("已送出本組答案。");
  });
  if (isStudent) return;

  if (location.hash) history.replaceState(null, "", location.pathname);
  try {
    await connect();
  } catch (error) {
    show("login-panel", true);
    if (error.status !== 401) notice(error.message, true);
  }
}

setup();
