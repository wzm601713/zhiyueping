"use strict";

const desktopSpecialKeys = new Set([
  "Backspace", "Tab", "Enter", "Escape", "PageUp", "PageDown", "End", "Home",
  "ArrowLeft", "ArrowUp", "ArrowRight", "ArrowDown", "Insert", "Delete", "NumpadEnter",
]);
const desktopShortcutKeys = /^(Key[A-Z]|Digit[0-9]|F([1-9]|1[0-2])|Space|Semicolon|Equal|Comma|Minus|Period|Slash|Backquote|BracketLeft|Backslash|BracketRight|Quote)$/;
const desktopButtons = [["left", 1], ["right", 2], ["middle", 4]];
const desktopInputAnchor = "\u200b";
const clampDesktop = (value, min, max) => Math.max(min, Math.min(max, value));

function bindDesktopButton(button, activate) {
  let touchStart;
  let touchActivatedAt = -Infinity;
  button.addEventListener("touchstart", (event) => {
    touchStart = event.touches.length === 1 ? event.changedTouches[0] : null;
  }, {passive: true});
  button.addEventListener("touchcancel", () => { touchStart = null; });
  button.addEventListener("touchend", (event) => {
    const start = touchStart;
    touchStart = null;
    if (!start || button.disabled || event.touches.length) return;
    const end = Array.from(event.changedTouches).find((touch) => touch.identifier === start.identifier);
    if (!end || Math.hypot(end.clientX - start.clientX, end.clientY - start.clientY) > 14) return;
    if (!button.contains(document.elementFromPoint(end.clientX, end.clientY))) return;
    if (event.cancelable) event.preventDefault();
    touchActivatedAt = performance.now();
    activate();
  }, {passive: false});
  button.addEventListener("click", (event) => {
    const touchClick = event.pointerType === "touch" || event.sourceCapabilities?.firesTouchEvents
      || (!event.pointerType && event.detail > 0);
    if (!touchClick || performance.now() - touchActivatedAt > 450) activate();
  });
}

class RemoteDesktop {
  constructor({send, typeText, onView}) {
    this.send = send;
    this.typeText = typeText;
    this.onView = onView;
    this.view = document.getElementById("remote-view");
    this.stage = document.getElementById("remote-stage");
    this.viewport = document.getElementById("remote-viewport");
    this.canvas = document.getElementById("remote-canvas");
    this.keyboard = document.getElementById("remote-keys");
    this.status = document.getElementById("remote-status");
    this.placeholder = document.getElementById("remote-placeholder");
    this.openButton = document.getElementById("open-desktop");
    this.keyButton = document.getElementById("remote-keyboard");
    this.fullscreenButton = document.getElementById("remote-fullscreen");
    this.fullscreenTools = document.getElementById("remote-floating");
    this.fullscreenExit = document.getElementById("remote-fullscreen-exit");
    this.fitButton = document.getElementById("remote-fullscreen-fit");
    this.panButton = document.getElementById("remote-pan");
    this.panOnly = false;
    this.keyButtons = [this.keyButton, document.getElementById("remote-fullscreen-keys")];
    this.audio = new RemoteAudio({
      buttons: [document.getElementById("remote-audio-toggle"), document.getElementById("remote-fullscreen-audio")],
      status: document.getElementById("remote-audio-status"),
      bindButton: bindDesktopButton,
      token: () => this.token,
      feedback: (message) => this.feedback(message),
    });
    this.enabled = false;
    this.visible = false;
    this.immersive = false;
    this.nativeFullscreen = false;
    this.rotated = false;
    this.zoom = 1;
    this.pan = {x: 0, y: 0};
    this.touches = new Map();
    this.ready = false;
    this.held = 0;
    this.retryDelay = 400;
    this.composing = false;
    this.keyboard.value = desktopInputAnchor;
    this.context = this.canvas.getContext("2d", {alpha: false});
    this.openButton.addEventListener("click", () => this.open());
    document.getElementById("remote-back").addEventListener("click", () => this.hide());
    this.fullscreenButton.addEventListener("click", () => this.enterFullscreen());
    if (document.querySelector(".shell.pc")) {
      this.fullscreenButton.title = "全屏后移到顶部中央显示工具栏，按 Esc 退出";
      this.fullscreenExit.textContent = "退出全屏";
      this.stage.addEventListener("pointermove", event => {
        if (!this.immersive || event.buttons) return;
        const rect = this.stage.getBoundingClientRect();
        const y = event.clientY - rect.top;
        const centered = Math.abs(event.clientX - rect.left - rect.width / 2) < 125;
        if (centered && y <= 8) this.fullscreenTools.classList.add("revealed");
        else if (!centered || y > 74) this.fullscreenTools.classList.remove("revealed");
      });
      this.stage.addEventListener("pointerleave", () => this.fullscreenTools.classList.remove("revealed"));
    }
    bindDesktopButton(this.fullscreenExit, () => this.leaveFullscreen());
    bindDesktopButton(this.fitButton, () => this.setZoom(1, 0, 0));
    bindDesktopButton(this.panButton, () => {
      this.cancelTouches();
      this.setPanMode(!this.panOnly);
    });
    document.addEventListener("fullscreenchange", () => this.fullscreenChanged());
    document.addEventListener("keydown", (event) => {
      if (this.immersive && !event.defaultPrevented && event.key === "Escape") this.leaveFullscreen();
    });
    const resize = () => this.resizeFullscreen();
    window.addEventListener("resize", resize);
    window.visualViewport?.addEventListener("resize", resize);
    window.visualViewport?.addEventListener("scroll", resize);
    screen.orientation?.addEventListener?.("change", resize);
    for (const button of this.keyButtons) {
      button.setAttribute("aria-pressed", "false");
      button.addEventListener("pointerdown", (event) => {
        if (document.activeElement === this.keyboard) event.preventDefault();
      });
      bindDesktopButton(button, () => {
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
      if (!this.ready || this.isFullscreenTouch(event)) return;
      event.preventDefault();
      if (event.pointerType === "mouse") this.focusKeyboard();
      this.canvas.setPointerCapture(event.pointerId);
      this.flushPointer(event);
    });
    this.canvas.addEventListener("pointermove", (event) => {
      if (!this.ready || this.isFullscreenTouch(event)) return;
      if ((event.buttons & 7) !== this.held) {
        this.flushPointer(event);
      } else {
        this.queuePointer(event);
      }
    });
    this.canvas.addEventListener("pointerup", (event) => {
      if (!this.isFullscreenTouch(event)) this.flushPointer(event);
    });
    for (const event of ["pointercancel", "lostpointercapture"]) {
      this.canvas.addEventListener(event, (pointer) => {
        if (!this.isFullscreenTouch(pointer)) this.releasePointer();
      });
    }
    this.viewport.addEventListener("pointerdown", (event) => this.touchDown(event));
    this.viewport.addEventListener("pointermove", (event) => this.touchMove(event));
    this.viewport.addEventListener("pointerup", (event) => this.touchEnd(event, false));
    for (const event of ["pointercancel", "lostpointercapture"]) {
      this.viewport.addEventListener(event, (pointer) => {
        if (event === "lostpointercapture" && pointer.target !== this.viewport) return;
        this.touchEnd(pointer, true);
      });
    }
    this.canvas.addEventListener("wheel", (event) => this.wheel(event), {passive: false});
    this.keyboard.addEventListener("focus", () => {
      this.updateKeyboardButtons();
      this.showStatus("键盘已接管 · Shift + Esc 释放");
    });
    this.keyboard.addEventListener("blur", () => {
      this.resetKeyboard();
      this.updateKeyboardButtons(false);
      if (this.ready) this.showStatus("");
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
      this.cancelTouches();
      this.keyboard.blur();
    });
  }

  update(enabled, token) {
    this.token = token;
    if (enabled === this.enabled) return;
    this.enabled = enabled;
    if (!enabled) this.hide();
    else if (document.querySelector(".shell.pc")) this.open();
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

  async enterFullscreen() {
    if (!this.visible || this.immersive) return;
    const intent = {};
    this.fullscreenIntent = intent;
    this.immersive = true;
    this.mobileFullscreen = matchMedia("(pointer: coarse)").matches;
    this.cancelTouches();
    this.stage.classList.add("is-immersive");
    this.stage.classList.toggle("is-mobile-fullscreen", this.mobileFullscreen);
    document.documentElement.classList.add("remote-page-fullscreen");
    this.fullscreenTools.hidden = false;
    this.resizeFullscreen();
    if (this.mobileFullscreen) this.fullscreenExit.focus({preventScroll: true});
    else this.fullscreenButton.blur();
    if (document.fullscreenEnabled && this.stage.requestFullscreen) {
      try { await this.stage.requestFullscreen({navigationUI: "hide"}); }
      catch { /* The page already uses the visible viewport. */ }
    }
    if (this.fullscreenIntent !== intent) {
      if (!this.immersive && document.fullscreenElement === this.stage) {
        document.exitFullscreen().catch(() => {});
      }
      return;
    }
    if (this.mobileFullscreen && screen.orientation?.lock) {
      try {
        await screen.orientation.lock("landscape");
        if (!this.immersive) {
          screen.orientation.unlock?.();
        } else if (this.fullscreenIntent === intent) {
          this.orientationLocked = true;
          this.resizeFullscreen();
        }
      } catch { /* Rotate the layout when the browser keeps the device in portrait. */ }
    }
  }

  leaveFullscreen(restoreFocus = true) {
    if (!this.immersive) return;
    this.cancelTouches();
    this.immersive = false;
    this.fullscreenIntent = null;
    this.nativeFullscreen = false;
    this.rotated = false;
    this.keyboard.blur();
    this.fullscreenTools.hidden = true;
    this.fullscreenTools.classList.remove("revealed");
    this.stage.classList.remove("is-immersive", "is-rotated", "is-mobile-fullscreen");
    this.setZoom(1, 0, 0);
    document.documentElement.classList.remove("remote-page-fullscreen");
    if (this.orientationLocked) {
      screen.orientation.unlock?.();
      this.orientationLocked = false;
    }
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
    if (!this.immersive) return;
    const viewport = window.visualViewport;
    const orientation = screen.orientation?.type;
    const portrait = orientation ? orientation.startsWith("portrait")
      : typeof window.orientation === "number" ? window.orientation % 180 === 0
        : innerHeight > innerWidth;
    const rotated = this.mobileFullscreen && portrait;
    if (rotated !== this.rotated) this.cancelTouches();
    this.rotated = rotated;
    this.stage.classList.toggle("is-rotated", rotated);
    this.stage.style.setProperty("--remote-screen-top", `${viewport?.offsetTop ?? 0}px`);
    this.stage.style.setProperty("--remote-screen-left", `${viewport?.offsetLeft ?? 0}px`);
    this.stage.style.setProperty("--remote-screen-width", `${viewport?.width ?? innerWidth}px`);
    this.stage.style.setProperty("--remote-screen-height", `${viewport?.height ?? innerHeight}px`);
    if (this.ready) this.setZoom(this.zoom, this.pan.x, this.pan.y);
  }

  hide() {
    if (!this.visible) return;
    this.cancelTouches();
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
    this.audio.setAvailable(false);
    this.updateKeyboardButtons(false);
    this.canvas.hidden = true;
    this.canvas.width = 1;
    this.canvas.height = 1;
    this.placeholder.hidden = false;
  }

  waitForFrame(text) {
    this.cancelTouches();
    this.keyboard.blur();
    this.clearFrame();
    this.placeholder.textContent = text;
    this.showStatus(text);
  }

  connect() {
    if (!this.visible || !this.enabled || !this.token || this.stream) return;
    this.waitForFrame("正在连接画面…");
    const ws = openPhonePadSocket("screen");
    ws.binaryType = "arraybuffer";
    this.slowStream = false;
    this.idleFrames = 0;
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
    let delay = 0;
    if (data instanceof ArrayBuffer) {
      this.idleFrames = 0;
      const elapsed = performance.now() - this.requestStarted;
      if (data.byteLength > 32768) {
        if (elapsed > 160) this.slowStream = true;
        else if (elapsed < 100) this.slowStream = false;
      }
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
      } else if (status === "screen-unchanged") {
        if (++this.idleFrames > 6) delay = 35;
      } else if (status === "screen-unavailable") {
        if (this.ready) this.waitForFrame("Windows 桌面暂不可用，解锁电脑后会恢复。");
        else this.showStatus("Windows 桌面暂不可用。");
        delay = 650;
      }
    }
    if (this.stream !== ws) return;
    if (delay) this.frameTimer = setTimeout(() => this.requestFrame(ws), delay);
    else this.requestFrame(ws);
  }

  async drawFrame(ws, data) {
    const header = new DataView(data);
    const patch = header.getUint32(0) === 0x50503031; // PP01 + big-endian x, y
    const x = patch ? header.getUint16(4) : 0;
    const y = patch ? header.getUint16(6) : 0;
    const bytes = new Uint8Array(data, patch ? 8 : 0);
    const blob = new Blob([bytes], {type: bytes[0] === 0x89 ? "image/png" : "image/jpeg"});
    let source, image;
    try {
      if (window.createImageBitmap) {
        image = await createImageBitmap(blob);
      } else {
        source = URL.createObjectURL(blob);
        image = new Image();
        image.src = source;
        await image.decode();
      }
      if (this.stream !== ws) return;
      if (patch && (!this.ready || x + image.width > this.canvas.width || y + image.height > this.canvas.height)) {
        throw new Error("Invalid desktop region");
      }
      const sizeChanged = !patch && (this.canvas.width !== image.width || this.canvas.height !== image.height);
      if (sizeChanged) {
        this.canvas.width = image.width;
        this.canvas.height = image.height;
        this.canvas.style.setProperty("--frame-ratio", image.width / image.height);
      }
      this.context.drawImage(image, x, y);
      if (!this.ready) {
        this.ready = true;
        this.audio.setAvailable(true);
        this.canvas.hidden = false;
        this.placeholder.hidden = true;
        this.updateKeyboardButtons();
        this.showStatus("");
      }
      if (sizeChanged && this.immersive) this.setZoom(this.zoom, this.pan.x, this.pan.y);
    } finally {
      image?.close?.();
      if (source) URL.revokeObjectURL(source);
    }
  }

  requestFrame(ws) {
    if (this.stream !== ws || ws.readyState !== WebSocket.OPEN) return;
    this.requestStarted = performance.now();
    ws.send(JSON.stringify({type: "frame", patches: true, lossless: true, slow: this.slowStream}));
    this.responseTimer = setTimeout(() => ws.close(), 12000);
  }

  localPoint(event, element) {
    const rect = element.getBoundingClientRect();
    return this.rotated
      ? {x: event.clientY - rect.top, y: rect.right - event.clientX, width: rect.height, height: rect.width}
      : {x: event.clientX - rect.left, y: event.clientY - rect.top, width: rect.width, height: rect.height};
  }

  point(event, clampToImage = true) {
    const {x, y, width, height} = this.localPoint(event, this.canvas);
    if (!clampToImage && (x < 0 || x > width || y < 0 || y > height)) return null;
    return ["position", Math.round(clampDesktop(x / width, 0, 1) * 65535),
      Math.round(clampDesktop(y / height, 0, 1) * 65535)];
  }

  setPanMode(enabled) {
    this.panOnly = enabled;
    this.panButton.setAttribute("aria-pressed", String(enabled));
    this.panButton.textContent = enabled ? "平移中" : "平移";
  }

  setZoom(scale, x, y) {
    this.zoom = clampDesktop(scale, 1, 6);
    // Allow corner controls to move inside the touchable area, away from system gestures.
    const inset = Math.min(44, (this.zoom - 1) * 100);
    const limit = (size, viewport) => Math.max(0, (size * this.zoom - viewport) / 2 + inset);
    const limitX = limit(this.canvas.offsetWidth, this.viewport.clientWidth);
    const limitY = limit(this.canvas.offsetHeight, this.viewport.clientHeight);
    this.pan = {x: clampDesktop(x, -limitX, limitX), y: clampDesktop(y, -limitY, limitY)};
    this.canvas.style.setProperty("--desktop-scale", String(this.zoom));
    this.canvas.style.setProperty("--desktop-pan-x", `${this.pan.x}px`);
    this.canvas.style.setProperty("--desktop-pan-y", `${this.pan.y}px`);
    if (this.fitButton.disabled !== (this.zoom === 1)) this.fitButton.disabled = this.zoom === 1;
    this.panButton.hidden = !this.mobileFullscreen || this.zoom === 1;
    if (this.panOnly && this.zoom === 1) this.setPanMode(false);
  }

  isFullscreenTouch(event) {
    return this.immersive && event.pointerType === "touch";
  }

  touchDown(event) {
    if (!this.ready || !this.isFullscreenTouch(event)) return;
    event.preventDefault();
    this.viewport.setPointerCapture(event.pointerId);
    this.touches.set(event.pointerId, event);
    if (this.touches.size === 1) {
      if (this.panOnly) {
        this.beginPan(event);
        return;
      }
      this.touchMode = "pending";
      this.touchStart = event;
      this.touchTarget = this.point(event, false);
    } else {
      this.releasePointer();
      this.touchMode = this.touches.size === 2 ? "view" : "blocked";
      this.pinch = this.touchMode === "view"
        ? {...this.measureTouch(), zoom: this.zoom, pan: this.pan}
        : null;
    }
  }

  beginPan(event) {
    this.touchMode = "pan";
    this.touchStart = this.localPoint(event, this.viewport);
    this.panStart = this.pan;
  }

  measureTouch() {
    const [a, b] = this.touches.values();
    const center = this.localPoint({
      clientX: (a.clientX + b.clientX) / 2,
      clientY: (a.clientY + b.clientY) / 2,
    }, this.viewport);
    return {
      x: center.x - center.width / 2,
      y: center.y - center.height / 2,
      distance: Math.max(1, Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY)),
    };
  }

  touchMove(event) {
    if (!this.touches.has(event.pointerId)) return;
    this.touches.set(event.pointerId, event);
    if (this.touchMode === "pan") {
      const current = this.localPoint(event, this.viewport);
      this.setZoom(this.zoom, this.panStart.x + current.x - this.touchStart.x,
        this.panStart.y + current.y - this.touchStart.y);
    } else if (this.touchMode === "view") {
      const current = this.measureTouch();
      const scale = clampDesktop(this.pinch.zoom * current.distance / this.pinch.distance, 1, 6);
      const factor = scale / this.pinch.zoom;
      this.setZoom(scale, current.x + (this.pinch.pan.x - this.pinch.x) * factor,
        current.y + (this.pinch.pan.y - this.pinch.y) * factor);
    } else if (this.touchMode === "pending" && this.touchTarget
      && Math.hypot(event.clientX - this.touchStart.clientX, event.clientY - this.touchStart.clientY) >= 6) {
      this.touchMode = "drag";
      this.held = 1;
      this.send([this.touchTarget, ["button", "left", true], this.point(event)]);
    } else if (this.touchMode === "drag") {
      this.queuePointer(event);
    }
  }

  touchEnd(event, cancelled) {
    if (!this.touches.delete(event.pointerId)) return;
    if (this.touchMode === "drag" && !cancelled) {
      this.flushPointer({clientX: event.clientX, clientY: event.clientY, buttons: 0});
    } else if (!cancelled && this.touchMode === "pending" && this.touchTarget) {
      this.send([this.touchTarget, ["button", "left", true], ["button", "left", false]]);
    }
    if (cancelled) this.releasePointer();
    this.pinch = null;
    if (!cancelled && this.touchMode === "view" && this.touches.size === 1 && this.zoom > 1) {
      this.beginPan(this.touches.values().next().value);
    } else {
      this.touchMode = this.touches.size ? "blocked" : null;
    }
  }

  cancelTouches() {
    this.touches.clear();
    this.touchMode = null;
    this.pinch = null;
    this.releasePointer();
  }

  queuePointer(event) {
    this.position = this.point(event);
    if (!this.pointerFrame) this.pointerFrame = requestAnimationFrame(() => this.flushPointer());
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
    if (event.code === "Escape" && this.immersive && !this.mobileFullscreen && !event.shiftKey) {
      event.preventDefault();
      this.leaveFullscreen();
      return;
    }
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
