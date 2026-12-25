"""Headless render and interaction checks against an isolated queue."""
import sys
import json
import time
import tempfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright, expect
import wechat_agent as agent
import wechat_gui as gui
from desktop_ui import Desktop, document


def seed():
    tasks = [
        ("产品设计组", "周会前请更新本周的设计进度", "小林", "pending"),
        ("陈晨", "下午好，记得确认明天的行程", "", "pending"),
        ("文件传输助手", "微信定时助手发送测试", "", "sent"),
        ("项目协作群", "本周辛苦啦，记得提交周报", "周宁", "sent"),
        ("许然", "会议时间调整到下午三点", "", "failed"),
        ("文件传输助手", "资料备份", "", "sent"),
        ("方一", "第一批物料已到库", "", "sent"),
        ("吴佳", "<b>你好</b>", "", "canceled")]
    with closing(agent.database()) as db, db:
        for i, (target, msg, who, status) in reversed(list(enumerate(tasks))):
            db.execute("INSERT INTO jobs(target,message,mention,status,due,repeat_seconds) VALUES(?,?,?,?,?,0)",
                       (target,msg,who,status,int(time.time())+([3600,10800][i] if i<2 else -3600*i)))


def exercise(folder, out=None):
    with (patch.object(agent,"HOME",Path(folder)), patch.object(gui,"install_background"),
          patch.object(agent,"desktop",return_value=(2,"电脑版微信未启动。可先管理任务。")) as desktop,
          patch.object(agent,"recipient_preview",return_value={}) as prepare,
          patch.object(agent,"run_desktop_script",side_effect=AssertionError("live call")),
          patch.object(gui.App,"launch_from_phone",return_value="模拟登录") as launch):
        seed()
        bridge=Desktop(gui.App)
        with sync_playwright() as p:
            browser=p.chromium.launch(channel="chrome",headless=True)
            page=browser.new_page(viewport={"width":1190,"height":755})
            page.set_default_timeout(4000)
            errors=[]
            page.on("pageerror",lambda e:errors.append(str(e)))
            page.expose_function("invoke",bridge.request)
            page.set_content(document())
            page.evaluate("window.pywebview={api:{request:window.invoke}};window.dispatchEvent(new Event('pywebviewready'))")
            expect(page.locator('#connection')).to_have_text('微信未启动')
            expect(page.locator('#panel')).not_to_be_visible()
            page.click('#connect')
            expect(page.locator('#loginState')).to_contain_text('未启动')
            count = desktop.call_count
            page.wait_for_timeout(5200)
            assert desktop.call_count == count
            desktop.return_value=(0,"微信运行中。执行任务时再核对登录状态和收件人。")
            page.click('#probe')
            expect(page.locator('#connection')).to_have_text('微信运行中')
            expect(page.locator('#launch')).to_have_text('手动打开微信')
            page.click('#enter')
            launch.assert_not_called()
            expect(page.locator('#hour')).not_to_have_text('--:--')
            def capture(name):
                if out:
                    page.wait_for_timeout(250)
                    page.screenshot(path=str(Path(out)/(name+".png")))
            capture("main")
            with (patch.object(bridge._main_tray,"park",return_value=True) as park,
                  patch.object(bridge._main_tray,"status",return_value=True),
                  patch.object(bridge._main_tray,"restore",return_value=False) as restore):
                page.click('#mainTray')
                expect(page.locator('#pcHint')).to_contain_text("无需重新扫码")
                capture("pc-tray")
                page.click('#pcManual')
                expect(page.locator('#summary')).to_contain_text("最小化")
                page.click('#no')
                park.assert_not_called()
                page.click('#mainTray')
                page.click('#pcManual')
                page.click('#yes')
                expect(page.locator('#mainTray')).to_have_text('恢复任务栏')
                expect(page.locator('#route')).to_contain_text('托盘驻留')
                expect(page.locator('#connection')).to_have_text('微信已最小化')
                assert not page.locator('#connect').evaluate("n=>n.classList.contains('online')")
                park.assert_called_once()
                page.set_viewport_size({"width":920,"height":610})
                assert page.evaluate("document.querySelector('#phone').getBoundingClientRect().right<=innerWidth")
                capture("tray_compact")
                page.set_viewport_size({"width":1190,"height":755})
                page.click('#mainTray')
                expect(page.locator('#mainTray')).to_have_text('收进托盘')
                restore.assert_called_once()
                launch.assert_not_called()
            page.locator('.pageSizes').select_option('5')
            expect(page.locator('.job')).to_have_count(5)
            expect(page.locator('#page')).to_have_text('1 / 2')
            page.click('#next')
            expect(page.locator('.job')).to_have_count(3)
            page.locator('.pageSizes').select_option('custom')
            page.locator('.sizeForm input').fill('3')
            page.locator('.sizeForm button').click()
            expect(page.locator('#page')).to_have_text('1 / 3')
            page.set_viewport_size({"width":960,"height":612})
            expect(page.locator('.job')).to_have_count(3)
            page.set_viewport_size({"width":1190,"height":755})
            expect(page.locator('.pageSizes')).to_have_value('3')
            assert bridge.request('init',{})['value']['pageSize']==3
            for size in ['10','20','100']:
                page.locator('.pageSizes').select_option(size)
                expect(page.locator('.job')).to_have_count(8)
            page.locator('.pageSizes').select_option('5')
            page.locator('.job').filter(has_text='陈晨').click()
            page.click('#editJob')
            page.fill('#editMessage','调整后的日程')
            page.select_option('#editRepeat','cron')
            page.fill('#editCron','0 8 * * 1-5')
            page.click('#editSave')
            expect(page.locator('#editSave')).to_have_text('确认保存修改')
            capture('edit')
            page.click('#editSave')
            expect(page.locator('#body')).to_contain_text('调整后的日程')
            expect(page.locator('.savedCron')).to_contain_text('周一至周五 08:00')
            page.click('.savedCron button')
            expect(page.locator('.cronExample')).to_have_count(0)
            page.click('.toolClose')
            page.click('#deleteJob')
            page.click('#no')
            page.click('#close')
            with closing(agent.database()) as db:
                row=db.execute("SELECT * FROM jobs WHERE target='陈晨'").fetchone()
                assert row["message"]=='调整后的日程' and row['cron']=='0 8 * * 1-5'
                assert db.execute("SELECT count(*) FROM jobs").fetchone()[0]==8
            page.click('#connect')
            with patch.object(bridge._resident,"status",return_value={"enabled":True,"state":"tray","info":"等待手动打开微信。"}) as status:
                page.click('#legacyStay summary')
                page.click('#stayToggle')
                expect(page.locator('#stayToggle')).to_have_text("关闭窗口置底")
                expect(page.locator('#minimizeTest')).not_to_be_visible()
                expect(page.locator('#launch')).not_to_be_visible()
                assert agent.resident_enabled()
                capture("stay")
                status.return_value={"enabled":True,"state":"ready","info":"已驻留。"}
                page.click('#stayCheck')
                expect(page.locator('#connection')).to_have_text('微信已驻留')
                status.side_effect=lambda **kw: status.return_value if agent.resident_enabled() else {"enabled":False,"state":"off","info":"驻留已关闭"}
                page.click('#stayToggle')
                expect(page.locator('#stayToggle')).to_have_text("开启窗口置底")
                assert not agent.resident_enabled()
            page.click('#enter')
            expect(page.locator('#linkCount')).to_have_text('按需查找')
            page.fill('#target','项目')
            with patch.object(agent,'desktop',return_value=(2,'微信已隐藏到托盘，只读到空白画面。')) as check:
                page.click('#check')
                expect(page.locator('#toast')).to_contain_text('收进托盘')
                page.click('#toast button')
                expect(page.locator('#linkName')).to_have_value('项目')
                assert check.call_count==1
                launch.assert_not_called()
            entry=dict(target="项目协作群",kind="group",ticket="a"*32,state="readable",
                       checkedInfo="独立聊天已移出屏幕和任务栏，当前画面可读。请用「试运行」验证新消息。")
            sample="iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
            def simulated(req):
                if req["op"]=="keep":
                    assert req["confirmed"] and req["ticket"]==entry["ticket"]
                    entry["keep"]=req["enabled"]
                if req["op"]=="preview":
                    assert req["target"]=="项目"
                    return dict(target=entry["target"],proof="3"*64,png=sample)
                if req["op"]=="bind":
                    assert req["target"]==entry["target"] and req["proof"]=="3"*64
                return [] if req["op"] in ("release","recover") else [entry]
            with patch("wechat_link.manage",side_effect=simulated) as action:
                page.select_option('#linkKind','group')
                page.click('#linkBind')
                expect(page.locator('#summary')).to_contain_text('项目协作群')
                expect(page.locator('#confirmTitle')).to_be_visible()
                page.click('#no')
                assert action.call_args.args[0]["op"]=="preview"
                expect(page.locator('.linkEmpty')).to_be_visible()
                page.click('#linkBind')
                page.click('#yes')
                expect(page.locator('#linkCards')).to_contain_text('项目协作群')
                assert action.call_args.args[0]["op"]=="bind"
                page.click('[data-next=keep]')
                expect(page.locator('#question')).to_contain_text('保持托管')
                page.click('#no')
                expect(page.locator('[data-next=keep]')).to_have_attribute('aria-checked','false')
                page.click('[data-next=keep]')
                page.click('#yes')
                expect(page.locator('[data-next=keep]')).to_have_attribute('aria-checked','true')
                capture("tray")
                page.click('[data-next=keep]')
                expect(page.locator('[data-next=keep]')).to_have_attribute('aria-checked','false')
                entry.update(state="sendonly",checkedInfo="模拟窗口无画面，仅支持文字发送。")
                page.click('[data-next=inspect]')
                expect(page.locator('.linkName span')).to_have_text('仅可发送文字')
                page.click('[data-next=use]')
                expect(page.locator('#panel')).not_to_be_visible()
                expect(page.locator('#target')).to_have_value(entry["target"])
                expect(page.locator('#route')).to_contain_text('托盘仅发送')
                assert action.call_args.args[0]["op"]=="inspect"
                page.fill('#target','另一个联系人')
                expect(page.locator('#route')).to_contain_text('后台发送')
                expect(page.locator('#targetHint')).to_contain_text('立即发送会查找')
                page.fill('#target',entry["target"])
                entry.update(state="readable",checkedInfo="模拟窗口可读。")
                page.click('#traySetup')
                page.click('[data-next=rule]')
                expect(page.locator('#raTarget')).to_have_value('项目协作群')
                expect(page.locator('#raKind')).to_have_value('group')
                expect(page.locator('#raCooldownHelp')).to_contain_text('整个群每 10 分钟最多自动回复一次')
                expect(page.locator('#raCooldownHelp')).to_contain_text('10:10')
                expect(page.locator('#raCooldownHelp')).to_contain_text('不补发')
                page.fill('#raCooldown','1440')
                expect(page.locator('#raCooldownHelp')).to_contain_text('次日 10:00')
                page.fill('#raCooldown','10')
                page.fill('#raTarget','项目')
                page.fill('#raAnswer','测试回复')
                page.click('#raSave')
                page.locator('#raFound button.ra-main').click()
                expect(page.locator('#raTarget')).to_have_value('项目协作群')
                expect(page.locator('#raAnswer')).to_have_value('测试回复')
                page.click('#close')
                expect(page.locator('#route')).to_contain_text('托盘会话')
                expect(page.locator('#target')).to_have_value(entry["target"])
                page.fill('#target','项目')
                with patch.object(agent,'current_chat',return_value={"target":entry["target"],"controls":True,"independent":True}):
                    page.click('#check')
                    expect(page.locator('#question')).to_have_text('核对托盘会话')
                    page.click('#no')
                    expect(page.locator('#target')).to_have_value('项目')
                    page.click('#check')
                    page.click('#yes')
                    expect(page.locator('#target')).to_have_value(entry["target"])
                page.click('#traySetup')
                previous=bridge.request('replies',dict(op="save",target="项目",kind="group",keyword="通知",answer="收到",cooldown=10))["value"]["rules"][0]
                page.click('[data-next=rule]')
                expect(page.locator('#question')).to_contain_text('沿用')
                page.click('#yes')
                expect(page.locator('#raTarget')).to_have_value(entry["target"])
                expect(page.locator('#raAnswer')).to_have_value("收到")
                expect(page.locator('#raKeyword')).to_have_value("通知")
                page.click('#raSave')
                expect(page.locator('.ra-state')).to_have_text("已关闭")
                saved,=bridge.request('replies',dict(op="list"))["value"]["rules"]
                assert saved["id"]==previous["id"] and saved["target"]==entry["target"] and saved["cooldown"]==10
                page.get_by_role('button',name='找回窗口',exact=True).click()
                expect(page.locator('#summary')).to_contain_text('不会发送消息或修改规则')
                page.click('#no')
                bridge.request('replies',dict(op="delete",id=saved["id"],revision=saved["revision"]))
                page.click('#close')
                page.click('#traySetup')
                page.click('[data-next=recover]')
                expect(page.locator('#summary')).to_contain_text("移回桌面")
                page.click('#no')
                assert action.call_args.args[0]["op"]=="list"
                page.click('[data-next=recover]')
                page.click('#yes')
                expect(page.locator('#linkCards')).to_contain_text('尚未绑定')
                assert action.call_args.args[0]["op"]=="recover" and action.call_args.args[0]["ticket"]==entry["ticket"]
                page.click('#close')
                expect(page.locator('#route')).to_contain_text('后台发送')
            # A visible detached window can be associated with the existing
            # short-name rule in place, with no real worker or desktop calls.
            full_name="模拟朋友🍼"
            def independent(script,payload):
                op=payload.get("operation")
                if op in ("preview","review"):
                    return 0,json.dumps(dict(target=full_name,proof="c"*64,png=sample))
                if op=="find":
                    return 0,json.dumps(dict(hwnd=9,process=8,x=50,y=40,bits=0,onScreen=True))
                if op=="recover":
                    return 0,"模拟解除"
                if payload["mode"]=="inbox":
                    w,=payload["watches"]
                    assert payload["linkedInbox"] and w["cooling"] and not w["seen"]
                    return 0,json.dumps(dict(items=[dict(id=w["id"],target=full_name,
                        kind="friend",seen="e"*64,independent=True)]))
                if payload["mode"]=="current" and payload["manualMain"]:
                    return 0,json.dumps(dict(target=full_name,titleKey="f"*64,hwnd=10,pid=8,png=sample,group=False))
                raise AssertionError(payload)
            with patch.object(agent,"_run_script",side_effect=independent):
                old,=bridge.request('replies',dict(op="save",target="模拟朋友",kind="friend",keyword="",answer="收到",cooldown=1))["value"]["rules"]
                bridge.request("replies",dict(op="toggle",id=old["id"],revision=old["revision"],enabled=True))
                page.fill("#target","模拟朋友")
                page.click("#replies")
                expect(page.locator(".ra-linked")).to_have_text("主窗口")
                expect(page.locator(".ra-pending")).to_contain_text("首次检查")
                capture("match_before")
                page.click(".ra-connect")
                expect(page.locator("#summary")).to_contain_text(full_name)
                page.click("#no")
                expect(page.locator(".ra-linked")).to_have_text("主窗口")
                expect(page.locator("#raStatus")).to_contain_text("已取消")
                page.click(".ra-connect")
                expect(page.locator("#yes")).to_have_text("确认并继续自动回复")
                page.click("#yes")
                expect(page.locator(".ra-linked")).to_have_text("独立窗口")
                expect(page.locator(".ra-rule")).to_contain_text(full_name)
                expect(page.locator(".ra-rule")).to_contain_text("初始检查通过")
                capture("match_after")
                page.click("#close")
                page.fill("#target",full_name)
                page.fill("#message","模拟正文")
                page.check("#viaMain")
                page.click("#check")
                expect(page.locator("#toast")).to_contain_text("已在主窗口核对")
                assert page.evaluate("document.querySelector('#send').getBoundingClientRect().bottom<=document.querySelector('.compose').getBoundingClientRect().bottom")
                capture("main_choice")
                page.click("#send")
                expect(page.locator("#summary")).to_contain_text("仅使用微信主窗口")
                page.click("#no")
                expect(page.locator("#message")).to_have_value("模拟正文")
                page.uncheck("#viaMain")
                with patch.object(agent,"prepare_from_ui",side_effect=ValueError("独立窗口已改变")):
                    page.click("#send")
                    expect(page.locator("#question")).to_contain_text("未通过核对")
                    page.click("#yes")
                    expect(page.locator("#question")).to_contain_text("确认立即发送")
                    expect(page.locator("#summary")).to_contain_text("仅使用微信主窗口")
                    page.click("#no")
                page.click("#replies")
                page.locator(".ra-rule").get_by_text("暂停",exact=True).click()
                expect(page.locator(".ra-state")).to_have_text("已关闭")
                page.locator(".ra-rule").get_by_text("解除窗口绑定",exact=True).click()
                page.click("#yes")
                expect(page.locator(".ra-linked")).to_have_text("主窗口")
                page.locator(".ra-rule").get_by_text("删除",exact=True).click()
                page.click("#yes")
                expect(page.locator(".ra-rule")).to_have_count(0)
                page.click("#close")
                page.fill("#message","")
                print("PASS cancelled and confirmed exact detached title, visible rule, manual main preflight and cancellation",flush=True)
            page.fill('#target','')
            page.click('#replies')
            page.click('#raNew')
            page.fill('#raTarget','模拟联系人')
            with patch.object(agent,"current_chat",return_value={
                    "target":"模拟联系人甲","titleKey":"b"*64,"group":False,
                    "png":"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="}):
                page.click('#raFind')
                page.locator('#raFound').get_by_text('选用此好友').click()
                expect(page.locator('#raTarget')).to_have_value('模拟联系人甲')
                expect(page.locator('#raTarget')).not_to_be_editable()
            page.fill('#raKeyword','会议')
            page.fill('#raAnswer','稍后答复')
            expect(page.locator('#raCooldown')).to_have_attribute("min","0")
            expect(page.locator('#raCooldownHelp')).to_contain_text("同一好友")
            for invalid in ('','-1','1.5','1441'):
                page.fill('#raCooldown',invalid)
                page.click('#raSave')
                expect(page.locator('#raCooldown')).to_have_attribute('aria-invalid','true')
                expect(page.locator('#raStatus')).to_contain_text('0 至 1440')
            page.fill('#raCooldown','10')
            page.click('#replyHost summary')
            page.fill('#raSample','会议通知')
            page.click('#raTest button')
            expect(page.locator('#raResult')).to_contain_text('稍后答复')
            capture("reply")
            page.click('#raNoCooldown')
            expect(page.locator('#raCooldown')).to_have_value('0')
            expect(page.locator('#raCooldownHelp')).to_contain_text('不冷却')
            expect(page.locator('#raCooldownHelp')).to_contain_text('重复消息')
            capture("reply_zero")
            page.click('#raSave')
            expect(page.locator('.ra-state')).to_have_text('已关闭')
            expect(page.locator('.ra-policy')).to_contain_text('0 分钟 · 不冷却')
            page.locator('.ra-rule').get_by_text('编辑',exact=True).click()
            expect(page.locator('#raCooldown')).to_have_value('0')
            page.click('#raSave')
            page.locator('.ra-rule').get_by_text('试运行',exact=True).click()
            page.click('#yes')
            expect(page.locator('.ra-state')).to_have_text('试运行')
            expect(page.locator('.ra-linked')).to_have_text('主窗口')
            capture("rules")
            page.get_by_text('运行日志',exact=True).click()
            expect(page.locator('#replyHost')).to_contain_text('不保存来信正文')
            page.get_by_text('会话规则',exact=True).click()
            page.locator('.ra-rule').get_by_text('暂停',exact=True).click()
            expect(page.locator('.ra-state')).to_have_text('已关闭')
            page.locator('.ra-rule').get_by_text('启用',exact=True).click()
            expect(page.locator('#summary')).to_contain_text('不冷却')
            expect(page.locator('#summary')).not_to_contain_text('每 0 分钟')
            page.click('#no')
            expect(page.locator('.ra-state')).to_have_text('已关闭')
            page.locator('.ra-rule').get_by_text('启用',exact=True).click()
            page.click('#yes')
            expect(page.locator('.ra-state')).to_have_text('已启用')
            page.get_by_text('全部暂停',exact=True).first.click()
            page.click('#yes')
            expect(page.locator('.ra-state')).to_have_text('已关闭')
            page.click('#close')
            for w,h in [(920,590),(990,630),(1190,755),(1400,900)]:
                page.set_viewport_size({"width":w,"height":h})
                page.click('#rotate')
                page.fill('#members','甲\n乙\n丙')
                page.wait_for_timeout(160)
                if w==920: capture("small")
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                assert page.evaluate("[...document.querySelectorAll('.job')].every(j=>j.scrollWidth<=j.clientWidth+2)")
                page.click('#fixed')
            page.set_viewport_size({"width":1190,"height":755})
            with patch.object(agent,"current_chat",return_value={
                    "target":"模拟备注","titleKey":"a"*64,
                    "png":"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="}) as read:
                page.fill('#target','test_id-1')
                expect(page.locator('#targetHint')).to_be_visible()
                page.fill('#message','保留原文')
                page.click('#readChat')
                page.click('#rejectChat')
                expect(page.locator('#target')).to_have_value('test_id-1')
                page.click('#readChat')
                page.click('#useChat')
                expect(page.locator('#target')).to_have_value('模拟备注')
                expect(page.locator('#target')).not_to_be_editable()
                expect(page.locator('#message')).to_have_value('保留原文')
                page.click('#check')
                expect(page.locator('#toast')).to_contain_text('未发送')
                assert desktop.call_args.args[0]['titleKey']=='a'*64
                page.click('#send')
                expect(page.locator('#confirmTitle')).to_be_visible()
                page.click('#no')
                with (patch.object(agent,"prepare_from_ui",return_value={"target":"模拟备注🍼","trayRoute":"current","trayTicket":"once","reselect":True}),
                      patch.object(agent,"send_now") as submit):
                    page.click('#send')
                    expect(page.locator('#question')).to_contain_text("重新确认托盘收件人")
                    expect(page.locator('#summary')).to_contain_text("模拟备注🍼")
                    page.click('#yes')
                    expect(page.locator('#question')).to_contain_text("确认立即发送")
                    expect(page.locator('#summary')).to_contain_text("保留原文")
                    page.click('#no')
                    expect(page.locator('#target')).to_have_value('模拟备注')
                    expect(page.locator('#target')).not_to_be_editable()
                    submit.assert_not_called()
                read.return_value['titleKey']='b'*64
                page.click('#create')
                expect(page.locator('#toast')).to_contain_text('不同')
                expect(page.locator('#confirm')).not_to_be_visible()
                page.click('#readChat')
                expect(page.locator('#target')).to_have_value('')
                expect(page.locator('#target')).to_be_editable()
                read.return_value.update(group=True,target="模拟项目群",titleKey="g:"+"d"*64)
                page.fill('#target','项目')
                page.click('#lookup')
                expect(page.locator('#heading')).to_have_text('核对群聊标题')
                page.click('#useChat')
                expect(page.locator('#target')).to_have_value('模拟项目群')
                expect(page.locator('#mention')).to_be_editable()
                page.click('#check')
                expect(page.locator('#toast')).to_contain_text('未发送')
                assert desktop.call_args.args[0]['titleKey']=='g:'+'d'*64
                page.click('#readChat')
                read.return_value={"target":"模拟好友","controls":True}
                page.fill('#target','模拟')
                page.click('#lookup')
                expect(page.locator('#summary')).to_contain_text('模拟好友')
                assert read.call_args.kwargs['allow_controls'] is True
                page.click('#no')
                expect(page.locator('#target')).to_have_value('模拟')
                page.click('#readChat')
                page.click('#yes')
                expect(page.locator('#target')).to_have_value('模拟好友')
                expect(page.locator('#message')).to_have_value('保留原文')
            prepare.return_value={"target":"模拟好友","controls":True}
            page.fill('#target','模拟')
            page.fill('#message','后台模拟')
            page.click('#send')
            expect(page.locator('#summary')).to_contain_text('已通过后台控件')
            expect(page.locator('#summary')).to_contain_text('当前会话为「模拟好友」')
            expect(page.locator('#confirmTitle')).not_to_be_visible()
            page.click('#no')
            with patch.object(agent,'send_now',return_value={"id":1,"status":"submitted","info":"模拟已提交"}) as instant:
                problem=("微信主窗口保持隐藏。只读到了窗口结构，没读到聊天控件。当前无法在托盘中查找或发送，修改收件人也无效。"
                         "\r\n已检查 4 个窗口、30 个子对象。标签 0 个、文本框 0 个、按钮 0 个、列表 0 个。"
                         "\r\n识别到聊天标题 0 个、输入框 0 个、发送按钮 0 个、最近会话 0 条。")
                before_prepare=prepare.call_count
                with patch.object(agent,'current_chat',side_effect=ValueError(problem)) as lookup:
                    page.click('#lookup')
                    expect(page.locator('#trayHeading')).to_contain_text('查找')
                    expect(page.locator('#trayReason')).to_contain_text('没读到聊天控件')
                    expect(page.locator('#trayCounts')).not_to_be_visible()
                    page.click('#trayDiagnostics summary')
                    expect(page.locator('#trayCounts')).to_contain_text('30 个子对象')
                    expect(page.locator('#trayCounts')).to_be_visible()
                    expect(page.locator('#trayRetry')).to_have_text('重新查找')
                    expect(page.locator('#toast')).not_to_be_visible()
                    page.click('#trayRetry')
                    expect(page.locator('#trayRetry')).to_be_enabled()
                    expect(page.locator('#trayCounts')).not_to_be_visible()
                    assert lookup.call_count==2 and lookup.call_args.kwargs["discover"]
                    assert prepare.call_count==before_prepare
                    instant.assert_not_called()
                prepare.side_effect=ValueError(problem)
                page.click('#send')
                expect(page.locator('#trayHelp')).to_be_visible()
                expect(page.locator('#trayHeading')).to_contain_text('未发送')
                expect(page.locator('#trayReason')).to_contain_text('修改收件人也无效')
                expect(page.locator('#trayRetry')).to_have_text('重新核对')
                expect(page.locator('#message')).to_have_value('后台模拟')
                expect(page.locator('#confirm')).not_to_be_visible()
                expect(page.locator('#toast')).not_to_be_visible()
                capture("tray_help")
                page.click('#trayDiagnostics summary')
                expect(page.locator('#trayCounts')).to_contain_text('发送按钮 0 个')
                capture("tray_detail")
                instant.assert_not_called()
                prepare.side_effect=None
                prepare.return_value=dict(target='模拟好友🍼',controls=True,trayRoute="recent",trayTicket="once",trayProvider="MSAA")
                page.click('#trayRetry')
                expect(page.locator('#summary')).to_contain_text('已通过 Windows 辅助接口')
                expect(page.locator('#summary')).to_contain_text('完整名称「模拟好友🍼」')
                expect(page.locator('#summary')).to_contain_text('可能标记为已读')
                expect(page.locator('#trayHelp')).not_to_be_visible()
                capture("tray_confirm")
                page.click('#no')
                instant.assert_not_called()
                page.click('#send')
                page.click('#yes')
                expect(page.locator('#panel')).to_be_visible()
                assert instant.call_count==1 and instant.call_args.kwargs["target"]=="模拟好友🍼"
                assert instant.call_args.kwargs["ticket"]=="once"
                page.click('#close')
            prepare.return_value={}
            page.fill('#target','模拟群')
            page.fill('#message','测试内容')
            page.fill('#mention','小李')
            page.click('#connect')
            expect(page.locator('#workerVersion')).to_have_text('开发环境')
            assert page.locator('#trayToggle').count()==0
            page.click('#minimizeTest')
            page.click('#no')
            assert "error" in bridge.request("minimizeTest",{})
            expect(page.locator('#route')).to_contain_text('后台发送')
            with patch.object(agent,"desktop",return_value=(0,"微信已隐藏，只读到空白画面。识别到标题 0 个、输入框 0 个。")) as inspect:
                page.click('#inspect')
                expect(page.locator('#inspection')).to_contain_text('输入框 0 个')
                expect(page.locator('#connection')).to_have_text('聊天页待核对')
                inspect.assert_called_once_with({"mode":"inspect"})
                launch.assert_not_called()
            capture("connect")
            page.click('#probe')
            expect(page.locator('#connection')).to_have_text('聊天页待核对')
            with patch.object(agent,"desktop",return_value=(0,"微信已最小化，能识别聊天页。")) as inspect:
                page.click('#minimizeTest')
                page.click('#yes')
                expect(page.locator('#inspection')).to_contain_text('微信已最小化')
                expect(page.locator('#connection')).to_have_text('微信运行中')
                inspect.assert_called_once_with({"mode":"inspect","minimize":True})
                launch.assert_not_called()
            expect(page.locator('#target')).to_have_value('模拟群')
            expect(page.locator('#message')).to_have_value('测试内容')
            page.click('#updateWorker')
            page.click('#no')
            page.click('#only')
            expect(page.locator('#toast')).to_contain_text('未发送')
            page.click('#enter')
            page.click('#phone')
            expect(page.locator('#pair')).to_be_visible()
            page.click('#close')
            page.click('[data-tab="3"]')
            expect(page.locator('.job')).to_have_count(1)
            page.click('.job')
            capture('detail')
            prepare.side_effect=ValueError("未在当前聊天和可见列表中识别到目标")
            page.click('#retry')
            expect(page.locator('#checkResult')).to_contain_text('未发送')
            expect(page.locator('#readInstead')).to_be_visible()
            expect(page.locator('#confirm')).not_to_be_visible()
            capture('no_match')
            prepare.side_effect=None
            prepare.return_value={"target":"许然同学","titleKey":"c"*64,"group":False,
                "png":"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="}
            page.click('#retry')
            expect(page.locator('#confirmTitle')).to_be_visible()
            expect(page.locator('#summary')).to_contain_text('许然同学')
            page.click('#no')
            with closing(agent.database()) as db:
                old=db.execute("SELECT * FROM jobs WHERE target='许然'").fetchone()
                assert old["status"]=="failed" and not old["title_key"]
            with patch.object(agent,"desktop",return_value=(5,"模拟确认")) as send:
                page.click('#retry')
                page.click('#yes')
                expect(page.locator('#body')).to_contain_text("模拟确认")
                assert send.call_count==1
                assert send.call_args.args[0]["target"]=="许然同学" and send.call_args.args[0]["titleKey"]=="c"*64
                with closing(agent.database()) as db:
                    updated=db.execute("SELECT * FROM jobs WHERE id=?",(old["id"],)).fetchone()
                    assert updated["message"]==old["message"] and updated["status"]=="sent"
            page.click('#close')
            prepare.return_value={}
            expect(page.locator('#message')).to_have_value('测试内容')
            page.click('[data-tab="0"]')
            page.fill('#search','到库')
            expect(page.locator('.job')).to_have_count(1)
            page.fill('#search','')
            page.click('#presets')
            page.click('[data-choice="2"]')
            expect(page.locator('#cron')).to_have_value('0 17 * * 1-5')
            expect(page.locator('#hour')).to_have_text('17:00')
            page.click('#send')
            page.click('#no')
            expect(page.locator('#message')).to_have_value('测试内容')
            page.select_option('#repeat','cron')
            page.fill('#cron','0 9 * * 1-5')
            expect(page.locator('#cronTip')).to_contain_text('周一至周五 09:00')
            capture('cron')
            page.locator('#cronTip button').click()
            expect(page.locator('.cronGrid>div')).to_have_count(6)
            expect(page.locator('.cronGrid')).to_contain_text('周一至周五')
            capture('fields')
            page.locator('.cronExample').nth(1).click()
            expect(page.locator('#cron')).to_have_value('*/15 * * * *')
            page.fill('#cron','0 9 * * 1-5')
            page.click('#details')
            expect(page.locator('#body')).to_contain_text('09:00')
            page.click('#close')
            prepare.return_value=dict(target="模拟群一",titleKey="g:"+"f"*64,group=True,
                png="iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
            page.click('#create')
            page.click('#yes')
            expect(page.locator('#message')).to_have_value('')
            with closing(agent.database()) as db:
                assert db.execute("SELECT title_key FROM jobs ORDER BY id DESC").fetchone()[0]=="g:"+"f"*64
            expect(page.locator('#total')).to_contain_text('9')
            page.locator('.job').filter(has_text='模拟群').first.click()
            page.click('#cancel')
            page.click('#yes')
            expect(page.locator('#panel')).not_to_be_visible()
            page.fill('#search','模拟群一')
            page.locator('.job').first.click()
            page.click('#deleteJob')
            page.click('#yes')
            expect(page.locator('#total')).to_contain_text('0')
            with closing(agent.database()) as db:
                assert db.execute("SELECT count(*) FROM jobs").fetchone()[0]==8
            assert not errors,errors
            launch.assert_not_called()
            assert all(c.args[0]['mode'] in ('probe','check') for c in desktop.call_args_list)
            browser.close()
        bridge._close()
        print('PASS responsive layout, login, phone panel, draft, search, filter, details, cron, cancellation')


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as folder:
        exercise(folder,sys.argv[1] if len(sys.argv)>1 else None)
