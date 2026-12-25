import os
import shutil
import sqlite3
import subprocess
import sys
import time
import tkinter as tk
import winreg
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import wechat_agent as agent
import wechat_mobile as mobile
import wechat_reply


STATUS = {
    "pending": "待发送",
    "sending": "发送中",
    "submitted": "已提交",
    "sent": "已发送",
    "failed": "未发送",
    "review": "待核对",
    "canceled": "已取消",
}
REPEAT = {
    "仅一次": "once", "每分钟": "minutely", "每小时": "hourly", "每天": "daily",
    "每周": "weekly", "每月": "monthly", "Cron 表达式": "cron",
}
FREQUENCY = {agent.REPEAT[key]: label for label, key in REPEAT.items() if key in agent.REPEAT}


def operation_tip():
    return "后台执行，可继续使用其他应用。" if agent.background_enabled() else "前台兼容模式会占用键鼠。"


def weixin_path():
    candidates = []
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for key in (r"SOFTWARE\Tencent\Weixin", r"SOFTWARE\WOW6432Node\Tencent\Weixin"):
            try:
                with winreg.OpenKey(hive, key) as reg:
                    directory, _ = winreg.QueryValueEx(reg, "InstallPath")
                    candidates.append(Path(directory) / "Weixin.exe")
            except OSError:
                continue
    for variable in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        if variable in os.environ:
            candidates.append(Path(os.environ[variable]) / "Tencent" / "Weixin" / "Weixin.exe")
    return next((path for path in candidates if path.is_file()), None)


def format_time(timestamp):
    date = datetime.fromtimestamp(timestamp, agent.CHINA)
    weekday = "一二三四五六日"[date.weekday()]
    return f"{date:%Y-%m-%d} 周{weekday} {date:%H:%M}"


def install_background():
    if not getattr(sys, "frozen", False):
        raise RuntimeError("请从打包后的 EXE 启用后台定时。")
    source = Path(sys.executable).resolve()
    destination = agent.HOME / "微信定时助手.exe"
    agent.HOME.mkdir(parents=True, exist_ok=True)
    if source != destination:
        changed = (not destination.exists() or source.stat().st_size != destination.stat().st_size
                   or source.stat().st_mtime_ns != destination.stat().st_mtime_ns)
        if changed:
            staged = destination.with_suffix(f".{os.getpid()}.tmp")
            shutil.copy2(source, staged)
            os.replace(staged, destination)
    env = dict(os.environ, ORCA_WECHAT_RUNNER=str(destination))
    task_script = agent.RESOURCES / "wechat_scheduler.ps1"
    result = subprocess.run(
        [str(agent.POWERSHELL), "-NoProfile", "-NonInteractive", "-File", str(task_script)],
        env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=30,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "注册 Windows 计划任务失败。")


class App:
    def __init__(self, root):
        self.root = root
        root.title("微信定时助手 · 立即发送与定时任务 · 12.15")
        root.geometry("1050x680")
        root.minsize(955, 640)
        root.option_add("*Font", ("Microsoft YaHei UI", 10))
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.rows = {}
        self.connected = False
        self.checking = False
        self.testing = False
        self.running_job = False
        self.poll_login = None
        self.test_result = None
        self.phone = None
        self.phone_timer = None
        self.connection = tk.StringVar(value="检测微信中")
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.target = tk.StringVar()
        self.mention = tk.StringVar()
        self.mode = tk.StringVar(value="固定收件人")
        self.cycle = tk.BooleanVar()
        self.cron = tk.StringVar(value="0 9 * * 1-5")
        self.when = tk.StringVar(value="指定时间")
        self.time = tk.StringVar(value=(datetime.now(agent.CHINA) + timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M"))
        self.frequency = tk.StringVar(value="仅一次")
        self.feedback = tk.StringVar(value="请保持电脑版微信已登录，并让电脑处于可交互状态。")
        self.detail = tk.StringVar(value="选择一项任务查看详情。")
        self.build()
        for variable in (self.frequency, self.when, self.mode):
            variable.trace_add("write", self.update_fields)
        for variable in (self.time, self.cron, self.cycle, self.mention):
            variable.trace_add("write", self.preview)
        self.update_fields()
        self.refresh()
        self.enter()
        self.probe()

    def build(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TFrame", background="#f4f6f5")
        style.configure("TLabel", background="#f4f6f5", foreground="#1c2922")
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 22, "bold"))
        style.configure("Section.TLabel", font=("Microsoft YaHei UI", 13, "bold"))
        style.configure("Hint.TLabel", foreground="#43584a")
        style.configure("Action.TButton", background="#0f6545", foreground="white", padding=(12, 7))
        style.map("Action.TButton", background=[("active", "#147c56"), ("disabled", "#6a887a")])
        style.configure("TButton", padding=(9, 5))
        style.configure("TCheckbutton", background="#f4f6f5")
        style.configure("Treeview", rowheight=30)

        canvas = self.workspace = ttk.Frame(self.root, padding=24)
        canvas.pack(fill="both", expand=True)
        canvas.columnconfigure(2, weight=1)
        canvas.rowconfigure(2, weight=1)
        header = ttk.Frame(canvas)
        header.grid(row=0, column=0, columnspan=3, sticky="ew")
        ttk.Label(header, text="微信定时助手", style="Title.TLabel").pack(side="left")
        ttk.Button(header, text="登录与测试", command=self.show_login).pack(side="right")
        ttk.Button(header, text="手机端", command=self.show_login).pack(side="right", padx=8)
        ttk.Label(header, textvariable=self.connection, style="Hint.TLabel").pack(side="right", padx=14)
        ttk.Label(canvas, textvariable=self.feedback, style="Hint.TLabel", wraplength=710).grid(
            row=1, column=0, columnspan=3, sticky="w", pady=(6, 20))

        form = ttk.Frame(canvas, width=280)
        form.grid(row=2, column=0, sticky="nsew")
        form.columnconfigure(0, weight=1)
        heading = ttk.Frame(form)
        heading.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        ttk.Label(heading, text="新建任务", style="Section.TLabel").pack(side="left")
        ttk.Combobox(heading, textvariable=self.mode, values=("固定收件人", "按周轮换"),
                     width=13, state="readonly").pack(side="right")
        self.target_label = ttk.Label(form)
        self.target_label.grid(row=1, column=0, sticky="w", pady=(0, 4))
        recipient = ttk.Frame(form)
        recipient.grid(row=2, column=0, sticky="ew")
        self.verify_button = ttk.Button(recipient, text="核对会话", command=self.verify_chat)
        self.verify_button.pack(side="right", padx=(6, 0))
        ttk.Entry(recipient, textvariable=self.target, width=16).pack(side="left", fill="x", expand=True)
        self.member_label = ttk.Label(form)
        self.member_label.grid(row=3, column=0, sticky="w", pady=(10, 4))
        self.member_entry = ttk.Entry(form, textvariable=self.mention)
        self.member_entry.grid(row=4, column=0, sticky="ew")
        self.roster = tk.Text(form, width=31, height=3, wrap="none", relief="solid", borderwidth=1, padx=8, pady=4)
        self.roster.grid(row=4, column=0, sticky="ew")
        self.roster.bind("<<Modified>>", self.roster_changed)
        ttk.Label(form, text="消息内容").grid(row=5, column=0, sticky="w", pady=(10, 4))
        self.message = tk.Text(form, width=31, height=3, wrap="word", relief="solid", borderwidth=1,
                               highlightthickness=0, padx=8, pady=6)
        self.message.grid(row=6, column=0, sticky="ew")
        options = ttk.Frame(form)
        options.grid(row=7, column=0, sticky="ew", pady=(10, 4))
        options.columnconfigure(0, weight=1)
        self.time_label = ttk.Label(options)
        self.time_label.grid(row=0, column=0, sticky="w")
        self.repeat_label = ttk.Label(options, text="重复")
        self.repeat_label.grid(row=0, column=1, sticky="w")
        self.timing = ttk.Combobox(options, values=("指定时间", "尽快发送"), textvariable=self.when,
                                   state="readonly", width=13)
        self.timing.grid(row=1, column=0, sticky="ew", padx=(0, 8), pady=(4, 0))
        self.repeat_box = ttk.Combobox(options, values=tuple(REPEAT), textvariable=self.frequency,
                                      state="readonly", width=11)
        self.repeat_box.grid(row=1, column=1, sticky="ew", pady=(4, 0))
        self.loop_box = ttk.Checkbutton(options, text="循环名单", variable=self.cycle)
        self.loop_box.grid(row=1, column=1, sticky="w", pady=(4, 0))
        self.time_entry = ttk.Entry(form, textvariable=self.time)
        self.time_entry.grid(row=8, column=0, sticky="ew", pady=(5, 0))
        self.cron_entry = ttk.Entry(options, textvariable=self.cron, width=15)
        self.cron_entry.grid(row=1, column=0, sticky="ew", padx=(0, 8), pady=(4, 0))
        self.cron_help = ttk.Label(form, text="周日填 0 或 7，周一至周五填 1-5", style="Hint.TLabel")
        self.cron_help.grid(row=8, column=0, sticky="w", pady=(5, 0))
        send_actions = ttk.Frame(form)
        send_actions.grid(row=10, column=0, sticky="ew", pady=(14, 0))
        self.send_button = ttk.Button(send_actions, text="立即发送", style="Action.TButton", command=self.send_new)
        self.send_button.pack(side="left", fill="x", expand=True)
        self.create_button = ttk.Button(send_actions, text="添加定时任务", command=self.submit)
        self.create_button.pack(side="left", fill="x", expand=True, padx=(8, 0))

        ttk.Separator(canvas, orient="vertical").grid(row=2, column=1, sticky="ns", padx=22)
        panel = ttk.Frame(canvas)
        panel.grid(row=2, column=2, sticky="nsew")
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(3, weight=1)
        preview_header = ttk.Frame(panel)
        preview_header.grid(row=0, column=0, sticky="ew")
        ttk.Label(preview_header, text="新任务预览 · 北京时间", style="Section.TLabel").pack(side="left")
        self.now_button = ttk.Button(preview_header, text="设为尽快执行", command=self.choose_now)
        self.now_button.pack(side="right")
        self.upcoming = tk.Listbox(panel, height=3, relief="flat", bg="#e3efe9", fg="#13472f",
                                   highlightthickness=0, exportselection=False)
        self.upcoming.grid(row=1, column=0, sticky="ew", pady=(8, 16))
        self.upcoming.bind("<ButtonRelease-1>", self.preview_clicked)
        upcoming_scroll = ttk.Scrollbar(panel, command=self.upcoming.yview)
        upcoming_scroll.grid(row=1, column=1, sticky="ns", pady=(8, 16))
        self.upcoming.configure(yscrollcommand=upcoming_scroll.set)
        ttk.Label(panel, text="任务记录", style="Section.TLabel").grid(row=2, column=0, sticky="w", pady=(0, 8))
        self.tree = ttk.Treeview(panel, columns=("target", "mention", "due", "status"), height=6,
                                 show="headings", selectmode="browse")
        for key, title, width in (("target", "会话", 126), ("mention", "@ 群成员", 108),
                                  ("due", "发送时间", 145), ("status", "状态", 72)):
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, minwidth=width - 20, stretch=(key == "target"))
        self.tree.grid(row=3, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(panel, orient="vertical", command=self.tree.yview)
        scroll.grid(row=3, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.bind("<<TreeviewSelect>>", lambda _event: self.show_detail())
        ttk.Label(panel, textvariable=self.detail, style="Hint.TLabel", wraplength=415).grid(
            row=4, column=0, sticky="w", pady=(10, 7))
        actions = ttk.Frame(panel)
        actions.grid(row=5, column=0, sticky="w")
        ttk.Button(actions, text="取消选中任务", command=self.cancel).pack(side="left")
        self.cancel_all = ttk.Button(actions, text="取消整组轮换", command=self.cancel_roster)
        self.cancel_all.pack(side="left", padx=(8, 0))
        ttk.Button(actions, text="检查微信", command=self.probe).pack(side="left", padx=(8, 0))
        self.retry = ttk.Button(actions, text="立即发送选中项", style="Action.TButton", command=self.run_selected)
        self.retry.pack(side="left", padx=(8, 0))
        self.build_login()

    def build_login(self):
        self.login_page = ttk.Frame(self.root, padding=28)
        page = self.login_page
        ttk.Label(page, text="微信定时助手", style="Title.TLabel").pack(anchor="w")
        card = ttk.Frame(page)
        card.place(relx=.02, rely=.53, anchor="w", relwidth=.55)
        self.build_phone(page)
        ttk.Label(card, text="1   登录电脑版微信", style="Section.TLabel").pack(anchor="w")
        ttk.Label(card, text="已登录可直接管理任务。需要登录时，在微信官方窗口扫码或用手机确认。",
                  style="Hint.TLabel", wraplength=510).pack(anchor="w", pady=(8, 14))
        login_actions = ttk.Frame(card)
        login_actions.pack(fill="x")
        self.open_button = ttk.Button(login_actions, text="跳转微信登录 / 扫码", command=self.open_weixin)
        self.open_button.pack(side="left")
        self.check_button = ttk.Button(login_actions, text="重新检测", command=self.probe)
        self.check_button.pack(side="left", padx=8)
        self.login_status = tk.StringVar()
        ttk.Label(card, textvariable=self.login_status, wraplength=530, foreground="#0f6545").pack(
            anchor="w", pady=(10, 16))
        ttk.Separator(card).pack(fill="x", pady=(0, 18))
        ttk.Label(card, text="2   验证消息发送", style="Section.TLabel").pack(anchor="w")
        ttk.Label(card, text=f"向自己的「{agent.TEST_TARGET}」发送一条「{agent.TEST_TEXT}」。",
                  style="Hint.TLabel", wraplength=510).pack(anchor="w", pady=(8, 12))
        tests = ttk.Frame(card)
        tests.pack(fill="x")
        self.check_self = ttk.Button(tests, text="仅核对会话", command=self.check_self_chat)
        self.check_self.pack(side="left", padx=(0, 8))
        self.test_button = ttk.Button(tests, text="发送一条测试消息", command=self.start_test)
        self.test_button.pack(side="left")
        self.verify_test = ttk.Button(tests, text="仅复核上次测试", command=lambda: self.start_test(True))
        self.verify_test.pack(side="left", padx=8)
        self.verify_test.state(["disabled"])
        self.test_status = tk.StringVar(value="默认后台执行，请保持微信已登录。")
        ttk.Label(card, textvariable=self.test_status, wraplength=530).pack(anchor="w", pady=(10, 22))
        self.enter_button = ttk.Button(card, text="3   进入任务管理", style="Action.TButton", command=self.enter)
        self.enter_button.pack(fill="x")

    def build_phone(self, page):
        panel = ttk.Frame(page)
        panel.place(relx=.79, rely=.53, anchor="center", relwidth=.40)
        ttk.Label(panel, text="手机端 · 扫码配对", style="Section.TLabel").pack()
        ttk.Label(panel, text="手机和电脑连接同一个可信局域网。\n用手机系统相机扫码，在浏览器里管理任务。",
                  justify="center", style="Hint.TLabel").pack(pady=(8, 12))
        self.ip = ttk.Combobox(panel, state="readonly", width=25)
        self.ip.pack()
        self.qr = tk.Canvas(panel, width=224, height=224, highlightthickness=0, bg="white")
        self.qr.pack(pady=9)
        self.mobile_status = tk.StringVar()
        ttk.Label(panel, textvariable=self.mobile_status, wraplength=335, justify="center",
                  foreground="#0f6545").pack()
        actions = ttk.Frame(panel)
        actions.pack(pady=10)
        self.pair_button = ttk.Button(actions, text="生成配对码", command=self.start_phone, style="Action.TButton")
        self.pair_button.pack(side="left")
        self.stop_button = ttk.Button(actions, text="断开", command=self.stop_phone)
        self.stop_button.pack(side="left", padx=(8, 0))
        ttk.Label(panel, text="扫码后可操作定时任务，请勿分享二维码。\n登录个人微信请使用左侧的官方窗口。",
                  justify="center", style="Hint.TLabel").pack()
        self.stop_phone()

    @staticmethod
    def launch_from_phone():
        code, detail = agent.run_desktop_script(agent.VISION_SCRIPT, {"mode": "open"})
        if code == 0:
            return detail
        if code != 6:
            raise ValueError(detail)
        path = weixin_path()
        if not path:
            raise ValueError("请在电脑的助手中点击「跳转微信登录」并选择 Weixin.exe。")
        os.startfile(path)
        return "请在电脑上查看微信官方窗口，用手机微信扫码或确认。"

    def start_phone(self):
        selected = self.ip.get()
        self.stop_phone()
        if not selected or selected not in self.ip.cget("values"):
            self.mobile_status.set("请选择和手机在同一网段的地址，然后再生成。")
            return
        self.ip.set(selected)
        try:
            self.phone = mobile.Controller(selected, self.create_job, self.launch_from_phone,
                                           replies=self.replies, ensure_worker=install_background)
        except (OSError, ValueError) as exc:
            self.mobile_status.set(f"无法开启手机连接。{exc}")
            return
        self.ip.state(["disabled"])
        self.stop_button.state(["!disabled"])
        self.pair_button.configure(text="刷新配对码")
        qr = self.phone.qr
        self.qr.delete("all")
        size = qr.symbol_size()[0]
        zoom = 224 // size
        offset = (224 - size * zoom) // 2
        for y, row in enumerate(qr.matrix_iter()):
            for x, black in enumerate(row):
                if black:
                    left, top = offset + x * zoom, offset + y * zoom
                    self.qr.create_rectangle(left, top, left+zoom, top+zoom, fill="#102e28", outline="")
        self.phone_tick()

    def phone_tick(self):
        self.phone_timer = None
        left = int(self.phone.expiry - time.monotonic())
        if left <= 0:
            self.stop_phone()
            self.mobile_status.set("连接已结束，需要时可重新生成配对码。")
            return
        if self.phone.peer:
            self.qr.delete("all")
            self.qr.create_text(112, 112, text=f"手机已连接\n{self.phone.peer}", justify="center",
                                font=("Microsoft YaHei UI", 14, "bold"), fill="#0f6545")
            self.pair_button.state(["disabled"])
            self.mobile_status.set(f"剩余 {left // 60} 分钟 · 关闭助手将断开手机")
        else:
            self.mobile_status.set(f"一次配对有效 · {left // 60}:{left % 60:02d} 后失效")
        self.phone_timer = self.root.after(1000, self.phone_tick)

    def stop_phone(self):
        if self.phone_timer is not None:
            self.root.after_cancel(self.phone_timer)
            self.phone_timer = None
        if self.phone:
            self.phone.close()
            self.phone = None
        self.qr.delete("all")
        self.qr.create_text(112, 112, text="点击下方按钮\n生成手机端二维码", justify="center",
                            font=("Microsoft YaHei UI", 12), fill="#43584a")
        self.pair_button.state(["!disabled"])
        self.pair_button.configure(text="生成配对码")
        self.stop_button.state(["disabled"])
        self.ip.state(["!disabled", "readonly"])
        ips = mobile.addresses()
        self.ip.configure(values=ips)
        self.ip.set(ips[0] if ips else "")
        self.mobile_status.set("选择与手机同网段的地址" if ips else "请连接局域网，再点击生成配对码。")

    def show_login(self):
        self.workspace.pack_forget()
        self.login_page.pack(fill="both", expand=True)
        if not self.test_result:
            last = next((row for row in sorted(self.rows.values(), key=lambda r: -r["id"])
                         if row["target"] == agent.TEST_TARGET and row["message"] == agent.TEST_TEXT
                         and row["status"] in ("sent", "submitted", "review", "sending", "failed")), None)
            if last:
                self.test_status.set(f"上次测试 {format_time(last['due'])} · {STATUS[last['status']]}。"
                                     "再次测试会另发一条消息。")
                if last["status"] == "submitted" and 0 <= datetime.now().timestamp() - last["due"] < agent.GRACE_SECONDS:
                    self.test_result = "submitted"
                    self.test_status.set("上次测试已提交。请打开文件传输助手，点击「仅复核上次测试」。")
        self.probe()

    def enter(self):
        if self.poll_login is not None:
            self.root.after_cancel(self.poll_login)
            self.poll_login = None
        self.login_page.pack_forget()
        self.workspace.pack(fill="both", expand=True)
        self.refresh(reschedule=False)

    def open_weixin(self):
        if self.checking:
            return
        self.checking = True
        self.open_button.state(["disabled"])
        self.test_button.state(["disabled"])
        self.verify_test.state(["disabled"])
        self.login_status.set("正在查找已打开的微信窗口…")
        self.watch(self.pool.submit(agent.run_desktop_script, agent.VISION_SCRIPT, {"mode":"open"}), self.opened)

    def opened(self, task):
        self.checking = False
        self.open_button.state(["!disabled"])
        code, detail = task.result()
        if code != 6:
            self.login_status.set(detail)
            self.schedule_probe()
            return
        path = weixin_path()
        if not path:
            chosen = filedialog.askopenfilename(title="选择电脑版微信 Weixin.exe",
                                                filetypes=[("电脑版微信", "Weixin.exe")])
            if not chosen:
                return
            path = Path(chosen)
        try:
            os.startfile(path)
        except OSError as error:
            self.login_status.set(f"无法打开微信。{error}")
            return
        self.connected = False
        self.login_status.set("等待微信登录…请在微信窗口完成扫码或确认。")
        self.connection.set("等待登录")
        self.test_button.state(["disabled"])
        self.schedule_probe()

    def schedule_probe(self):
        if self.poll_login is not None:
            self.root.after_cancel(self.poll_login)
        self.poll_login = self.root.after(4000, self.probe)

    def check_self_chat(self):
        if self.checking or self.testing or not self.connected:
            return
        self.testing = True
        for button in (self.check_self, self.test_button, self.verify_test, self.enter_button,
                       self.open_button, self.check_button):
            button.state(["disabled"])
        self.test_status.set("正在核对文件传输助手，不会发送消息。")
        def checked(task):
            self.testing = False
            try:
                code, detail = task.result()
            except Exception:
                code, detail = 3, "暂时无法检查会话，请重试。"
            self.test_status.set((detail if code else "已核对「文件传输助手」会话标题。") + " 本次未发送消息。")
            for button in (self.check_self, self.enter_button, self.open_button, self.check_button):
                button.state(["!disabled"])
            if self.test_result == "submitted":
                self.verify_test.state(["!disabled"])
            elif self.test_result not in ("sent", "review"):
                self.test_button.state(["!disabled"])
            self.root.lift()
        self.watch(self.pool.submit(agent.check_chat, agent.TEST_TARGET), checked)

    def start_test(self, verify=False):
        if self.testing or not self.connected or self.test_result in ("review", "sent"):
            return
        if verify != (self.test_result == "submitted"):
            return
        self.testing = True
        for button in (self.check_self, self.test_button, self.verify_test, self.enter_button, self.open_button, self.check_button):
            button.state(["disabled"])
        self.test_status.set("正在核对现有消息，不会重发。" if verify else
                             "正在核对文件传输助手、填写消息并检查发送结果。")
        self.watch(self.pool.submit(agent.verify_self if verify else agent.test_self), self.tested)

    def tested(self, task):
        self.testing = False
        try:
            status, detail = task.result()
        except Exception as error:
            status, detail = "review", f"测试中断，请在微信里核对。{error}"
        self.test_result = status
        self.test_status.set(f"{STATUS[status]} · {detail}")
        for button in (self.check_self, self.enter_button, self.open_button, self.check_button):
            button.state(["!disabled"])
        if status == "failed":
            self.test_button.state(["!disabled"])
        if status == "submitted":
            self.verify_test.state(["!disabled"])
        self.refresh(reschedule=False)
        self.root.lift()

    def preview_clicked(self, event):
        if self.upcoming.get(0).startswith("发送时间已过"):
            self.choose_now()

    def choose_now(self):
        self.when.set("尽快发送")
        self.feedback.set("直接发送请点「立即发送」。添加到定时队列后，后台每分钟检查一次。")

    def update_fields(self, *_):
        rotating = self.mode.get() == "按周轮换"
        cron = not rotating and self.frequency.get() == "Cron 表达式"
        self.target_label.configure(text="群聊全名" if rotating else "聊天标题（备注或昵称，非微信号）")
        self.member_label.configure(text="按周 @ 群成员（每行一个群昵称）" if rotating else "@ 群成员（选填一位群昵称）")
        self.time_label.configure(text="分 时 日 月 周" if cron else "首次发送（北京时间）")
        soon = self.when.get() == "尽快发送" and not cron
        self.now_button.state(["disabled"] if cron else ["!disabled"])
        self.send_button.state(["disabled"] if rotating or self.running_job else ["!disabled"])
        self.create_button.configure(text=("开始轮换" if rotating else "加入队列")
                                     if soon else ("添加轮换任务" if rotating else "添加定时任务"))
        for widget, visible in ((self.roster, rotating), (self.member_entry, not rotating),
                                (self.repeat_box, not rotating), (self.repeat_label, not rotating),
                                (self.loop_box, rotating), (self.timing, not cron), (self.time_entry, not cron),
                                (self.cron_entry, cron), (self.cron_help, cron)):
            if visible:
                widget.grid()
            else:
                widget.grid_remove()
        self.time_entry.configure(state="disabled" if self.when.get() == "尽快发送" else "normal")
        self.preview()

    def roster_changed(self, _event):
        if self.roster.edit_modified():
            self.roster.edit_modified(False)
            self.preview()

    def schedule(self):
        rotating = self.mode.get() == "按周轮换"
        return {
            "time": "now" if self.when.get() == "尽快发送" else self.time.get().strip(),
            "repeat": "once" if rotating else REPEAT[self.frequency.get()],
            "mention": "" if rotating else agent.normalize_mention(self.mention.get()),
            "rotation": self.roster.get("1.0", "end-1c").splitlines() if rotating else None,
            "cycle": rotating and self.cycle.get(),
            "cron": self.cron.get().strip(),
        }

    def preview(self, *_):
        try:
            config = self.schedule()
            due, interval, expression = agent.schedule_start(config["time"], config["repeat"], config["cron"])
            if config["rotation"] is not None:
                slots = agent.weekly_slots(due, config["rotation"])
                if config["cycle"]:
                    slots.append((due + len(slots) * agent.REPEAT["weekly"], slots[0][1] + "（下一轮）"))
            else:
                slots = [(due, config["mention"])]
                while len(slots) < 3 and (interval or expression):
                    due = agent.next_due(due, interval, expression, due)
                    slots.append((due, config["mention"]))
            lines = [format_time(at) + (f"    @{name}" if name else "") for at, name in slots]
            if config["time"] == "now" and config["repeat"] != "cron":
                lines[0] = "尽快发送 · " + lines[0]
        except (ValueError, OverflowError, OSError) as error:
            lines = [str(error)]
        if list(self.upcoming.get(0, "end")) != lines:
            self.upcoming.delete(0, "end")
            self.upcoming.insert("end", *lines)

    def refresh(self, reschedule=True):
        self.preview()
        try:
            with closing(agent.database()) as conn:
                rows = conn.execute("""
                    SELECT * FROM jobs ORDER BY status IN ('pending','sending') DESC,
                    CASE WHEN status IN ('pending','sending') THEN due END, id DESC
                """).fetchall()
            self.rows = {str(row["id"]): row for row in rows}
            for row_id in self.tree.get_children():
                if row_id not in self.rows:
                    self.tree.delete(row_id)
            for index, (row_id, row) in enumerate(self.rows.items()):
                due = datetime.fromtimestamp(row["due"], agent.CHINA).strftime("%Y-%m-%d %H:%M")
                values = (row["target"], row["mention"], due, STATUS[row["status"]])
                if self.tree.exists(row_id):
                    self.tree.item(row_id, values=values)
                    self.tree.move(row_id, "", index)
                else:
                    self.tree.insert("", index, iid=row_id, values=values)
            self.show_detail()
        except sqlite3.Error:
            self.feedback.set("暂时无法读取任务队列。")
        if reschedule:
            self.root.after(3000, self.refresh)

    def show_detail(self):
        chosen = self.tree.selection()
        row = self.rows.get(chosen[0]) if chosen else None
        due_now = row and row["status"] == "pending" and row["due"] <= time.time()
        self.retry.state(["!disabled"] if agent.can_send_now(row) and not self.running_job else ["disabled"])
        self.cancel_all.state(["!disabled"] if row and row["rotation_id"] else ["disabled"])
        if row:
            if row["rotation_id"]:
                interval = row["repeat_seconds"] // agent.REPEAT["weekly"]
                rule = f"轮换 #{row['rotation_id']} · " + (f"每 {interval} 周一次" if interval else "一轮")
            elif row["cron"]:
                rule = f"Cron {row['cron']}"
            else:
                rule = FREQUENCY[row["repeat_seconds"]]
            summary = f"#{row['id']} · {rule}"
            if due_now:
                deadline = datetime.fromtimestamp(row["due"] + agent.GRACE_SECONDS, agent.CHINA)
                summary += f" · {deadline:%H:%M} 前重试"
            if row["mention"]:
                summary += f" · @{row['mention']}"
            preview = row["message"][:42] + ("…" if len(row["message"]) > 42 else "")
            self.detail.set(f"{summary} · {preview}\n{row['last_result']}".rstrip())
        else:
            self.detail.set("选择一项任务查看详情。")

    def verify_chat(self):
        target = self.target.get().strip()
        if not agent.valid_target(target):
            self.feedback.set("无备注时填微信聊天顶部的完整昵称，有备注时填备注，群聊填全名。")
            return
        self.verify_button.state(["disabled"])
        self.feedback.set(f"正在打开并核对「{target}」，不会发送消息。")
        group = self.mode.get() == "按周轮换" or bool(self.mention.get().strip())
        def finished(task):
            self.verify_button.state(["!disabled"])
            try:
                code, detail = task.result()
            except Exception as error:
                code, detail = 3, str(error)
            self.feedback.set(f"「{target}」会话标题已核对，未发送消息。" if not code else detail)
            self.root.lift()
        self.watch(self.pool.submit(agent.check_chat, target, group), finished)

    def submit(self):
        if self.running_job:
            return
        target = self.target.get().strip()
        content = self.message.get("1.0", "end-1c")
        try:
            if not agent.valid_target(target):
                raise ValueError("请填写聊天顶部显示的完整昵称、备注或群聊全名。")
            if not agent.valid_target(content):
                raise ValueError("请输入一行非空的消息内容。")
            config = self.schedule()
            due, _, _ = agent.schedule_start(config["time"], config["repeat"], config["cron"])
            if config["rotation"] is not None:
                agent.weekly_slots(due, config["rotation"])
        except ValueError as error:
            self.feedback.set(str(error))
            return
        self.create_button.state(["disabled"])
        self.send_button.state(["disabled"])
        self.feedback.set("正在准备后台定时…")
        self.watch(self.pool.submit(self.create_job, target, content, config), self.created)

    @staticmethod
    def update_worker():
        with closing(agent.database()), agent.worker_lock() as acquired:
            if not acquired:
                raise ValueError("后台任务正在执行，请稍后重试。")
            install_background()
        return "已更新本机后台程序，原计划保持不变。"

    @staticmethod
    def replies(data):
        return wechat_reply.manage(data, install_background)

    @staticmethod
    def ensure_worker():
        install_background()

    @staticmethod
    def create_job(target, content, config):
        install_background()
        with closing(agent.database()) as conn:
            return agent.add_jobs(conn, target, content, **config)

    def created(self, task):
        self.create_button.state(["!disabled"])
        self.update_fields()
        try:
            ids = task.result()
        except Exception as error:
            messagebox.showerror("未创建任务", str(error), parent=self.root)
            self.feedback.set("未创建任务。")
            return
        self.message.delete("1.0", "end")
        self.mention.set("")
        label = f"轮换 #{ids[0]} 的 {len(ids)} 个任务" if len(ids) > 1 else f"任务 #{ids[0]}"
        self.feedback.set(f"{label}已加入队列。后台每分钟检查一次。")
        self.refresh(reschedule=False)
        self.tree.selection_set(str(ids[0]))
        self.tree.see(str(ids[0]))
        if self.rows[str(ids[0])]["due"] <= time.time() and getattr(sys, "frozen", False):
            def check_first():
                with closing(agent.database()) as conn:
                    agent.run(conn, only_id=ids[0])
            self.watch(self.pool.submit(check_first), lambda _: self.refresh(reschedule=False))

    def send_new(self):
        if self.running_job or self.mode.get() == "按周轮换":
            return
        try:
            fields = agent.immediate_fields(self.target.get(), self.message.get("1.0", "end-1c"),
                                            self.mention.get())
        except ValueError as error:
            self.feedback.set(str(error))
            return
        self.confirm_now(*fields)

    def run_selected(self):
        selected = self.tree.selection()
        if not selected or self.running_job:
            return
        key = selected[0]
        row = self.rows.get(key)
        if not agent.can_send_now(row):
            return
        self.confirm_now(row["target"], row["message"], row["mention"], row)

    def confirm_now(self, target, message, mention, row=None):
        if self.running_job:
            return
        job_id = row["id"] if row else None
        note = "只发送一次，不创建定时任务。"
        if row:
            note = f"使用原任务 #{job_id}，原定时间为 {format_time(row['due'])}。"
            if row["status"] == "pending":
                note += "确认后替换原计划，即使本次失败也不会自动补发。"
        body = (f"发给「{target}」" + (f"  @{mention}" if mention else "") +
                f"\n\n{message}\n\n{note}\n{operation_tip()}")
        if not messagebox.askokcancel("确认立即发送", body, parent=self.root):
            return
        self.running_job = True
        for button in (self.retry, self.send_button, self.create_button, self.verify_button):
            button.state(["disabled"])
        self.feedback.set(f"正在核对「{target}」并发送。")
        def finished(task):
            self.running_job = False
            self.create_button.state(["!disabled"])
            self.verify_button.state(["!disabled"])
            self.update_fields()
            self.refresh(reschedule=False)
            try:
                result = task.result()
            except (ValueError, RuntimeError) as error:
                self.feedback.set(str(error))
                return
            except Exception:
                self.feedback.set("无法确认操作结果，请查看任务记录和微信会话。")
                return
            key = str(result["id"])
            if self.tree.exists(key):
                self.tree.selection_set(key)
                self.tree.see(key)
            if (result["status"] != "failed" and self.message.get("1.0", "end-1c") == message
                    and self.target.get().strip() == target and self.mention.get().strip().removeprefix("@") == mention):
                self.message.delete("1.0", "end")
            self.feedback.set(f"任务 #{key} · {STATUS[result['status']]} · {result['info']}")
            self.root.lift()
        self.watch(self.pool.submit(agent.send_now, target=target, message=message,
                                    mention=mention, job_id=job_id), finished)

    def cancel(self):
        chosen = self.tree.selection()
        if not chosen:
            self.feedback.set("请先选中一项待发送任务。")
            return
        with closing(agent.database()) as conn:
            changed = agent.cancel_job(conn, int(chosen[0]))
        self.feedback.set("已取消任务。" if changed else "这项任务已经开始处理或结束。")
        self.refresh(reschedule=False)

    def cancel_roster(self):
        chosen = self.tree.selection()
        if not chosen:
            return
        rotation_id = self.rows[chosen[0]]["rotation_id"]
        if rotation_id is None:
            return
        with closing(agent.database()) as conn:
            count = agent.cancel_rotation(conn, rotation_id)
        self.feedback.set(f"已取消轮换 #{rotation_id} 的 {count} 项待发送任务。")
        self.refresh(reschedule=False)

    def probe(self):
        if self.poll_login is not None:
            self.root.after_cancel(self.poll_login)
            self.poll_login = None
        if self.checking or self.testing:
            return
        self.checking = True
        self.test_button.state(["disabled"])
        self.check_self.state(["disabled"])
        self.verify_test.state(["disabled"])
        self.check_button.state(["disabled"])
        self.open_button.state(["disabled"])
        if not self.login_status.get():
            self.login_status.set("正在检查微信窗口…")
        if self.workspace.winfo_manager():
            self.feedback.set("正在检查微信窗口…")
        self.watch(self.pool.submit(agent.desktop, {"mode": "probe"}), self.probed)

    def probed(self, task):
        self.checking = False
        self.check_button.state(["!disabled"])
        self.open_button.state(["!disabled"])
        try:
            code, detail = task.result()
        except Exception:
            code, detail = 2, "无法检查微信窗口。"
        self.connected = code == 0
        if self.connected:
            self.check_self.state(["!disabled"])
        self.open_button.configure(text="手动打开微信" if self.connected else "跳转微信登录 / 扫码")
        self.connection.set("微信运行中" if self.connected else "微信未就绪")
        self.login_status.set(detail)
        self.feedback.set(self.login_status.get())
        if self.connected and self.test_result not in ("sent", "review", "submitted"):
            self.test_button.state(["!disabled"])
        if self.connected and self.test_result == "submitted":
            self.verify_test.state(["!disabled"])

    def watch(self, task, finished):
        if task.done():
            finished(task)
        else:
            self.root.after(150, self.watch, task, finished)

    def close(self):
        if self.phone:
            self.phone.close()
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.root.destroy()


def main():
    if sys.argv[1:] == ["--run-agent"]:
        with closing(agent.database()) as conn:
            agent.run(conn)
            wechat_reply.poll(conn)
    elif sys.argv[1:] == ["--install-background"]:
        install_background()
    elif sys.argv[1:] == ["--test-self"]:
        status, _ = agent.test_self()
        return 0 if status == "sent" else 1
    elif sys.argv[1:] == ["--verify-self"]:
        status, _ = agent.verify_self()
        return 0 if status == "sent" else 1
    else:
        if "--classic" not in sys.argv:
            try:
                from desktop_ui import launch
                launch(App)
                return
            except Exception as error:
                # Keep the original native client available when WebView2 cannot initialize.
                sys.stderr and print(type(error).__name__, str(error), file=sys.stderr)
        root = tk.Tk()
        App(root)
        root.mainloop()


if __name__ == "__main__":
    sys.exit(main())
