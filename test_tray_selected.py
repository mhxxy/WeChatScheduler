"""R14 interactive recovery and tray checks. No Weixin discovery or shell calls."""
from ctypes import wintypes as win
import json
from unittest.mock import patch

import wechat_agent as agent
import wechat_link as link
import wechat_resident as resident
from wechat_instant import Tickets
from test_instant import mock_window, rejected
from test_legacy import FORM
from test_tray_window import owner, user


def minimized_controls():
    # A never-shown mock with WinForms MSAA elements. Only the test adapter
    # reports WS_VISIBLE + iconic, without a drawable chat or primary handle.
    with mock_window(legacy=FORM) as root:
        hwnd=int((root/"handle").read_text())
        src=agent.VISION_SCRIPT.read_text(encoding="utf-8-sig")
        src=src.replace("MainWindowHandle=[IntPtr]::Zero;MainWindowTitle=''","MainWindowHandle=[IntPtr]"+str(hwnd)+";MainWindowTitle='微信'")
        src=src.replace(f" -or [WeChatScreen]::IsWindowVisible([IntPtr]{hwnd})","")
        for func in ("IsWindowVisible","IsIconic"):
            src=src.replace('[DllImport("user32.dll")] public static extern bool '+func+'(IntPtr window);',
                            'public static bool '+func+'(IntPtr window){ return window.ToInt64()=='+str(hwnd)+'; }')
        # Use the original size of the hidden mock in place of shell placement.
        src=src.replace('if(!IsIconic(h)) return true;', 'if(h.ToInt64()=='+str(hwnd)+' || !IsIconic(h)) return true;')
        src=src.replace('$readable=Test-BackgroundPage','$readable=$false')
        assert "Get-Process" not in src and "extern bool EnumWindows" not in src
        agent.VISION_SCRIPT.write_text(src,encoding="utf-8-sig")
        path=root/"LegacyChat.cs"
        code=path.read_text(encoding="utf-8-sig")
        for func in ("IsWindowVisible","IsIconic"):
            code=code.replace('[DllImport("user32.dll")] static extern bool '+func+'(IntPtr h);',
                              'static bool '+func+'(IntPtr h){return h.ToInt64()=='+str(hwnd)+';}')
        path.write_text(code,encoding="utf-8-sig")
        tickets=Tickets()
        view=agent.prepare_from_ui(dict(target="模拟好友甲",titleKey="a"*64,immediate=True),tickets)
        assert view["trayMinimized"] and view["reselect"] and view["trayProvider"]=="MSAA",view
        assert not (root/"typed").exists()
        reply=agent.send_now(target=view["target"],message="小窗模拟",instant=tickets,ticket=view["trayTicket"])
        assert reply["status"]=="submitted",reply
        assert (root/"sent").read_text(encoding="utf8").splitlines()==["小窗模拟"]
        print("PASS minimized MSAA, no drawable frame, one verified mock submission, no focus",flush=True)


def selected():
    old = dict(target="模拟好友 0", titleKey="a"*64, immediate=True)
    tickets = Tickets()
    with mock_window(legacy=FORM.replace("模拟好友甲", "\x7f \x7f模拟好友🍼")) as root:
        code, result = agent.check_chat(old["target"], title_key=old["titleKey"])
        assert code==0 and "模拟好友🍼" in result, (code,result)
        view=agent.prepare_from_ui(old, tickets)
        assert view["target"]=="模拟好友🍼" and view["reselect"] and view["trayRoute"]=="current", view
        assert not any((root/name).exists() for name in ("sent","typed","selected"))
        def submit():
            return agent.send_now(target=view["target"],message="仅模拟",instant=tickets,ticket=view["trayTicket"])
        assert submit()["status"]=="submitted"
        rejected(submit, "未重复发送")
        rejected(lambda:tickets.take(view["trayTicket"],view["target"]), "过期")
        assert (root/"sent").read_text(encoding="utf8").splitlines()==["仅模拟"]
        print("PASS hidden selected OCR alias, DEL prefix, preview, one use and no activation",flush=True)
    with mock_window(legacy=FORM) as root:
        rejected(lambda:agent.prepare_from_ui(old, tickets),"无法核对已选标题")
        for opts in (dict(mention="成员"),dict(rotate=True),dict(id=8),dict(immediate=False),dict(group=True),dict(titleKey="g:"+"c"*64)):
            rejected(lambda:agent.prepare_from_ui(dict(old,**opts), tickets), "按原会话")
        assert not any((root/name).exists() for name in ("sent","typed","selected"))
        print("PASS no unrelated suffix substitution or retry of groups, jobs, schedules and mentions",flush=True)


def record(name, hwnd, ticket):
    return dict(target=name,kind="friend",ticket=ticket,process=owner(hwnd),hwnd=hwnd,
                x=-21064,y=23040,bits=0,onScreen=False,proof="d"*64,keep=True,
                state="unavailable",checkedInfo="模拟")


def bound():
    with mock_window() as root:
        hwnd=int((root/"handle").read_text())
        name="模拟好友🍼"
        item=record(name,hwnd,"1"*32)
        old=dict(target="模拟好友 0",titleKey="e"*64,immediate=True)
        tickets=Tickets()
        entries={name:item}
        def fake(script,payload):
            assert script==agent.VISION_SCRIPT and payload["background"]
            if payload["mode"]=="recheck":
                assert payload["selectedPreview"]
                return 0,'{"hiddenSelection":true}'
            assert payload["mode"]=="lookup" and payload["link"]==item and payload["trayOnly"]
            return 0,json.dumps(dict(controls=True,target=name,independent=True))
        with patch.object(link,"read",return_value=entries),patch.object(agent,"_run_script",side_effect=fake) as run:
            view=agent.prepare_from_ui(old,tickets)
            assert view["target"]==name and view["trayRoute"]=="bound" and "binding" not in view
            assert run.call_count==2
            ref=tickets.take(view["trayTicket"],name)
            item["ticket"]="9"*32
            rejected(lambda:agent._send_verified_window(ref,dict(target=name,mode="send")),"已改变")
            assert run.call_count==2
            item["kind"]="group"
            rejected(lambda:agent.prepare_from_ui(old,tickets),"无法读取")
            entries.clear()
            run.side_effect=None
            run.return_value=(3,"原会话已变化")
            rejected(lambda:agent.prepare_from_ui(old,tickets),"原会话已变化")
            assert run.call_args.args[1]["mode"]=="recheck"
    print("PASS confirmation bound to cookie, protected from stale window, group substitution and title mismatch",flush=True)


def inject_layout(root, handle):
    """Only the tagged test fixture is real. No native show/position/style/taskbar call."""
    path=root/"wechat_link.ps1"
    src=path.read_text(encoding="utf-8-sig")
    start=src.index("    static void Taskbar(")
    end=src.index('    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId',start)
    code=r"""
    static string file=@"ROOT\events";
    static bool moved, shown;
    static Box position;
    static void Taskbar(IntPtr h,bool add) {
        if(h.ToInt64()!=HANDLE)throw new Exception("wrong window");
        System.IO.File.AppendAllText(file,add?"A":"D");
    }
    static bool GetWindowRect(IntPtr h,out Box r) {
        r=moved?position:new Box{Left=-998,Top=32,Right=-384,Bottom=680};
        return true;
    }
    static bool SetWindowPos(IntPtr h,IntPtr after,int x,int y,int w,int height,uint flags) {
        if(h.ToInt64()!=HANDLE || (flags&16)==0 || w!=0 || height!=0 || x<0 || y<0)
            throw new Exception("wrong target or placement");
        position=new Box{Left=x,Top=y,Right=x+614,Bottom=y+648};
        moved=true;
        if((flags&64)!=0)shown=true;
        System.IO.File.AppendAllText(file,shown?"S":"P");
        return true;
    }
    public static bool IsWindowVisible(IntPtr h) {
        return shown || !System.IO.File.Exists(file+".hidden");
    }
    public static bool IsIconic(IntPtr h) { return System.IO.File.Exists(file+".min"); }
"""
    src=src[:start]+code.replace("ROOT",str(root)).replace("HANDLE",str(handle))+src[end:]
    for signature in ("bool IsWindowVisible(","bool IsIconic(","bool GetWindowRect(","bool SetWindowPos("):
        line,=[s for s in src.splitlines() if "extern "+signature in s]
        src=src.replace(line,"")
    src=src.replace("[WeChatScreen]::VisibleWindows($ownerId)",f"@([IntPtr]{handle})")
    src=src.replace("[WeChatScreen]::IsIconic([IntPtr]$one.hwnd)","[ChatBinding]::IsIconic([IntPtr]$one.hwnd)")
    # An off-screen Form can be owned by a dummy Forms parent. Model a top-level window.
    src=src.replace("GetWindow(h,4)!=IntPtr.Zero","false").replace("GetWindow(h,4)==IntPtr.Zero","true")
    src=src.replace("GetWindowLongW(h,-20)&Tool","0&Tool")
    src=src.replace("GetWindowLongW(h,-20)&Mask","0&Mask")
    src=src.replace("int style=GetWindowLongW(h,-20);","int style=0;")
    assert "extern bool SetWindowPos" not in src and "Activator.CreateInstance" not in src
    path.write_text(src,encoding="utf-8-sig")


def taskbar():
    with mock_window(legacy=FORM.replace("$f.ShowInTaskbar=$false", "$f.Text='\x7f \x7f微信'")) as root:
        handle=int((root/"handle").read_text())
        inject_layout(root,handle)
        events=root/"events"
        tray=resident.MainTray()
        rejected(tray.park,"最小化")
        assert not events.exists()
        (root/"events.min").touch()
        with patch.object(resident,"observe",return_value="minimized") as observe:
            assert tray.park() and tray.park() and tray.status()
            assert events.read_text()=="D"
            ref=tray._receipt
            assert ref["hwnd"]==handle and ref["pid"]==owner(handle)
            tray._change("restore",**dict(ref,ticket="5"*32))
            assert events.read_text()=="D"
            observe.return_value="available"
            assert not tray.status() and not tray.restore()
            assert events.read_text()=="DA"
            observe.return_value="minimized"
            assert tray.park()
            (root/"events.hidden").touch()
            observe.return_value="tray"
            assert not tray.status() and events.read_text()=="DAD"
            rejected(tray.park,"状态已改变")
            assert events.read_text()=="DAD"
        print("PASS simulated minimized button, idempotent receipt, wrong cookie, reopen, hidden refusal",flush=True)


def recover():
    name="模拟好友🍼"
    form=FORM.replace("$f.ShowInTaskbar=$false", "$f.Text='\x7f \x7f"+name+"'")
    with mock_window(legacy=form,independent=True) as root:
        hwnd=int((root/"handle").read_text())
        inject_layout(root,hwnd)
        (root/"events.hidden").touch()
        item=record(name,hwnd,"b"*32)
        other=record("模拟其他会话",hwnd,"c"*32)
        props=dict(op="recover",target=name,ticket=item["ticket"],kind="friend",confirmed=True)
        tag="OrcaWeChat.Single."+item["ticket"]
        user.SetPropW.argtypes=(win.HWND,win.LPCWSTR,win.HANDLE)
        user.GetPropW.argtypes=(win.HWND,win.LPCWSTR)
        user.GetPropW.restype=win.HANDLE
        with patch.object(link,"read",return_value={name:item,other["target"]:other}),patch.object(link,"write") as write:
            rejected(lambda:link.manage(props),"身份已改变")
            assert not (root/"events").exists()
            assert user.SetPropW(hwnd,tag,1)
            rejected(lambda:link.manage(dict(props,op="forget")),"仍由助手托管")
            rejected(lambda:link.manage(dict(props,ticket="9"*32)),"已改变")
            with patch.object(link,"read",return_value={"模拟好友乙":dict(item,target="模拟好友乙")}):
                rejected(lambda:link.manage(dict(props,target="模拟好友乙")),"身份已改变")
            assert not (root/"events").exists()
            write.assert_not_called()
            result=link.manage(props)
            assert len(result)==1 and result[0]["target"]==other["target"]
            write.assert_called_once_with({other["target"]:other})
            assert not user.GetPropW(hwnd,tag)
            assert (root/"events").read_text()=="PSA"
            assert not any((root/k).exists() for k in ("sent","selected","typed"))
        print("PASS simulated recovery clamped to monitor, stale cookie or different title refused, single release",flush=True)


if __name__=="__main__":
    minimized_controls()
    selected()
    bound()
    taskbar()
    recover()
