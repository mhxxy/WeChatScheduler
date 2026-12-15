import argparse
import hashlib
import json
import msvcrt
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from contextlib import closing, contextmanager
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


def database():
    HOME.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(HOME / "jobs.sqlite3", timeout=15)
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
    return conn


def run_desktop_script(script, payload):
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
    if result.returncode not in (0, 2, 3, 4, 5, 6) or not result.stdout.strip():
        if payload["mode"] != "send":
            return 3, "无法检查微信窗口，请确认电脑版微信正在运行。"
        return 4, "桌面代理异常退出，无法确认发送结果"
    return result.returncode, result.stdout.strip()


def background_enabled():
    return not (HOME / "foreground.optin").is_file()


def set_background(enabled):
    HOME.mkdir(parents=True, exist_ok=True)
    flag = HOME / "foreground.optin"
    if enabled:
        flag.unlink(missing_ok=True)
    else:
        flag.touch()


def desktop(payload):
    if payload["mode"] != "open" and background_enabled():
        # No UIA/foreground retry, even when the window is unavailable.
        return run_desktop_script(VISION_SCRIPT, dict(payload, background=True))
    # Setting an edit control's plain value would discard WeChat's mention metadata.
    # File Transfer is a feature cell, not a regular UIA contact cell.
    if payload.get("mention") or payload.get("target") in (TEST_TARGET, "檔案傳輸助手", "File Transfer"):
        return run_desktop_script(VISION_SCRIPT, payload)
    code, detail = run_desktop_script(DESKTOP_SCRIPT, payload)
    if code == 2:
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


def check_chat(target, group=False):
    with closing(database()), worker_lock() as acquired:
        if not acquired:
            return 2, "后台正在处理其他任务，请稍后核对。"
        if not valid_target(target):
            return 3, "请输入完整的会话名称。"
        return desktop({"mode": "check", "target": target, "mention": group})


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
            payload = {"mode": "send", "target": job["target"], "message": job["message"]}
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


def send_now(*, target="", message="", mention="", job_id=None):
    """Claim exactly one message, bypassing the scheduler and its catch-up window."""
    with closing(database()) as conn, worker_lock() as acquired:
        if not acquired:
            raise RuntimeError("微信正在处理其他任务，请稍后再试。本次没有创建新任务。")
        now = int(datetime.now().timestamp())
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            if job_id is not None:
                row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
                if not can_send_now(row):
                    raise ValueError("该任务已处理、状态有变化或属于重复计划，请刷新后核对。")
                target, message, mention = immediate_fields(row["target"], row["message"], row["mention"])
                conn.execute("UPDATE jobs SET status='sending', due=?, last_result='' WHERE id=?",
                             (now, job_id))
            else:
                target, message, mention = immediate_fields(target, message, mention)
                duplicate = conn.execute("""SELECT id FROM jobs WHERE target=? AND message=? AND mention=?
                    AND (status IN ('pending','sending','review') OR
                         (status IN ('sent','submitted') AND due>=?)) LIMIT 1""",
                                         (target, message, mention, now - 30)).fetchone()
                if duplicate:
                    raise ValueError(f"已有相同消息，请先核对任务 #{duplicate['id']}，本次未重复发送。")
                job_id = conn.execute("""INSERT INTO jobs(target,message,mention,due,repeat_seconds,status)
                    VALUES(?,?,?,?,0,'sending')""", (target, message, mention, now)).lastrowid
        payload = {"mode": "send", "target": target, "message": message, "immediate": True}
        if mention:
            payload["mention"] = mention
        try:
            code, detail = desktop(payload)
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


def add_jobs(conn, target, message, time, repeat, mention="", *, rotation=None, cycle=False, cron=""):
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
                "INSERT INTO jobs (target,message,due,repeat_seconds,mention,rotation_id,cron) VALUES (?,?,?,?,?,?,?)",
                (target, message, slot_due, interval, member, ids[0] if ids else None, expression),
            )
            ids.append(cursor.lastrowid)
        if rotation is not None:
            conn.execute("UPDATE jobs SET rotation_id=id WHERE id=?", (ids[0],))
    return ids


def add_job(conn, target, message, time, repeat, mention=""):
    return add_jobs(conn, target, message, time, repeat, mention)[0]


def cancel_job(conn, job_id):
    with conn:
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
