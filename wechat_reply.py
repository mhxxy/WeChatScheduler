"""Opt-in, per-conversation replies. Incoming text and screenshots are never stored."""
import json
import re
import sqlite3
import secrets
import time
from contextlib import closing

import wechat_agent as agent
import wechat_link


def setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS reply_activity (
        id INTEGER PRIMARY KEY AUTOINCREMENT, rule_id INTEGER NOT NULL,
        stamp INTEGER NOT NULL, state TEXT NOT NULL, detail TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS replies (
        id INTEGER PRIMARY KEY AUTOINCREMENT, target TEXT NOT NULL UNIQUE,
        kind TEXT NOT NULL, keyword TEXT NOT NULL, answer TEXT NOT NULL,
        cooldown INTEGER NOT NULL, enabled INTEGER NOT NULL DEFAULT 0,
        revision INTEGER NOT NULL DEFAULT 1, seen TEXT NOT NULL DEFAULT '',
        checked INTEGER NOT NULL DEFAULT 0, attempted INTEGER NOT NULL DEFAULT 0,
        result TEXT NOT NULL DEFAULT '', info TEXT NOT NULL DEFAULT '待启用')""")
    if "title_key" not in {r[1] for r in db.execute("PRAGMA table_info(replies)")}:
        with db:
            db.execute("BEGIN IMMEDIATE")
            if "title_key" not in {r[1] for r in db.execute("PRAGMA table_info(replies)")}:
                db.execute("ALTER TABLE replies ADD COLUMN title_key TEXT NOT NULL DEFAULT ''")


def fields(data):
    def text(name, size, optional=False):
        value = data.get(name, "")
        if not isinstance(value, str) or len(value) > size or any(ord(c)<32 for c in value):
            raise ValueError("请填写长度合适的单行文字。")
        if not optional and not value.strip():
            raise ValueError("请填写完整聊天标题和回复内容。")
        return value.strip()
    kind, minutes = data.get("kind"), data.get("cooldown")
    if kind not in ("friend", "group"):
        raise ValueError("请选择好友或群聊。")
    if type(minutes) is not int or not 0 <= minutes <= 1440:
        raise ValueError("冷却时间请填写 0 至 1440 的整数，单位为分钟。填 0 表示不冷却。")
    key=data.get("titleKey","")
    agent.title_options(key)
    if key and key.startswith("g:") != (kind=="group"):
        raise ValueError("会话类型不匹配，请重新查找。")
    return dict(target=text("target",120), title_key=key, kind=kind, keyword=text("keyword",80,True),
                answer=text("answer",1000), cooldown=minutes)


def match(rule, incoming):
    if not isinstance(incoming,str) or not incoming.strip() or len(incoming)>2000:
        return "没有识别到可核对的文字"
    def compact(text):
        return "".join(text.split())
    if compact(incoming) == compact(rule["answer"]):
        return "与回复内容相同，已跳过"
    if compact(rule["keyword"]) not in compact(incoming):
        return "未命中关键词"
    return ""


def initial_observation(row):
    """Read one explicitly enabled linked chat, never send or poll other rules."""
    target = agent.chat_name(row)
    watch = dict(id=row["id"],target=target,kind=row["kind"],titleKey="",seen="",cooling=True)
    try:
        code, raw = agent.run_desktop_script(agent.VISION_SCRIPT,dict(mode="inbox",background=True,watches=[watch]))
        if not code:
            item, = json.loads(raw)["items"]
            if (item["id"] == row["id"] and item.get("target") == target and item.get("kind") == row["kind"]
                    and digest(item.get("seen")) and not item.get("incoming")):
                return item["seen"]
    except (OSError,RuntimeError,ValueError,KeyError,TypeError,AttributeError):
        pass
    return ""



def attach_window(data, install):
    """Desktop only. Confirm a full native title for exactly one existing rule.

    An unbound chat stays in place. An existing link must still be the same
    marked HWND. Never infer a recipient from a substring in the timer.
    """
    rid = data.get("id")
    if type(rid) is not int or data.get("op") not in ("preview","attach"):
        raise ValueError("请选择要关联的规则。")
    if not agent.background_enabled():
        raise ValueError("请先开启电脑版后台发送。")
    with closing(agent.database()) as db, agent.worker_lock() as acquired:
        if not acquired:
            raise ValueError("后台正在核对消息，请稍后再试。")
        setup(db)
        rule=db.execute("SELECT * FROM replies WHERE id=?",(rid,)).fetchone()
        if not rule or rule["revision"]!=data.get("revision"):
            raise ValueError("规则已更新，请刷新后再核对。")
        original=agent.chat_name(rule)
        kind=rule["kind"]
        links=wechat_link.read()
        query=original.lstrip("\x7f ")
        if rule["title_key"] and query not in links:
            # Old OCR can append a spaced zero in place of a final emoji.
            query=re.sub(r"(?<=[\u3400-\u9fff])\s+0$","",query)
        current=wechat_link.suggestion(links,query)
        if current and current["kind"]!=kind:
            raise ValueError("独立窗口与规则的好友或群聊类型不同，请先检查规则。")
        view=wechat_link.preview_label(current["target"] if current else query,kind,current)
        name=view["target"]
        if not current and any(k.lstrip("\x7f ")==name for k in links):
            raise ValueError("该独立窗口已有绑定，请按完整名称重新核对。")
        others=db.execute("SELECT * FROM replies WHERE id<>?",(rid,))
        if any(agent.chat_name(r).lstrip("\x7f ")==name for r in others):
            raise ValueError("「"+name+"」已有另一条规则。请编辑原规则，避免重复回复。")
        binding=current["ticket"] if current else ""
        if data["op"]=="preview":
            return dict(view,binding=binding,onsite=not current or bool(current.get("onsite")))
        if (data.get("confirmed") is not True or data.get("target")!=name or
                data.get("binding")!=binding or data.get("proof")!=view["proof"]
                or data.get("enabled")!=rule["enabled"]):
            raise ValueError("规则、窗口或标题发生变化，未切换。请重新确认。")
        if current:
            entry=dict(current,proof=view["proof"])
        else:
            entry=wechat_link.mark_chat(dict(target=name,kind=kind,onsite=True,
                    proof=view["proof"],ticket=secrets.token_hex(16)))
        # Read only this one chat, with no comparison point, before switching.
        # Failure or cancellation leaves the original rule and links intact.
        try:
            watch=dict(id=rid,target=name,kind=kind,link=entry,seen="",cooling=True,titleKey="")
            code,raw=agent._run_script(agent.VISION_SCRIPT,dict(
                mode="inbox",background=True,linkedInbox=True,watches=[watch]))
            if code:
                raise ValueError(raw[:180])
            items=json.loads(raw).get("items")
            event=items[0] if isinstance(items,list) and len(items)==1 else {}
            if (not isinstance(event,dict) or event.get("id")!=rid or event.get("target")!=name
                    or event.get("kind")!=kind or event.get("independent") is not True
                    or not digest(event.get("seen")) or event.get("incoming")):
                detail=event.get("info","") if isinstance(event,dict) else ""
                raise ValueError(str(detail)[:160] or "未能读取独立窗口，规则未更改。")
            active=bool(rule["enabled"])
            if active:
                install()
            entry.update(state="readable",checkedInfo="已核对独立聊天。"+
                ("保留原位置，请勿最小化或关闭该窗口。" if entry.get("onsite") else "已使用托管窗口。"))
            now=int(time.time())
            info="初始检查通过，等待对方发来下一条文字" if active else "独立窗口已核对，请试运行或启用"
            updated=False
            try:
                with db:
                    changed=db.execute("""UPDATE replies SET target=?,title_key='',revision=revision+1,
                        seen=?,checked=?,info=? WHERE id=? AND revision=?""",
                        (name,event["seen"] if active else "",now if active else 0,info,rid,rule["revision"]))
                    if changed.rowcount!=1:
                        raise ValueError("规则已变化，未切换。")
                    activity(db,rid,now,"就绪" if active else "已核对",info)
                    wechat_link.write({**links,name:entry})
                    updated=True
            except Exception:
                if updated:
                    wechat_link.write(links)
                raise
        except Exception:
            if not current:
                wechat_link.call("release",entry)
            raise
        return dict(target=name,links=wechat_link.public({**links,name:entry}),info=info)


def manage(data, install):
    action = data.get("op")
    if action == "lookup":
        query = data.get("target","")
        entry = wechat_link.suggestion(wechat_link.read(),query)
        if entry:
            result = agent.current_chat(query,lookup=True,allow_controls=True)
            if not result.get("independent") or result["target"] != entry["target"]:
                raise ValueError("托盘会话已变化，请重新核对。")
            return dict(result,group=entry["kind"] == "group")
        return agent.current_chat(query,lookup=True)
    if action == "simulate":
        rule = fields(data)
        reason = match(rule, data.get("sample"))
        return {"preview": reason or "将回复「" + rule["answer"] + "」"}
    with closing(agent.database()) as db:
        setup(db)
        def listing():
            rows = db.execute("""SELECT id,target,title_key,kind,keyword,answer,cooldown,enabled,
                revision,checked,attempted,result,info,seen<>'' AS observed FROM replies ORDER BY id DESC""")
            activity=db.execute("""SELECT rule_id,stamp,state,detail FROM reply_activity
                ORDER BY id DESC LIMIT 50""")
            try:
                links = wechat_link.read()
            except ValueError:
                links = None  # A malformed binding must not prevent pausing a rule.
            rules = []
            for row in rows:
                target = agent.chat_name(row)
                entry = (links or {}).get(target)
                route = "主窗口" if links is not None else "托盘配置读取失败"
                if entry:
                    if row["title_key"] or row["kind"] != entry["kind"]:
                        route = "托盘绑定与规则不符"
                    elif entry.get("onsite"):
                        route = "独立窗口" if entry["state"]=="readable" else "独立窗口待检查"
                    else:
                        route = {"readable":"托盘会话", "sendonly":"托盘仅可发送"}.get(
                            entry.get("state"), "托盘会话待检测")
                rules.append(dict(row,target=target,dry=row["enabled"]==2,route=route))
            return {"rules":rules,"activity":[dict(row) for row in activity]}
        if action == "list":
            return listing()
        if action not in ("save","toggle","delete","stop"):
            raise ValueError("未知的自动回复操作。")
        with agent.worker_lock() as acquired, db:
            if not acquired:
                raise ValueError("后台正在核对消息，设置尚未改变，请稍后重试。")
            rid = data.get("id")
            if action == "stop":
                db.execute("UPDATE replies SET enabled=0,revision=revision+1,seen='',info='已暂停' WHERE enabled IN (1,2)")
                return listing()
            if action != "save" or rid is not None:
                if type(rid) is not int:
                    raise ValueError("请选择一条规则。")
                row = db.execute("SELECT * FROM replies WHERE id=?", (rid,)).fetchone()
                if not row or data.get("revision") != row["revision"]:
                    raise ValueError("规则已更新，请刷新后核对。")
            if action == "delete":
                db.execute("DELETE FROM reply_activity WHERE rule_id=?",(rid,))
                db.execute("DELETE FROM replies WHERE id=?", (rid,))
            elif action == "toggle":
                enabled = data.get("enabled")
                dry = data.get("dry",False)
                if type(enabled) is not bool or type(dry) is not bool:
                    raise ValueError("请选择启用或暂停。")
                seen = ""
                if enabled:
                    if not agent.background_enabled():
                        raise ValueError("请先在电脑端选择后台发送模式。")
                    link = wechat_link.read().get(agent.chat_name(row))
                    if link and (row["title_key"] or row["kind"] != link["kind"]):
                        raise ValueError("请编辑规则，改用托盘会话的完整名称和类型，不要混用主窗口标题绑定。")
                    if link:
                        seen = initial_observation(row)
                        if not seen and (link.get("onsite") or link["state"] != "readable"):
                            raise ValueError("独立窗口暂时无法读取新消息。请保持独立窗口打开，切回助手并重新核对独立窗口。")
                    install()
                # Version 7 only sends enabled=1. A trial must remain inert even
                # if an older worker happens to run after a rollback.
                value = (2 if dry else 1) if enabled else 0
                checked = int(time.time()) if seen else 0
                info = "等待首次检查，旧消息将跳过" if enabled else "已暂停"
                if seen:
                    info = "已记录独立聊天的初始状态，等待新文字"
                    activity(db,rid,checked,"就绪",info)
                db.execute("""UPDATE replies SET enabled=?,revision=revision+1,seen=?,checked=?,
                              info=? WHERE id=?""", (value,seen,checked,info,rid))
            else:
                values = fields(data)
                name=values["target"]
                if db.execute("SELECT 1 FROM replies WHERE target IN (?,?) AND id<>?",
                              (name,agent.BOUND_PREFIX+name,rid or 0)).fetchone():
                    raise ValueError("同一会话只保留一条规则，请编辑已有规则。")
                values["target"]=agent.stored_target(name,values["title_key"])
                try:
                    if rid is None:
                        db.execute("""INSERT INTO replies(target,title_key,kind,keyword,answer,cooldown)
                            VALUES(:target,:title_key,:kind,:keyword,:answer,:cooldown)""",values)
                    else:
                        db.execute("DELETE FROM reply_activity WHERE rule_id=?",(rid,))
                        db.execute("""UPDATE replies SET target=:target,title_key=:title_key,kind=:kind,keyword=:keyword,
                            answer=:answer,cooldown=:cooldown,enabled=0,revision=revision+1,
                            seen='',checked=0,result='',info='已编辑，请重新启用' WHERE id=:id""",dict(values,id=rid))
                except sqlite3.IntegrityError:
                    raise ValueError("同一会话只保留一条规则，请编辑已有规则。") from None
            return listing()


def digest(value):
    return isinstance(value,str) and re.fullmatch("[a-f0-9]{64}",value) is not None


def activity(db, rid, now, state, detail):
    # Store outcomes only. No incoming text, screenshots or recipient copies.
    db.execute("INSERT INTO reply_activity(rule_id,stamp,state,detail) VALUES(?,?,?,?)",
               (rid,now,state,detail))
    db.execute("DELETE FROM reply_activity WHERE id <= (SELECT max(id)-50 FROM reply_activity)")


def poll(db, call=None, now=None):
    """Called only by the scheduled worker, after time-based jobs."""
    setup(db)
    if not db.execute("SELECT 1 FROM replies WHERE enabled IN (1,2)").fetchone():
        return
    if call is None:
        def call(payload):
            return agent.run_desktop_script(agent.VISION_SCRIPT, dict(payload, background=True))
    with agent.worker_lock() as acquired:
        if not acquired:
            return
        now = int(time.time()) if now is None else now
        rules = [dict(r,target=agent.chat_name(r)) for r in db.execute("SELECT * FROM replies WHERE enabled IN (1,2) ORDER BY checked,id")]
        if not rules:
            return
        watches = [dict(id=r["id"],target=r["target"],kind=r["kind"],titleKey=r["title_key"],
                        seen=r["seen"] if 0 <= now-r["checked"] <= 150 else "",
                        cooling=r["cooldown"] > 0 and r["attempted"] > 0 and
                        now-r["attempted"] < r["cooldown"]*60) for r in rules]
        if agent.background_enabled():
            code, raw = call({"mode":"inbox","watches":watches})
        else:
            code, raw = 2, "前台兼容模式下不自动回复"
        try:
            events = {} if code else {x["id"]:x for x in json.loads(raw)["items"]}
        except (TypeError, KeyError, ValueError):
            code, raw, events = 3,"微信状态读取失败，已跳过",{}
        acted = False
        for rule, watch in zip(rules,watches):
            rid = rule["id"]
            event = events.get(rid,{})
            seen = event.get("seen","")
            info = raw[:160] if code else str(event.get("info","会话不可见，请将它置顶"))[:160]
            if "微信已隐藏到托盘" in info:
                info = "主窗口已隐藏，这条规则没有对应的托盘会话。请在电脑端绑定独立聊天，再按完整名称设置规则。"
            attempt = False
            outcome = ""
            checked = now
            if not digest(seen):
                seen = ""
                busy = any(s in info for s in ("微信正在使用","正在使用微信","微信正在前台使用"))
                if (busy or event.get("transient") is True) and digest(watch["seen"]):
                    # Do not erase the comparison point on a single busy tick.
                    # Keep its original time so repeated pauses cannot extend
                    # the 150-second freshness window or replay stale messages.
                    seen, checked = watch["seen"], rule["checked"]
                    if busy:
                        info = "微信正在使用或窗口状态变化，已暂缓。下一轮将再次检查。"
                    else:
                        info += " 下一轮将再次检查。"
                    outcome = "暂缓"
                elif info != rule["info"]:
                    outcome = "不可用"
            elif not watch["seen"]:
                info = "已记录初始状态，等待新消息"
                outcome = "就绪"
            elif seen == watch["seen"]:
                info = "等待新消息"
            elif watch["cooling"]:
                info = "仍在冷却，本轮已跳过，冷却结束后不补发。"
                outcome = "冷却"
            elif (event.get("target")==rule["target"] and event.get("kind")==rule["kind"]
                  and digest(event.get("incomingKey")) and event.get("incoming") is True):
                reason = match(rule,event.get("text"))
                attempt = not reason
                info = reason or "正在核对回复"
                if reason:
                    outcome = "跳过"
                elif rule["enabled"] == 2:
                    # No send payload or access to the composer in trial mode.
                    attempt = False
                    outcome = "试运行"
                    info = "已识别并匹配新文字，未写入、未发送"
                elif acted:
                    # A linked chat and main-window watch may both have changed.
                    # Keep the second preview unconsumed until the next pass.
                    attempt,seen,info = False,watch["seen"],"等待下一轮核对"
            with db:
                db.execute("UPDATE replies SET checked=?,seen=?,info=? WHERE id=?", (checked,seen,info,rid))
                if outcome:
                    activity(db,rid,now,outcome,info if outcome!="不可用" else "本轮无法核对窗口，请查看规则状态")
                if attempt:
                    acted = True
                    # Commit before touching the composer. Crashes never replay this event.
                    db.execute("UPDATE replies SET attempted=?,result='结果待核对，勿重复发送' WHERE id=?", (now,rid))
            if not attempt:
                continue
            try:
                status, detail = call(dict(mode="send",target=rule["target"],message=rule["answer"],
                                           **agent.title_options(rule["title_key"]),
                                           autoKind=rule["kind"],incomingKey=event["incomingKey"]))
            except (RuntimeError,OSError):
                status,detail = 4,"操作中断，请查看微信"
            outcome = {0:"已提交",5:"已发送",4:"待核对"}.get(status,"未发送")
            with db:
                if status == 2 and event.get("independent") is True and digest(watch["seen"]):
                    # The independent-window adapter only returns 2 before
                    # touching the composer. Keep the original expiry and
                    # compare against the current incoming message next tick.
                    info = "托盘会话暂不可用，未写入。下一轮将重新核对新消息。"
                    db.execute("UPDATE replies SET seen=?,checked=?,attempted=?,result=?,info=? WHERE id=?",
                               (watch["seen"],rule["checked"],rule["attempted"],rule["result"],info,rid))
                    activity(db,rid,now,"暂缓",info)
                    continue
                activity(db,rid,now,outcome,"已核对新消息气泡" if status==5 else "请检查微信中的实际发送结果")
                db.execute("UPDATE replies SET result=?,info=? WHERE id=?",
                           (outcome+" · "+detail[:160],"等待新消息",rid))
