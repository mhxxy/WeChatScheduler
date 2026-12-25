"""Independent, opt-in desktop channel. No Win32 chat windows or phone endpoints."""
import base64
import json
import msvcrt
import queue
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from collections import OrderedDict
from contextlib import suppress

import wechat_agent as agent
import wechat_mobile as mobile
import wechat_reply as reply

STATES = {
    "idle": "这是可选的独立网页版。只想用已登录的电脑版微信，无需再次扫码。",
    "loading": "正在加载微信网页版，请在登录窗口查看进度。",
    "scan": "请在独立登录窗口用手机微信扫码并确认，连接后登录窗口自动隐藏。",
    "expired": "二维码已过期，请在登录页刷新二维码。",
    "blocked": "微信提示暂不支持使用网页版微信。已关闭登录页。已登录的电脑版微信无需再次扫码。",
    "offline": "网络已断开，已暂停独立收发。恢复后请重新确认任务和规则。",
    "unavailable": "微信网页版未能加载。请检查网络和登录页，断开后可重新打开。",
    "incompatible": "登录页或收发接口暂不可用。请查看登录页，当前不能安全收发。",
    "lost": "独立会话已结束，请重新扫码。原计划和回复规则不会自行恢复。",
    "changed": "登录已变化，请重新选择收件人。原计划和规则已停止。",
    "ready": "登录有效，可在后台搜索、发送和监听新文字。",
}
ERRORS = {
    "missing": "原会话已不在网页版通讯录内，请重新查找。",
    "changed": "会话名称变化或存在重名，已停止操作。请设置唯一备注再重新查找。",
    "members": "网页版尚未同步完整群成员列表，暂时无法核对 @ 对象。",
    "member": "无法唯一核对群成员，请检查完整群昵称和重名。",
    "helper": "文件传输助手仅用于手动测试，不能自动回复。",
    "format": "网页版转换后的文字或收件人与原内容不一致，已停止。",
    "invalid": "请检查收件人、群成员和单行正文。",
}


class WebHost:
    """The helper owns an InPrivate WebView. No public HTTP or debugging port."""
    def __init__(self, binary=None):
        binary = binary or agent.RESOURCES / ("web-host" if getattr(sys, "frozen", False) else "dist/web-host") / "WebLogin.exe"
        if not binary.is_file():
            raise ValueError("缺少独立收发组件，请使用完整的安装包。")
        self.folder = tempfile.TemporaryDirectory(prefix="wechat-web-", ignore_cleanup_errors=True)
        self.output = queue.Queue()
        self.process = subprocess.Popen(
            [str(binary), self.folder.name], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        try:
            for line in self.process.stdout:
                self.output.put(line)
        finally:
            self.output.put(None)

    def call(self, obj, timeout=8):
        if isinstance(obj, str):
            if obj not in ("HIDE", "SHOW"):
                raise ValueError("不支持该操作。")
            line = obj.encode("ascii")
        else:
            line = base64.b64encode(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode())
        try:
            self.process.stdin.write(line+b"\n")
            self.process.stdin.flush()
            response = self.output.get(timeout=timeout)
            if response and len(response) < 2_000_000:
                result = json.loads(response)
                if isinstance(result, dict):
                    return result
        except (OSError, ValueError, queue.Empty):
            pass
        # Poison the pipe after a timeout. A late result cannot acknowledge a later command.
        self.close()
        raise OSError("登录组件已停止或超时，请检查 WebView2 运行环境。")

    def close(self):
        if self.process.poll() is None:
            with suppress(OSError, ValueError):
                self.process.stdin.write(b"QUIT\n")
                self.process.stdin.flush()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=3)
        self.process.stdin.close()
        self.reader.join(timeout=1)
        self.process.stdout.close()
        self.folder.cleanup()


class Channel:
    """One owner per machine profile. All state transitions are serialized by the same lock."""
    def __init__(self, factory=WebHost, *, background=True):
        self.factory = factory
        self.background = background
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.thread = self.owner = self.host = self.db = None
        self.session = self.name = ""
        self.state = "idle"
        self.hidden = False
        self.plans, self.watches, self.seen = {}, {}, OrderedDict()
        self.tickets = OrderedDict()
        self.checked = 0
        self.loading_since = None
        self.fault = ""

    def _open(self):
        if self.db is not None:
            return
        agent.HOME.mkdir(parents=True, exist_ok=True)
        owner = open(agent.HOME/"web-channel.lock", "a+b")
        try:
            owner.seek(0)
            msvcrt.locking(owner.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            owner.close()
            raise ValueError("另一窗口正在使用独立收发，请在那个窗口管理任务。") from None
        try:
            self.db = agent.database("web-channel.sqlite3", shared_thread=True)
            reply.setup(self.db)
            self._invalidate("上次独立会话已结束，请编辑并重新确认。")
            self.owner = owner
        except Exception:
            if self.db is not None:
                self.db.close()
                self.db = None
            owner.close()
            raise

    def _invalidate(self, info):
        self.session = self.name = ""
        self.plans.clear()
        self.watches.clear()
        self.tickets.clear()
        self.seen.clear()
        if self.db is not None:
            with self.db as db:
                db.execute("UPDATE jobs SET status='failed',last_result=? WHERE status='pending'", (info,))
                db.execute("UPDATE jobs SET status='review',last_result='提交后连接中断，请核对，禁止自动重发。' WHERE status='sending'")
                db.execute("UPDATE replies SET enabled=0,revision=revision+1,info=? WHERE enabled<>0", (info,))

    def _end(self, state):
        host, self.host = self.host, None
        self.hidden = False
        self.loading_since = None
        self.state = state
        try:
            self._invalidate("独立会话已断开，未补发。请重新核对并设置。")
        finally:
            if host:
                host.close()

    def close(self):
        self.stop.set()
        with self.lock:
            try:
                self._end("idle")
            finally:
                if self.db is not None:
                    self.db.close()
                    self.db = None
                if self.owner:
                    self.owner.close()
                    self.owner = None

    def _loop(self):
        while not self.stop.wait(2):
            with self.lock:
                if not self.host or self.stop.is_set():
                    continue
                try:
                    self.tick()
                except Exception:
                    self.fault = "独立收发检查中断，已停止执行。请核对任务记录。"
                    with suppress(Exception):
                        self._end("lost")

    def _call(self, data, **kwargs):
        if not self.host:
            raise ValueError(STATES[self.state])
        try:
            return self.host.call(data, **kwargs)
        except OSError:
            self._end("lost")
            raise ValueError(STATES["lost"]) from None

    def _ready(self, op, **kwargs):
        if not self.session:
            raise ValueError(STATES[self.state])
        res = self._call(dict(op=op, session=self.session, **kwargs))
        if res.get("state") == "blocked":
            self.fault = ""
            self._end("blocked")
            raise ValueError(STATES["blocked"])
        if res.get("state", "ready") != "ready" or res.get("session", self.session) != self.session:
            self._invalidate("独立会话状态变化，请重新核对。")
            self.state = "changed"
            raise ValueError(STATES["changed"])
        if "error" in res:
            raise ValueError(ERRORS.get(res["error"], "无法再核对该会话。"))
        return res

    def _status(self):
        return dict(state=self.state, connected=bool(self.host), name=self.name, hidden=self.hidden,
                    info=self.fault or STATES[self.state], checked=self.checked,
                    active=len(self.watches), scheduled=len(self.plans))

    def tick(self):
        state = self._call({"op": "status"})
        self.checked = int(time.time())
        self.state = state.get("state")
        if self.state not in STATES:
            self.state = "incompatible"
        if self.state == "blocked":
            self.fault = ""
            self._end("blocked")
            return
        if self.state == "loading":
            if self.loading_since is None:
                self.loading_since = time.monotonic()
            if time.monotonic() - self.loading_since >= 45:
                self._end("unavailable")
                return
        else:
            self.loading_since = None
        if self.state == "ready" and not state.get("session"):
            self.state = "incompatible"
        if self.state != "ready":
            if self.session:
                self._invalidate("网页版登录已失效，请重新确认。")
            return
        if self.session != state["session"]:
            if self.session:
                self._invalidate("登录账号或会话变化，请重新确认。")
            self.session = state["session"]
            self.name = state.get("name", "")
            self._call("HIDE")
            self.hidden = True
        if self.watches:
            batch = self._ready("poll")
            if batch.get("dropped"):
                self.fault = "新消息过多，已跳过积压的文字。"
            for event in batch["queue"]:
                if self.stop.is_set() or not self.session:
                    return
                self._event(event)
        if self.plans:
            for row in self.db.execute("SELECT * FROM jobs WHERE status='pending' AND due<=? ORDER BY due,id LIMIT 10",
                                       (int(time.time()),)).fetchall():
                if self.stop.is_set() or not self.session:
                    return
                self._dispatch(row)

    def _lookup(self, target):
        if not isinstance(target, str) or len(target)>120:
            raise ValueError("搜索内容过长。")
        result = self._ready("lookup", target=target.strip())
        if not result.get("items"):
            raise ValueError("网页版通讯录尚未同步，请稍后查找。" if not result.get("loaded") else
                             "网页版已同步的好友和群聊中没有匹配。请尝试备注、昵称或群名。")
        return result

    def _resolve(self, target, *, group=False, exact=False):
        if not target.strip():
            raise ValueError("请输入收件人。")
        result = self._lookup(target)
        items = result["items"]
        matches = [item for item in items if item["target"] == target]
        if not matches and not exact and result["total"] == 1:
            matches = items
        if len(matches)!=1 or matches[0]["ambiguous"]:
            raise ValueError("请点「模糊查找」选择完整名称。遇到同名，请先设置唯一备注。")
        item = matches[0]
        if group and not item["group"]:
            raise ValueError("请选择群聊后再 @ 成员。")
        return item

    def _bind(self, item, mention=""):
        bind = dict(peer=item["peer"], target=item["target"], mention=mention)
        res = self._ready("verify", **bind)
        if res.get("ok") is not True or (mention and not res.get("member")):
            raise ValueError("会话或群成员无法核对。")
        return dict(bind, member=res.get("member", ""))

    @staticmethod
    def _members(d):
        if d.get("rotate"):
            names = [agent.normalize_mention(v) for v in d.get("members","").splitlines() if v.strip()]
            if not 2 <= len(names) <= 50:
                raise ValueError("请填写 2 至 50 位轮换成员。")
            return names
        return [agent.normalize_mention(d.get("mention", ""))]

    def _prepare(self, d):
        names = self._members(d)
        item = self._resolve(d["target"], group=bool(names[0]) or d.get("rotate"))
        binds = {name:self._bind(item,name) for name in names}
        if d.get("expected") and d["expected"] != item["peer"]:
            raise ValueError("之前选中的会话已变化，请重新选择。")
        ticket = secrets.token_hex(20)
        self.tickets[ticket] = (time.monotonic(), binds, d.get("message"), d.get("id"), names)
        while len(self.tickets)>24:
            self.tickets.popitem(last=False)
        return dict(target=item["target"], alias=item["alias"], group=item["group"], webTicket=ticket)

    def _authorized(self, d):
        saved = self.tickets.pop(d.get("webTicket"), None)
        if not saved or time.monotonic()-saved[0]>120 or saved[2:]!=(d.get("message"),d.get("id"),self._members(d)):
            raise ValueError("确认已失效，请重新核对本次任务。")
        for binding in saved[1].values():
            if binding["target"] != d["target"] or not self._ready("verify", **binding).get("ok"):
                raise ValueError("收件人或群成员已变化。")
        return saved[1]

    def _send(self, bind, text):
        # A timeout after submission is inconclusive. Only poll the original object,
        # never re-submit or fall back to Windows, even if the WebView goes away.
        try:
            result = self._ready("send", **bind, text=text)
        except ValueError as error:
            if self.session and str(error) in ERRORS.values():
                return "failed", str(error)
            return "review", "独立会话中断，请在微信核对，助手不会重发。"
        for _ in range(12):
            if result.get("status") != "submitted" or self.stop.wait(.25):
                break
            try:
                result.update(self._ready("receipt", ref=result["ref"]))
            except (ValueError, KeyError):
                return "review", "发送回执中断，请在微信核对。"
        if result.get("status") == "sent":
            return "sent", "网页版已返回发送成功。"
        if result.get("status") == "failed":
            return "failed", "网页版返回发送失败，请检查登录状态。"
        return "review", "未收到明确回执，请先查看微信。助手不会自动重发。"

    def _dispatch(self, row):
        jid = row["id"]
        plan = self.plans.get(jid)
        now = int(time.time())
        with self.db as db:
            if not db.execute("UPDATE jobs SET status='sending' WHERE id=? AND status='pending'", (jid,)).rowcount:
                raise ValueError("任务状态已变更。")
        if not plan or (row["target"], row["mention"]) != (plan["target"],plan["mention"]):
            status, info = "failed", "原会话已失效，请重新编辑任务。"
        elif now-row["due"] >= agent.GRACE_SECONDS:
            status, info = "failed", "已超过计划 15 分钟，未补发。"
        else:
            status, info = self._send(plan, row["message"])
        with self.db as db:
            if status=="sent" and (row["repeat_seconds"] or row["cron"]):
                agent.resolve(db, row, int(time.time()), 5, info)
                status = "pending"
            else:
                db.execute("UPDATE jobs SET status=?,last_result=? WHERE id=?", (status,info,jid))
                self.plans.pop(jid,None)
        return dict(id=jid,status=status,info=info)

    def _submit(self, op, d):
        target, message, mention = agent.immediate_fields(d["target"],d["message"],d.get("mention",""))
        if len(target)>120 or len(message)>1000 or d.get("titleKey") or d.get("title_key"):
            raise ValueError("请重新选择网页版收件人，正文最多 1000 个字。")
        bindings = self._authorized(d)
        if op=="add":
            config,_ = mobile.fields(d,channel_db=self.db)
            ids = agent.add_jobs(self.db,**config)
            for jid,member in zip(ids,self._members(d)):
                self.plans[jid] = bindings[member]
            return ids
        if d.get("rotate"):
            raise ValueError("轮换提醒请使用计划发送。")
        if "id" in d:
            jid = d["id"]
            row = self.db.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
            if not agent.can_send_now(row) or agent.job_version(row)!=d.get("version") or (
                    row["target"],row["message"],row["mention"]) != (target,message,mention):
                raise ValueError("原任务已经变化，请刷新。")
            with self.db as db:
                db.execute("UPDATE jobs SET status='pending',due=? WHERE id=?", (int(time.time()),jid))
        else:
            jid = agent.add_job(self.db,target,message,"now","once",mention)
        self.plans[jid] = bindings[mention]
        return self._dispatch(self.db.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone())

    def _event(self, event):
        watch = self.watches.get(event["tag"])
        now = int(time.time())
        if not watch or event["id"] in self.seen or abs(now-event["ts"])>90:
            return
        self.seen[event["id"]] = True
        if len(self.seen)>4096:
            self.seen.popitem(last=False)
        rid, bind = watch
        row = self.db.execute("SELECT * FROM replies WHERE id=? AND enabled<>0",(rid,)).fetchone()
        if not row or row["target"]!=bind["target"]:
            return
        reason = reply.match(row,event["text"])
        if not reason and row["cooldown"] and row["attempted"]+row["cooldown"]*60>now:
            reason = "冷却中，已跳过"
        if not reason and row["enabled"]==2:
            reason = "试运行命中，未发送"
        if reason:
            with self.db as db:
                db.execute("UPDATE replies SET checked=?,info=? WHERE id=?", (now,reason,rid))
                reply.activity(db,rid,now,"试运行" if row["enabled"]==2 else "跳过",reason)
            return
        with self.db as db:
            db.execute("UPDATE replies SET checked=?,attempted=?,result='等待回执' WHERE id=?", (now,now,rid))
        status,info = self._send(bind,row["answer"])
        if status!="sent":
            self._unwatch(rid)
            info += " 已暂停规则。"
        with self.db as db:
            db.execute("""UPDATE replies SET info=?,result=?,enabled=?,revision=revision+1 WHERE id=?""",
                       (info,info,int(status=="sent"),rid))
            reply.activity(db,rid,now,{"sent":"已发送","failed":"未发送","review":"待核对"}[status],info)

    def _unwatch(self, rid):
        for tag, (match, _) in list(self.watches.items()):
            if rid is None or match==rid:
                self.watches.pop(tag, None)
                if self.session:
                    self._ready("unwatch", tag=tag)

    def _listing(self):
        rows = self.db.execute("SELECT * FROM replies ORDER BY id DESC")
        events = self.db.execute("SELECT * FROM reply_activity ORDER BY id DESC LIMIT 50")
        return dict(rules=[dict(r,dry=r["enabled"]==2,route="独立收发") for r in rows],
                    activity=[dict(r) for r in events])

    def _replies(self,d):
        op,rid = d.get("op"),d.get("id")
        if op=="list":
            return self._listing()
        if op=="lookup":
            return self._lookup(d.get("target",""))
        if op=="simulate":
            cfg = reply.fields(d)
            return {"preview":reply.match(cfg,d.get("sample")) or "将回复「"+cfg["answer"]+"」"}
        if op=="stop":
            self._unwatch(None)
            with self.db as db:
                db.execute("UPDATE replies SET enabled=0,revision=revision+1,info='已暂停' WHERE enabled<>0")
            return self._listing()
        if op!="save" or rid is not None:
            row = self.db.execute("SELECT * FROM replies WHERE id=?", (rid,)).fetchone()
            if not row or row["revision"]!=d.get("revision"):
                raise ValueError("规则已更新，请刷新。")
        if op=="save":
            cfg = reply.fields(d)
            if cfg["title_key"]:
                raise ValueError("独立收发不使用电脑版标题。")
            if self.db.execute("SELECT 1 FROM replies WHERE target=? AND id<>?",
                               (cfg["target"],rid or 0)).fetchone():
                raise ValueError("此会话已有规则，请编辑原规则。")
            if rid:
                self._unwatch(rid)
            with self.db as db:
                if not rid:
                    db.execute("""INSERT INTO replies(target,kind,keyword,answer,cooldown)
                       VALUES(:target,:kind,:keyword,:answer,:cooldown)""",cfg)
                else:
                    db.execute("""UPDATE replies SET target=:target,kind=:kind,keyword=:keyword,answer=:answer,
                        cooldown=:cooldown,enabled=0,checked=0,result='',attempted=0,revision=revision+1,
                        info='已编辑，请重新启用' WHERE id=:id""",dict(cfg,id=rid))
                    db.execute("DELETE FROM reply_activity WHERE rule_id=?", (rid,))
        elif op=="delete":
            self._unwatch(rid)
            with self.db as db:
                db.execute("DELETE FROM replies WHERE id=?", (rid,))
                db.execute("DELETE FROM reply_activity WHERE rule_id=?", (rid,))
        elif op=="toggle":
            if type(d.get("enabled")) is not bool or type(d.get("dry",False)) is not bool:
                raise ValueError("请选择暂停、试运行或启用。")
            mode = (2 if d.get("dry") else 1) if d["enabled"] else 0
            if mode:
                item = self._resolve(row["target"],exact=True)
                if item["group"]!=(row["kind"]=="group"):
                    raise ValueError("会话类型与规则不符，请编辑规则。")
                binding = self._bind(item)
            self._unwatch(rid)
            with self.db as db:
                db.execute("UPDATE replies SET enabled=0,info='已暂停',revision=revision+1 WHERE id=?", (rid,))
            if mode:
                tag = secrets.token_hex(16)
                if not self._ready("watch",tag=tag,**binding).get("ok"):
                    raise ValueError("监听无法启用，已暂停。")
                self.watches[tag] = (rid,binding)
                with self.db as db:
                    db.execute("UPDATE replies SET enabled=?,checked=?,info='已开始监听新文字' WHERE id=?",
                               (mode,int(time.time()),rid))
        else:
            raise ValueError("未知的独立回复操作。")
        return self._listing()

    def request(self, op, d):
        with self.lock:
            if self.stop.is_set():
                raise ValueError("助手已退出。")
            if op=="status":
                return self._status()
            self._open()
            if op=="start":
                if self.state == "blocked":
                    raise ValueError(STATES["blocked"])
                if not self.host:
                    self.host = self.factory()
                    self.state,self.fault,self.checked = "loading","",0
                    self.loading_since = time.monotonic()
                    if self.background and self.thread is None:
                        self.thread = threading.Thread(target=self._loop,daemon=True)
                        self.thread.start()
                else:
                    self._call("SHOW")
                    self.hidden = False
                return self._status()
            if op=="hide":
                self._call("HIDE")
                self.hidden = True
                return self._status()
            if op=="disconnect":
                self._end("idle")
                self.fault = ""
                return self._status()
            if op=="jobs":
                rows = self.db.execute("""SELECT * FROM jobs ORDER BY status IN ('pending','sending') DESC,
                         CASE WHEN status IN ('pending','sending') THEN due END,id DESC""")
                return [dict(mobile.job_view(row),web=True) for row in rows]
            if op=="preview":
                cfg,lines = mobile.fields(dict(d,target="预览",message="预览"),channel_db=self.db)
                if cfg["cycle"]:
                    due,_,_ = agent.schedule_start(cfg["time"],"once")
                    lines.append(mobile.stamp(due+len(lines)*agent.REPEAT["weekly"])+"  @"+cfg["rotation"][0]+"（下一轮）")
                return lines
            if op=="lookup":
                return self._lookup(d.get("target",""))
            if op=="check":
                item = self._resolve(d["target"],group=d.get("group"))
                self._bind(item,d.get("mention",""))
                return "已核对网页版"+("群聊" if item["group"] else "好友")+"「"+item["target"]+"」。"
            if op=="prepare":
                return self._prepare(d)
            if op in ("send","add"):
                return self._submit(op,d)
            if op=="replies":
                return self._replies(d)
            if op in ("edit","delete","cancel"):
                jid = d.get("id")
                if op=="cancel":
                    if d.get("rotation"):
                        count = agent.cancel_rotation(self.db,jid)
                    else:
                        count = int(agent.cancel_job(self.db,jid,d.get("version","")))
                    live = {r[0] for r in self.db.execute("SELECT id FROM jobs WHERE status='pending'")}
                    self.plans = {k:v for k,v in self.plans.items() if k in live}
                    return count
                if d.get("confirmed") is not True:
                    raise ValueError("请确认本次更改。")
                change = None
                if op=="edit":
                    change,_ = mobile.fields(d,channel_db=self.db)
                    change.update(firstDue=d.get("firstDue"))
                    binding = self._bind(self._resolve(change["target"],exact=True),change["mention"])
                agent.change_job(jid,d["version"],change,channel_db=self.db)
                if op=="edit":
                    self.plans[jid] = binding
                else:
                    self.plans.pop(jid,None)
                return jid
            raise ValueError("独立通道不支持该操作。")
