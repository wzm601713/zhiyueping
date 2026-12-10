"use strict";

const desktopSpecialKeys = new Set([
  "Backspace", "Tab", "Enter", "Escape", "PageUp", "PageDown", "End", "Home",
  "ArrowLeft", "ArrowUp", "ArrowRight", "ArrowDown", "Insert", "Delete", "NumpadEnter",
]);
const desktopShortcutKeys = /^(Key[A-Z]|Digit[0-9]|F([1-9]|1[0-2])|Space|Semicolon|Equal|Comma|Minus|Period|Slash|Backquote|BracketLeft|Backslash|BracketRight|Quote)$/;
const desktopButtons = [["left", 1], ["right", 2], ["middle", 4]];
const desktopInputAnchor = "\u200b";

class RemoteDesktop {
  constructor({send, typeText, onView}) {
    this.send = send;
    this.typeText = typeText;
    this.onView = onView;
    this.view = document.getElementById("remote-view");
    this.stage = document.getElementById("remote-stage");
    this.canvas = document.getElementById("remote-canvas");
    this.keyboard = document.getElementById("remote-keys");
    this.status = document.getElementById("remote-status");
    this.placeholder = document.getElementById("remote-placeholder");
    this.openButton = document.getElementById("open-desktop");
    this.keyButton = document.getElementById("remote-keyboard");
    this.fullscreenButton = document.getElementById("remote-fullscreen");
    this.fullscreenTools = document.getElementById("remote-floating");
    this.fullscreenExit = document.getElementById("remote-fullscreen-exit");
    this.keyButtons = [this.keyButton, document.getElementById("remote-fullscreen-keys")];
    this.enabled = false;
    this.visible = false;
    this.immersive = false;
    this.nativeFullscreen = false;
    this.ready = false;
    this.held = 0;
    this.retryDelay = 400;
    this.composing = false;
    this.keyboard.value = desktopInputAnchor;
    this.context = this.canvas.getContext("2d", {alpha: false});
    this.openButton.addEventListener("click", () => this.open());
    document.getElementById("remote-back").addEventListener("click", () => this.hide());
    this.fullscreenButton.addEventListener("click", () => this.enterFullscreen());
    this.fullscreenExit.addEventListener("click", () => this.leaveFullscreen());
    document.addEventListener("fullscreenchange", () => this.fullscreenChanged());
    document.addEventListener("keydown", (event) => {
      if (this.immersive && !event.defaultPrevented && event.key === "Escape") this.leaveFullscreen();
    });
    const resize = () => this.resizeFullscreen();
    window.addEventListener("resize", resize);
    window.visualViewport?.addEventListener("resize", resize);
    window.visualViewport?.addEventListener("scroll", resize);
    for (const button of this.keyButtons) {
      button.setAttribute("aria-pressed", "false");
      button.addEventListener("pointerdown", (event) => {
        if (document.activeElement === this.keyboard) event.preventDefault();
      });
      button.addEventListener("click", () => {
        if (document.activeElement === this.keyboard) {
          this.keyboard.blur();
          button.focus({preventScroll: true});
        } else {
          this.focusKeyboard();
        }
      });
    }
    this.canvas.addEventListener("contextmenu", (event) => event.preventDefault());
    this.canvas.addEventListener("pointerdown", (event) => {
      if (!this.ready) return;
      event.preventDefault();
      if (event.pointerType === "mouse") this.focusKeyboard();
      this.canvas.setPointerCapture(event.pointerId);
      this.flushPointer(event);
    });
    this.canvas.addEventListener("pointermove", (event) => {
      if (!this.ready) return;
      if ((event.buttons & 7) !== this.held) {
        this.flushPointer(event);
      } else {
        this.position = this.point(event);
        if (!this.pointerFrame) {
          this.pointerFrame = requestAnimationFrame(() => this.flushPointer());
        }
      }
    });
    this.canvas.addEventListener("pointerup", (event) => this.flushPointer(event));
    for (const event of ["pointercancel", "lostpointercapture"]) {
      this.canvas.addEventListener(event, () => this.releasePointer());
    }
    this.canvas.addEventListener("wheel", (event) => this.wheel(event), {passive: false});
    this.keyboard.addEventListener("focus", () => {
      this.updateKeyboardButtons();
      this.showStatus("键盘已接管 · Shift + Esc 释放");
    });
    this.keyboard.addEventListener("blur", () => {
      this.resetKeyboard();
      this.updateKeyboardButtons(false);
      if (this.ready) this.showStatus("画面已连接 · 点画面开始操作");
    });
    this.keyboard.addEventListener("keydown", (event) => this.key(event));
    this.keyboard.addEventListener("compositionstart", () => { this.composing = true; });
    this.keyboard.addEventListener("compositionend", () => {
      this.composing = false;
      queueMicrotask(() => this.commitText());
    });
    this.keyboard.addEventListener("input", (event) => {
      if (!event.isComposing && !this.composing) this.commitText(event.inputType);
    });
    window.addEventListener("blur", () => {
      this.releasePointer();
      this.keyboard.blur();
    });
  }

  update(enabled, token) {
    this.token = token;
    if (enabled === this.enabled) return;
    this.enabled = enabled;
    if (!enabled) this.hide();
    else if (matchMedia("(pointer: fine)").matches) this.open();
    this.openButton.hidden = !enabled || this.visible;
  }

  open() {
    if (!this.enabled || this.visible) return;
    this.visible = true;
    this.view.hidden = false;
    this.openButton.hidden = true;
    this.onView(true);
    this.connect();
  }

  enterFullscreen() {
    if (!this.visible || this.immersive) return;
    this.immersive = true;
    this.stage.classList.add("is-immersive");
    document.documentElement.classList.add("remote-page-fullscreen");
    this.fullscreenTools.hidden = false;
    this.resizeFullscreen();
    this.fullscreenExit.focus({preventScroll: true});
    if (document.fullscreenEnabled && this.stage.requestFullscreen) {
      this.stage.requestFullscreen({navigationUI: "hide"}).then(() => {
        if (!this.immersive && document.fullscreenElement === this.stage) {
          document.exitFullscreen().catch(() => {});
        }
      }).catch(() => {
        // The stage already fills the visible page when native fullscreen is unavailable.
      });
    }
  }

  leaveFullscreen(restoreFocus = true) {
    if (!this.immersive) return;
    this.releasePointer();
    this.immersive = false;
    this.nativeFullscreen = false;
    this.keyboard.blur();
    this.fullscreenTools.hidden = true;
    this.stage.classList.remove("is-immersive");
    document.documentElement.classList.remove("remote-page-fullscreen");
    if (document.fullscreenElement === this.stage) document.exitFullscreen().catch(() => {});
    if (restoreFocus && this.visible) this.fullscreenButton.focus({preventScroll: true});
  }

  fullscreenChanged() {
    const active = document.fullscreenElement === this.stage;
    const typingOnTouchscreen = document.activeElement === this.keyboard
      && matchMedia("(pointer: coarse)").matches;
    if (this.nativeFullscreen && !active && !typingOnTouchscreen) this.leaveFullscreen();
    this.nativeFullscreen = active;
    this.resizeFullscreen();
  }

  resizeFullscreen() {
    const viewport = window.visualViewport;
    if (!this.immersive || !viewport) return;
    this.stage.style.setProperty("--remote-screen-top", `${viewport.offsetTop}px`);
    this.stage.style.setProperty("--remote-screen-left", `${viewport.offsetLeft}px`);
    this.stage.style.setProperty("--remote-screen-width", `${viewport.width}px`);
    this.stage.style.setProperty("--remote-screen-height", `${viewport.height}px`);
  }

  hide() {
    if (!this.visible) return;
    this.releasePointer();
    this.visible = false;
    this.leaveFullscreen(false);
    this.keyboard.blur();
    this.clearFrame();
    clearTimeout(this.retryTimer);
    clearTimeout(this.responseTimer);
    clearTimeout(this.frameTimer);
    const stream = this.stream;
    this.stream = null;
    if (stream && stream.readyState < WebSocket.CLOSING) stream.close();
    this.view.hidden = true;
    this.openButton.hidden = !this.enabled;
    this.onView(false);
  }

  showStatus(text) {
    if (this.status.textContent !== text) this.status.textContent = text;
  }

  feedback(text) {
    if (this.visible) this.showStatus(text);
  }

  clearFrame() {
    this.ready = false;
    this.updateKeyboardButtons(false);
    this.canvas.hidden = true;
    this.canvas.width = 1;
    this.canvas.height = 1;
    this.placeholder.hidden = false;
  }

  waitForFrame(text) {
    this.releasePointer();
    this.keyboard.blur();
    this.clearFrame();
    this.placeholder.textContent = text;
    this.showStatus(text);
  }

  connect() {
    if (!this.visible || !this.enabled || !this.token || this.stream) return;
    this.waitForFrame("正在连接画面…");
    const ws = new WebSocket(`ws://${location.host}/screen`);
    this.stream = ws;
    ws.addEventListener("open", () => {
      if (this.stream === ws) ws.send(JSON.stringify({type: "auth", token: this.token}));
    });
    ws.addEventListener("close", (event) => {
      if (this.stream !== ws) return;
      this.stream = null;
      clearTimeout(this.responseTimer);
      clearTimeout(this.frameTimer);
      if (!this.visible) return;
      this.waitForFrame(event.code === 4001 ? "屏幕共享已结束。" : "画面连接中断，正在重连…");
      if (event.code !== 4001) {
        this.retryTimer = setTimeout(() => this.connect(), this.retryDelay);
        this.retryDelay = Math.min(4000, this.retryDelay * 2);
      }
    });
    ws.addEventListener("message", (event) => this.receiveFrame(ws, event.data));
  }

  async receiveFrame(ws, data) {
    if (this.stream !== ws) return;
    clearTimeout(this.responseTimer);
    let delay = 50;
    if (data instanceof Blob) {
      try {
        await this.drawFrame(ws, data);
      } catch {
        if (this.stream !== ws) return;
        ws.close();
        return;
      }
    } else {
      const status = JSON.parse(data).type;
      if (status === "screen-ready") {
        this.retryDelay = 400;
        delay = 0;
      } else if (status === "screen-unavailable") {
        if (this.ready) this.waitForFrame("Windows 桌面暂不可用，解锁电脑后会恢复。");
        else this.showStatus("Windows 桌面暂不可用。");
        delay = 650;
      }
    }
    if (this.stream === ws) this.frameTimer = setTimeout(() => this.requestFrame(ws), delay);
  }

  async drawFrame(ws, blob) {
    const source = URL.createObjectURL(blob);
    try {
      const image = new Image();
      image.src = source;
      await image.decode();
      if (this.stream !== ws) return;
      if (this.canvas.width !== image.naturalWidth || this.canvas.height !== image.naturalHeight) {
        this.canvas.width = image.naturalWidth;
        this.canvas.height = image.naturalHeight;
      }
      this.context.drawImage(image, 0, 0);
      if (!this.ready) {
        this.ready = true;
        this.canvas.hidden = false;
        this.placeholder.hidden = true;
        this.updateKeyboardButtons();
        this.showStatus("画面已连接 · 点画面开始操作");
      }
    } finally {
      URL.revokeObjectURL(source);
    }
  }

  requestFrame(ws) {
    if (this.stream !== ws || ws.readyState !== WebSocket.OPEN) return;
    ws.send('{"type":"frame"}');
    this.responseTimer = setTimeout(() => ws.close(), 5000);
  }

  point(event) {
    const rect = this.canvas.getBoundingClientRect();
    const position = (value, length) => Math.round(Math.max(0, Math.min(1, value / length)) * 65535);
    return ["position", position(event.clientX - rect.left, rect.width),
      position(event.clientY - rect.top, rect.height)];
  }

  flushPointer(event) {
    if (this.pointerFrame) cancelAnimationFrame(this.pointerFrame);
    this.pointerFrame = null;
    if (!this.ready) return;
    const position = event ? this.point(event) : this.position;
    this.position = null;
    if (!position) return;
    const actions = [position];
    if (event) {
      const wanted = event.buttons & 7;
      for (const [button, mask] of desktopButtons) {
        if ((this.held & mask) !== (wanted & mask)) actions.push(["button", button, Boolean(wanted & mask)]);
      }
      this.held = wanted;
    }
    this.send(actions);
  }

  releasePointer() {
    if (this.pointerFrame) cancelAnimationFrame(this.pointerFrame);
    this.pointerFrame = null;
    this.position = null;
    if (this.held) this.send([["release"]]);
    this.held = 0;
  }

  wheel(event) {
    if (!this.ready) return;
    event.preventDefault();
    const factor = event.deltaMode === 0 ? 1.5 : event.deltaMode === 1 ? 40 : 120;
    const limit = (value) => Math.max(-960, Math.min(960, Math.round(value * factor)));
    this.send([this.point(event), ["scroll", limit(event.deltaX), limit(-event.deltaY)]]);
  }

  focusKeyboard() {
    if (this.ready) this.keyboard.focus({preventScroll: true});
  }

  updateKeyboardButtons(active = document.activeElement === this.keyboard) {
    for (const button of this.keyButtons) {
      button.disabled = !this.ready;
      button.setAttribute("aria-pressed", String(active));
      button.textContent = active ? "收起键盘" : "键盘";
    }
  }

  key(event) {
    if (!this.ready || this.composing || event.isComposing || event.keyCode === 229) return;
    if (event.code === "Escape" && event.shiftKey) {
      event.preventDefault();
      this.releasePointer();
      this.keyboard.blur();
      this.keyButtons[this.immersive ? 1 : 0].focus({preventScroll: true});
      return;
    }
    const {code, ctrlKey, shiftKey, altKey, metaKey} = event;
    if (event.getModifierState("AltGraph") && event.key.length === 1) return;
    if (!desktopSpecialKeys.has(code) && !(desktopShortcutKeys.test(code)
      && (ctrlKey || altKey || metaKey || /^F\d+$/.test(code)))) return;
    event.preventDefault();
    const modifiers = Number(shiftKey) | (Number(ctrlKey) << 1) | (Number(altKey) << 2) | (Number(metaKey) << 3);
    this.send([["key", code, modifiers]]);
  }

  resetKeyboard() {
    this.composing = false;
    this.keyboard.value = desktopInputAnchor;
    this.keyboard.setSelectionRange(1, 1);
  }

  commitText(inputType) {
    if (!this.ready || this.composing || document.activeElement !== this.keyboard) return;
    const text = this.keyboard.value.startsWith(desktopInputAnchor)
      ? this.keyboard.value.slice(1) : this.keyboard.value;
    this.resetKeyboard();
    if (text) {
      let chunk = "";
      for (const character of text) {
        if (chunk.length + character.length > 1024) {
          if (!this.typeText({text: chunk})) return;
          chunk = "";
        }
        chunk += character;
      }
      if (chunk) this.typeText({text: chunk});
    } else if (inputType === "deleteContentBackward") {
      this.send([["key", "Backspace", 0]]);
    }
  }
}
