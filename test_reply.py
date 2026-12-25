"""All inbox and send operations here use simulated data and a temporary queue."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from contextlib import closing

import wechat_agent as agent
import wechat_reply as replies


class ReplyTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(agent, "HOME", Path(folder)))
        self.enterContext(patch.object(agent, "run_desktop_script", side_effect=AssertionError("live operation")))
        self.install = Mock()
        self.db = self.enterContext(closing(agent.database()))
        self.sent = []
        self.now = 1800000000
        self.spec = dict(target="模拟项目群", kind="group", answer="收到通知", keyword="会议", cooldown=2)
        self.saved = self.manage("save", **self.spec)[0]

    def manage(self, op, **data):
        return replies.manage(dict(data,op=op),self.install)["rules"]

    def enable(self):
        rule = self.manage("list")[0]
        return self.manage("toggle",id=rule["id"],revision=rule["revision"],enabled=True)[0]

    def tick(self, token, text="确认会议时间", outcome=5, **overrides):
        def fake(data):
            if data["mode"]=="inbox":
                event=dict(id=1, seen=token*64, target=self.spec["target"],kind="group",
                           incoming=True,incomingKey="f"*64,text=text)
                event.update(overrides)
                return 0,json.dumps(dict(items=[event]))
            self.sent.append(data)
            return outcome,"模拟结果"
        replies.poll(self.db,fake,self.now)
        self.now+=60

    def test_freshness_keyword_cooldown_and_restart(self):
        self.assertFalse(self.saved["enabled"])
        replies.poll(self.db)
        self.install.assert_not_called()
        self.enable()
        self.install.assert_called_once()
        self.tick("a")
        self.tick("b","别的内容")
        self.tick("c",incoming=False)
        self.tick("d",kind="friend")
        self.tick("e",target="其他群")
        self.assertEqual(self.sent,[])
        self.tick("f",outcome=4)
        self.assertIn("待核对",self.manage("list")[0]["result"])
        self.tick("1")
        self.db.close()
        self.db=self.enterContext(closing(agent.database()))
        self.tick("1")
        self.assertEqual(len(self.sent),1)
        self.tick("2")
        self.assertEqual(len(self.sent),2)
        self.assertEqual(self.sent[-1],dict(mode="send",target="模拟项目群",message="收到通知",
                                          autoKind="group",incomingKey="f"*64))
        self.now+=400
        self.tick("3")
        self.assertEqual(len(self.sent),2)
        self.assertNotIn("确认会议时间", str(list(self.db.iterdump())))
        self.assertEqual(self.db.execute("select count(*) from jobs").fetchone()[0],0)

    def test_controls(self):
        with self.assertRaises(ValueError):
            self.manage("save", **self.spec)
        active=self.enable()
        with self.assertRaises(ValueError):
            self.manage("delete", id=1,revision=1)
        updated=self.manage("save",id=1,revision=active["revision"],**dict(self.spec,answer="变更"))[0]
        self.assertFalse(updated["enabled"])
        self.enable()
        stopped=self.manage("stop")[0]
        self.assertFalse(stopped["enabled"])
        self.assertEqual(self.manage("delete",id=1,revision=stopped["revision"]),[])

    def test_invalid_and_simulation(self):
        for bad in (dict(answer=""),dict(answer="x\ny"),dict(cooldown=-1),dict(kind="all")):
            with self.assertRaises(ValueError):
                self.manage("save", **dict(self.spec,**bad))
        for bad in (-1,1441,1.5,True,"",None):
            with self.assertRaisesRegex(ValueError,"0 至 1440"):
                replies.fields(dict(self.spec,cooldown=bad))
        for allowed in (0,1,1440):
            self.assertEqual(replies.fields(dict(self.spec,cooldown=allowed))["cooldown"],allowed)
        rule=dict(self.spec,keyword="",op="simulate",sample="在吗")
        self.assertIn("将回复",replies.manage(rule,self.install)["preview"])
        self.assertIn("跳过",replies.manage(dict(rule,sample="收到通知"),self.install)["preview"])
        self.assertFalse(replies.match(dict(self.spec,keyword="HELLO"),"H ELLO"))
        agent.set_background(False)
        with self.assertRaises(ValueError):
            self.enable()
        self.install.assert_not_called()

    def test_zero_disables_only_cooldown(self):
        self.enable()
        self.tick("a")
        self.tick("b")
        self.assertEqual(len(self.sent),1)
        active=self.manage("list")[0]
        self.manage("save",id=active["id"],revision=active["revision"],**dict(self.spec,cooldown=0))
        self.assertEqual(self.manage("list")[0]["cooldown"],0)
        self.enable()
        self.now-=59
        self.tick("b")
        self.now-=59
        self.tick("c")
        self.now-=59
        self.tick("d")
        self.assertEqual(len(self.sent),3)
        self.tick("d")
        self.tick("e","不匹配的文字")
        self.tick("f",incoming=False)
        self.assertEqual(len(self.sent),3)
        self.assertNotIn("冷却",self.manage("list")[0]["info"])

    def test_positive_interval_skips_instead_of_delaying(self):
        self.enable()
        self.tick("a")
        self.tick("b")
        start=self.manage("list")[0]["attempted"]
        self.tick("c")
        status=self.manage("list")[0]
        self.assertIn("不补发",status["info"])
        self.assertEqual(status["attempted"],start)
        self.tick("c")
        self.assertEqual(len(self.sent),1)
        self.tick("d")
        self.assertEqual(len(self.sent),2)
        self.tick("e")
        self.tick("f")
        self.assertEqual(len(self.sent),3)

    def test_reset_on_unavailable(self):
        self.enable()
        self.tick("a")
        replies.poll(self.db,lambda data:(2,"暂不可用"),self.now)
        self.tick("b")
        self.assertFalse(self.sent)
        self.tick("c")
        self.assertEqual(len(self.sent),1)

    def test_blank_tray_or_blocked_preflight_does_not_consume_message(self):
        self.enable()
        self.tick("a")
        self.tick("",transient=True, info="暂时没有画面")
        self.tick("b",independent=True)
        self.assertEqual(len(self.sent),1)
        self.tick("b",independent=True)
        self.tick("c",independent=True,outcome=2)
        self.assertIn("未写入",self.manage("list")[0]["info"])
        self.tick("c",independent=True,outcome=4)
        self.tick("c",independent=True)
        self.assertEqual(len(self.sent),3)
        self.assertIn("待核对",self.manage("list")[0]["result"])
        self.tick("", transient=True)
        self.tick("", transient=True)
        self.tick("d",independent=True)
        self.assertEqual(len(self.sent),3)

    def test_busy_tick_keeps_only_recent_comparison(self):
        self.enable()
        self.tick("a")
        def busy():
            replies.poll(self.db,lambda data:(2,"微信正在使用或窗口状态已变化，已暂停后台操作。"),self.now)
            self.now+=60
        busy()
        self.assertIn("暂缓",self.manage("list")[0]["info"])
        self.tick("b")
        self.assertEqual(len(self.sent),1)
        self.tick("c")
        busy()
        busy()
        self.tick("d")
        self.assertEqual(len(self.sent),1)
        self.assertIn("初始状态",self.manage("list")[0]["info"])

    def test_preview_is_read_only_and_audit_is_bounded(self):
        row=self.manage("toggle",id=1,revision=self.saved["revision"],enabled=True,dry=True)[0]
        self.assertTrue(row["dry"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM replies WHERE enabled=1").fetchone()[0],0)
        self.tick("a")
        for i in range(54):
            self.tick("bc"[i%2],"确认会议时间")
        self.assertEqual(self.sent,[])
        log=replies.manage({"op":"list"},self.install)["activity"]
        self.assertEqual(len(log),50)
        self.assertEqual(log[0]["state"],"试运行")
        self.assertNotIn("确认会议时间",str(list(self.db.iterdump())))
        self.assertFalse(self.manage("stop")[0]["enabled"])

    def test_desktop_window_pair_confirm_and_rollback(self):
        import wechat_link as links
        row=self.enable()
        self.install.reset_mock()
        name=self.spec["target"]+"🍼"
        args=dict(id=1,revision=row["revision"],enabled=1)
        view=dict(target=name,proof="f"*64,png="iVBORw0KGgoABC")
        ref=dict(hwnd=10,process=9,x=1,y=2,bits=0,onScreen=True)
        called=[]
        def mock_window(script,request):
            op=request.get("operation",request["mode"])
            called.append(op)
            if op in ("preview","review"):
                return 0,json.dumps(view)
            if op=="find":
                return 0,json.dumps(ref)
            if op=="release":
                self.assertTrue(request["link"]["onsite"])
                return 0,"released"
            self.assertEqual(op,"inbox")
            watch,=request["watches"]
            self.assertTrue(request["linkedInbox"] and watch["cooling"] and not watch["seen"])
            return 0,json.dumps(dict(items=[dict(id=1,kind="group",target=name,independent=True,seen="e"*64)]))
        with patch.object(agent,"_run_script",side_effect=mock_window):
            def attach(**values):
                return replies.attach_window(dict(args,**values),self.install)
            preview=attach(op="preview")
            self.assertNotIn("hwnd",preview)
            self.assertEqual(called,["preview"])
            self.assertFalse(links.read())
            args.update(op="attach",proof=preview["proof"],target=name,binding="",confirmed=True)
            for change in (dict(confirmed=False),dict(proof="a"*64),dict(enabled=2),
                           dict(target="别的名称"),dict(revision=8),dict(binding="b"*32)):
                with self.assertRaises(ValueError):
                    attach(**change)
            self.assertNotIn("find",called)
            self.install.side_effect=RuntimeError("install")
            with self.assertRaises(RuntimeError):
                attach()
            self.assertEqual(called[-1],"release")
            self.assertFalse(links.read())
            self.assertEqual(row,self.manage("list")[0])
            self.install.side_effect=None
            attach()
            result=self.manage("list")[0]
            self.assertEqual(result["route"],"独立窗口")
            self.assertTrue(result["checked"] and result["observed"])
            for key in ("keyword","answer","cooldown","enabled","id"):
                self.assertEqual(result[key],row[key])
            self.assertNotIn("png",str(links.read()))
            self.assertNotIn("send",called)
            with self.assertRaisesRegex(ValueError,"更新"):
                attach()
            with self.assertRaisesRegex(ValueError,"未知"):
                self.manage("attach")

    def test_window_pair_rejects_multiple_links_and_other_rule(self):
        import wechat_link as links
        original=self.spec["target"]
        one,two=(original+k for k in ("甲","乙"))
        args=dict(id=1,revision=1,op="preview")
        linked={name:dict(ticket="c"*32,target=name,kind="group",hwnd=i,process=7,
                          state="readable",checkedInfo="") for i,name in enumerate((one,two),1)}
        links.write(linked)
        with patch.object(agent,"_run_script",side_effect=AssertionError("must not access window")):
            with self.assertRaisesRegex(ValueError,"多个"):
                replies.attach_window(args,self.install)
        links.write({})
        self.manage("save",**dict(self.spec,target=one))
        with patch.object(links,"preview_label",return_value=dict(target=one)):
            with self.assertRaisesRegex(ValueError,"另一条"):
                replies.attach_window(args,self.install)
        self.install.assert_not_called()

    def test_link_does_not_fallback(self):
        import wechat_link
        fixture=dict(target="模拟项目群",ticket="b"*32,kind="group",state="readable",
                     checkedInfo="模拟",process=100,hwnd=10,bits=0,x=100,y=100,onScreen=True)
        wechat_link.write({"模拟项目群":fixture})
        send=Mock(return_value=(2,"模拟不可用"))
        payload=dict(target="模拟项目群",mode="send",autoKind="group",message="回复")
        result=wechat_link.route(payload,send)
        self.assertEqual(result[0],2)
        send.assert_called_once_with(dict(payload,link=fixture))
        send.reset_mock()
        for change in (dict(titleKey="g:"+"a"*64),dict(autoKind="friend"),dict(mention="模拟")):
            self.assertNotEqual(wechat_link.route(dict(payload,**change),send)[0],0)
        send.assert_not_called()
        def sample(script,payload):
            self.assertEqual(payload["mode"],"inbox")
            watch, = payload["watches"]
            self.assertFalse(watch["seen"])
            self.assertTrue(watch["cooling"])
            return 0,json.dumps(dict(items=[dict(id=1,target="模拟项目群",kind="group",seen="b"*64)]))
        with patch.object(agent,"run_desktop_script",side_effect=sample) as read, patch.object(replies.time,"time",return_value=self.now):
            row=self.enable()
            read.assert_called_once()
            self.assertIn("初始状态",row["info"])
            self.assertFalse(self.sent)
        self.now+=60
        self.tick("c")
        self.assertEqual(len(self.sent),1)
        with self.assertRaisesRegex(ValueError,"先暂停"):
            wechat_link.manage(dict(op="release",target="模拟项目群",ticket=fixture["ticket"],confirmed=True))
        watches=[dict(id=4,kind="group",target="模拟项目群"),dict(id=7,kind="friend",target="模拟个人")]
        def run(req):
            self.assertEqual(len(req["watches"]),1)
            watch=req["watches"][0]
            self.assertEqual(bool(watch.get("link")),watch["id"]==4)
            return 0,json.dumps(dict(items=[dict(id=watch["id"])]))
        code,raw=wechat_link.route(dict(mode="inbox",watches=watches),run)
        self.assertEqual(code,0)
        self.assertEqual([e["id"] for e in json.loads(raw)["items"]],[4,7])

    def test_bound_group(self):
        key="g:"+"5"*64
        change=dict(self.spec,titleKey=key)
        with self.assertRaises(ValueError):
            self.manage("save",id=1,revision=1,**dict(change,kind="friend"))
        rule=self.manage("save",id=1,revision=1,**change)[0]
        self.assertEqual(rule["target"],self.spec["target"])
        self.assertEqual(rule["title_key"],key)
        self.enable()
        self.tick("a")
        self.tick("b")
        self.assertEqual(self.sent[0]["titleKey"],key)

    def test_partial_names_are_preview_only(self):
        import wechat_link
        def entry(name):
            return dict(target=name,kind="group",state="readable",checkedInfo="",ticket="a"*32,
                        process=100,hwnd=40)
        name=self.spec["target"]
        linked={name:entry(name)}
        wechat_link.write(linked)
        check=Mock(return_value=(0,"preview"))
        payload=dict(mode="lookup",target="项目",allowControls=True)
        self.assertEqual(wechat_link.route(payload,check),(0,"preview"))
        self.assertEqual(check.call_args.args[0]["target"],name)
        self.assertEqual(payload["target"],"项目")
        for op in ("check","send","verify","recheck"):
            req=dict(mode=op,target="项目")
            wechat_link.route(req,check)
            check.assert_called_with(req)
        inbox=dict(mode="inbox",watches=[dict(id=1,kind="group",target="项目")])
        wechat_link.route(inbox,check)
        check.assert_called_with(inbox)
        with patch.object(agent,"current_chat",return_value=dict(target=name,independent=True)) as mock:
            info=replies.manage(dict(op="lookup",target="项目"),self.install)
            self.assertTrue(info["group"] and info["independent"])
            mock.assert_called_once_with("项目",lookup=True,allow_controls=True)
        linked["项目二组"]=entry("项目二组")
        wechat_link.write(linked)
        check.reset_mock()
        self.assertEqual(wechat_link.route(payload,check)[0],3)
        with self.assertRaisesRegex(ValueError,"多个"):
            replies.manage(dict(op="lookup",target="项目"),self.install)
        check.assert_not_called()
        self.assertEqual(self.manage("list")[0]["route"],"托盘会话")
        wechat_link.write({})
        self.assertEqual(self.manage("list")[0]["route"],"主窗口")
        self.enable()
        replies.poll(self.db,lambda data:(2,"微信已隐藏到托盘，只读到空白画面。"),self.now)
        self.assertIn("绑定独立聊天",self.manage("list")[0]["info"])
        self.assertFalse(self.sent)

    def test_independent_for_all_main_window_states(self):
        import wechat_link
        full="模拟会话甲"
        entry=dict(target=full,kind="friend",ticket="b"*32,process=10,hwnd=24,state="readable")
        wechat_link.write({full:entry})
        for main in ("模拟会话乙","空白主窗口","主窗口在托盘"):
            def driver(req):
                if req["mode"]=="inbox":
                    self.assertTrue(req.get("linkedInbox"),main)
                    self.assertEqual(req["watches"][0]["link"],entry)
                    return 0,json.dumps(dict(items=[dict(id=1,seen="c"*64)]))
                self.assertEqual(req.get("link"),entry,main)
                self.assertEqual(req["target"],full)
                return 0,"模拟"
            for mode in ("check","send","lookup"):
                code,_=wechat_link.route(dict(mode=mode,target=full,allowControls=True),driver)
                self.assertEqual(code,0)
            code,_=wechat_link.route(dict(mode="inbox",watches=[dict(target=full,kind="friend",id=1)]),driver)
            self.assertEqual(code,0)


if __name__=="__main__":
    unittest.main()
