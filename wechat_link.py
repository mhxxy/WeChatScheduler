"""Explicit, desktop-only bindings for WeChat's independent conversation windows.

The primary WeChat window stays in its own tray. Optional off-screen redraw
is restricted to a confirmed, parked chat with per-window consent.
"""
import json
import os
import re
import secrets
from contextlib import closing

import wechat_agent as agent


def valid_proof(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def read():
    path = agent.HOME / "tray-links.json"
    try:
        records = json.loads(path.read_text(encoding="utf8"))
        if not isinstance(records,dict) or any(
                not isinstance(item,dict) or item["target"] != name or item["kind"] not in ("friend","group")
                or not isinstance(item["ticket"],str) or len(item["ticket"]) != 32
                or type(item.get("keep",False)) is not bool
                or type(item.get("onsite",False)) is not bool
                or (item.get("onsite") and (item.get("keep") or not valid_proof(item.get("proof"))))
                or ("proof" in item and not valid_proof(item["proof"]))
                or any(type(item[k]) is not int or item[k] <= 0 for k in ("hwnd","process"))
                for name, item in records.items()):
            raise ValueError()
        return records
    except FileNotFoundError:
        return {}
    except (KeyError,TypeError,ValueError,OSError):
        raise ValueError("独立聊天绑定读取失败，已停止操作。请检查本机托盘设置。") from None


def write(records):
    path = agent.HOME / "tray-links.json"
    stage = path.with_suffix(".new")
    stage.write_text(json.dumps(records, ensure_ascii=False),encoding="utf8")
    os.replace(stage,path)


def public(records):
    return [dict({key: item[key] for key in ("target","kind","ticket","state","checkedInfo")},
                 keep=item.get("keep",False), onsite=item.get("onsite",False)) for item in records.values()]


def suggestion(records, query):
    """Resolve a name for an interactive preview only. Never use in a worker."""
    if not isinstance(query, str):
        return None
    query = query.strip()
    if query in records:
        return records[query]
    if len(agent.search_name(query)) < 2:
        return None
    matches = [record for name, record in records.items() if query in name]
    if len(matches) > 1:
        raise ValueError("匹配到多个托盘会话，请补全名称或在「托盘会话」中选择。")
    return matches[0] if matches else None


def call(op, item):
    return agent._run_script(agent.VISION_SCRIPT,dict(mode="link",operation=op,link=item,background=True))


def preview_label(name, kind, current=None):
    if current and (current["kind"]!=kind or current["target"]!=name):
        raise ValueError("原独立窗口的名称或类型不同，未更改绑定。")
    code, raw = call("review" if current else "preview", current or dict(target=name,kind=kind))
    if code:
        raise ValueError(raw[:200])
    view = json.loads(raw)
    target = view.get("target")
    if (not isinstance(target,str) or not agent.valid_target(target) or len(target)>120
            or name not in target or target.strip()!=target or target in {"微信","Weixin","WeChat"}
            or (name != target and (current or len(agent.search_name(name))<2))
            or not valid_proof(view.get("proof")) or not isinstance(view.get("png"),str)
            or not re.fullmatch("iVBORw0KGgo[A-Za-z0-9+/=]+",view["png"])):
        raise ValueError("未能确认窗口全名和标题原图，请重新核对。")
    return dict(target=target,proof=view["proof"],png=view["png"])


def mark_chat(item):
    code, raw = call("find",item)
    if code:
        raise ValueError(raw[:200])
    found = json.loads(raw)
    if any(type(found.get(k)) is not int or found[k] <= 0 for k in ("hwnd","process")):
        raise ValueError("没有唯一的独立聊天窗口。")
    return dict(item,hwnd=found["hwnd"],process=found["process"],
                x=found["x"],y=found["y"],bits=found["bits"],onScreen=found["onScreen"],
                state="pending",checkedInfo="绑定待核对，可重新检测或解除。")


def manage(data):
    action = data.get("op")
    if action == "list":
        return public(read())
    if action not in ("preview","bind","inspect","release","recover","forget","park","keep","review","renew") or data.get("confirmed") is not True:
        raise ValueError("请在电脑端确认托盘操作。")
    name = data.get("target")
    if (not isinstance(name,str) or not agent.valid_target(name) or len(name)>120 or
            name != name.strip() or name in {"微信","Weixin","WeChat"}):
        raise ValueError("请输入一个完整的聊天名称。")
    with closing(agent.database()) as db, agent.worker_lock() as lock:
        if not lock:
            raise ValueError("助手正在处理任务，请稍后重试。")
        links = read()
        current = links.get(name)
        if action in ("preview","bind"):
            if current or any(k.lstrip("\x7f ")==name for k in links) or data.get("kind") not in ("friend","group"):
                raise ValueError("请确认会话类型，已绑定的会话请直接检测。")
            if not agent.background_enabled():
                raise ValueError("请先在微信连接里启用后台发送。")
        elif not current or current["ticket"] != data.get("ticket"):
            raise ValueError("绑定已改变，请刷新后重试。")
        if action in ("review","renew"):
            if not agent.background_enabled():
                raise ValueError("请先启用后台发送。")
            view=preview_label(name,current["kind"],current)
            if action=="review":
                return view
            if view["proof"]!=data.get("proof"):
                raise ValueError("核对期间标题再次发生变化，保留原绑定。")
            if (db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='replies'").fetchone()
                    and db.execute("SELECT 1 FROM replies WHERE enabled<>0 AND target IN (?,?)",
                                   (name,agent.BOUND_PREFIX+name)).fetchone()):
                raise ValueError("请到「自动回复」对应规则点「重新核对独立窗口」，以免回复旧消息。")
            current=dict(current,proof=view["proof"])
            code, raw=call("inspect",current)
            if code or raw.startswith("仅可发送文字。"):
                raise ValueError(raw[:200])
            current.update(state="readable",checkedInfo=raw[:200])
            links[name]=current
            write(links)
            return public(links)
        if action in ("keep","park") and current.get("onsite"):
            if action!="park" or data.get("confirmMove") is not True or not agent.background_enabled():
                raise ValueError("请先确认移出屏幕并开启保持托管。")
            code,raw=call("inspect",current)
            if code:
                raise ValueError(raw[:200])
            # Persist recovery information before attempting the change, even
            # if the window stops rendering after its tool-window style is set.
            current.update(onsite=False,keep=True,state="pending",checkedInfo="正在移出屏幕，可用「找回窗口」还原。")
            write(links)
        if action == "keep":
            if type(data.get("enabled")) is not bool:
                raise ValueError("请确认是否保持这一个托盘会话。")
            if not data["enabled"]:
                current["keep"]=False
                write(links)
                return public(links)
            if not agent.background_enabled() or not valid_proof(current.get("proof")):
                raise ValueError("请启用后台发送，并用标题原图重新确认此独立窗口。")
            current["keep"]=True
            action="inspect"
        if action in ("bind","release","recover","forget"):
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='replies'").fetchone():
                clean=name.lstrip("\x7f ")
                if db.execute("SELECT 1 FROM replies WHERE enabled<>0 AND target IN (?,?,?,?)",
                              (name,agent.BOUND_PREFIX+name,clean,agent.BOUND_PREFIX+clean)).fetchone():
                    raise ValueError("请先暂停这个会话的自动回复，再更换绑定。")
        if action == "preview":
            view=preview_label(name,data["kind"])
            target=view["target"]
            if any(k.lstrip("\x7f ") == target for k in links):
                raise ValueError("该会话已绑定，请在下方选择「重新检测」或「配置自动回复」。")
            return dict(target=target,proof=view["proof"],png=view["png"])
        if action == "bind":
            item = dict(target=name,kind=data["kind"],ticket=secrets.token_hex(16))
            if "proof" in data:
                if not valid_proof(data["proof"]):
                    raise ValueError("请重新核对独立窗口的标题原图。")
                item["proof"] = data["proof"]
            current=mark_chat(item)
            # Save the original position before moving the independent window.
            links[name] = current
            write(links)
            action = "park"
        code, raw = call(action,current)
        if action in ("release","recover","forget"):
            if code:
                raise ValueError(raw[:200])
            del links[name]
        else:
            current["state"] = "unavailable" if code else "sendonly" if raw.startswith("仅可发送文字。") else "readable"
            current["checkedInfo"] = raw[:200]
        write(links)
        return public(links)


def route(payload, run):
    """Exclusive route. Never retry an operation on a different window."""
    mode = payload["mode"]
    if mode not in ("lookup","check","send","inbox","recheck","verify"):
        return run(payload)
    try:
        links = read()
    except ValueError as e:
        return 2, str(e)
    if not links:
        return run(payload)
    if mode == "inbox":
        watched, other, items = [], [], []
        for watch in payload.get("watches",[]):
            link = links.get(watch["target"])
            if not link:
                other.append(watch)
            elif link["kind"] != watch["kind"] or watch.get("titleKey"):
                items.append(dict(id=watch["id"],info="请按绑定的完整名称和类型重建规则，勿混用主窗口标题截图。"))
            else:
                watched.append(dict(watch,link=link))
        if not watched and not items:
            return run(payload)
        for batch, single in ((watched,True),(other,False)):
            if not batch:
                continue
            code, raw = run(dict(payload,watches=batch,linkedInbox=single))
            if code:
                items.extend(dict(id=w["id"],info=raw[:160]) for w in batch)
            else:
                try:
                    events = json.loads(raw)["items"]
                    valid = {w["id"] for w in batch}
                    if not isinstance(events,list) or any(e["id"] not in valid for e in events):
                        raise ValueError()
                    items.extend(events)
                except (TypeError,ValueError,KeyError):
                    return 2,"独立会话检查未完成，未触发回复。"
        return 0,json.dumps(dict(items=items))
    link = links.get(payload.get("target"))
    if not link and mode == "lookup" and payload.get("allowControls") and not payload.get("titleKey"):
        try:
            link = suggestion(links, payload.get("target"))
        except ValueError as exc:
            return 3, str(exc)
        if link:
            payload = dict(payload, target=link["target"])
    if not link:
        return run(payload)
    if payload.get("selectedPreview") and mode in ("check","recheck") and payload.get("titleKey"):
        return 0,'{"hiddenSelection":true}'
    # The last check is a snapshot. A confirmed window that was temporarily
    # blank can recover. The worker rechecks the ticket, parking, title and
    # composer on this exact HWND before doing anything, never another window.
    if link["state"] != "readable" and (
            link["state"] not in ("unavailable","sendonly") or not valid_proof(link.get("proof"))):
        return 2,"该独立窗口上次未通过核对。请在「托盘会话」中重新检测或解除绑定。"
    if payload.get("titleKey") or payload.get("mention") or mode in ("recheck","verify"):
        return 3,"独立会话仅支持完整名称的普通文字。请勿混用主窗口标题绑定或群聊 @。"
    if payload.get("autoKind") and payload["autoKind"] != link["kind"]:
        return 3,"独立聊天的类型与规则不符。"
    if mode == "lookup" and not payload.get("allowControls"):
        return 3,"已绑定独立会话，请使用完整名称，无需模糊查找。"
    code, raw = run(dict(payload,link=link))
    if not code and mode=="lookup" and payload.get("trayOnly"):
        # Keep the previously bound HWND, window cookie and proof private to
        # this preview. A release/rebind must invalidate the confirmation.
        if not valid_proof(link.get("proof")):
            return 3, "请先重新核对独立窗口的标题原图。"
        info=json.loads(raw)
        if info.get("target")!=link["target"] or info.get("controls") is not True:
            return 3,"独立会话已变化，请重新核对。"
        info["instant"]=dict(route="bound",target=link["target"],kind=link["kind"],hwnd=link["hwnd"],
                             pid=link["process"],binding=link["ticket"],proof=link["proof"],visible=False)
        raw=json.dumps(info)
    return code, raw
