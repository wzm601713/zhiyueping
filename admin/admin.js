"use strict";

const byId = id => document.getElementById(id);
const search = byId("search");
const registration = byId("registration");
let page = 1;
let revision = 0;
let timer;

function signedIn(active) {
  byId("login").hidden = active;
  byId("change").hidden = !active;
  if (!active) { byId("editor").close(); byId("notice").hidden = true; }
  byId("dashboard").hidden = byId("logout").hidden = !active;
  if (!active) {
    revision++;
    clearTimeout(timer);
    search.value = "";
    page = 1;
    byId("users").replaceChildren();
  }
}

async function request(path, data) {
  const response = await fetch(path, {
    cache: "no-store", signal: AbortSignal.timeout(12000),
    ...(data ? {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data)} : {}),
  });
  if (response.status === 401 && path !== "login") {
    signedIn(false);
    return null;
  }
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "操作失败");
  return result;
}

function fail(error) {
  byId("error").textContent = error.message || "无法连接服务器，请重试";
  byId("error").hidden = false;
}

function cell(value, className = "") {
  const span = document.createElement("span");
  span.textContent = value;
  span.className = className;
  return span;
}

function userRow(user) {
  const row = document.createElement("div");
  row.className = "row";
  const action = document.createElement("button");
  action.textContent = user.disabled ? "启用" : "禁用";
  action.className = user.disabled ? "" : "danger";
  action.onclick = async () => {
    if (!user.disabled && !confirm(`禁用「${user.name}」并断开该账号的所有远程连接？`)) return;
    action.disabled = true;
    try {
      if (await request("user", {id: user.id, disabled: !user.disabled})) await load();
    } catch (error) { fail(error); }
    finally { action.disabled = false; }
  };
  const date = user.created ? new Date(user.created * 1000).toLocaleString("zh-CN", {hour12: false}) : "未记录";
  const reset = document.createElement("button");
  reset.textContent = "重置密码";
  reset.onclick = () => edit(user);
  const buttons = document.createElement("div");
  buttons.className = "actions";
  buttons.append(reset, action);
  row.append(cell(user.name, "name"), cell(date, "date"), cell(user.devices + " 台", "count"),
             cell(user.disabled ? "已禁用" : "正常", user.disabled ? "blocked" : "active"), buttons);
  return row;
}

function setRegistration(enabled) {
  registration.checked = enabled;
  byId("state").textContent = enabled ? "注册已开放" : "注册已暂停，已有账号可继续登录";
}

async function load() {
  const current = ++revision;
  byId("error").hidden = true;
  try {
    const result = await request("users?" + new URLSearchParams({q: search.value, page}));
    if (!result || revision !== current) return;
    signedIn(true);
    setRegistration(result.registration);
    byId("users").replaceChildren(...result.users.map(userRow));
    byId("empty").hidden = result.users.length > 0;
    byId("total").textContent = result.total;
    const pages = Math.max(1, Math.ceil(result.total / 25));
    byId("page").textContent = `${page} / ${pages}`;
    byId("prev").disabled = page <= 1;
    byId("next").disabled = page >= pages;
  } catch (error) { if (current === revision) fail(error); }
}

byId("login").onsubmit = async event => {
  event.preventDefault();
  const password = byId("password");
  try {
    byId("notice").hidden = true;
    await request("login", {username: byId("username").value.trim(), password: password.value});
    password.value = "";
    await load();
  } catch (error) { fail(error); }
};
byId("logout").onclick = async () => {
  try { await request("logout", {}); signedIn(false); }
  catch (error) { fail(error); }
};
registration.onchange = async () => {
  const enabled = registration.checked;
  registration.disabled = true;
  revision++;
  try {
    if (await request("registration", {enabled})) await load();
  } catch (error) { setRegistration(!enabled); fail(error); }
  finally { registration.disabled = false; }
};
search.oninput = () => {
  revision++;
  clearTimeout(timer);
  page = 1;
  timer = setTimeout(load, 200);
};
byId("prev").onclick = () => { page--; load(); };
byId("next").onclick = () => { page++; load(); };
window.addEventListener("pageshow", () => load());

const editor = byId("editor");
const editForm = byId("edit-form");
let target = null;
function edit(user) {
  target = user;
  editForm.reset();
  for (const id of ["new-password", "repeat"]) byId(id).autocomplete = user ? "off" : "new-password";
  byId("notice").hidden = byId("edit-error").hidden = true;
  byId("edit-title").textContent = user ? "重置密码 · " + user.name : "修改管理员密码";
  byId("warning").textContent = user
    ? "该账号的远程连接将断开。电脑列表保留，每台电脑和浏览器都需要重新登录。"
    : "修改后所有管理员会话将退出，请使用新密码登录。";
  byId("save").textContent = user ? "确认重置" : "确认修改";
  editor.showModal();
  byId("current").focus();
}
byId("change").onclick = () => edit(null);
byId("cancel").onclick = () => editor.close();
editor.oncancel = event => { if (byId("save").disabled) event.preventDefault(); };
editor.onclose = () => editForm.reset();
editForm.onsubmit = async event => {
  event.preventDefault();
  const password = byId("new-password").value;
  const payload = {password, current: byId("current").value};
  const user = target;
  if (user) payload.id = user.id;
  byId("save").disabled = byId("cancel").disabled = true;
  try {
    if (password !== byId("repeat").value) throw new Error("两次输入的新密码不一致");
    if (!await request(user ? "reset-password" : "password", payload)) return;
    editor.close();
    if (!user) signedIn(false);
    byId("notice").textContent = user ? user.name + " 的密码已重置" : "管理员密码已修改，请重新登录";
    byId("notice").hidden = false;
  } catch (error) {
    byId("edit-error").textContent = error.message;
    byId("edit-error").hidden = false;
  } finally { byId("save").disabled = byId("cancel").disabled = false; }
};
