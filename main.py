from pathlib import Path
from dataclasses import replace
from io import BytesIO
from queue import Empty, SimpleQueue
from secrets import token_urlsafe
from threading import Thread
import asyncio
import ctypes
import socket
import sys
import tkinter as tk
from tkinter import messagebox, ttk
import webbrowser
import winreg

import qrcode
from PIL import Image, ImageDraw
import updater

from host import Controller, local_addresses, start_server
from mouse_input import WindowsMouse
from public_profile import bind_computer, default_origin, load_lan_code, load_profile, save_lan_code, save_profile
from relay_agent import RelayAgent
from relay_protocol import PUBLIC_PATH, https_origin
from text_focus import WindowsTextFocus
from windows_desktop import APP_ID, TITLE, TrayIcon, close_handle, set_foreground, set_startup, startup_enabled, take_instance


LIGHT = {
    "background": "#edf3f1", "card": "#ffffff", "panel": "#deeee8",
    "ink": "#142725", "muted": "#465c56", "accent": "#10645a",
    "active": "#cae7dd", "warning": "#8e3a21",
}
DARK = {
    "background": "#101b1b", "card": "#192926", "panel": "#213c35",
    "ink": "#edf9f4", "muted": "#adc5bd", "accent": "#9ce6d0",
    "active": "#30564b", "warning": "#ffb5a3",
}


def system_palette():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, (
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        )) as key:
            light = winreg.QueryValueEx(key, "AppsUseLightTheme")[0]
            return LIGHT if light else DARK
    except OSError:
        return LIGHT


def qr_image(value, scale):
    qr = qrcode.QRCode(border=4)
    qr.add_data(value)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    cell = max(1, min(round(5 * scale), round(204 * scale) // len(matrix)))
    size = len(matrix) * cell
    photo = tk.PhotoImage(width=size, height=size)
    photo.put("#ffffff", to=(0, 0, size, size))
    for row, modules in enumerate(matrix):
        for column, dark in enumerate(modules):
            if dark:
                photo.put("#122521", to=(column * cell, row * cell, (column + 1) * cell, (row + 1) * cell))
    return photo


def rounded_panel(parent, palette, scale, *, style, color, radius, padding, **layout):
    canvas = tk.Canvas(parent, background=palette["background"], highlightthickness=0,
                       width=1, height=1, borderwidth=0)
    canvas.pack(**layout)
    body = ttk.Frame(canvas, style=style, padding=padding)
    inset = round(radius * scale * .35)
    body.place(x=inset, y=inset, relwidth=1, relheight=1, width=-2 * inset, height=-2 * inset)

    def redraw(event):
        canvas.delete("outline")
        w, h = event.width, event.height
        r = min(round(radius * scale), w // 2, h // 2)
        canvas.create_polygon(r, 0, w-r, 0, w, 0, w, r, w, h-r, w, h, w-r, h,
                              r, h, 0, h, 0, h-r, 0, r, 0, 0, r, 0,
                              smooth=True, fill=palette[color], tags="outline")

    canvas.bind("<Configure>", redraw)
    return body


def button_surface(color, radius):
    size = 2 * radius + 2
    image = Image.new("RGBA", (size * 4, size * 4))
    ImageDraw.Draw(image).rounded_rectangle((0, 0, size * 4 - 1, size * 4 - 1),
                                            radius=radius * 4, fill=color)
    with BytesIO() as data:
        image.resize((size, size), Image.Resampling.LANCZOS).save(data, "PNG")
        return tk.PhotoImage(data=data.getvalue())


class Desktop:
    def __init__(self, root, controller, server):
        self.root = root
        self.controller = controller
        self.server = server
        self.scale = root.winfo_fpixels("1i") / 96
        self.palette = system_palette()
        self.addresses = []
        self.selected_address = ""
        self.copy_after = None
        self.status_value = None
        self.qr_photo = None
        self.tray = None
        self.available_release = None
        self.update_status_text = ""
        self.exiting = False
        self.relay = None
        self.relay_config = load_profile()
        self.mode = tk.StringVar(value="lan")
        self.address = tk.StringVar()
        self.configure_style()
        root.title(TITLE)
        root.minsize(round(700 * self.scale), round(468 * self.scale))
        initial_width = round(754 * self.scale)
        initial_height = round(468 * self.scale)
        root.geometry(f"{initial_width}x{initial_height}")
        root.configure(bg=self.palette["background"])
        root.protocol("WM_DELETE_WINDOW", self.hide)

        icon = Path(__file__).with_name("phonepad.ico")
        if icon.exists():
            root.iconbitmap(default=str(icon))

        frame = ttk.Frame(root, padding=(24, 20, 24, 16))
        frame.pack(fill="both", expand=True)
        modes = ttk.Frame(frame)
        modes.pack(fill="x", pady=(0, 14))
        identity = ttk.Frame(modes)
        identity.pack(side="left", fill="x", expand=True)
        ttk.Label(identity, text="PhonePad", style="Title.TLabel").pack(anchor="w")
        self.status = ttk.Label(identity, style="Status.TLabel")
        self.status.pack(anchor="w", pady=(2, 0))
        segments = ttk.Frame(modes, style="Share.TFrame", padding=3)
        segments.pack(side="right")
        for mode, label in (("lan", "局域网"), ("public", "公网")):
            ttk.Radiobutton(
                segments, text=label, value=mode, variable=self.mode, width=9,
                style="Segment.TRadiobutton", command=self.select_mode,
                takefocus=True,
            ).pack(side="left")
        card = rounded_panel(frame, self.palette, self.scale, style="Card.TFrame", color="card",
                             radius=22, padding=(12, 8), fill="both", expand=True)
        card.columnconfigure(1, weight=1)
        card.rowconfigure(0, weight=1)
        qr_box = ttk.Frame(card, style="Card.TFrame", width=round(204 * self.scale))
        qr_box.grid(row=0, column=0, padx=(0, 20), sticky="nsew")
        qr_box.pack_propagate(False)
        self.qr = ttk.Label(qr_box, style="Card.TLabel", anchor="center")
        self.qr.pack(fill="both", expand=True)
        content = ttk.Frame(card, style="Card.TFrame")
        content.grid(row=0, column=1, sticky="ew")

        self.connection_title = ttk.Label(content, style="Heading.Card.TLabel")
        self.connection_title.pack(anchor="w")
        self.pair_hint = ttk.Label(content, style="Muted.Card.TLabel")
        self.pair_hint.pack(anchor="w", pady=(3, 0))
        address_row = ttk.Frame(content, style="Card.TFrame")
        address_row.pack(fill="x", pady=(10, 12))
        self.address_box = ttk.Combobox(
            address_row, textvariable=self.address, state="readonly", width=36,
            font=("Consolas", 9),
        )
        self.address_box.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.address_box.bind("<<ComboboxSelected>>", self.select_address)
        self.copy = ttk.Button(address_row, text="复制链接", width=8, command=self.copy_address, style="Primary.TButton")
        self.copy.pack(side="right")

        self.code_label = ttk.Label(content, text="局域网配对码", style="Muted.Card.TLabel")
        self.code_row = ttk.Frame(content, style="Card.TFrame")
        self.code = ttk.Label(self.code_row, style="Code.TLabel", padding=(0, 2))
        self.code.pack(side="left")
        self.device_paired = False
        self.action = ttk.Button(self.code_row, text="刷新配对码", command=self.reset_pairing, style="Card.TButton")
        self.action.pack(side="right")
        self.relay_settings = ttk.Button(content, text="账号与服务器设置", command=self.configure_relay)

        sharing = rounded_panel(frame, self.palette, self.scale, style="Share.TFrame", color="panel",
                                radius=16, padding=(10, 0), fill="x", pady=(12, 0))
        sharing.master.configure(height=round(68 * self.scale))
        self.share_label = ttk.Label(sharing, style="Share.TLabel")
        self.share_label.pack(side="left")
        self.share_action = ttk.Button(sharing, width=15, command=self.toggle_screen_share, style="Share.TButton")
        self.share_action.pack(side="right")

        footer = ttk.Frame(frame)
        footer.pack(fill="x", pady=(8, 0))
        self.footer_note = ttk.Label(footer, text="关闭窗口后在系统托盘运行", style="Status.TLabel")
        self.footer_note.pack(side="left")
        self.install_button = ttk.Button(footer, text="下载并安装", style="Primary.TButton",
                                         command=lambda: self.check_update(self.available_release))
        self.refresh = ttk.Button(footer, text="刷新地址", command=self.refresh_addresses)
        self.refresh.pack(side="right")
        try:
            if getattr(sys, "frozen", False) and "--tray" not in sys.argv and startup_enabled():
                set_startup(True)
        except OSError:
            messagebox.showwarning(TITLE, "无法更新开机自启路径，请在托盘菜单中重新设置。", parent=root)

        if self.relay_config and self.relay_config.start_public:
            self.start_relay(self.relay_config)
        else:
            self.refresh_addresses()
        try:
            self.tray = TrayIcon(root, icon, self.show, self.exit,
                                 self.stop_screen_share, self.controller.screen_shared,
                                 self.toggle_startup, self.check_update)
        except OSError:
            pass
        self.update_status()
        if getattr(sys, "frozen", False):
            self.root.after(2000, self.auto_check)

    def configure_style(self):
        p = self.palette
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", background=p["background"], foreground=p["ink"], font=("Microsoft YaHei UI", 10))
        style.configure("Title.TLabel", font=("Segoe UI", 22, "bold"))
        style.configure("Heading.Card.TLabel", font=("Microsoft YaHei UI", 14, "bold"))
        style.configure("Status.TLabel", foreground=p["muted"])
        style.configure("Online.Status.TLabel", foreground=p["accent"])
        style.configure("Warning.Status.TLabel", foreground=p["warning"])
        style.configure("Card.TFrame", background=p["card"])
        style.configure("Share.TFrame", background=p["panel"])
        style.configure("Share.TLabel", background=p["panel"], foreground=p["ink"])
        style.configure("Active.Share.TLabel", foreground=p["warning"])
        style.configure("Card.TLabel", background=p["card"])
        style.configure("Muted.Card.TLabel", foreground=p["muted"])
        style.configure("Code.TLabel", background=p["card"], foreground=p["accent"], font=("Consolas", 22, "bold"))
        radius = round(10 * self.scale)
        self.surfaces = {name: button_surface(color, radius) for name, color in p.items()}
        for name, base, hover, ink, background in (
            ("TButton", "panel", "active", "ink", "background"),
            ("Card.TButton", "panel", "active", "ink", "card"),
            ("Primary.TButton", "accent", "ink", "card", "card"),
            ("Share.TButton", "card", "active", "accent", "panel"),
            ("Stop.TButton", "card", "active", "warning", "panel"),
            ("Segment.TRadiobutton", "panel", "active", "ink", "panel"),
        ):
            surface = "PhonePad." + name
            style.element_create(surface, "image", self.surfaces[base],
                                 ("disabled", self.surfaces["panel"]),
                                 ("pressed", self.surfaces[hover]),
                                 ("selected", self.surfaces["card"]),
                                 ("active", self.surfaces[hover]), border=radius, padding=0, sticky="nsew")
            style.layout(name, [(surface, {"sticky": "nsew", "children": [
                ("Button.focus", {"sticky": "nsew", "children": [
                    ("Button.padding", {"sticky": "nsew", "children": [
                        ("Button.label", {"sticky": "nsew"})]})]})]})])
            style.configure(name, padding=(10, 7), anchor="center", foreground=p[ink],
                            background=p[background], focuscolor=p["muted"])
            style.map(name, foreground=[("disabled", p["muted"]), ("selected", p["accent"])])
        style.configure("TEntry", fieldbackground=p["card"], foreground=p["ink"], padding=(7, 5))
        style.configure("TCombobox", padding=(7, 9), arrowsize=13, arrowcolor=p["ink"],
                        selectforeground=p["ink"], selectbackground=p["active"])
        style.map("TCombobox", fieldbackground=[("readonly", p["card"])],
                  foreground=[("readonly", p["ink"])])
        self.root.option_add("*TCombobox*Listbox.background", p["card"])
        self.root.option_add("*TCombobox*Listbox.foreground", p["ink"])

    def refresh_addresses(self):
        if self.relay:
            self.addresses = [self.relay.origin] if self.relay.state[0] == "online" else []
        else:
            self.addresses = [f"http://{address}:{self.server.server_port}" for address in local_addresses()]
        if self.selected_address not in self.addresses:
            self.selected_address = next(iter(self.addresses), "")
        self.update_pairing_links(*self.controller.snapshot())

    def remember_mode(self, public):
        if not self.relay_config or self.relay_config.start_public == public:
            return
        self.relay_config = replace(self.relay_config, start_public=public)
        try:
            save_profile(self.relay_config)
        except OSError:
            messagebox.showwarning(TITLE, "无法保存本次模式切换，下次启动仍会使用之前的模式。", parent=self.root)

    def select_mode(self):
        if self.mode.get() == "lan":
            self.controller.set_transport(None)
            if self.relay:
                self.relay.close()
                self.relay = None
            self.relay_settings.pack_forget()
            self.refresh.pack(side="right")
            self.refresh_addresses()
            self.remember_mode(False)
        elif not self.relay:
            if self.relay_config:
                self.remember_mode(True)
                self.start_relay(self.relay_config)
            else:
                self.mode.set("lan")
                self.configure_relay()

    def start_relay(self, profile):
        ticket = token_urlsafe(32)
        self.controller.set_transport(ticket, account_mode=True)
        if self.relay:
            self.relay.close()
        self.relay_config = profile
        self.relay = RelayAgent(self.controller, self.server.server_port, profile.origin,
                                profile.key, ticket, device=profile.device, account_mode=True)
        self.mode.set("public")
        self.refresh.pack_forget()
        self.relay_settings.pack(anchor="w")
        self.refresh_addresses()
        self.relay.start()

    def configure_relay(self):
        dialog = tk.Toplevel(self.root)
        dialog.title("登录并绑定电脑")
        dialog.configure(bg=self.palette["background"])
        dialog.transient(self.root)
        dialog.resizable(False, False)
        frame = ttk.Frame(dialog, padding=18)
        frame.pack(fill="both", expand=True)
        saved = self.relay_config
        origin = tk.StringVar(value=saved.origin if saved else default_origin())
        username = tk.StringVar(value=saved.username if saved else "")
        password = tk.StringVar()
        ttk.Label(frame, text="HTTPS 服务器地址").pack(anchor="w")
        address = ttk.Entry(frame, textvariable=origin, width=40)
        address.pack(fill="x", pady=(4, 12))
        ttk.Label(frame, text="公网账号").pack(anchor="w")
        account = ttk.Entry(frame, textvariable=username, width=40)
        account.pack(fill="x", pady=(4, 12))
        ttk.Label(frame, text="密码").pack(anchor="w")
        password_row = ttk.Frame(frame)
        password_row.pack(fill="x", pady=(4, 8))
        password_entry = ttk.Entry(password_row, textvariable=password, show="•")
        password_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))

        def show_password(visible):
            password_entry.configure(show="" if visible else "•")
            password_button.configure(text="👁 隐藏" if visible else "👁 显示")

        password_button = ttk.Button(password_row, text="👁 显示", width=8,
                                     command=lambda: show_password(bool(password_entry.cget("show"))))
        password_button.pack(side="right")
        hint = ttk.Label(frame, text="登录绑定后，公网模式会自动共享桌面。", style="Status.TLabel")
        hint.pack(anchor="w")
        pending = False
        replies = SimpleQueue()

        def server_origin():
            try:
                return https_origin(origin.get())
            except ValueError:
                hint.configure(text="请输入 HTTPS 地址，例如 https://pad.example.com。",
                               style="Warning.Status.TLabel")

        def register():
            endpoint = server_origin()
            if endpoint:
                webbrowser.open(endpoint + PUBLIC_PATH)

        def cancel():
            if not pending:
                dialog.destroy()

        def finish():
            nonlocal pending
            try:
                profile, failure = replies.get_nowait()
            except Empty:
                dialog.after(80, finish)
                return
            pending = False
            if profile is None:
                submit.configure(state="normal")
                cancel_button.configure(state="normal")
                hint.configure(text=failure, style="Warning.Status.TLabel")
                return
            dialog.destroy()
            self.start_relay(profile)
            if failure:
                messagebox.showwarning(TITLE, failure, parent=self.root)

        def save():
            nonlocal pending
            if pending:
                return
            endpoint = server_origin()
            if endpoint is None:
                return
            login, secret = username.get().strip().lower(), password.get()
            if not login or not secret:
                hint.configure(text="请输入账号和密码。", style="Warning.Status.TLabel")
                return
            show_password(False)
            password.set("")
            pending = True
            submit.configure(state="disabled")
            cancel_button.configure(state="disabled")
            hint.configure(text="正在验证账号并绑定此电脑…", style="Status.TLabel")

            def worker():
                try:
                    profile = asyncio.run(bind_computer(endpoint, login, secret, socket.gethostname(), saved))
                except ValueError as failure:
                    replies.put((None, str(failure)))
                    return
                notice = None
                try:
                    save_profile(profile)
                except OSError:
                    notice = "本次登录已生效，下次启动时请重新登录。"
                replies.put((profile, notice))

            Thread(target=worker, name="PhonePad device binding", daemon=True).start()
            dialog.after(80, finish)

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(14, 0))
        ttk.Button(buttons, text="注册账号", command=register).pack(side="left")
        submit = ttk.Button(buttons, text="登录并绑定", command=save)
        submit.pack(side="right")
        cancel_button = ttk.Button(buttons, text="取消", command=cancel)
        cancel_button.pack(side="right", padx=(0, 8))
        dialog.protocol("WM_DELETE_WINDOW", cancel)
        dialog.bind("<Escape>", lambda _event: cancel())
        dialog.bind("<Return>", lambda _event: save())
        dialog.wait_visibility()
        dialog.grab_set()
        (account if origin.get() else address).focus_set()

    def pairing_link(self, address, code):
        if self.relay:
            return f"{address}{PUBLIC_PATH}#{self.relay.device}"
        return f"{address}/#{code}"

    def update_pairing_links(self, state, detail):
        ready = bool(self.addresses) and (self.relay is not None or state == "ready")
        links = [self.pairing_link(address, detail) for address in self.addresses] if ready else []
        self.address_box.configure(values=links, state="readonly" if ready else "disabled")
        self.address.set(self.pairing_link(self.selected_address, detail) if ready else "")
        self.copy.configure(state="normal" if ready else "disabled")
        self.update_qr(state)

    def select_address(self, _event):
        index = self.address_box.current()
        if 0 <= index < len(self.addresses):
            self.selected_address = self.addresses[index]
            self.update_qr("ready")

    def update_qr(self, state):
        url = self.address.get()
        if url:
            self.qr_photo = qr_image(url, self.scale)
            self.qr.configure(image=self.qr_photo, text="")
        else:
            hint = {
                "connected": "已有设备配对",
                "away": "已有设备配对",
                "locked": "请刷新配对码",
            }.get(state, "等待公网中继" if self.relay else "请连接局域网")
            self.qr.configure(image="", text=hint)
            self.qr_photo = None

    def copy_address(self):
        self.update_pairing_links(*self.controller.snapshot())
        link = self.address.get()
        if not link:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(link)
        self.copy.configure(text="已复制")
        if self.copy_after:
            self.root.after_cancel(self.copy_after)
        self.copy_after = self.root.after(1200, self.reset_copy_label)

    def reset_copy_label(self):
        self.copy_after = None
        self.copy.configure(text="复制链接")

    def reset_pairing(self):
        if self.device_paired:
            self.controller.revoke()
            return
        try:
            self.controller.refresh_lan_code(save_lan_code)
        except OSError as error:
            messagebox.showerror(TITLE, f"无法保存新配对码，原配对码仍然有效。\n{error}", parent=self.root)

    def toggle_screen_share(self):
        self.controller.set_screen_share(not self.controller.screen_shared())

    def stop_screen_share(self):
        if self.relay:
            self.mode.set("lan")
            self.select_mode()
        else:
            self.controller.set_screen_share(False)

    def update_status(self):
        relay_state = self.relay.state if self.relay else None
        if self.relay:
            addresses = [self.relay.origin] if relay_state[0] == "online" else []
            self.addresses = addresses
            self.selected_address = next(iter(addresses), "")
        state, detail = self.controller.snapshot()
        sharing, viewing = self.controller.screen_status()
        snapshot = (state, detail, tuple(self.addresses), sharing, viewing, relay_state)
        if self.status_value != snapshot:
            self.status_value = snapshot
            status = {
                "connected": f"已连接 · {detail}",
                "away": "设备暂时离线，返回页面可重连",
                "ready": "等待配对 · 两台设备须在同一局域网",
                "locked": "配对尝试过多，请刷新配对码",
            }[state]
            if relay_state:
                if relay_state[0] != "online":
                    status = relay_state[1]
                elif state == "ready":
                    status = "公网已就绪 · 登录账号即可连接"
            elif not self.addresses and state == "ready":
                status = "未找到局域网地址，连上网络后点击「刷新地址」"
            style = {
                "connected": "Online.Status.TLabel",
                "locked": "Warning.Status.TLabel",
            }.get(state, "Status.TLabel")
            if relay_state and relay_state[0] == "error":
                style = "Warning.Status.TLabel"
            self.status.configure(text=status, style=style)
            self.update_pairing_links(state, detail)
            self.show_sharing_controls(state, detail, sharing, viewing)
            if self.tray:
                self.tray.set_sharing(sharing, stop_label="停止公网访问" if self.relay else "停止屏幕共享")
        self.root.after(200, self.update_status)

    def show_sharing_controls(self, state, detail, sharing, viewing):
        if self.relay:
            self.connection_title.configure(text="公网连接")
            self.pair_hint.configure(text=f"扫码后使用账号 {self.relay_config.username} 登录")
            self.code_label.pack_forget()
            self.code_row.pack_forget()
            self.share_action.pack_forget()
            self.share_label.configure(
                text="正在共享主屏幕 · 切换至局域网可停止公网访问" if viewing
                else "公网桌面共享已就绪" if sharing else "连接公网后自动开启桌面共享",
                style="Active.Share.TLabel" if sharing else "Share.TLabel",
            )
            return
        self.connection_title.configure(text="局域网连接")
        self.pair_hint.configure(text="手机连接同一网络后扫码，或打开下方链接")
        if not self.code_label.winfo_manager():
            self.code_label.pack(anchor="w")
            self.code_row.pack(fill="x", pady=(2, 0))
            self.share_action.pack(side="right")
        self.code.configure(text=" ".join(detail) if state == "ready" and self.addresses else "— — — — — —")
        self.device_paired = state in ("connected", "away")
        self.action.configure(text="断开设备" if self.device_paired else "刷新配对码")
        self.share_label.configure(
            text=("主屏幕正在共享" if viewing else "共享已开启 · 等待配对设备打开桌面")
            if sharing else "共享主屏幕 · 配对设备可操作并播放系统声音",
            style="Active.Share.TLabel" if sharing else "Share.TLabel",
        )
        self.share_action.configure(text="停止屏幕共享" if sharing else "开启屏幕共享",
                                    style="Stop.TButton" if sharing else "Share.TButton")

    def auto_check(self):
        self.check_update(automatic=True)
        self.root.after(6 * 60 * 60 * 1000, self.auto_check)

    def update_progress(self, text):
        self.update_status_text = text
        if self.tray:
            self.tray.update_status = text
        if self.available_release:
            self.install_button.configure(text=text or "下载并安装", state="disabled" if text else "normal")

    def check_update(self, release=None, *, automatic=False):
        if self.update_status_text:
            return
        self.update_progress("正在下载…" if release else "正在检查…")
        replies = SimpleQueue()

        def worker():
            try:
                if release:
                    updater.prepare(release, lambda value: replies.put(("progress", value)))
                    replies.put(("restart", None))
                else:
                    replies.put(("release", updater.check_release()))
            except Exception as error:
                replies.put(("error", str(error)))

        def finish():
            while not replies.empty():
                kind, value = replies.get()
                if kind == "progress":
                    self.update_progress(f"下载 {value}%")
                    continue
                if kind == "restart":
                    self.exit()
                    return
                self.update_progress("")
                if kind == "error":
                    if not automatic:
                        messagebox.showerror("更新失败", f"请检查网络和安装目录的写入权限。\n{value}", parent=self.root)
                elif value[0] > updater.VERSION:
                    self.available_release = value
                    self.footer_note.configure(text=f"发现新版 v{value[0]} · 安装后自动重启", style="Online.Status.TLabel")
                    self.install_button.pack(side="left", padx=(12, 0))
                    if not automatic and messagebox.askyesno("发现新版本", f"下载并安装 PhonePad v{value[0]}（{value[1] / 1024**2:.1f} MB）？\n"
                                           "安装时会断开当前连接并自动重启。", parent=self.root):
                        self.check_update(value)
                else:
                    self.available_release = None
                    self.install_button.pack_forget()
                    self.footer_note.configure(text="关闭窗口后在系统托盘运行", style="Status.TLabel")
                    if not automatic:
                        messagebox.showinfo("检查更新", f"PhonePad v{updater.VERSION} 已是最新版本。", parent=self.root)
                return
            self.root.after(100, finish)

        Thread(target=worker, name="PhonePad update", daemon=True).start()
        self.root.after(100, finish)

    def toggle_startup(self):
        try:
            set_startup(not startup_enabled())
        except OSError as error:
            messagebox.showerror(TITLE, f"无法保存自动启动设置。\n{error}", parent=self.root)

    def show(self):
        self.refresh_addresses()
        self.root.deiconify()
        self.root.lift()
        if self.tray:
            set_foreground(self.tray.window)

    def hide(self):
        if self.tray and (self.tray.available or self.tray.add()):
            self.root.withdraw()
        else:
            self.exit()

    def exit(self):
        if self.exiting:
            return
        self.exiting = True
        self.controller.revoke(closing=True)
        if self.relay:
            self.relay.close()
        if self.controller.text_focus:
            self.controller.text_focus.stop.set()
        if self.tray:
            self.tray.close()
        self.server.shutdown()
        self.server.server_close()
        self.root.destroy()


def main():
    if getattr(sys, "frozen", False) and "--apply-update" in sys.argv:
        try:
            updater.replace_and_restart(Path(sys.executable))
        except (OSError, ValueError) as error:
            messagebox.showerror("更新失败", f"请重新打开 PhonePad。\n{error}")
        return
    start_in_tray = "--tray" in sys.argv[1:]
    mutex = take_instance(show_existing=not start_in_tray)
    if not mutex:
        return
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except AttributeError:
        pass
    try:
        root = tk.Tk()
        root.withdraw()
        try:
            text_focus = WindowsTextFocus()
            try:
                lan_code = load_lan_code()
            except OSError as error:
                if not messagebox.askyesno(TITLE, f"无法读取局域网配对码。要重新生成吗？\n{error}", parent=root):
                    root.destroy()
                    return
                lan_code = None
            controller = Controller(WindowsMouse(), text_focus, lan_code=lan_code)
            if lan_code is None:
                save_lan_code(controller.lan_code)
            server = start_server(controller)
        except OSError as error:
            messagebox.showerror(TITLE, f"无法启动局域网服务。\n{error}", parent=root)
            root.destroy()
            return
        Thread(target=server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True).start()
        text_focus.start(lambda: controller.snapshot()[0] == "connected")
        desktop = Desktop(root, controller, server)
        if getattr(sys, "frozen", False) and "--updated" in sys.argv:
            Thread(target=updater.clean_helper, daemon=True).start()
        if not start_in_tray or not desktop.tray or not desktop.tray.available:
            root.deiconify()
        root.mainloop()
    finally:
        close_handle(mutex)


if __name__ == "__main__":
    main()
