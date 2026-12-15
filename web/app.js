"use strict";

const element = (id) => document.getElementById(id);
const shell = document.querySelector(".shell");
const pairView = element("pair-view");
const controlView = element("control-view");
const connection = element("connection");
const trackpad = element("trackpad");
const pairForm = element("pair-form");
const code = element("code");
const codeHint = element("code-hint");
const pairError = element("pair-error");
const pairSubmit = element("pair-submit");
const accessKey = element("access-key");
const publicConnection = location.protocol === "https:";
const accountRelay = publicConnection && location.pathname === "/public/";
const settings = element("settings");
const panel = element("settings-panel");
const sensitivity = element("sensitivity");
const natural = element("natural");
const disconnect = element("disconnect");
const keyboard = element("keyboard");
const composer = element("composer");
const draft = element("draft");
const inputHint = element("input-hint");
const textStatus = element("text-status");
const controls = ["left", "right", "scroll", "drag", "keyboard"].map(element);

if (publicConnection && !accountRelay) element("pair-title").textContent = "远程配对";
if (publicConnection && !accountRelay) {
  element("access-field").hidden = false;
  accessKey.disabled = false;
  accessKey.required = true;
}

let selectedDevice = "";
let accountPortal;

function openPhonePadSocket(path) {
  const endpoint = new URL(accountRelay ? `device/${selectedDevice}/${path}` : path, location.href);
  endpoint.protocol = publicConnection ? "wss:" : "ws:";
  return new WebSocket(endpoint);
}

function readStored(storage, key) {
  try { return window[storage].getItem(key); }
  catch { return null; }
}

function store(storage, key, value) {
  try {
    if (value === null) window[storage].removeItem(key);
    else window[storage].setItem(key, value);
  } catch { /* The page works when browser storage is unavailable. */ }
}

const tokenKey = accountRelay ? "phonepad.multi.session" : "phonepad.session";
const sensitivityKey = "phonepad.sensitivity";
const naturalKey = "phonepad.natural";
const savedSensitivity = readStored("localStorage", sensitivityKey);
if (savedSensitivity !== null) sensitivity.value = savedSensitivity;
natural.checked = readStored("localStorage", naturalKey) !== "false";

function updateSensitivity() {
  element("sensitivity-value").value = `${Number(sensitivity.value).toFixed(1)}×`;
}
updateSensitivity();
sensitivity.addEventListener("input", () => {
  updateSensitivity();
  store("localStorage", sensitivityKey, sensitivity.value);
});
natural.addEventListener("change", () => store("localStorage", naturalKey, String(natural.checked)));

let token = accountRelay ? null : readStored("sessionStorage", tokenKey);
let openDesktopOnReady = false;
let socket;
let online = false;
let heartbeat;
let retryTimer;
let reconnectDelay = 300;
let lastReply = 0;
let signingOff = false;
let mode = "move";
let revision = 0;
let noticeTimer;
let composing = false;
let discardComposition = false;
let textSerial = 0;
let textTimer;
let mirroredText = "";
let automaticComposer = false;
let pcFocus = {revision: null, editable: false, hover: false};
const pendingText = new Set();
const anchor = "\u200b";
const segmenter = typeof Intl.Segmenter === "function" ? new Intl.Segmenter() : null;
let editorViewport;
let linkedCode = "";
const pcView = matchMedia("(pointer: fine)").matches ||
  (!matchMedia("(pointer: coarse)").matches && navigator.maxTouchPoints === 0);
const themeButton = element("theme-toggle");
const systemDark = matchMedia("(prefers-color-scheme: dark)");
let preference = readStored("localStorage", "screen-theme");
function renderTheme() {
  const dark = preference ? preference === "dark" : systemDark.matches;
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  themeButton.title = dark ? "切换到浅色主题" : "切换到深色主题";
  themeButton.setAttribute("aria-label", themeButton.title);
}
renderTheme();
systemDark.addEventListener("change", renderTheme);
themeButton.addEventListener("click", () => {
  preference = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  store("localStorage", "screen-theme", preference);
  renderTheme();
});
if (pcView) {
  shell.classList.add("pc");
  themeButton.hidden = false;
  themeButton.before(element("remote-audio-toggle"), element("remote-fullscreen"));
  connection.after(element("remote-status"));
  const logout = element("account-logout");
  logout.className = "glass toolbar-button";
  settings.after(logout);
}

const manualCodeHint = codeHint.textContent;

function setStatus(text, ready = false) {
  if (pcView) element("pc-wait").textContent = ready ? "等待被控电脑开启屏幕共享…" : text;
  connection.textContent = text;
  connection.title = ready ? `已连接 · ${text}` : text;
  connection.classList.toggle("online", ready);
}

function showError(text) {
  pairError.textContent = text;
  pairError.hidden = !text;
  code.setAttribute("aria-invalid", String(Boolean(text)));
}

function fillLinkedCode() {
  code.value = linkedCode;
  codeHint.textContent = linkedCode ? "配对码已填好，点「配对并连接」继续。" : manualCodeHint;
  linkedCode = "";
}

function readPairingLink() {
  const match = /^#([0-9]{6})$/.exec(location.hash);
  if (!match) return;
  try { history.replaceState(history.state, "", location.pathname + location.search); }
  catch { /* The code is still available if the browser limits history updates. */ }
  if (online) return;
  linkedCode = match[1];
  if (!pairView.hidden) {
    fillLinkedCode();
    showError("");
  }
}

function notify(text) {
  const notice = element("notice");
  window.clearTimeout(noticeTimer);
  notice.hidden = !text;
  notice.textContent = text;
  if (text) noticeTimer = window.setTimeout(() => { notice.hidden = true; }, 4500);
}

function enableControls(enabled) {
  online = enabled;
  if (!enabled) remoteDesktop.update(false, null);
  for (const button of controls) button.disabled = !enabled;
  disconnect.disabled = false;
  trackpad.setAttribute("aria-disabled", String(!enabled));
  draft.readOnly = !enabled;
}

function showPair(message = "") {
  token = null;
  signingOff = false;
  store("sessionStorage", tokenKey, null);
  closeSocket();
  if (panel.open) panel.close();
  const hasLinkedCode = Boolean(linkedCode);
  fillLinkedCode();
  showError(hasLinkedCode ? "" : message);
  pairView.hidden = false;
  controlView.hidden = true;
  setComposer(false);
  shell.classList.remove("is-controlling");
  element("pc-wait").hidden = true;
  document.querySelector("h1").textContent = "指跃屏";
  disconnect.hidden = true;
  settings.hidden = pcView || !accountPortal?.signedIn;
  setStatus(accountPortal?.signedIn ? "已登录 · " + accountPortal.username : "等待配对");
  notify("");
}

function showControls() {
  pairView.hidden = true;
  controlView.hidden = pcView;
  shell.classList.add("is-controlling");
  element("pc-wait").hidden = !pcView;
  document.querySelector("h1").textContent = pcView ? "远程桌面" : "触控板";
  settings.hidden = pcView;
  disconnect.hidden = false;
  openDesktopOnReady = pcView || accountPortal?.accountConnect() === true;
  enableControls(false);
  setStatus("正在连接…");
  connect();
}

function closeSocket() {
  window.clearInterval(heartbeat);
  window.clearTimeout(retryTimer);
  const previous = socket;
  socket = null;
  if (previous && previous.readyState < WebSocket.CLOSING) previous.close();
  enableControls(false);
  const unfinished = pendingText.size > 0;
  pendingText.clear();
  window.clearTimeout(textTimer);
  applyPcFocus(null);
  if (unfinished) textIssue("unknown");
  resetGesture();
  setMode("move", false);
}

function connect() {
  if (!token || socket || document.hidden) return;
  const client = openPhonePadSocket("control");
  socket = client;
  lastReply = Date.now();
  client.addEventListener("open", () => {
    if (socket === client) client.send(JSON.stringify({type: "auth", token}));
  });
  client.addEventListener("message", (event) => {
    if (socket !== client) return;
    lastReply = Date.now();
    const message = JSON.parse(event.data);
    if (message.type === "ready") {
      reconnectDelay = 300;
      linkedCode = "";
      setStatus(accountPortal?.selected()?.name || message.computer, true);
      enableControls(true);
      remoteDesktop.update(message.screen === true, token);
      if (openDesktopOnReady && message.screen === true) remoteDesktop.open();
      openDesktopOnReady = false;
      applyPcFocus(message.focus);
      return;
    }
    if (message.type === "input-error") {
      setMode("move", false);
      notify("Windows 暂时无法接收操作，请回到普通桌面后重试。");
    }
    if (message.type === "text-result" && pendingText.delete(message.id)) {
      if (!pendingText.size) window.clearTimeout(textTimer);
      if (message.status !== "sent") textIssue(message.status);
    }
    if (message.type === "desktop-error" || message.type === "desktop-unavailable") {
      remoteDesktop.feedback("Windows 桌面暂时无法接收操作。");
    }
    if (message.type === "pong") {
      remoteDesktop.update(message.screen === true, token);
      applyPcFocus(message.focus);
      if (mode === "drag" && message.revision === revision && !message.drag) {
        setMode("move", false);
        notify("拖拽已松开，请重新开启。");
      }
    }
  });
  client.addEventListener("close", (event) => {
    if (socket !== client) return;
    if (signingOff || event.code === 4001 || event.code === 4002) {
      const direct = accountPortal?.accountConnect();
      const message = event.code === 4002
        ? "这台电脑已从另一个页面连接。"
        : direct ? "连接已结束，选择电脑后可重新连接。" : "连接已结束，请使用电脑上的配对码。";
      const requested = signingOff;
      showPair(requested ? "" : message);
      if (requested) accountPortal?.refresh();
      else accountPortal?.verifyLogin();
      return;
    }
    closeSocket();
    scheduleReconnect();
    accountPortal?.verifyLogin();
  });
  heartbeat = window.setInterval(() => {
    if (socket !== client) return;
    if (Date.now() - lastReply > 5000) {
      closeSocket();
      scheduleReconnect();
      return;
    }
    if (online) send({type: "ping", drag: mode === "drag", revision, desktopHeld: Boolean(remoteDesktop.held)});
  }, 250);
}

function scheduleReconnect() {
  if (!token || document.hidden) return;
  setStatus("连接中断，正在重连…");
  retryTimer = window.setTimeout(connect, reconnectDelay);
  reconnectDelay = Math.min(reconnectDelay * 2, 4500);
}

function send(message) {
  if (socket?.readyState !== WebSocket.OPEN) return false;
  if (socket.bufferedAmount > 8192) {
    closeSocket();
    scheduleReconnect();
    return false;
  }
  socket.send(JSON.stringify(message));
  return true;
}

function setTextStatus(text, issue = false) {
  textStatus.textContent = text;
  textStatus.hidden = !text;
  textStatus.classList.toggle("issue", issue);
}

function resetDraft() {
  mirroredText = "";
  if (composing) {
    discardComposition = true;
    return;
  }
  draft.value = anchor;
  draft.setSelectionRange(1, 1);
}

function textIssue(status) {
  const descriptions = {
    blocked: "Windows 暂时无法输入，请检查电脑上的输入位置。",
    partial: "输入可能中断，请检查电脑当前输入框。",
    invalid: "部分内容无法输入到电脑。",
  };
  const message = descriptions[status] || "输入未获确认，请检查电脑当前输入框。";
  if (remoteDesktop.visible) {
    remoteDesktop.feedback(message);
  } else {
    resetDraft();
    setTextStatus(message, true);
  }
}

function liveEdit(edit, type = "text") {
  const id = ++textSerial;
  if (!online || !send({type, id, ...edit})) {
    textIssue("unknown");
    return false;
  }
  if (!pendingText.size) {
    textTimer = window.setTimeout(() => {
      pendingText.clear();
      textIssue("unknown");
    }, 4500);
  }
  pendingText.add(id);
  setTextStatus("");
  return true;
}

function characters(text) {
  return segmenter ? Array.from(segmenter.segment(text), ({segment}) => segment) : Array.from(text);
}

function syncDraft(inputType = "") {
  if (!online || composing) return;
  const anchored = draft.value.startsWith(anchor);
  const next = anchored ? draft.value.slice(1) : draft.value;
  const previousParts = characters(mirroredText);
  const nextParts = characters(next);
  let shared = 0;
  while (shared < previousParts.length && previousParts[shared] === nextParts[shared]) shared += 1;
  let backspaces = previousParts.length - shared;
  if (!anchored && !next && !mirroredText && inputType === "deleteContentBackward") backspaces = 1;
  const text = nextParts.slice(shared).join("");
  if ((backspaces || text) && !liveEdit({backspaces, text})) return;
  mirroredText = next;
  if (next.length >= 768 && draft.selectionStart === draft.value.length) {
    mirroredText = nextParts.slice(-256).join("");
    draft.value = anchor + mirroredText;
    draft.setSelectionRange(draft.value.length, draft.value.length);
  } else if (!anchored) {
    const [start, end] = [draft.selectionStart, draft.selectionEnd];
    draft.value = anchor + next;
    draft.setSelectionRange(start + 1, end + 1);
  }
}

function markKeyboard() {
  const ready = online && pcFocus.editable;
  keyboard.classList.toggle("input-ready", ready);
  element("keyboard-label").textContent = !composer.hidden ? "收起" : ready ? "输入" : "键盘";
  inputHint.textContent = ready ? "电脑输入框已选中。打字、退格和听写会同步到电脑。"
    : "点输入区打开手机键盘，也可使用输入法听写。";
}

function applyPcFocus(state) {
  const next = state ?? {revision: null, editable: false, hover: false};
  const changed = next.revision !== pcFocus.revision || next.editable !== pcFocus.editable;
  pcFocus = next;
  if (changed) {
    if (!composer.hidden) resetDraft();
    if (!pcView && online && next.editable && composer.hidden && mode !== "drag" && !remoteDesktop.visible) {
      setComposer(true, {activate: false, automatic: true});
    } else if (!next.editable && automaticComposer) {
      setComposer(false);
    }
  }
  markKeyboard();
}

function syncKeyboardViewport() {
  const viewport = window.visualViewport;
  const height = viewport?.height ?? window.innerHeight;
  const inset = Math.max(0, window.innerHeight - height - (viewport?.offsetTop ?? 0));
  const sameWidth = editorViewport && Math.abs(editorViewport.width - window.innerWidth) < 40;
  const shrunk = sameWidth && editorViewport.height - height > 65;
  const keyboardVisible = !composer.hidden && (viewport?.scale ?? 1) < 1.02
    && (window.innerHeight - height > 65 || shrunk || (height < 250 && document.activeElement === draft));
  shell.classList.toggle("keyboard-visible", keyboardVisible);
  if (keyboardVisible) {
    shell.style.setProperty("--keyboard-inset", `${Math.round(inset)}px`);
    shell.style.setProperty("--visual-height", `${Math.floor(height)}px`);
  }
}

function setComposer(open, {activate = true, automatic = false} = {}) {
  if (open && mode === "drag") setMode("move");
  if (open && composer.hidden) {
    editorViewport = {width: window.innerWidth, height: window.visualViewport?.height ?? window.innerHeight};
    resetDraft();
  } else {
    if (!open) {
      resetDraft();
      draft.blur();
      editorViewport = null;
    }
  }
  automaticComposer = open && automatic;
  composer.hidden = !open;
  shell.classList.toggle("composer-open", open);
  keyboard.setAttribute("aria-expanded", String(open));
  markKeyboard();
  if (open && activate) draft.focus({preventScroll: true});
  syncKeyboardViewport();
}

function closeComposer() {
  setComposer(false);
  keyboard.focus({preventScroll: true});
}

keyboard.addEventListener("click", () => {
  if (composer.hidden) setComposer(true);
  else closeComposer();
});
element("keyboard-close").addEventListener("click", closeComposer);
window.visualViewport?.addEventListener("resize", syncKeyboardViewport);
window.visualViewport?.addEventListener("scroll", syncKeyboardViewport);
window.addEventListener("resize", syncKeyboardViewport);
draft.addEventListener("focus", syncKeyboardViewport);
draft.addEventListener("blur", syncKeyboardViewport);
draft.addEventListener("compositionstart", () => {
  composing = true;
});
draft.addEventListener("compositionend", () => {
  composing = false;
  if (discardComposition) {
    discardComposition = false;
    resetDraft();
    return;
  }
  queueMicrotask(() => syncDraft());
});
draft.addEventListener("beforeinput", (event) => {
  if (composing || event.isComposing || !event.cancelable) return;
  if (["insertLineBreak", "insertParagraph"].includes(event.inputType)) {
    event.preventDefault();
    if (liveEdit({key: "enter"})) resetDraft();
  } else if (event.inputType === "deleteContentForward" && draft.selectionStart === draft.value.length) {
    event.preventDefault();
    liveEdit({key: "delete"});
  }
});
draft.addEventListener("keydown", (event) => {
  if (!composing && !event.isComposing && event.key === "Backspace"
      && draft.selectionStart === 0 && draft.selectionEnd === 0) {
    event.preventDefault();
    liveEdit({backspaces: 1});
  }
});
draft.addEventListener("input", (event) => {
  if (!event.isComposing) syncDraft(event.inputType);
});

code.addEventListener("input", () => {
  code.value = code.value.replace(/[^0-9]/g, "").slice(0, 6);
  codeHint.textContent = manualCodeHint;
  showError("");
});
accessKey.addEventListener("input", () => showError(""));

pairForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (pairSubmit.disabled) return;
  showError("");
  pairSubmit.disabled = true;
  accountPortal?.busy(true);
  pairSubmit.textContent = "连接中…";
  const abort = new AbortController();
  const timeout = window.setTimeout(() => abort.abort(), 5000);
  const submittedCode = code.value;
  const submittedDevice = selectedDevice;
  const direct = accountPortal?.accountConnect() === true;
  const payload = direct ? {} : {code: submittedCode};
  if (accountRelay) payload.device = selectedDevice;
  else if (publicConnection) payload.accessKey = accessKey.value.trim();
  try {
    const response = await fetch(direct ? "connect" : "pair", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(payload),
      signal: abort.signal,
    });
    const data = await response.json();
    if (accountRelay && response.status === 401) {
      accountPortal.askLogin(data.error);
      return;
    }
    if (!response.ok) {
      if (code.value === submittedCode) showError(data.error || "连接失败，请重试。");
      return;
    }
    if (accountRelay && (!accountPortal.signedIn || submittedDevice !== selectedDevice)) return;
    token = data.token;
    accessKey.value = "";
    store("sessionStorage", tokenKey, accountRelay ? `${selectedDevice}.${token}` : token);
    code.blur();
    showControls();
  } catch {
    if (code.value === submittedCode) showError("暂时无法联系电脑，请确认电脑端仍在运行并检查网络。");
  } finally {
    window.clearTimeout(timeout);
    accountPortal?.busy(false);
    pairSubmit.textContent = accountPortal?.connectLabel() || "配对并连接";
    pairSubmit.disabled = accountRelay && !accountPortal.devices.some(
      (device) => device.id === selectedDevice && device.online,
    );
  }
});

function pause() {
  if (!token) return;
  closeSocket();
  setStatus("连接已暂停");
}

document.addEventListener("visibilitychange", () => {
  if (document.hidden) pause();
  else if (token) {
    setStatus("正在连接…");
    connect();
  }
});
window.addEventListener("pagehide", pause);
window.addEventListener("pageshow", () => { if (token && !socket) connect(); });
window.addEventListener("online", () => {
  if (token && !socket && !document.hidden) {
    window.clearTimeout(retryTimer);
    connect();
  }
});

settings.addEventListener("click", () => {
  if (mode === "drag") setMode("move");
  panel.showModal();
});
disconnect.addEventListener("click", () => {
  if (send({type: "bye"})) {
    signingOff = true;
    disconnect.disabled = true;
    window.setTimeout(() => {
      if (signingOff) showPair();
    }, 1500);
  } else {
    showPair();
  }
});

const pointers = new Map();
let gesture;
let frame = null;
let moveX = 0;
let moveY = 0;
let scrollX = 0;
let scrollY = 0;
const limit = (num) => Math.max(-960, Math.min(960, num));

function refreshMode() {
  element("scroll").setAttribute("aria-pressed", String(mode === "scroll"));
  element("drag").setAttribute("aria-pressed", String(mode === "drag"));
  element("pad-mode").textContent = {move: "移动光标", scroll: "单指滚动", drag: "拖拽中"}[mode];
  element("trackpad-guide").textContent = {
    move: "单指移动 · 双指滚动",
    scroll: "滑动以滚动 · 再点一次恢复",
    drag: "滑动以拖拽 · 再点一次松开",
  }[mode];
}

function setMode(next, sendChange = true) {
  if (mode === next) return;
  const dragChanged = (mode === "drag") !== (next === "drag");
  if (online && sendChange) flushMotion();
  mode = next;
  revision += 1;
  resetGesture();
  if (dragChanged && sendChange && online) send({type: "input", actions: [["drag", next === "drag"]]});
  refreshMode();
}

function flushMotion() {
  if (frame !== null) window.cancelAnimationFrame(frame);
  frame = null;
  const dx = limit(Math.trunc(moveX));
  const dy = limit(Math.trunc(moveY));
  const sx = limit(Math.trunc(scrollX / 30) * 120);
  const sy = limit(Math.trunc(scrollY / 30) * 120);
  moveX %= 1;
  moveY %= 1;
  scrollX %= 30;
  scrollY %= 30;
  if (!online || socket?.bufferedAmount > 4096) return;
  const actions = [];
  if (dx || dy) actions.push(["move", dx, dy]);
  if (sx || sy) actions.push(["scroll", sx, sy]);
  if (actions.length) send({type: "input", actions});
}

function queueMotion(kind, dx, dy) {
  if (kind === "move") {
    pcFocus.hover = false;
    moveX += dx * Number(sensitivity.value);
    moveY += dy * Number(sensitivity.value);
  } else {
    scrollX += dx * (natural.checked ? -1 : 1);
    scrollY += dy * (natural.checked ? 1 : -1);
  }
  if (frame === null) frame = window.requestAnimationFrame(flushMotion);
}

function clickButton(button) {
  if (!online || (mode === "drag" && button === "left")) return;
  flushMotion();
  if (send({type: "input", actions: [["click", button]]}) && button === "left") {
    if (!composer.hidden) resetDraft();
    if (pcFocus.hover) {
      if (remoteDesktop.visible) remoteDesktop.focusKeyboard();
      else setComposer(true, {automatic: true});
    }
  }
}

element("left").addEventListener("click", () => clickButton("left"));
element("right").addEventListener("click", () => clickButton("right"));
element("scroll").addEventListener("click", () => setMode(mode === "scroll" ? "move" : "scroll"));
element("drag").addEventListener("click", () => setMode(mode === "drag" ? "move" : "drag"));

function center() {
  let x = 0;
  let y = 0;
  for (const point of pointers.values()) {
    x += point.x;
    y += point.y;
  }
  return {x: x / pointers.size, y: y / pointers.size};
}

function resetGesture() {
  const captures = [...pointers.keys()];
  pointers.clear();
  gesture = null;
  for (const id of captures) {
    if (trackpad.hasPointerCapture(id)) trackpad.releasePointerCapture(id);
  }
  trackpad.classList.remove("touched");
  if (frame !== null) window.cancelAnimationFrame(frame);
  frame = null;
  moveX = moveY = scrollX = scrollY = 0;
}

trackpad.addEventListener("pointerdown", (event) => {
  if (!online || event.button !== 0 || pointers.has(event.pointerId)) return;
  if (event.pointerType !== "mouse") event.preventDefault();
  const {clientX: x, clientY: y, pointerId} = event;
  if (!pointers.size) {
    gesture = {start: performance.now(), count: 1, moved: false, blocked: false, axis: null};
    trackpad.classList.add("touched");
  } else {
    flushMotion();
    scrollX = scrollY = 0;
    gesture.axis = null;
  }
  pointers.set(pointerId, {x, y, startX: x, startY: y});
  gesture.count = Math.max(gesture.count, pointers.size);
  if (gesture.count > 2) gesture.blocked = true;
  gesture.last = center();
  gesture.origin = gesture.last;
  trackpad.setPointerCapture(pointerId);
});

trackpad.addEventListener("pointermove", (event) => {
  const point = pointers.get(event.pointerId);
  if (!point || !gesture || gesture.blocked) return;
  point.x = event.clientX;
  point.y = event.clientY;
  const current = center();
  const isScroll = mode === "scroll" || (pointers.size === 2 && mode !== "drag");
  if (mode === "drag" && pointers.size !== 1) return;
  const distance = Math.hypot(current.x - gesture.origin.x, current.y - gesture.origin.y);
  const movedFinger = Math.hypot(point.x - point.startX, point.y - point.startY) >= 6;
  if (movedFinger) gesture.moved = true;
  if (distance < 4 && gesture.last === gesture.origin) return;
  const dx = current.x - gesture.last.x;
  const dy = current.y - gesture.last.y;
  gesture.last = current;
  gesture.moved = true;
  if (isScroll) {
    gesture.axis ??= Math.abs(dx) > Math.abs(dy) * 1.15 ? "x" : "y";
    queueMotion("scroll", gesture.axis === "x" ? dx : 0, gesture.axis === "y" ? dy : 0);
  } else {
    queueMotion("move", dx, dy);
  }
});

function pointerEnd(event) {
  if (!pointers.delete(event.pointerId) || !gesture) return;
  if (event.type !== "pointerup") gesture.moved = true;
  if (pointers.size) {
    gesture.blocked = true;
    return;
  }
  const tap = !gesture.moved && gesture.count <= 2 && performance.now() - gesture.start < 280;
  const count = gesture.count;
  flushMotion();
  resetGesture();
  if (tap && mode === "move") clickButton(count === 1 ? "left" : "right");
}

for (const event of ["pointerup", "pointercancel", "lostpointercapture"]) {
  trackpad.addEventListener(event, pointerEnd);
}

trackpad.addEventListener("contextmenu", (event) => event.preventDefault());
trackpad.addEventListener("keydown", (event) => {
  if (!online) return;
  const step = event.shiftKey ? 45 : 14;
  const action = {
    ArrowLeft: ["move", -step, 0], ArrowRight: ["move", step, 0],
    ArrowUp: ["move", 0, -step], ArrowDown: ["move", 0, step],
    PageUp: ["scroll", 0, 120], PageDown: ["scroll", 0, -120],
  }[event.key];
  if (action) {
    event.preventDefault();
    send({type: "input", actions: [action]});
  } else if (event.key === "Enter" || event.key === " " || (event.shiftKey && event.key === "F10")) {
    event.preventDefault();
    if (!event.repeat) clickButton(event.key === "F10" ? "right" : "left");
  }
});

const phonePortrait = matchMedia("(pointer: coarse) and (orientation: portrait) and (min-height: 520px)");
function arrangeControls() {
  const combined = !pcView && remoteDesktop.visible && phonePortrait.matches;
  shell.classList.toggle("combined", combined);
  controlView.hidden = pcView || !token || (remoteDesktop.visible && !combined);
  document.querySelector("h1").textContent = remoteDesktop.visible || (pcView && token) ? "远程桌面" : token ? "触控板" : "指跃屏";
}
phonePortrait.addEventListener("change", arrangeControls);

const remoteDesktop = new RemoteDesktop({
  send: (actions) => send({type: "desktop", actions}),
  typeText: (edit) => liveEdit(edit, "desktop-text"),
  onView: (visible) => {
    if (visible) {
      setMode("move");
      resetGesture();
      setComposer(false);
    }
    arrangeControls();
    shell.classList.toggle("desktop-visible", visible);
  },
});

if (accountRelay) {
  pairView.hidden = true;
  setStatus("正在检查登录状态…");
  accountPortal = new AccountPortal({
    showPair,
    showControls: (savedToken) => {
      token = savedToken;
      showControls();
    },
    showError, setStatus,
    setDevice: (device) => { selectedDevice = device; },
    setCode: (value) => {
      linkedCode = value;
      fillLinkedCode();
    },
    readToken: () => {
      const match = /^([A-Za-z0-9_-]{16})\.([A-Za-z0-9_-]{43})$/.exec(
        readStored("sessionStorage", tokenKey) || "",
      );
      return match && {device: match[1], token: match[2]};
    },
  });
  accountPortal.readInvite();
  accountPortal.refresh();
  window.addEventListener("hashchange", () => {
    if (accountPortal.readInvite() && !online) accountPortal.refresh();
  });
} else {
  window.addEventListener("hashchange", readPairingLink);
  if (token) showControls();
  readPairingLink();
}
