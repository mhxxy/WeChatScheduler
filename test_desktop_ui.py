"""Headless render and interaction checks against an isolated queue."""
import sys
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
          patch.object(agent,"desktop",return_value=(0,"检测到微信主窗口和搜索框。")) as desktop,
          patch.object(agent,"run_desktop_script",side_effect=AssertionError("live call")),
          patch.object(gui.App,"launch_from_phone",return_value="模拟登录")):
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
            expect(page.locator('#connection')).to_have_text('微信已连接')
            expect(page.locator('#hour')).not_to_have_text('--:--')
            def capture(name):
                if out:
                    page.wait_for_timeout(250)
                    page.screenshot(path=str(Path(out)/(name+".png")))
            capture("main")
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
            page.fill('#target','模拟群')
            page.fill('#message','测试内容')
            page.fill('#mention','小李')
            page.click('#connect')
            capture("connect")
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
            page.click('#retry')
            page.click('#no')
            page.click('#close')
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
            page.click('#details')
            expect(page.locator('#body')).to_contain_text('09:00')
            page.click('#close')
            page.click('#create')
            page.click('#yes')
            expect(page.locator('#message')).to_have_value('')
            expect(page.locator('#total')).to_contain_text('9')
            page.locator('.job').filter(has_text='模拟群').first.click()
            page.click('#cancel')
            page.click('#yes')
            expect(page.locator('#panel')).not_to_be_visible()
            assert not errors,errors
            assert all(c.args[0]['mode'] in ('probe','check') for c in desktop.call_args_list)
            browser.close()
        bridge._close()
        print('PASS responsive layout, login, phone panel, draft, search, filter, details, cron, cancellation')


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as folder:
        exercise(folder,sys.argv[1] if len(sys.argv)>1 else None)
