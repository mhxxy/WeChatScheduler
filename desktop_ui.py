"""Local WebView2 interface. Only explicitly listed operations cross the UI boundary."""
import base64
import filecmp
import io
import os
import subprocess
import sys
from contextlib import closing
from datetime import datetime, timedelta
import threading
import time

import wechat_agent as agent
import wechat_mobile as mobile
from wechat_instant import Tickets
from wechat_web import Channel
from wechat_resident import MainTray, Resident


def worker_version():
    """Report the installed worker copy without starting it or changing its schedule."""
    if not getattr(sys, "frozen", False):
        return "开发环境"
    worker = agent.HOME / "微信定时助手.exe"
    try:
        if not worker.is_file():
            return "尚未安装后台副本"
        if filecmp.cmp(sys.executable, worker, shallow=False):
            return "后台副本与当前版本一致"
        return "后台副本与当前版本不同，已有定时任务仍使用另一版本"
    except OSError:
        return "暂时无法读取后台副本版本"


def phone_rule(local, remote, remove=False):
    """Only available from the local desktop after confirmation and a Windows UAC prompt."""
    if not getattr(sys, "frozen", False) or local not in mobile.addresses():
        raise ValueError("请使用新版 EXE 并选择正在连接的本机网卡。")
    if not remove:
        source = mobile.phone_route(remote)
        if source != local:
            raise ValueError("请断开旧配对，将电脑网卡切换到 " + source + " 后重试。")
        phone = remote
    program = sys.executable.replace("'", "''")
    rule = "OrcaWeChatPair-" + local
    command = ("$ErrorActionPreference='Stop';try{"
               f"Get-NetFirewallRule -Name '{rule}' -ErrorAction SilentlyContinue | Remove-NetFirewallRule;")
    if not remove:
        command += (f"New-NetFirewallRule -Name '{rule}' -DisplayName 'Orca WeChat Pair {local}' "
                    f"-Direction Inbound -Action Allow -Program '{program}' -Protocol TCP "
                    f"-LocalPort {mobile.LAN_PORT} -LocalAddress '{local}' -RemoteAddress '{phone}' "
                    "-EdgeTraversalPolicy Block | Out-Null;")
    command += "exit 0}catch{exit 1}"
    # Use the OS elevation dialog only for this command, never elevate the webview or the HTTP server.
    runner = ("$ErrorActionPreference='Stop';$line=[Console]::ReadToEnd();"
              "$p=Start-Process -FilePath (Join-Path $PSHOME 'powershell.exe') -Verb RunAs "
              "-WindowStyle Hidden -ArgumentList ('-NoProfile -NonInteractive -Command ' + "
              "[char]34 + $line + [char]34) -PassThru -Wait; exit $p.ExitCode")
    result = subprocess.run([str(agent.POWERSHELL), "-NoProfile", "-NonInteractive", "-Command",
                             "[Console]::InputEncoding=[Text.UTF8Encoding]::new($false);" + runner],
                            input=command, encoding="utf-8", capture_output=True,
                            creationflags=subprocess.CREATE_NO_WINDOW, timeout=90)
    if result.returncode:
        raise ValueError("Windows 未批准或未完成更改，请检查管理员授权。")
    return "已移除此网卡的手机放行规则。" if remove else "仅已允许指定手机访问本程序，请重新扫码。"


class Desktop:
    def __init__(self, callbacks):
        self._callbacks = callbacks
        self._lock = threading.Lock()
        self._phone_lock = threading.RLock()
        self._phone = None
        self._timer = None
        self._closed = False
        self._window = None
        self._resident = Resident()
        self._main_tray = MainTray()
        self._tickets = Tickets()
        self._web = Channel()
        self._assistant_icon = None

    def _hide_assistant(self):
        # Executed only by an explicit click on the local WebView2 desktop.
        if self._web.request("status", {})["state"] != "ready":
            raise ValueError("请先登录独立收发。")
        native = getattr(self._window, "native", None)
        if not native:
            raise ValueError("当前桌面环境不支持收起助手，仍可最小化。")
        from System import Action
        from System.Drawing import Icon
        from System.Windows.Forms import ContextMenuStrip, FormWindowState, NotifyIcon, ToolStripMenuItem

        def park():
            if self._assistant_icon is None:
                tray = NotifyIcon()
                tray.Text = "微信定时助手 · 双击打开"
                tray.Icon = Icon.ExtractAssociatedIcon(sys.executable) or native.Icon
                if not tray.Icon:
                    tray.Dispose()
                    return

                def reveal(sender, event):
                    if not native.IsDisposed:
                        native.Show()
                        if native.WindowState == FormWindowState.Minimized:
                            native.WindowState = FormWindowState.Normal
                        native.Activate()
                        tray.Visible = False

                menu = ContextMenuStrip()
                show_item = ToolStripMenuItem("打开微信定时助手")
                show_item.Click += reveal
                menu.Items.Add(show_item)
                tray.ContextMenuStrip = menu
                tray.DoubleClick += reveal
                self._assistant_icon = tray
            self._assistant_icon.Visible = True
            if self._assistant_icon.Visible:
                native.Hide()

        native.Invoke(Action(park))
        if not self._assistant_icon:
            raise ValueError("无法建立托盘图标，助手仍在桌面。")
        return True

    def _stop(self):
        with self._phone_lock:
            if self._timer:
                self._timer.cancel()
                self._timer = None
            if self._phone:
                self._phone.close()
                self._phone = None

    def _expire(self):
        with self._phone_lock:
            if not self._phone:
                return
            ttl = self._phone.expiry - time.monotonic()
            if ttl <= 0:
                self._stop()
            else:
                self._timer = threading.Timer(ttl, self._expire)
                self._timer.daemon = True
                self._timer.start()

    def _close(self):
        self._closed = True
        self._stop()
        self._web.close()
        if self._assistant_icon is not None:
            self._assistant_icon.Dispose()
            self._assistant_icon = None
        try:
            self._main_tray.restore()
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            # The event handler and finally block both try to release our button.
            # An unavailable shell on shutdown must not launch a second GUI.
            pass

    def _phone_status(self, action, data):
        with self._phone_lock:
            if action in ("pair", "disconnect"):
                self._stop()
            if action == "pair":
                ip = data["ip"]
                if ip not in mobile.addresses():
                    raise ValueError("请选择手机所在局域网对应的地址。")
                self._phone = mobile.Controller(ip, self._callbacks.create_job, self._callbacks.launch_from_phone,
                                                replies=self._callbacks.replies, ensure_worker=self._callbacks.ensure_worker)
                self._expire()
            c = self._phone
            result = {"ips": mobile.addresses() if action != "tick" else None, "ttl": 0}
            if c:
                ttl = int(c.expiry - time.monotonic())
                if ttl <= 0:
                    self._stop()
                else:
                    result.update(ttl=ttl, peer=c.peer, ip=c.host.split(":")[0],
                                  url=c.url, localOK=c.local_ok, stage=c.stage)
                    qr = c.qr
                    if qr and not c.peer and action != "tick":
                        out = io.BytesIO()
                        qr.save(out, kind="png", scale=6)
                        result["qr"] = "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()
            return result

    def _jobs(self):
        with closing(agent.database()) as db:
            rows = db.execute("""SELECT * FROM jobs ORDER BY status IN ('pending','sending') DESC,
               CASE WHEN status IN ('pending','sending') THEN due END, id DESC""")
            return [dict(mobile.job_view(r),
                         selfTest=r["target"] == agent.TEST_TARGET and r["message"] == agent.TEST_TEXT,
                         recent=0 <= time.time() - r["due"] < agent.GRACE_SECONDS) for r in rows]

    def _preview(self, data):
        # A time preview is useful before a recipient or a message is entered.
        config, lines = mobile.fields(dict(data, target="预览", message="预览"))
        if config["cycle"]:
            due, _, _ = agent.schedule_start(config["time"], "once")
            lines.append(mobile.stamp(due + len(lines) * agent.REPEAT["weekly"]) +
                         "  @" + config["rotation"][0] + "（下一轮）")
        return lines

    def _perform(self, action, data):
        if action == "hideAssistant":
            return self._hide_assistant()
        if action == "verifiedTray":
            if data.get("confirmed") is not True:
                raise ValueError("请先确认电脑版托盘自检。")
            return self._main_tray.park(verify=True)
        if action == "mainTrayStatus":
            return self._main_tray.status()
        if action == "mainTray":
            if data.get("confirmed") is not True or type(data.get("enabled")) is not bool:
                raise ValueError("请先确认任务栏操作。")
            return self._main_tray.park() if data["enabled"] else self._main_tray.restore()
        if action == "ruleWindow":
            import wechat_reply
            return wechat_reply.attach_window(data,self._callbacks.ensure_worker)
        if action == "trayChat":
            import wechat_link
            return wechat_link.manage(data)
        if action in ("resident","residentStatus"):
            if action=="resident":
                if type(data.get("enabled")) is not bool:
                    raise ValueError("请选择是否启用后台驻留。")
                agent.set_resident(data["enabled"])
            return self._resident.status(force=action=="resident" or data.get("force") is True)
        if action in ("edit","delete"):
            return mobile.change_record(action,data,self._callbacks.ensure_worker)
        if action == "pageSize":
            size=data.get("size")
            if type(size) is not int or not 0 <= size <= 2147483647:
                raise ValueError("请填写有效的每页条数。")
            agent.HOME.mkdir(parents=True,exist_ok=True)
            (agent.HOME/"page-size").write_text(str(size),encoding="ascii")
            return size
        if action == "updateWorker":
            return self._callbacks.update_worker()
        if action == "replies":
            return self._callbacks.replies(data)
        if action == "phoneRoute":
            return mobile.phone_route(data.get("phone", ""))
        if action in ("allowPhone", "removePhone"):
            return phone_rule(data["ip"], data.get("phone", ""), action == "removePhone")
        if action == "background":
            if type(data.get("enabled")) is not bool:
                raise ValueError("请选择发送模式。")
            if not data["enabled"]:
                self._main_tray.restore()
            agent.set_background(data["enabled"])
            return agent.background_enabled()
        if action == "probe":
            code, text = agent.desktop({"mode": "probe"})
            return {"ready": code == 0, "info": text, "background": agent.background_enabled(),
                    "worker": worker_version(),"resident":agent.resident_enabled()}
        if action in ("inspect", "minimizeTest"):
            payload = {"mode": "inspect"}
            if action == "minimizeTest":
                if agent.resident_enabled() or not agent.background_enabled() or data.get("confirmed") is not True:
                    raise ValueError("请先关闭后台驻留，并在后台模式下确认最小化自检。")
                payload["minimize"] = True
            with closing(agent.database()), agent.worker_lock() as acquired:
                if not acquired:
                    return "后台任务正在运行，请稍后再自检。"
                code, text = agent.desktop(payload)
                return "后台自检超时，未操作会话。" if code == 4 else text
        if action == "open":
            try:
                return self._callbacks.launch_from_phone()
            except ValueError:
                import webview
                result = self._window.create_file_dialog(webview.FileDialog.OPEN,
                    file_types=("电脑版微信 (Weixin.exe)",))
                if not result or os.path.basename(result[0]).lower() != "weixin.exe":
                    raise ValueError("请选择电脑版微信 Weixin.exe。")
                os.startfile(result[0])
                return "请在微信官方窗口确认登录。"
        if action in ("checkMain","prepareMain"):
            if data.get("id") is not None or data.get("titleKey") or data.get("mention") or data.get("rotate"):
                raise ValueError("仅适用于新消息中的普通文字。")
            return agent.main_preview(data.get("target"),data.get("message",""),
                                      self._tickets if action=="prepareMain" else None)
        if action == "prepare":
            return agent.prepare_from_ui(data,self._tickets)
        if action in ("current","lookup"):
            controls=data.get("allowControls") is True
            options=dict(discover=True) if action=="lookup" and controls and agent.background_enabled() else {}
            return agent.current_chat(data.get("target",""),lookup=action=="lookup",title_key=data.get("titleKey",""),
                                      allow_controls=controls,**options)
        if action == "check":
            code, text = agent.check_chat(data["target"].strip(), data.get("group", False), data.get("titleKey", ""))
            if code:
                raise ValueError(text)
            return text
        if action in ("test", "verify"):
            state, text = (agent.test_self if action == "test" else agent.verify_self)()
            return {"status": state, "info": text}
        if action == "send":
            auth = {"instant":self._tickets, "ticket":data["trayTicket"]} if "trayTicket" in data else {}
            if "id" in data:
                return agent.send_now(job_id=int(data["id"]),original=data.get("original"),version=data.get("version") or "",
                                      target=data.get("target",""),title_key=data.get("titleKey",""),**auth)
            return agent.send_now(target=data["target"], message=data["message"], mention=data["mention"],
                                  title_key=data.get("titleKey", ""),**auth)
        if action == "add":
            config, _ = mobile.fields(data)
            if data.get("titleKey"):
                config["title_key"] = data["titleKey"]
            target, message = config.pop("target"), config.pop("message")
            ids = self._callbacks.create_job(target, message, config)
            if config["time"] == "now" and config["repeat"] != "cron":
                with closing(agent.database()) as db:
                    agent.run(db, only_id=ids[0])
            return ids
        if action == "cancel":
            with closing(agent.database()) as db:
                if data.get("rotation"):
                    return agent.cancel_rotation(db,int(data["id"]))
                return int(agent.cancel_job(db,int(data["id"]),data.get("version") or ""))
        raise ValueError("无法识别操作。")

    def request(self, action, data):
        if self._closed:
            return {"error": "助手已关闭。"}
        try:
            if action == "independent":
                value = self._web.request(data["op"], data.get("data", {}))
            elif action == "jobs":
                value = self._jobs()
            elif action == "init":
                value = {"when": (datetime.now(agent.CHINA) + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M"),
                         "test": agent.TEST_TEXT, "target": agent.TEST_TARGET, "background": agent.background_enabled(),
                         "resident":agent.resident_enabled()}
                try:
                    size=int((agent.HOME/"page-size").read_text(encoding="ascii"))
                    if 0<size<=2147483647:
                        value["pageSize"]=size
                except (ValueError,OSError):
                    pass
                if len(sys.argv) == 3 and sys.argv[1] == "--pair-phone":
                    value["phone"] = sys.argv[2]
            elif action in ("pair", "phone", "tick", "disconnect"):
                value = self._phone_status(action, data)
            elif action == "preview":
                value = self._preview(data)
            else:
                if not self._lock.acquire(False):
                    raise ValueError("上一项操作正在进行，请稍候。")
                try:
                    value = self._perform(action, data)
                finally:
                    self._lock.release()
            return {"value": value}
        except (ValueError, RuntimeError, OSError) as exc:
            return {"error": str(exc)[:320]}
        except Exception:
            return {"error": "操作未完成，请先刷新任务记录并核对微信会话。"}


def document():
    def read(file):
        return (agent.RESOURCES / file).read_text(encoding="utf-8")
    return (read("desktop.html").replace("/*STYLE*/", read("desktop.css")+"\n"+read("reply.css")+"\n"+read("job_ui.css")+"\n"+read("independent.css"))
            .replace("/*APP*/",read("job_ui.js")+"\n"+read("reply.js")+"\n"+read("independent.js")+"\n"+read("desktop.js")))


def launch(callbacks):
    import webview
    api = Desktop(callbacks)
    webview.settings["ALLOW_DOWNLOADS"] = False
    webview.settings["ALLOW_FILE_URLS"] = False
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
    app = webview.create_window("微信定时助手 · v0.1 会话匹配测试版 R17", html=document(), js_api=api, width=1190, height=792,
                                min_size=(920, 630), background_color="#F4F7F9", text_select=True)
    api._window = app
    app.events.closed += api._close
    try:
        webview.start(gui="edgechromium", private_mode=True)
    finally:
        api._close()
