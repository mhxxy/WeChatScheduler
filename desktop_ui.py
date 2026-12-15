"""Local WebView2 interface. Only explicitly listed operations cross the UI boundary."""
import base64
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

    def _phone_status(self, action, data):
        with self._phone_lock:
            if action in ("pair", "disconnect"):
                self._stop()
            if action == "pair":
                ip = data["ip"]
                if ip not in mobile.addresses():
                    raise ValueError("请选择手机所在局域网对应的地址。")
                self._phone = mobile.Controller(ip, self._callbacks.create_job, self._callbacks.launch_from_phone)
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
            return [dict(r, due=mobile.stamp(r["due"]), canSend=agent.can_send_now(r),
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
        if action == "phoneRoute":
            return mobile.phone_route(data.get("phone", ""))
        if action in ("allowPhone", "removePhone"):
            return phone_rule(data["ip"], data.get("phone", ""), action == "removePhone")
        if action == "background":
            if type(data.get("enabled")) is not bool:
                raise ValueError("请选择发送模式。")
            agent.set_background(data["enabled"])
            return agent.background_enabled()
        if action == "probe":
            code, text = agent.desktop({"mode": "probe"})
            return {"ready": code == 0, "info": text, "background": agent.background_enabled()}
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
        if action == "check":
            code, text = agent.check_chat(data["target"].strip(), data.get("group", False))
            if code:
                raise ValueError(text)
            return text
        if action in ("test", "verify"):
            state, text = (agent.test_self if action == "test" else agent.verify_self)()
            return {"status": state, "info": text}
        if action == "send":
            if "id" in data:
                return agent.send_now(job_id=int(data["id"]))
            return agent.send_now(target=data["target"], message=data["message"], mention=data["mention"])
        if action == "add":
            config, _ = mobile.fields(data)
            target, message = config.pop("target"), config.pop("message")
            ids = self._callbacks.create_job(target, message, config)
            if config["time"] == "now" and config["repeat"] != "cron":
                with closing(agent.database()) as db:
                    agent.run(db, only_id=ids[0])
            return ids
        if action == "cancel":
            with closing(agent.database()) as db:
                cancel = agent.cancel_rotation if data.get("rotation") else agent.cancel_job
                return int(cancel(db, int(data["id"])))
        raise ValueError("无法识别操作。")

    def request(self, action, data):
        if self._closed:
            return {"error": "助手已关闭。"}
        try:
            if action == "jobs":
                value = self._jobs()
            elif action == "init":
                value = {"when": (datetime.now(agent.CHINA) + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M"),
                         "test": agent.TEST_TEXT, "target": agent.TEST_TARGET, "background": agent.background_enabled()}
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
    return read("desktop.html").replace("/*STYLE*/", read("desktop.css")).replace("/*APP*/", read("desktop.js"))


def launch(callbacks):
    import webview
    api = Desktop(callbacks)
    webview.settings["ALLOW_DOWNLOADS"] = False
    webview.settings["ALLOW_FILE_URLS"] = False
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
    app = webview.create_window("微信定时助手 · 后台版", html=document(), js_api=api, width=1190, height=792,
                                min_size=(920, 630), background_color="#F4F7F9", text_select=True)
    api._window = app
    app.events.closed += api._close
    webview.start(gui="edgechromium", private_mode=True)
