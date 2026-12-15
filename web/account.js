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
    this.list = byId("device-list");
    this.manage = byId("manage-devices");
    this.editor = byId("rename-dialog");
    this.nameField = byId("device-name");
    this.renameError = byId("rename-error");
    this.saveName = byId("rename-save");
    this.cancelName = byId("rename-cancel");
    this.cancelName.onclick = () => this.editor.close();
    this.editor.oncancel = event => { if (this.saveName.disabled) event.preventDefault(); };
    byId("rename-form").onsubmit = event => {
      event.preventDefault();
      this.rename();
    };
    this.refreshButton = byId("refresh-devices");
    this.deviceId = "";
    this.managing = false;
    this.hint = byId("device-hint");
    this.codeField = byId("code-field");
    this.codeInput = byId("code");
    this.pairSubmit = byId("pair-submit");
    this.pairForm = byId("pair-form");
    this.devices = [];
    this.invite = null;
    this.signedIn = false;
    this.registering = false;
    this.revision = 0;
    byId("device-field").hidden = false;
    this.pair.classList.add("device-view");
    this.pair.setAttribute("aria-labelledby", "devices-title");
    this.refreshButton.addEventListener("click", () => this.refresh());
    this.manage.addEventListener("click", () => {
      this.managing = !this.managing;
      this.showError("");
      this.renderDevices();
      this.select("");
    });
    this.form.addEventListener("submit", (event) => this.authenticate(event));
    this.logoutButton.addEventListener("click", () => this.logout());
    this.change.addEventListener("click", () => this.toggleForm());
    this.passwordVisibility.addEventListener("click", () => this.showPassword(this.password.type === "password"));
    const fitLogin = () => {
      const viewport = window.visualViewport;
      if (!viewport || this.view.hidden) return;
      const compact = innerHeight - viewport.height > 80 && viewport.scale === 1;
      this.view.classList.toggle("compact-login", compact);
      if (compact) this.view.parentElement.style.setProperty("--login-height", viewport.height + "px");
    };
    window.visualViewport?.addEventListener("resize", fitLogin);
    this.view.addEventListener("focusin", fitLogin);
  }

  toggleForm() {
    this.registering = !this.registering;
    this.title.textContent = this.registering ? "注册 指跃屏" : "登录 指跃屏";
    this.submit.textContent = this.registering ? "注册并登录" : "登录";
    this.change.textContent = this.registering ? "返回登录" : "注册账号";
    this.password.autocomplete = this.registering ? "new-password" : "current-password";
    this.password.placeholder = this.registering ? "至少 8 个字符" : "请输入密码";
    this.name.placeholder = this.registering ? "3 至 32 个字符" : "请输入账号";
    this.showPassword(false);
    this.displayError("");
    this.name.focus();
  }

  showPassword(visible) {
    this.password.type = visible ? "text" : "password";
    this.passwordVisibility.setAttribute("aria-pressed", String(visible));
    this.passwordVisibility.title = visible ? "隐藏密码" : "显示密码";
    this.passwordVisibility.setAttribute("aria-label", this.passwordVisibility.title);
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
    this.editor.close();
    this.devices = [];
    this.list.replaceChildren();
    this.deviceId = "";
    this.setDevice("");
    this.revision++;
    this.showPair();
    this.pair.hidden = true;
    this.view.hidden = false;
    this.logoutButton.hidden = true;
    this.setStatus("登录后选择电脑");
    this.showPassword(false);
    this.displayError(message);
    this.registrationStatus();
  }

  async registrationStatus() {
    try {
      const {result, data} = await this.request("registration");
      if (!result.ok || this.signedIn) return;
      if (!data.registration && this.registering) this.toggleForm();
      this.change.hidden = !data.registration;
      document.getElementById("registration-note").hidden = data.registration;
    } catch { /* Registration is also checked when the request is submitted. */ }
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
        if (this.registering && result.status === 403) this.registrationStatus();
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
    this.busy(true);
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
      this.username = data.username;
      this.devices = data.devices.sort((a, b) => Number(b.online) - Number(a.online));
      this.view.hidden = true;
      this.logoutButton.hidden = false;
      const selected = this.invite?.device || existing?.device || this.deviceId;
      this.managing = false;
      this.renderDevices();
      if (this.invite && !this.devices.some((device) => device.id === selected)) {
        this.invite = null;
        this.showPair("此配对链接不属于当前账号。");
        this.select("");
        return;
      }
      this.select(this.devices.some((device) => device.id === selected) ? selected : "");
      if (existing?.device === this.deviceId && !this.invite) {
        this.showControls(existing.token);
        return;
      }
      this.showPair();
      this.applyInvite();
    } catch {
      if (revision === this.revision) this.askLogin("暂时无法读取账号状态，请重试。");
    } finally {
      if (revision === this.revision || !this.signedIn) this.busy(false);
    }
  }

  renderDevices() {
    this.manage.hidden = !this.devices.length;
    this.manage.textContent = this.managing ? "完成" : "管理";
    this.manage.setAttribute("aria-pressed", String(this.managing));
    this.list.replaceChildren();
    for (const device of this.devices) {
      const row = document.createElement("div");
      row.setAttribute("role", "listitem");
      const button = document.createElement("button");
      button.type = "button";
      button.className = "device-row";
      button.classList.toggle("online", device.online);
      button.disabled = !this.managing && !device.online;
      const icon = document.createElement("span");
      icon.className = "display-icon";
      const name = document.createElement("strong");
      name.textContent = device.name;
      const status = document.createElement("small");
      status.textContent = device.online ? "在线" : "离线";
      const action = document.createElement("span");
      action.className = "device-action";
      action.textContent = this.managing ? "改名" : device.online ? (device.accountConnect ? "连接" : "配对") : "";
      button.append(icon, name, status, action);
      button.addEventListener("click", () => {
        if (this.managing) {
          this.editing = device;
          this.nameField.value = device.name;
          this.renameError.hidden = true;
          this.editor.showModal();
          this.nameField.select();
          return;
        }
        this.showError("");
        this.setCode("");
        this.select(device.id);
        if (device.accountConnect) this.pairForm.requestSubmit();
        else this.codeInput.focus();
      });
      row.append(button);
      if (this.managing) {
        row.className = "device-edit";
        const unlink = document.createElement("button");
        unlink.type = "button";
        unlink.className = "unlink";
        unlink.textContent = "解绑";
        unlink.setAttribute("aria-label", "解绑 " + device.name);
        unlink.onclick = () => this.remove(device);
        row.append(unlink);
      }
      this.list.append(row);
    }
  }

  busy(value) {
    this.list.inert = value;
    this.manage.disabled = value;
    this.refreshButton.disabled = value;
    this.list.setAttribute("aria-busy", String(value));
  }

  select(id) {
    this.deviceId = id;
    this.setDevice(id);
    const device = this.selected();
    const showCode = Boolean(device?.online && !device.accountConnect);
    this.codeField.hidden = !showCode;
    this.codeInput.disabled = !showCode;
    this.pairSubmit.hidden = !showCode;
    this.pairSubmit.disabled = !device?.online;
    this.pairSubmit.textContent = this.connectLabel();
    this.hint.textContent = !this.devices.length ? "在电脑上打开 指跃屏，选择远程连接并登录同一账号。"
      : device && !device.online ? "请在电脑端开启远程连接，再点击刷新。" : "";
  }

  selected() {
    return this.devices.find((item) => item.id === this.deviceId);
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
    document.getElementById("settings-panel").close();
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

  async rename() {
    if (this.saveName.disabled) return;
    const device = this.editing;
    const name = this.nameField.value.trim();
    this.saveName.disabled = this.cancelName.disabled = true;
    try {
      if (!name) throw new Error("请输入电脑名称。");
      const {result, data} = await this.request("device/" + device.id, "PATCH", {name});
      if (result.status === 401) return this.askLogin("登录已到期，请重新登录。");
      if (!result.ok) throw new Error(data.error || "保存失败，请刷新后重试。");
      device.name = data.name;
      this.editor.close();
      this.renderDevices();
      this.list.children[this.devices.indexOf(device)]?.firstElementChild.focus({preventScroll: true});
    } catch (error) {
      this.renameError.textContent = error instanceof TypeError ? "无法连接服务器，请重试。" : error.message;
      this.renameError.hidden = false;
    } finally {
      this.saveName.disabled = this.cancelName.disabled = false;
    }
  }

  async remove(device) {
    if (!window.confirm(`解除「${device.name}」的绑定？之后需要在这台电脑上重新登录。`)) return;
    this.busy(true);
    try {
      const {result, data} = await this.request(`device/${device.id}`, "DELETE");
      if (result.ok) await this.refresh();
      else this.showError(data.error);
    } catch {
      this.showError("解绑失败，请重试。");
    } finally {
      this.busy(false);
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
