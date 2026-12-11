"use strict";

class AccountPortal {
  constructor({showPair, showControls, showError, readToken, setDevice, setCode, setStatus}) {
    Object.assign(this, {showPair, showControls, showError, readToken, setDevice, setCode, setStatus});
    const byId = (id) => document.getElementById(id);
    this.view = byId("account-view");
    this.pair = byId("pair-view");
    this.form = byId("account-form");
    this.name = byId("account-name");
    this.password = byId("account-password");
    this.passwordVisibility = byId("account-password-visibility");
    this.title = byId("account-title");
    this.change = byId("account-change");
    this.submit = byId("account-submit");
    this.error = byId("account-error");
    this.logoutButton = byId("account-logout");
    this.choice = byId("device-choice");
    this.hint = byId("device-hint");
    this.codeField = byId("code-field");
    this.codeInput = byId("code");
    this.pairSubmit = byId("pair-submit");
    this.removeButton = byId("remove-device");
    this.pairForm = byId("pair-form");
    this.devices = [];
    this.invite = null;
    this.signedIn = false;
    this.registering = false;
    this.revision = 0;
    byId("device-field").hidden = false;
    byId("refresh-devices").addEventListener("click", () => this.refresh());
    this.choice.addEventListener("change", () => {
      this.invite = null;
      this.select(this.choice.value);
      this.showError("");
      this.setCode("");
    });
    this.form.addEventListener("submit", (event) => this.authenticate(event));
    this.logoutButton.addEventListener("click", () => this.logout());
    this.removeButton.addEventListener("click", () => this.remove());
    this.change.addEventListener("click", () => this.toggleForm());
    this.passwordVisibility.addEventListener("click", () => this.showPassword(this.password.type === "password"));
  }

  toggleForm() {
    this.registering = !this.registering;
    this.title.textContent = this.registering ? "注册 PhonePad" : "登录 PhonePad";
    this.submit.textContent = this.registering ? "注册并登录" : "登录";
    this.change.textContent = this.registering ? "返回登录" : "注册账号";
    this.password.autocomplete = this.registering ? "new-password" : "current-password";
    this.showPassword(false);
    this.displayError("");
    this.name.focus();
  }

  showPassword(visible) {
    this.password.type = visible ? "text" : "password";
    this.passwordVisibility.setAttribute("aria-pressed", String(visible));
    this.passwordVisibility.title = visible ? "隐藏密码" : "显示密码";
  }

  displayError(message) {
    this.error.textContent = message;
    this.error.hidden = !message;
  }

  async request(path, method = "GET", data) {
    const result = await fetch(path, {
      method,
      credentials: "same-origin",
      cache: "no-store",
      signal: AbortSignal.timeout(8000),
      ...(data ? {headers: {"Content-Type": "application/json"}, body: JSON.stringify(data)} : {}),
    });
    return {result, data: await result.json()};
  }

  askLogin(message = "") {
    this.signedIn = false;
    this.revision++;
    this.showPair();
    this.pair.hidden = true;
    this.view.hidden = false;
    this.logoutButton.hidden = true;
    this.setStatus("登录后选择电脑");
    this.showPassword(false);
    this.displayError(message);
  }

  async authenticate(event) {
    event.preventDefault();
    if (this.submit.disabled) return;
    this.submit.disabled = true;
    this.change.disabled = true;
    this.showPassword(false);
    this.displayError("");
    const payload = {username: this.name.value, password: this.password.value};
    try {
      const {result, data} = await this.request(this.registering ? "register" : "login", "POST", payload);
      if (!result.ok) {
        this.displayError(data.error);
        return;
      }
      this.password.value = "";
      await this.refresh();
    } catch {
      this.displayError("暂时无法连接服务器，请重试。");
    } finally {
      this.submit.disabled = false;
      this.change.disabled = false;
    }
  }

  async refresh() {
    const revision = ++this.revision;
    try {
      const {result, data} = await this.request("session");
      if (revision !== this.revision) return;
      if (result.status === 401) {
        this.askLogin(this.signedIn ? "登录已到期，请重新登录。" : "");
        return;
      }
      if (!result.ok) throw new Error("session");
      const existing = this.readToken();
      this.signedIn = true;
      this.devices = data.devices;
      this.view.hidden = true;
      this.logoutButton.hidden = false;
      const selected = this.invite?.device || existing?.device || this.choice.value;
      this.choice.replaceChildren();
      for (const device of this.devices) {
        this.choice.add(new Option(device.name + (device.online ? " · 在线" : " · 离线"), device.id));
      }
      if (this.invite && !this.devices.some((device) => device.id === selected)) {
        this.invite = null;
        this.showPair("此配对链接不属于当前账号。");
        this.select("");
        return;
      }
      const fallback = this.devices.find((device) => device.online) || this.devices[0];
      this.select(this.devices.some((device) => device.id === selected) ? selected : fallback?.id || "");
      if (existing?.device === this.choice.value && !this.invite) {
        this.showControls(existing.token);
        return;
      }
      this.showPair();
      this.applyInvite();
    } catch {
      if (revision === this.revision) this.askLogin("暂时无法读取账号状态，请重试。");
    }
  }

  select(id) {
    this.choice.value = id;
    this.setDevice(id);
    const device = this.selected();
    const showCode = Boolean(device && !device.accountConnect);
    this.codeField.hidden = !showCode;
    this.codeInput.disabled = !showCode;
    this.choice.disabled = !this.devices.length;
    this.removeButton.disabled = !device;
    this.pairSubmit.disabled = !device?.online;
    this.pairSubmit.textContent = this.connectLabel();
    this.hint.textContent = !device ? "在 Windows PhonePad 登录同一账号并绑定电脑。"
      : device.online ? "" : "请在电脑端开启公网模式，再点击刷新。";
  }

  selected() {
    return this.devices.find((item) => item.id === this.choice.value);
  }

  accountConnect() {
    return this.selected()?.accountConnect === true;
  }

  connectLabel() {
    return this.accountConnect() ? "连接电脑" : "配对并连接";
  }

  readInvite() {
    const link = /^#([A-Za-z0-9_-]{16})(?:\.([0-9]{6}))?$/.exec(location.hash);
    if (!link) return false;
    try { history.replaceState(history.state, "", location.pathname + location.search); }
    catch { /* The page can still complete pairing if history is restricted. */ }
    this.invite = {device: link[1], code: link[2] || ""};
    return true;
  }

  applyInvite() {
    if (!this.invite) return;
    const {device, code} = this.invite;
    this.invite = null;
    this.select(device);
    const direct = this.accountConnect();
    this.setCode(direct ? "" : code);
    if (!this.pairSubmit.disabled && (direct || code)) this.pairForm.requestSubmit();
  }

  async logout() {
    this.logoutButton.disabled = true;
    try {
      const {result, data} = await this.request("logout", "POST");
      if (result.ok) this.askLogin();
      else this.setStatus(data.error);
    } catch {
      this.setStatus("暂时无法退出，请重试。");
    } finally {
      this.logoutButton.disabled = false;
    }
  }

  async remove() {
    const device = this.choice.value;
    if (!device || !window.confirm("解除绑定后，需要在这台电脑上重新登录。继续解绑？")) return;
    this.removeButton.disabled = true;
    try {
      const {result, data} = await this.request(`device/${device}`, "DELETE");
      if (result.ok) await this.refresh();
      else this.showError(data.error);
    } catch {
      this.showError("解绑失败，请重试。");
    } finally {
      this.removeButton.disabled = !this.choice.value;
    }
  }

  async verifyLogin() {
    try {
      const {result} = await this.request("session");
      if (result.status === 401) {
        this.askLogin("登录已到期，请重新登录。");
        return false;
      }
    } catch { /* The control socket keeps its normal reconnect behavior. */ }
    return true;
  }
}
