"""Exercise Win32 off-screen placement, OCR and output with a mock, no WeChat."""
import ctypes as ct
from ctypes import wintypes as win
import shutil
import subprocess
import tempfile
import time
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import wechat_agent as agent
import wechat_link as link
import wechat_reply as replies
from test_tray_flow import FORM, user, owner


def check(label="示例好友🍼", legacy=False, hide_with_owner=False, scheduled=False, unbound=False, onsite=False, transfer=False):
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp)
        form=FORM.replace('$f.ShowInTaskbar=$true',"$f.ShowInTaskbar=$true\n$f.Text='TestChat'")
        form=form.replace("g.Clear(Color.White);","g.Clear(Color.FromArgb(245,245,245));")
        form=form.replace("p.ExStyle|=0x08000080","p.ExStyle|=0x08000000")
        form=form.replace("[Windows.Forms.Application]::DoEvents()", "$f.Invalidate();[Windows.Forms.Application]::DoEvents()")
        if hide_with_owner:
            form=form.replace('$f.Invalidate();', '''
    if ($f.Visible -and [IO.File]::Exists($f.Log+".toTray")) { $f.Hide() }
    $f.Invalidate();''')
        form=form.replace('g.DrawString("搜索",font,Brushes.Black,90,45);','')
        form=form.replace('"模拟好友",heading,Brushes.Black,264,40','"TestChat",heading,Brushes.Black,24,29')
        form=form.replace('g.DrawString("TestChat",heading', 'g.DrawString(System.IO.File.Exists(Log+".changed")?"示例好友B":"TestChat",heading')
        form=form.replace("TestChat",label)
        if not legacy:
            form=form.replace('heading,Brushes.Black,24,29','heading,Brushes.Black,16,44')
            form=form.replace("g.FillRectangle(Brushes.LimeGreen,815,616,70,40);","")
            form=form.replace('g.DrawString("发送",font,draft.Length>0?Brushes.White:Brushes.Black,830,624);','''
                using(var small=new Font("Microsoft YaHei UI",12,FontStyle.Regular,GraphicsUnit.Pixel))
                using(var fill=new SolidBrush(draft.Length>0?Color.FromArgb(7,193,96):Color.FromArgb(237,237,237)))
                using(var text=new SolidBrush(draft.Length>0?Color.White:Color.FromArgb(158,158,158))){
                    g.FillRectangle(fill,834,637,56,24);
                    g.DrawLine(Pens.LightGray,817,640,817,657);
                    g.DrawString("发送",small,text,847,641);
                }''')
            # Only the new button centre should submit. The legacy coordinates
            # are on the top edge and would leave the draft untouched.
            form=form.replace("(m.LParam.ToInt32() & 65535)>815","(m.LParam.ToInt32() & 65535)==862")
            form=form.replace("(m.LParam.ToInt32() >> 16)>610","(m.LParam.ToInt32() >> 16)==649")
        form=form.replace("if (!Readable) return;",'if (!Readable || System.IO.File.Exists(Log+".blank")) return;')
        form=form.replace("if(bubble.Length>0) {",'''if(bubble.Length==0 && System.IO.File.Exists(Log+".hello")){
                  using(var grey=new SolidBrush(Color.FromArgb(237,237,237)))
                      g.FillRectangle(grey,72,477,110,36);
                  g.DrawString("HELLO",font,Brushes.Black,85,483);
                }
                if(bubble.Length>0) {''')
        (root/"form.ps1").write_text(form,encoding="utf-8-sig")
        proc=subprocess.Popen([str(agent.POWERSHELL),"-NoProfile","-NonInteractive","-File",
                               str(root/"form.ps1"),"-Readable"],creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            pointer=root/"mock-handle"
            for _ in range(110):
                if pointer.exists() and pointer.stat().st_size:
                    break
                assert proc.poll() is None
                time.sleep(.1)
            handle=int(pointer.read_text())
            assert owner(handle)==proc.pid and user.IsWindowVisible(handle)
            user.GetWindowLongW.argtypes=(win.HWND,ct.c_int)
            user.GetWindowRect.argtypes=(win.HWND,ct.POINTER(win.RECT))
            def position():
                rc=win.RECT()
                assert user.GetWindowRect(handle,ct.byref(rc))
                return rc.left,rc.top,user.GetWindowLongW(handle,-20)&0x40080
            original=position()
            text=agent.VISION_SCRIPT.read_text(encoding="utf-8-sig")
            start=text.index("    $processes = @(Get-Process -Name Weixin")
            end=text.index("    $windows = @($processes",start)
            if unbound:
                end=text.index("    if ($windows.Count -gt 1)",start)
                text=text[:start]+f"    $processes=@(@{{Id={proc.pid}}});$windows=@()\n"+text[end:]
            else:
                text=text[:start]+"    throw 'primary window must not be used'\n"+text[end:]
            # Model an unrelated foreground program in this fixture only.
            # Keep the actual mock window visibility and activation checks.
            text=text.replace("GetWindowThreadProcessId(GetForegroundWindow(), out active);",
                              "active=uint.MaxValue;")
            assert "Get-Process" not in text
            vision=root/"isolated.ps1"
            vision.write_text(text,encoding="utf-8-sig")
            for name in ("wechat_background.ps1","wechat_inbox.ps1","QuietControls.cs","LegacyChat.cs","wechat_instant.ps1"):
                shutil.copyfile(agent.RESOURCES/name,root/name)
            script=(agent.RESOURCES/"wechat_link.ps1").read_text(encoding="utf-8-sig")
            start=script.index("function Get-LinkOwners")
            end=script.index("function Test-LinkOwner",start)
            script=script[:start]+f"""
function Get-LinkOwners {{ {proc.pid} }}
function Test-SingleClass([IntPtr]$Hwnd) {{ return $Hwnd.ToInt64() -eq {handle} }}
"""+script[end:]
            assert "Get-Process" not in script
            (root/"wechat_link.ps1").write_text(script,encoding="utf-8-sig")
            with (patch.object(agent,"HOME",root),patch.object(agent,"VISION_SCRIPT",vision),
                  patch.object(agent,"DESKTOP_SCRIPT",root/"no-other-operations.ps1"),
                  closing(agent.database()) as db):
                if onsite:
                    # Like a user typing the first characters of a full name
                    # with an emoji. The fixture has no accessible main window.
                    import json
                    def edit(op,**fields):
                        return replies.manage(dict(op=op,**fields),lambda:None)["rules"][0]
                    alias=label[:2]
                    row=edit("save",kind="friend",target=alias,keyword="HELLO",answer="收到",cooldown=0)
                    row=edit("toggle",id=row["id"],revision=row["revision"],enabled=True)
                    assert row["route"]=="主窗口"
                    args=dict(id=row["id"],revision=row["revision"],enabled=row["enabled"])
                    installed=[]
                    def attach(op,**values):
                        return replies.attach_window(dict(args,op=op,**values),lambda:installed.append(True))
                    view=attach("preview")
                    assert view["target"]==label and view["onsite"] and not link.read() and not installed
                    assert not (root/"input").exists() and original==position()
                    args.update(target=label,proof=view["proof"],binding=view["binding"],confirmed=True)
                    # A message already present must not be answered on attachment.
                    incoming=root/"dummy-log.hello"
                    incoming.touch()
                    record,=attach("attach")["links"]
                    assert record["onsite"] and record["state"]=="readable" and installed==[True]
                    assert not (root/"input").exists() and position()==original
                    assert "png" not in json.dumps(link.read())
                    row=edit("list")
                    assert row["target"]==label and row["route"]=="独立窗口" and row["observed"] and row["enabled"]
                    if transfer:
                        # A newly attached in-place chat can be parked only by
                        # a second confirmation. Its token and rule survive.
                        props=dict(target=label,ticket=record["ticket"],confirmed=True)
                        try:
                            link.manage(dict(props,op="park"))
                            raise AssertionError("moved without consent")
                        except ValueError as error:
                            assert "确认" in str(error)
                        assert position()==original
                        hosted,=link.manage(dict(props,op="park",confirmMove=True))
                        assert not hosted["onsite"] and hosted["keep"] and hosted["state"]=="readable",hosted
                        assert position()[0]!=original[0] and position()[2]==0x80
                        assert edit("list")["route"]=="托盘会话"
                        edit("stop")
                        # Same marked window can be explicitly re-confirmed without recovery.
                        view=link.manage(dict(props,op="review"))
                        assert view["target"]==label and view["png"].startswith("iVBOR")
                        entry,=link.manage(dict(props,op="renew",proof=view["proof"]))
                        assert entry["state"]=="readable" and not (root/"input").exists()
                        assert not link.manage(dict(props,op="release"))
                        assert original==position()
                        print("PASS in-place to hosted by confirmation, review, release, no input")
                        return
                    replies.poll(db,now=row["checked"]+4)
                    assert not (root/"input").exists()
                    incoming.unlink()
                    replies.poll(db,now=row["checked"]+20)
                    incoming.touch()
                    replies.poll(db,now=row["checked"]+75)
                    row=edit("list")
                    assert "已发送" in row["result"],row
                    assert (root/"dummy-log").read_text(encoding="utf8").splitlines()==["收到"]
                    assert position()==original and not (root/"activated").exists()
                    edit("stop")
                    assert not link.manage(dict(op="recover",target=label,ticket=record["ticket"],confirmed=True))
                    assert original==position() and not (root/"visibility").exists()
                    print("PASS visible independent rule, partial name with emoji, baseline skipped, one reply, unchanged layout")
                    return
                if unbound:
                    from wechat_instant import Tickets
                    tickets=Tickets()
                    def confirm():
                        return agent.prepare_from_ui(dict(target=label[:2],immediate=True),tickets)
                    def submit(info):
                        return agent.send_now(target=info["target"],message="收到",instant=tickets,ticket=info["trayTicket"])
                    preview=confirm()
                    assert preview["trayRoute"]=="picture" and preview["png"].startswith("iVBOR")
                    assert preview["target"]==label and not (root/"input").exists()
                    assert not link.read() and position()==original
                    (root/"dummy-log.changed").touch()
                    stale=submit(preview)
                    assert stale["status"]=="failed" and "确认时不同" in stale["info"],stale
                    assert not (root/"input").exists()
                    (root/"dummy-log.changed").unlink()
                    good=submit(confirm())
                    assert good["status"]=="sent",good
                    assert (root/"dummy-log").read_text(encoding="utf8").splitlines()==["收到"]
                    assert not link.read() and position()==original
                    assert not (root/"activated").exists() and not (root/"visibility").exists()
                    print("PASS unbound chat header changed, fresh confirmation, one bubble, original layout")
                    return
                props=dict(target=label,kind="friend",confirmed=True)
                if not legacy:
                    preview=link.manage(dict(props,op="preview",target=label[:2]))
                    assert preview["target"]==label and preview["png"].startswith("iVBOR")
                    assert not link.read() and position()==original
                    assert not (root/"input").exists()
                    bad="0"*64
                    try:
                        link.manage(dict(props,op="bind",proof=bad))
                        raise AssertionError("stale confirmation accepted")
                    except ValueError as exc:
                        assert "确认时不同" in str(exc),exc
                    assert position()==original and not link.read()
                    props["proof"]=preview["proof"]
                entry=link.manage(dict(props,op="bind"))[0]
                print("bind",entry["checkedInfo"],flush=True)
                assert entry["state"]=="readable",entry["checkedInfo"]
                props["ticket"]=entry["ticket"]
                assert user.IsWindowVisible(handle)
                assert link.read()[label]["x"]==original[0]
                assert "png" not in (root/"tray-links.json").read_text(encoding="utf8")
                assert position()[0]!=original[0] and position()[2]==0x80
                assert not original[2]&0x80
                assert not (root/"input").exists()
                code,msg=agent.check_chat(label)
                assert code==0,(code,msg)
                preview=agent.recipient_preview(label[:2])
                assert preview==dict(target=label,controls=True,independent=True),preview
                assert not (root/"input").exists()
                if legacy:
                    assert not link.manage(dict(props,op="release"))
                    assert position()==original
                    print("PASS compatible R8 binding")
                    return
                changed=root/"dummy-log.changed"
                changed.touch()
                code,msg=agent.check_chat(label)
                assert code and "确认时不同" in msg,(code,msg)
                changed.unlink()
                assert not (root/"input").exists()
                if hide_with_owner:
                    parked=position()
                    assert not entry["keep"]
                    if scheduled:
                        record,=link.manage(dict(props,op="keep",enabled=True))
                        assert record["keep"] and record["state"]=="readable"
                    (root/"dummy-log.toTray").touch()
                    for _ in range(70):
                        if not user.IsWindowVisible(handle):
                            break
                        time.sleep(.1)
                    assert not user.IsWindowVisible(handle)
                    if scheduled:
                        with db:
                            job=db.execute("INSERT INTO jobs(target,message,due,repeat_seconds) VALUES(?,?,?,0)",
                                           (label,"收到",int(time.time()))).lastrowid
                        agent.run(db)
                        agent.run(db)
                        row=db.execute("SELECT status,last_result FROM jobs WHERE id=?", (job,)).fetchone()
                        assert row["status"]=="sent",tuple(row)
                        assert (root/"dummy-log").read_text(encoding="utf8").splitlines()==["收到"]
                        assert user.IsWindowVisible(handle) and position()==parked
                        assert not (root/"activated").exists()
                        assert not link.manage(dict(props,op="release"))
                        print("PASS worker recovered hidden chat after opt-in, one scheduled bubble, no activation")
                        return
                    agent.check_chat(label)
                    assert not user.IsWindowVisible(handle)
                    record,=link.manage(dict(props,op="keep",enabled=True))
                    assert record["keep"] and record["state"]=="readable",record["checkedInfo"]
                    assert user.IsWindowVisible(handle) and position()==parked
                    assert not (root/"activated").exists() and not (root/"input").exists()
                    visibility=(root/"visibility").read_bytes()
                    print("PASS hidden with owner, opt-in redraw off screen, original binding, no focus")
                spec=dict(kind="friend",target=label,keyword="HELLO",answer="收到",cooldown=1)
                def manage(op,**values):
                    return replies.manage(dict(values,op=op),lambda:None)["rules"]
                def tick(i):
                    replies.poll(db,now=1800000000+60*i)
                    row=manage("list")[0]
                    print("tick",i,row["info"],row["result"],flush=True)
                    return row
                rule=manage("save",**spec)[0]
                assert rule["route"]=="托盘会话"
                trial=manage("toggle",id=rule["id"],revision=rule["revision"],enabled=True,dry=True)[0]
                tick(0)
                (root/"dummy-log.hello").touch()
                assert "未发送" in tick(1)["info"]
                assert not (root/"input").exists()
                manage("toggle",id=rule["id"],revision=trial["revision"],enabled=True,dry=False)
                tick(2)
                assert not (root/"input").exists()
                (root/"dummy-log.hello").unlink()
                tick(3)
                (root/"dummy-log.hello").touch()
                assert "已发送" in tick(4)["result"]
                tick(5)
                assert (root/"dummy-log").read_text(encoding="utf-8").splitlines()==["收到"]
                assert user.IsWindowVisible(handle)
                (root/"dummy-log.blank").touch()
                code,msg=agent.check_chat(label)
                assert code!=0 and "没有提供" in msg,(code,msg)
                assert link.manage(dict(props,op="inspect"))[0]["state"]=="unavailable"
                (root/"dummy-log.blank").unlink()
                code,msg=agent.check_chat(label)
                assert code==0,(code,msg)
                assert user.IsWindowVisible(handle)
                if hide_with_owner:
                    assert (root/"visibility").read_bytes()==visibility
                    assert not link.manage(dict(props,op="keep",enabled=False))[0]["keep"]
                else:
                    assert not (root/"visibility").exists()
                assert not (root/"activated").exists()
                manage("stop")
                assert not link.manage(dict(props,op="release"))
                assert user.IsWindowVisible(handle)
                assert position()==original
                assert not (root/"activated").exists()
                print("PASS toolbar removal, no main, fresh incoming only, one reply, blank fail-closed, manual release")
        finally:
            proc.terminate()
            proc.wait(timeout=10)


if __name__=="__main__":
    check(onsite=True)
    check(onsite=True,transfer=True)
    check("TestChat",legacy=True)
    check()
    check(hide_with_owner=True)
    check(hide_with_owner=True,scheduled=True)
