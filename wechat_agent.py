import argparse
import hashlib
import json
import msvcrt
import os
import re
from pathlib import Path
import sqlite3
import subprocess
import sys
import unicodedata
from contextlib import closing, contextmanager, nullcontext
from datetime import datetime

from wechat_schedule import CHINA, REPEAT, next_due, schedule_start


HOME = Path(os.environ.get("WECHAT_AGENT_DATA", Path(os.environ["LOCALAPPDATA"]) / "OrcaWeChatAgent-test1"))
GRACE_SECONDS = 15 * 60
POWERSHELL = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
RESOURCES = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
DESKTOP_SCRIPT = RESOURCES / "wechat_desktop.ps1"
VISION_SCRIPT = RESOURCES / "wechat_vision.ps1"
TEST_TARGET = "文件传输助手"
TEST_TEXT = "微信定时助手发送测试"
BOUND_PREFIX = "【已选会话】"


def database(filename="jobs.sqlite3", *, shared_thread=False):
    HOME.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(HOME / filename, timeout=15, check_same_thread=not shared_thread)
    conn.row_factory = sqlite3.Row
    # The GUI and the scheduled worker may both open an older queue on upgrade.
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                target TEXT NOT NULL,
                message TEXT NOT NULL,
                due INTEGER NOT NULL,
                repeat_seconds INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                last_result TEXT NOT NULL DEFAULT '',
                mention TEXT NOT NULL DEFAULT '',
                rotation_id INTEGER,
                cron TEXT NOT NULL DEFAULT ''
            )
        """)
        columns = {column["name"] for column in conn.execute("PRAGMA table_info(jobs)")}
        if "mention" not in columns:
            conn.execute("ALTER TABLE jobs ADD COLUMN mention TEXT NOT NULL DEFAULT ''")
        if "rotation_id" not in columns:
            conn.execute("ALTER TABLE jobs ADD COLUMN rotation_id INTEGER")
        if "cron" not in columns:
            conn.execute("ALTER TABLE jobs ADD COLUMN cron TEXT NOT NULL DEFAULT ''")
        if "title_key" not in columns:
            conn.execute("ALTER TABLE jobs ADD COLUMN title_key TEXT NOT NULL DEFAULT ''")
    return conn


def _run_script(script, payload):
    # Use stdin so that message contents are not exposed in the process arguments.
    cmd = [str(POWERSHELL), "-NoProfile", "-NonInteractive", "-File", str(script)]
    try:
        result = subprocess.run(
            cmd, input=json.dumps(payload), encoding="utf-8", errors="replace",
            capture_output=True, timeout=40, creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        return 4, "桌面操作超时，无法确认发送结果"
    except OSError:
        return 3, "无法启动 Windows 桌面代理"
    if result.returncode not in (0, 2, 3, 4, 5, 6, 7) or not result.stdout.strip():
        if payload["mode"] != "send":
            return 3, "无法检查微信窗口，请确认电脑版微信正在运行。"
        return 4, "桌面代理异常退出，无法确认发送结果"
    return result.returncode, result.stdout.strip()


OLD_TRAY_RESULT = "微信在托盘，未强制打开。请双击托盘微信，看到聊天后切回助手。"


def run_desktop_script(script, payload):
    # Never honor an old wake ticket or forward R5 visibility requests. A
    # native window can become visible while its chat stays hidden in Qt.
    if payload.get("mode") == "open" and resident_enabled():
        return 0, "后台驻留期间不会打开窗口。需要使用微信时，请从任务栏或托盘手动打开。"
    clean = {k: v for k, v in payload.items() if k not in ("allowTray", "trayHandle", "trayPid", "resident","link","linkedInbox","instantWindow","manualMain")}
    if clean.get("mode") == "link":
        return 3, "请使用电脑端托盘设置。"
    if (script == VISION_SCRIPT and clean.get("background") and clean.get("mode") not in ("probe","open")
            and resident_enabled()):
        clean["resident"] = True
        clean.pop("minimize", None)
    elif clean.pop("stayCheck",False):
        return 2, "后台驻留已关闭。"
    if clean.get("mode") != "inspect" or not clean.get("background"):
        clean.pop("minimize", None)
    if script == VISION_SCRIPT and clean.get("background"):
        import wechat_link
        code, text = wechat_link.route(clean, lambda p: _run_script(script,p))
    else:
        code, text = _run_script(script, clean)
    return (2, OLD_TRAY_RESULT) if code == 7 else (code, text)


def background_enabled():
    return resident_enabled() or not (HOME / "foreground.optin").is_file()


def resident_enabled():
    return (HOME / "resident.optin").is_file()


def set_resident(enabled):
    if enabled:
        set_background(True)
        (HOME / "resident.optin").touch()
    else:
        (HOME / "resident.optin").unlink(missing_ok=True)


def set_background(enabled):
    if not enabled and (HOME/"tray-links.json").exists():
        import wechat_link
        if wechat_link.read():
            raise ValueError("请先解除独立聊天绑定，再切换到前台模式。")
    if not enabled and resident_enabled():
        raise ValueError("请先关闭后台驻留，再切换到前台兼容模式。")
    HOME.mkdir(parents=True, exist_ok=True)
    flag = HOME / "foreground.optin"
    if enabled:
        flag.unlink(missing_ok=True)
    else:
        flag.touch()


def desktop(payload):
    # Probing must stay passive even in the optional foreground compatibility mode.
    if payload["mode"] in ("probe","inspect"):
        return run_desktop_script(VISION_SCRIPT, dict(payload, background=True))
    if payload.get("titleKey") or payload["mode"] in ("current","lookup"):
        if not background_enabled():
            return 3, "已选会话需要后台模式，未改用名称搜索。"
        return run_desktop_script(VISION_SCRIPT, dict(payload, background=True))
    if payload["mode"] != "open" and background_enabled():
        # No UIA/foreground retry, even when the window is unavailable.
        return run_desktop_script(VISION_SCRIPT, dict(payload, background=True))
    # Setting an edit control's plain value would discard WeChat's mention metadata.
    # File Transfer is a feature cell, not a regular UIA contact cell.
    if payload.get("mention") or payload.get("target") in (TEST_TARGET, "檔案傳輸助手", "File Transfer"):
        return run_desktop_script(VISION_SCRIPT, payload)
    code, detail = run_desktop_script(DESKTOP_SCRIPT, payload)
    if code == 2 and detail != OLD_TRAY_RESULT:
        return run_desktop_script(VISION_SCRIPT, payload)
    return code, detail


def resolve(conn, job, now, code, detail):
    due = job["due"]
    if code == 2 and now - due < GRACE_SECONDS:
        status = "pending"
    elif code == 4:
        status = "review"
    elif job["repeat_seconds"] or job["cron"]:
        due = next_due(due, job["repeat_seconds"], job["cron"], now)
        status = "pending"
    else:
        status = {0: "submitted", 5: "sent"}.get(code, "failed")
    conn.execute("UPDATE jobs SET due=?, status=?, last_result=? WHERE id=?",
                 (due, status, detail, job["id"]))
    conn.commit()


@contextmanager
def worker_lock():
    # An OS lock is released even if the agent crashes. A persisted in-flight job is never resent.
    with open(HOME / "worker.lock", "a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            yield False
            return
        yield True


def current_chat(query="", *, lookup=False, title_key="", allow_controls=False, instant=None, discover=False,
                 selected_preview=False, tray_only=False):
    """Read a local preview. It grants no permission to send or update an existing job."""
    if not isinstance(query,str) or len(query)>120 or (query and not valid_target(query)):
        raise ValueError("请填写有效的聊天名称。")
    if lookup and sum(c.isalnum() for c in query)<2 and instant is None and not tray_only:
        raise ValueError("模糊查找至少需要两个汉字、字母或数字。")
    payload = {"mode":"lookup" if lookup else "recheck" if title_key else "current", "target":query.strip(),
               **title_options(title_key)}
    if selected_preview and title_key and not lookup:
        payload["selectedPreview"]=True
    if allow_controls and not title_key and (lookup or not query):
        payload["allowControls"] = True
    if (instant is not None or discover) and lookup and payload.get("allowControls"):
        payload["instantProbe"] = True
        if tray_only:
            payload["trayOnly"]=True
        if (instant is not None or tray_only) and (len(search_name(query)) < 2 or query in (TEST_TARGET, "檔案傳輸助手", "File Transfer")):
            payload["exactOnly"] = True
    with closing(database()), worker_lock() as acquired:
        if not acquired:
            raise ValueError("助手正在处理任务，请稍后重新读取。")
        code, result = desktop(payload)
    if code:
        raise ValueError(result)
    try:
        info = json.loads(result)
        if payload.get("selectedPreview") and info=={"hiddenSelection":True}:
            return info
        if payload.get("exactOnly"):
            if info == {"exactOnly": True}:
                return {}
            if info["target"] != query.strip():
                raise ValueError()
        if (payload.get("allowControls") and isinstance(info,dict) and info.get("controls") is True
                and isinstance(info.get("target"),str) and valid_target(info["target"])
                and len(info["target"])<=120 and query.strip() in info["target"]):
            if "instant" in info and payload.get("instantProbe"):
                if tray_only and info["instant"].get("kind")!="friend":
                    raise ValueError("该会话不是原先的好友。")
                if instant is None:
                    from wechat_instant import Tickets
                    return Tickets.describe(info)
                return instant.preview(info)
            return {"target":info["target"], "controls":True, **({"independent":True} if info.get("independent") is True else {})}
        if not (valid_target(info["target"]) and len(info["target"]) <= 120
                and re.fullmatch(("g:" if info.get("group") else "")+"[0-9a-f]{64}", info["titleKey"])
                and re.fullmatch("iVBORw0KGgo[A-Za-z0-9+/=]+", info["png"])):
            raise ValueError()
        return info
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ValueError("无法读取完整的聊天标题，请打开好友聊天页重试。") from None


def search_name(name):
    return "".join(c for c in unicodedata.normalize("NFKC",name).lower() if c.isalnum())


def main_preview(target, message, tickets):
    """An explicit desktop override for a linked name, never a timer fallback."""
    import wechat_link
    if (not isinstance(target,str) or not valid_target(target) or len(target)>120
            or not background_enabled()):
        raise ValueError("请在电脑版后台模式下确认收件人。")
    if tickets is not None:
        target, message, _ = immediate_fields(target,message,"")
    with closing(database()),worker_lock() as acquired:
        if not acquired:
            raise ValueError("后台正在处理其他任务，请稍后核对。")
        link=wechat_link.read().get(target)
        if not link:
            raise ValueError("独立窗口绑定已变化，请刷新后重新核对。")
        code,raw=_run_script(VISION_SCRIPT,dict(mode="current",background=True,
            manualMain=True,target=target))
    if code:
        raise ValueError(raw[:200])
    try:
        view=json.loads(raw)
        group=link["kind"]=="group"
        key=view["titleKey"]
        if (view["target"]!=target or view["group"] is not group or not key
                or not title_options(key,group) or key.startswith("g:")!=group):
            raise ValueError()
        if tickets is None:
            return "已在主窗口核对「"+target+"」，没有发送。"
        ref=dict(route="main",target=target,kind=link["kind"],binding=link["ticket"],
                 pid=view["pid"],hwnd=view["hwnd"],visible=True,proof=key.removeprefix("g:"),
                 bodyHash=hashlib.sha256(message.encode("utf8")).hexdigest())
        return tickets.preview(dict(target=target,instant=ref,png=view["png"]))
    except (KeyError,TypeError,AttributeError,ValueError):
        raise ValueError("主窗口的完整标题或会话类型不符，请选中目标聊天后切回助手。") from None


def _send_verified_window(window, payload):
    import wechat_link
    link=wechat_link.read().get(payload["target"])
    if not background_enabled() or payload.get("mention") or payload.get("titleKey"):
        raise ValueError("发送模式或托盘会话绑定已变化，请重新核对。")
    if window.get("route")=="main":
        if (not link or link["ticket"]!=window["binding"] or link["kind"]!=window["kind"]
                or payload.get("immediate") is not True
                or hashlib.sha256(payload["message"].encode("utf8")).hexdigest()!=window["bodyHash"]):
            raise ValueError("绑定或正文已经变化，本次未发送。")
        key=("g:" if window["kind"]=="group" else "")+window["proof"]
        return _run_script(VISION_SCRIPT,dict(payload,background=True,titleKey=key,
            manualMain=dict(hwnd=window["hwnd"],pid=window["pid"])))
    if window.get("route")=="bound":
        if not link or any(link.get(k)!=window[v] for k,v in (("target","target"),("kind","kind"),("ticket","binding"),
                                                           ("proof","proof"),("hwnd","hwnd"),("process","pid"))):
            raise ValueError("托管窗口已改变，本次未发送。")
        return _run_script(VISION_SCRIPT,dict(payload,background=True,link=link))
    if link:
        raise ValueError("发送模式或托盘会话绑定已变化，请重新核对。")
    return _run_script(VISION_SCRIPT,dict(payload,background=True,instantWindow=window,exactOnly=True))


def selected_alternative(target, tickets=None):
    # The old OCR label is only a search hint. A digit misread from a final
    # emoji may locate a candidate, but never authorizes a send to that name.
    name=target.lstrip("\x7f ")
    suffix=re.fullmatch(r"([\u3400-\u9fff]{2,})\s+0",name)
    query=suffix[1] if suffix else name
    info=current_chat(query,lookup=True,allow_controls=True,instant=tickets,discover=True,tray_only=True)
    candidate=info.get("target","").lstrip("\x7f ")
    emoji=suffix and candidate.startswith(query) and re.fullmatch(r"[\U0001f300-\U0001faff\u2600-\u27bf]\ufe0f?",candidate[len(query):])
    if (not info.get("trayRoute") or (tickets is not None and not info.get("trayTicket"))
            or (candidate!=name and not emoji)):
        raise ValueError("微信主窗口保持隐藏。无法核对已选标题。没有找到可供重新确认的唯一收件人。")
    return dict(info,reselect=True)


def prepare_from_ui(data, tickets):
    target = data.get("target")
    group = data.get("group",False)
    key=data.get("titleKey","")
    if key:
        if (data.get("immediate") is not True or group or data.get("id") is not None
                or data.get("mention") or data.get("rotate") or not isinstance(target,str) or not valid_target(target)
                or not isinstance(key,str) or key.startswith("g:") or not background_enabled()):
            raise ValueError("请按原会话标题核对。")
        view=current_chat(target,title_key=key,selected_preview=True)
        if view.get("hiddenSelection"):
            return selected_alternative(target,tickets)
        if view.get("titleKey")!=key or view.get("target")!=target:
            raise ValueError("当前会话与选取时不同，未发送。")
        return view
    if data.get("immediate") is True and not group and background_enabled():
        return recipient_preview(target,instant=tickets)
    return recipient_preview(target,group)


def recipient_preview(target, group=False, *, instant=None):
    """Resolve a typed name before asking the user to send. Never create a job here."""
    if not isinstance(target,str) or not valid_target(target) or len(target)>120:
        raise ValueError("请输入聊天名称。")
    target=target.strip()
    if not background_enabled() or (instant is None and
            (len(search_name(target))<2 or target in (TEST_TARGET, "檔案傳輸助手", "File Transfer"))):
        return {}
    options = dict(instant=instant) if instant is not None else {}
    info=current_chat(target,lookup=True,allow_controls=not group,**options)
    if not info:
        return {}
    if not group and info.get("controls") and target in info["target"]:
        return info
    if search_name(target) not in search_name(info["target"]):
        raise ValueError("识别出的标题与输入不符，请打开目标聊天后重新核对。")
    title_options(info["titleKey"],group)
    return info


def title_options(key, group=False):
    if key == "":
        return {}
    if not isinstance(key, str) or not re.fullmatch("(g:)?[0-9a-f]{64}", key) or (group and not key.startswith("g:")):
        raise ValueError("请重新选取会话。使用 @ 或轮换时需选取群聊。")
    return {"titleKey": key}


def stored_target(name, key):
    # Older workers share the queue but do not understand title_key. Never give
    # them a bare OCR name which might have lost the distinguishing emoji.
    return BOUND_PREFIX + name if key else name


def chat_name(row):
    return row["target"].removeprefix(BOUND_PREFIX) if row["title_key"] else row["target"]


def check_chat(target, group=False, title_key=""):
    with closing(database()), worker_lock() as acquired:
        if not acquired:
            return 2, "后台正在处理其他任务，请稍后核对。"
        if not valid_target(target):
            return 3, "请输入完整的会话名称。"
        selected=title_key and not group and not title_key.startswith("g:") and background_enabled()
        code,raw=desktop({"mode": "check", "target": target, "mention": group,
                          **title_options(title_key, group),**({"selectedPreview":True} if selected else {})})
    if selected and not code and raw=='{"hiddenSelection":true}':
        try:
            info=selected_alternative(target)
        except ValueError as exc:
            return 3,str(exc)
        return 0,"原图暂时不可读，托盘中找到候选「"+info["target"]+"」。立即发送时需重新确认。"
    return code,raw


def test_self():
    """Submit just the user-requested test. Never queue a delayed retry."""
    with closing(database()) as conn, worker_lock() as acquired:
        if not acquired:
            return "failed", "后台正在处理其他任务，请稍后再测试。"
        code, detail = desktop({"mode": "probe"})
        if code:
            return "failed", detail
        now = int(datetime.now().timestamp())
        with conn:
            cursor = conn.execute(
                "INSERT INTO jobs(target,message,due,repeat_seconds,status) VALUES(?,?,?,0,'sending')",
                (TEST_TARGET, TEST_TEXT, now),
            )
        job = conn.execute("SELECT * FROM jobs WHERE id=?", (cursor.lastrowid,)).fetchone()
        code, detail = desktop({"mode": "send", "target": TEST_TARGET, "message": TEST_TEXT, "immediate": True})
        resolve(conn, job, now, 3 if code == 2 else code, detail)
        row = conn.execute("SELECT status,last_result FROM jobs WHERE id=?", (job["id"],)).fetchone()
        return row["status"], row["last_result"]


def verify_self():
    """Read the open conversation only. A recheck cannot submit or retry a message."""
    with closing(database()) as conn, worker_lock() as acquired:
        if not acquired:
            return "submitted", "后台正忙，请稍后复核。"
        row = conn.execute(
            "SELECT * FROM jobs WHERE target=? ORDER BY id DESC LIMIT 1", (TEST_TARGET,)
        ).fetchone()
        if not row or row["message"] != TEST_TEXT or row["status"] != "submitted" or (
            row["repeat_seconds"] or row["cron"] or row["mention"]
        ):
            return "review", "没有可复核的单次自测。"
        if not 0 <= datetime.now().timestamp() - row["due"] < GRACE_SECONDS:
            return "review", "测试已超过 15 分钟，请在微信中查看。"
        code, detail = run_desktop_script(VISION_SCRIPT, {
            "mode": "verify", "target": TEST_TARGET, "message": TEST_TEXT, "background": background_enabled(),
        })
        if code != 5:
            return "submitted", f"请打开文件传输助手后复核。{detail}"
        with conn:
            conn.execute("UPDATE jobs SET status='sent',last_result=? WHERE id=? AND status='submitted'",
                         (detail, row["id"]))
        return "sent", detail


def draft_grant(job):
    # An optional one-use grant binds to one job, one due time and its exact contents.
    identity = [job[k] for k in ("id", "due", "target", "message", "mention")]
    digest = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    return HOME / ("once-" + digest + ".grant")


def run(conn, sender=desktop, *, only_id=None):
    with worker_lock() as acquired:
        if not acquired:
            return
        with conn:
            conn.execute("UPDATE jobs SET status='review', last_result=? WHERE status='sending'",
                         ("代理中断，无法确认发送结果",))
        now = int(datetime.now().timestamp())
        jobs = conn.execute("SELECT * FROM jobs WHERE status='pending' AND due<=? "
                            "AND (? IS NULL OR id=?) ORDER BY due, id", (now, only_id, only_id)).fetchall()
        for job in jobs:
            now = int(datetime.now().timestamp())
            with conn:
                claimed = conn.execute("UPDATE jobs SET status='sending' WHERE id=? AND status='pending'",
                                       (job["id"],)).rowcount
            if not claimed:
                continue
            if now - job["due"] >= GRACE_SECONDS:
                previous = job["last_result"]
                detail = "超过发送时间 15 分钟，已跳过"
                if previous and not previous.startswith(detail) and not (job["repeat_seconds"] or job["cron"]):
                    detail += "。此前提示为“" + previous + "”"
                resolve(conn, job, now, 3, detail)
                continue
            payload = {"mode": "send", "target": chat_name(job), "message": job["message"]}
            if job["title_key"]:
                payload["titleKey"] = job["title_key"]
            if job["mention"]:
                payload["mention"] = job["mention"]
            grant = draft_grant(job)
            if not job["mention"] and grant.is_file():
                payload["allowIdenticalDraft"] = True
            code, detail = sender(payload)
            if code != 2 and payload.get("allowIdenticalDraft"):
                grant.unlink(missing_ok=True)
            resolve(conn, job, now, code, detail)


def valid_target(target):
    return bool(target.strip()) and all(ord(character) >= 32 for character in target)


def normalize_mention(value):
    if not value.strip():
        return ""
    member = value.strip().removeprefix("@").strip()
    if not valid_target(member) or member.startswith("@") or not member.isprintable():
        raise ValueError("请填写一位群成员的完整群昵称。")
    if member.casefold() in {"所有人", "全体成员", "全體成員", "所有成員", "all", "everyone"}:
        raise ValueError("请指定一位群成员。")
    return member


def can_send_now(row):
    return bool(row and row["status"] in ("pending", "failed")
                and not (row["repeat_seconds"] or row["cron"] or row["rotation_id"]))


def job_version(row):
    # Include the raw timestamp (the display rounds to minutes) and current
    # result so another window cannot overwrite a decision by the worker.
    return hashlib.sha256(json.dumps(dict(row), sort_keys=True).encode()).hexdigest()


def edit_due(row, due, expression):
    # Monthly plans are stored as Cron with a possibly later first date.
    # Editing only the text must not pull that first date forward.
    if expression and row["status"] == "pending" and row["cron"] == expression:
        return max(row["due"], due)
    return due


def change_job(job_id, version, changes=None, ensure_worker=None, *, channel_db=None):
    """Delete one record or reschedule it in place. Never dispatch a message."""
    if type(job_id) is not int or not isinstance(version, str):
        raise ValueError("请刷新任务记录后重试。")
    # A separate channel owns its own lock and must never touch desktop draft grants.
    isolated = channel_db is not None
    manager = nullcontext(channel_db) if isolated else closing(database())
    with manager as db, (nullcontext(True) if isolated else worker_lock()) as acquired:
        if not acquired:
            raise ValueError("助手正在处理任务，请稍后重试。")
        with db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not row or version != job_version(row):
                raise ValueError("任务已变化或被删除，请刷新任务记录后重试。")
            if row["status"] == "sending":
                raise ValueError("正在发送的任务暂时不能编辑或删除。")
            if changes is None:
                db.execute("DELETE FROM jobs WHERE id=?", (job_id,))
            else:
                if row["status"] not in ("pending", "failed", "canceled"):
                    raise ValueError("此记录已有发送结果，请复制为新任务。")
                if changes["rotation"] is not None or changes["cycle"] or changes["time"] == "now":
                    raise ValueError("修改单条任务时请选择未来时间，不能立即执行或创建轮换。")
                target, message, member = immediate_fields(changes["target"], changes["message"], changes["mention"])
                key = changes.get("title_key", "")
                if key and (key != row["title_key"] or target != chat_name(row)):
                    raise ValueError("收件人变化后请重新核对完整名称。")
                if row["title_key"] and not key and not changes.get("unbind"):
                    raise ValueError("请先明确解除之前选取的标题。")
                title_options(key, bool(member))
                due, interval, cron = schedule_start(changes["time"],changes["repeat"],changes["cron"])
                due = edit_due(row, due, cron)
                preview = changes.get("firstDue")
                if preview is not None and datetime.fromtimestamp(due,CHINA).strftime("%Y-%m-%d %H:%M") != preview:
                    raise ValueError("下次发送时间已变化，请重新预览。")
                if row["rotation_id"]:
                    if (target != chat_name(row) or key != row["title_key"] or not member
                            or changes["repeat"] != "once"):
                        raise ValueError("轮换中的单项可修改成员、正文和时间，原群聊及轮换周期保持不变。")
                    interval = row["repeat_seconds"]
                duplicate = db.execute("""SELECT id FROM jobs WHERE id<>? AND status='pending' AND due=?
                    AND target IN (?,?) AND message=? AND mention=? LIMIT 1""",
                    (job_id,due,target,BOUND_PREFIX+target,message,member)).fetchone()
                if duplicate:
                    raise ValueError(f"相同时间已有相同任务 #{duplicate['id']}，请先核对。")
                # A failed immediate send may be the first scheduled task on
                # this computer. Leave it unchanged if registration fails.
                if ensure_worker:
                    ensure_worker()
                if due <= datetime.now().timestamp():
                    raise ValueError("保存时计划时间已到，请重新预览。")
                db.execute("""UPDATE jobs SET target=?,message=?,mention=?,title_key=?,due=?,repeat_seconds=?,
                    cron=?,status='pending',last_result='' WHERE id=?""",
                    (stored_target(target,key),message,member,key,due,interval,cron,job_id))
            if not isolated:
                draft_grant(row).unlink(missing_ok=True)
    return job_id


def immediate_fields(target, message, mention):
    if not all(isinstance(s, str) for s in (target, message, mention)):
        raise ValueError("请填写收件人和消息。")
    target = target.strip()
    if not valid_target(target) or not valid_target(message):
        raise ValueError("请填写完整会话名和单行消息。")
    member = normalize_mention(mention)
    if member and target in (TEST_TARGET, "檔案傳輸助手", "File Transfer"):
        raise ValueError("只能在群聊中 @ 成员。")
    return target, message, member


def send_now(*, target="", message="", mention="", job_id=None, title_key="", original=None, version=None,
             instant=None, ticket=None):
    """Claim exactly one message, bypassing the scheduler and its catch-up window."""
    with closing(database()) as conn, worker_lock() as acquired:
        if not acquired:
            raise RuntimeError("微信正在处理其他任务，请稍后再试。本次没有创建新任务。")
        now = int(datetime.now().timestamp())
        window = None
        existing_job = job_id is not None
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            if job_id is not None:
                row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
                if not can_send_now(row) or (version is not None and version != job_version(row)):
                    raise ValueError("该任务已处理、状态有变化或属于重复计划，请刷新后核对。")
                if original is not None:
                    if (row["title_key"] or original != chat_name(row) or not title_key
                            or not isinstance(target,str) or len(target)>120
                            or len(search_name(original))<2 or search_name(original) not in search_name(target)):
                        raise ValueError("原任务或匹配结果已变化，请刷新后重新确认。")
                    target, message, mention = immediate_fields(target, row["message"], row["mention"])
                    duplicate = conn.execute("""SELECT id FROM jobs WHERE id<>? AND target IN (?,?)
                        AND message=? AND mention=? AND (status IN ('pending','sending','review')
                        OR (status IN ('sent','submitted') AND due>=?)) LIMIT 1""",
                        (job_id,target,BOUND_PREFIX+target,message,mention,now-30)).fetchone()
                    if duplicate:
                        raise ValueError(f"已有相同消息，请先核对任务 #{duplicate['id']}。")
                else:
                    target, message, mention = immediate_fields(chat_name(row), row["message"], row["mention"])
                    title_key = row["title_key"]
                title_options(title_key, mention)
                conn.execute("UPDATE jobs SET target=?,title_key=?,status='sending',due=?,last_result='' WHERE id=?",
                             (stored_target(target,title_key),title_key,now, job_id))
            else:
                target, message, mention = immediate_fields(target, message, mention)
                title_options(title_key, mention)
                duplicate = conn.execute("""SELECT id FROM jobs WHERE target IN (?,?) AND message=? AND mention=?
                    AND (status IN ('pending','sending','review') OR
                         (status IN ('sent','submitted') AND due>=?)) LIMIT 1""",
                                         (target, BOUND_PREFIX + target, message, mention, now - 30)).fetchone()
                if duplicate:
                    raise ValueError(f"已有相同消息，请先核对任务 #{duplicate['id']}，本次未重复发送。")
                job_id = conn.execute("""INSERT INTO jobs(target,message,mention,due,repeat_seconds,status,title_key)
                    VALUES(?,?,?,?,0,'sending',?)""", (stored_target(target, title_key), message, mention, now, title_key)).lastrowid
            if instant is not None or ticket is not None:
                if instant is None or mention or title_key or not background_enabled():
                    raise ValueError("请在后台模式下重新核对本次普通文字消息。")
                window = instant.take(ticket,target)
                if window.get("route")=="main" and existing_job:
                    raise ValueError("主窗口单次确认只用于新建消息。")
        payload = {"mode": "send", "target": target, "message": message, "immediate": True,
                   **title_options(title_key, mention)}
        if mention:
            payload["mention"] = mention
        try:
            code, detail = _send_verified_window(window,payload) if window is not None else desktop(payload)
        except ValueError as exc:
            code, detail = 3, str(exc)
        except Exception:
            code, detail = 4, "操作中断，发送结果不确定，请先查看微信会话。"
        status = {0: "submitted", 5: "sent", 2: "failed", 3: "failed"}.get(code, "review")
        with conn:
            conn.execute("UPDATE jobs SET status=?, last_result=? WHERE id=?", (status, detail, job_id))
        return {"id": job_id, "status": status, "info": detail}


def weekly_slots(start, members):
    """Each roster position has a fixed week, even if a previous send was skipped."""
    names = [normalize_mention(name) for name in members]
    if len(names) < 2 or not all(names):
        raise ValueError("按周轮换至少需要两行群昵称，每行一位。")
    week = REPEAT["weekly"]
    if start + (len(names) - 1) * week > datetime.max.replace(tzinfo=CHINA, microsecond=0).timestamp():
        raise ValueError("轮换时间超出日期范围，请调整首次发送时间。")
    return [(start + index * week, member) for index, member in enumerate(names)]


def add_jobs(conn, target, message, time, repeat, mention="", *, rotation=None, cycle=False, cron="", title_key=""):
    title_options(title_key, mention or rotation is not None)
    if not valid_target(target):
        raise ValueError("请填写单行的好友昵称、备注或群聊全名")
    if not message.strip():
        raise ValueError("正文不能为空")
    target = target.strip()
    due, interval, expression = schedule_start(time, repeat, cron)
    if rotation is None:
        if cycle:
            raise ValueError("循环名单需要提供轮换成员。")
        slots = [(due, normalize_mention(mention))]
    else:
        if mention or repeat != "once":
            raise ValueError("轮换时请用名单和循环选项设置提醒。")
        slots = weekly_slots(due, rotation)
        interval = len(slots) * REPEAT["weekly"] if cycle else 0
    if slots[0][1] and (not valid_target(message) or target in {"文件传输助手", "檔案傳輸助手", "File Transfer"}):
        raise ValueError("@ 群成员需要群聊名称和单行消息。")

    # Commit the entire roster together. The first slot's ID identifies the rotation.
    ids = []
    with conn:
        for slot_due, member in slots:
            cursor = conn.execute(
                "INSERT INTO jobs (target,message,due,repeat_seconds,mention,rotation_id,cron,title_key) VALUES (?,?,?,?,?,?,?,?)",
                (stored_target(target, title_key), message, slot_due, interval, member, ids[0] if ids else None, expression, title_key),
            )
            ids.append(cursor.lastrowid)
        if rotation is not None:
            conn.execute("UPDATE jobs SET rotation_id=id WHERE id=?", (ids[0],))
    return ids


def add_job(conn, target, message, time, repeat, mention=""):
    return add_jobs(conn, target, message, time, repeat, mention)[0]


def cancel_job(conn, job_id, version=None):
    with conn:
        if version is not None:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not row or version != job_version(row):
                raise ValueError("任务已变化，请刷新后再取消。")
        cursor = conn.execute("UPDATE jobs SET status='canceled' WHERE id=? AND status='pending'",
                              (job_id,))
    return bool(cursor.rowcount)


def cancel_rotation(conn, rotation_id):
    with conn:
        cursor = conn.execute("UPDATE jobs SET status='canceled' WHERE rotation_id=? AND status='pending'",
                              (rotation_id,))
    return cursor.rowcount


def main():
    parser = argparse.ArgumentParser(description="个人微信定时消息代理")
    commands = parser.add_subparsers(dest="operation", required=True)
    add = commands.add_parser("add", help="创建一条好友或群聊消息任务")
    add.add_argument("--to", required=True)
    add.add_argument("--message", required=True)
    add.add_argument("--mention", default="", help="群聊中要 @ 的一位成员的群昵称")
    add.add_argument("--rotate", nargs="+", metavar="群昵称", help="按周依次 @ 名单中的成员")
    add.add_argument("--cycle", action="store_true", help="名单轮完后从第一位继续")
    schedule = add.add_mutually_exclusive_group(required=True)
    schedule.add_argument("--at")
    schedule.add_argument("--cron", help="按北京时间填写五段式 Cron（分 时 日 月 周）")
    add.add_argument("--repeat", choices=[*REPEAT, "monthly"], default="once")
    commands.add_parser("list", help="显示任务状态")
    commands.add_parser("probe", help="检查微信窗口，不发送消息")
    check = commands.add_parser("check", help="核对会话，不填写或发送消息")
    check.add_argument("--to", required=True)
    cancel = commands.add_parser("cancel", help="取消一项尚未提交的任务")
    cancel.add_argument("id", type=int)
    cancel.add_argument("--rotation", action="store_true", help="按轮换编号取消整组待发送任务")
    commands.add_parser("run", help="处理到期任务")
    args = parser.parse_args()

    if hasattr(args, "to") and not valid_target(args.to):
        parser.error("请填写单行的好友或群聊名称")
    if args.operation in ("probe", "check"):
        code, detail = desktop({"mode": args.operation, "target": getattr(args, "to", "").strip()})
        print(detail)
        return code

    with closing(database()) as conn:
        if args.operation == "add":
            if args.cron is not None and args.repeat != "once":
                parser.error("Cron 表达式已定义重复时间，请去掉 --repeat。")
            try:
                repeat = "cron" if args.cron is not None else args.repeat
                ids = add_jobs(conn, args.to, args.message, args.at, repeat, args.mention,
                               rotation=args.rotate, cycle=args.cycle, cron=args.cron)
            except ValueError as error:
                parser.error(str(error))
            if args.rotate:
                print(f"已创建轮换 #{ids[0]}，共 {len(ids)} 个任务。")
            else:
                print(f"已加入任务 #{ids[0]}")
        elif args.operation == "list":
            for job in conn.execute("SELECT * FROM jobs ORDER BY id"):
                due = datetime.fromtimestamp(job['due'], CHINA).strftime("%Y-%m-%d %H:%M")
                mention = f"  @{job['mention']}" if job["mention"] else ""
                group = f"  轮换 #{job['rotation_id']}" if job["rotation_id"] else ""
                rule = f"  Cron {job['cron']}" if job["cron"] else ""
                print(f"#{job['id']}  {due}  {job['target']}{mention}{group}{rule}  {job['status']}  {job['last_result']}")
        elif args.operation == "cancel":
            if args.rotation:
                count = cancel_rotation(conn, args.id)
                print(f"已取消轮换 #{args.id} 的 {count} 项待发送任务。")
                return 0
            if not cancel_job(conn, args.id):
                parser.error("没有找到可以取消的待执行任务")
            print(f"已取消任务 #{args.id}")
        else:
            run(conn)
    return 0


if __name__ == "__main__":
    sys.exit(main())
