"use strict";

class RemoteAudio {
  constructor({buttons, status, bindButton, token, feedback}) {
    this.buttons = buttons;
    this.status = status;
    this.token = token;
    this.feedback = feedback;
    this.AudioContext = window.AudioContext || window.webkitAudioContext;
    this.available = false;
    this.context = null;
    this.socket = null;
    this.sources = new Set();
    this.state = "off";
    for (const button of buttons) bindButton(button, () => this.toggle());
    this.render();
  }

  setAvailable(value) {
    this.available = value;
    if (value) this.render();
    else this.stop();
  }

  render() {
    const [label, compact] = {
      off: ["播放声音", "声音"],
      starting: ["正在连接声音…", "连接中"],
      playing: ["静音", "静音"],
      error: ["重试声音", "重试"],
    }[this.state];
    for (const button of this.buttons) {
      button.textContent = button.dataset.compact === "true" ? compact : label;
      button.disabled = !this.available || !this.AudioContext;
      button.setAttribute("aria-label", label);
      button.setAttribute("aria-pressed", String(this.state === "playing"));
      if (this.error) button.title = this.error;
      else button.removeAttribute("title");
    }
  }

  async toggle() {
    if (!this.available || !this.AudioContext) return;
    if (this.context) {
      this.stop();
      return;
    }

    let context;
    this.error = "";
    this.status.textContent = "";
    this.state = "starting";
    this.render();
    try {
      context = new this.AudioContext({latencyHint: "interactive"});
      this.context = context;
      this.output = context.createGain();
      this.output.connect(context.destination);
      this.timeout = setTimeout(() => this.fail("声音连接超时，请重试。"), 6000);
      await context.resume();
      if (this.context !== context) return;
      if (context.state !== "running") throw new Error("Playback is suspended");
      context.addEventListener("statechange", () => {
        if (this.context === context && this.state === "playing" && context.state !== "running") {
          this.fail("浏览器暂停了声音，点「重试声音」继续。");
        }
      });
      this.connect(context);
    } catch {
      if (!context || this.context === context) this.fail("浏览器暂时无法播放声音，请重试。");
    }
  }

  connect(context) {
    const socket = new WebSocket(`ws://${location.host}/audio`);
    socket.binaryType = "arraybuffer";
    this.socket = socket;
    socket.addEventListener("open", () => {
      if (this.socket === socket) socket.send(JSON.stringify({type: "auth", token: this.token()}));
    });
    socket.addEventListener("message", (event) => {
      if (this.socket !== socket || this.context !== context) return;
      if (typeof event.data === "string") {
        const message = JSON.parse(event.data);
        if (message.type === "audio-ready") {
          if (!Number.isInteger(message.rate) || message.rate < 8000 || message.rate > 192000
              || !Number.isInteger(message.channels) || message.channels < 1 || message.channels > 8) {
            this.fail("浏览器无法播放被控电脑的声音格式。");
            return;
          }
          clearTimeout(this.timeout);
          this.format = {rate: message.rate, channels: message.channels};
          this.state = "playing";
          this.status.textContent = "已开启远程声音。";
          this.render();
        } else if (message.type === "audio-unavailable") {
          this.fail("暂时无法采集声音，请检查被控电脑的默认播放设备。");
        }
      } else if (this.state === "playing") {
        try { this.playPacket(event.data); }
        catch { this.fail("浏览器无法播放被控电脑的声音格式。"); }
      }
    });
    socket.addEventListener("close", (event) => {
      if (this.socket !== socket) return;
      if (event.code === 4001) this.stop();
      else this.fail("声音连接中断，请重试。");
    });
  }

  playPacket(data) {
    const {rate, channels} = this.format;
    const frames = data.byteLength / (2 * channels);
    if (!Number.isInteger(frames) || frames < 1 || frames > rate / 2) return;

    const context = this.context;
    const now = context.currentTime;
    if (this.nextStart > now + 0.32) {
      this.clearSources();
      this.nextStart = 0;
    }
    if (!this.nextStart || this.nextStart < now) this.nextStart = now + 0.06;
    const input = new DataView(data);
    const buffer = context.createBuffer(channels, frames, rate);
    for (let channel = 0; channel < channels; channel += 1) {
      const output = buffer.getChannelData(channel);
      for (let frame = 0; frame < frames; frame += 1) {
        output[frame] = input.getInt16(2 * (frame * channels + channel), true) / 32768;
      }
    }
    const source = context.createBufferSource();
    source.buffer = buffer;
    source.connect(this.output);
    source.addEventListener("ended", () => this.sources.delete(source), {once: true});
    source.start(this.nextStart);
    this.sources.add(source);
    this.nextStart += buffer.duration;
  }

  clearSources() {
    for (const source of this.sources) {
      source.stop();
      source.disconnect();
    }
    this.sources.clear();
  }

  fail(message) {
    this.stop(message);
    this.feedback(message);
  }

  stop(error = "") {
    clearTimeout(this.timeout);
    const socket = this.socket;
    this.socket = null;
    if (socket && socket.readyState < WebSocket.CLOSING) socket.close();
    const context = this.context;
    this.context = null;
    if (context && context.state !== "closed") {
      this.output.gain.setValueAtTime(0, context.currentTime);
      this.clearSources();
      context.close().catch(() => {});
    }
    this.output = null;
    this.nextStart = 0;
    this.format = null;
    this.error = error;
    this.state = error ? "error" : "off";
    this.status.textContent = error;
    this.render();
  }
}
