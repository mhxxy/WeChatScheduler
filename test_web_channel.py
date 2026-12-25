"""Exercise the real browser bridge on a local synthetic page; no network or Weixin."""
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import wechat_agent as agent
from wechat_web import Channel, WebHost
from web_build import build


FIXTURE = """<!doctype html><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'">
<div class="login_box">模拟扫码页</div>
<script>
let emit=null, me='@self', calls=0;
const friend={UserName:'@friend',NickName:'小雨🍼',RemarkName:'样例同学',RemarkPYInitial:'YLTX',Alias:'example_friend'};
const friends=[friend,{UserName:'@a',NickName:'同名'},{UserName:'@b',NickName:'同名'},
    {UserName:'@c',NickName:'样例二'}, {UserName:'@brand',NickName:'公众号',VerifyFlag:8}];
const rooms=[{UserName:'@@g',NickName:'样例项目群',MemberCount:2, MemberList:[
  {UserName:'@friend',DisplayName:'小雨'}, {UserName:'@c',NickName:'小雪'}]}];
const services={
 accountFactory:{getUserName:()=>me,getUserInfo:()=>({NickName:'模拟用户'})},
 contactFactory:{getAllFriendContact:()=>friends,getAllChatroomContact:()=>rooms,
   getContact:id=>id==='filehelper'?{UserName:'filehelper'}:null},
 confFactory:{MSGTYPE_TEXT:1,MSG_SEND_STATUS_SUCC:2,MSG_SEND_STATUS_FAIL:5},
 $rootScope:{$on:(event,fn)=>{
   if(event!=='message:add:success')throw Error();
   emit=fn;return ()=>{emit=null;};
 }},
 chatFactory:{
  createMessage:function(o){
   const input=document.createElement('div');input.innerHTML=o.Content;
   const mention=input.querySelector('input');
   return {...o,FromUserName:me,LocalID:'local',MsgId:'local',MMStatus:0,
      MMSendContent:(mention?.value||'')+input.textContent,MMAtContacts:mention?.getAttribute('un')||''};
  },
  appendMessage:function(m){m.MMStatus=1;emit(null,m);},
  sendMessage:function(m){
    calls++;
    if(m.ToUserName==='@@g'&&m.MMAtContacts!=='@friend'&&m.MMSendContent!=='群回复')throw Error();
    if(m.MMSendContent==='拒收'){m.MMStatus=5;return;}
    if(m.MMSendContent==='无回执')return;
    m.MsgId=String(calls);m.MMStatus=2;
    if(m.MMSendContent==='更名')friend.RemarkName='已更名';
    if(m.MMSendContent==='换账号')me='@other';
    if(m.MMSendContent==='模拟来信'){
      let ts=Math.floor(Date.now()/1000);
      const message={MsgType:1,FromUserName:'@friend',ToUserName:me,MsgId:'44',CreateTime:ts,Content:'咨询'};
      for(const change of [{MsgId:'40',MMIsSend:true},{MsgId:'41',MsgType:3},
          {MsgId:'42',CreateTime:ts-200},{MsgId:'43',Content:'收到'},
          {},{}, {MsgId:'45',Content:'咨询'}, {MsgId:'46',FromUserName:'@@g',MMActualSender:'@friend'}])
        emit(null,{...message,...change});
    }
  }
 }
};
const inj={get:n=>services[n]};
window.angular={element:()=>({injector:()=>inj})};
</script>"""


def fake_browser(root):
    files = build(Path(__file__).resolve().parent,root,fixture=True)
    (root/"fixture.html").write_text(FIXTURE,encoding="utf8")
    return lambda: WebHost(files[0])


def future():
    return (datetime.now(agent.CHINA)+timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")


def activate(channel):
    channel.request("start",{})
    for _ in range(20):
        channel.tick()
        if channel.state=="ready":
            return
        time.sleep(.1)
    raise AssertionError(channel.state)


class WebChannelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.factory = staticmethod(fake_browser(Path(cls.tmp.name)))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        data = patch.object(agent,"HOME",Path(tmp.name))
        data.start()
        self.addCleanup(data.stop)
        no_desktop = patch.object(agent,"desktop",side_effect=AssertionError("no live desktop"))
        no_desktop.start()
        self.addCleanup(no_desktop.stop)
        self.c = Channel(self.factory,background=False)
        self.addCleanup(self.c.close)
        self.req = self.c.request
        activate(self.c)

    def submit(self,msg="测试",target="样例同学",op="send",**values):
        data=dict(target=target,message=msg,**values)
        return self.req(op,{**data,**self.req("prepare",data)})

    def rule(self,target="样例同学",kind="friend",answer="收到",dry=False,cooldown=0):
        saved = self.req("replies",dict(op="save",kind=kind,target=target,answer=answer,cooldown=cooldown))
        row = saved["rules"][0]
        self.req("replies",dict(op="toggle",id=row["id"],revision=row["revision"],enabled=True,dry=dry))

    def test_contact_and_oneshot(self):
        self.assertTrue(self.req("status",{})["hidden"])
        self.assertEqual(self.req("lookup",dict(target="小雨"))["items"][0]["target"],"样例同学")
        self.assertEqual(self.req("lookup",dict(target="样例"))["total"],3)
        for term in ["yltx","example_friend"]:
            self.assertEqual(self.req("lookup",dict(target=term))["items"][0]["target"],"样例同学")
        for name in ["同名","样例","公众号","不存在"]:
            with self.assertRaises(ValueError):
                self.req("prepare",dict(target=name))
        data=dict(target="小雨",message="A&B <b> 😀")
        data.update(self.req("prepare",data))
        self.assertEqual(self.req("send",data)["status"],"sent")
        with self.assertRaises(ValueError):
            self.req("send",data)
        wrong=dict(target="样例同学",message="一")
        wrong.update(self.req("prepare",wrong))
        with self.assertRaises(ValueError):
            self.req("send",dict(wrong,message="二"))
        self.assertEqual(len(self.req("jobs",{})),1)
        self.assertEqual(self.submit("拒收")["status"],"failed")
        self.assertEqual(self.submit("无回执")["status"],"review")
        self.assertEqual(self.submit("组内提醒","样例项目群",mention="小雨")["status"],"sent")
        with self.assertRaises(ValueError):
            self.submit("提醒","样例项目群",mention="所有人")
        self.assertFalse((agent.HOME/"jobs.sqlite3").exists())

    def test_schedule_and_session(self):
        cfg=dict(time=future(),repeat="daily",op="add")
        self.submit(**cfg)
        row = self.req("jobs",{})[0]
        edit=dict(id=row["id"],version=row["version"],confirmed=True,target=row["target"],message="新内容",
                  time=future(),repeat="cron",cron="0 9 * * 1-5")
        times = self.req("preview",edit)
        self.req("edit",dict(edit,firstDue=times[0]))
        with self.c.db as db:
            db.execute("UPDATE jobs SET due=?",(int(time.time())-1,))
        self.c.tick()
        row = self.req("jobs",{})[0]
        self.assertEqual(row["status"],"pending")
        self.assertIn("成功",row["last_result"])
        self.assertEqual(row["message"],"新内容")
        self.assertEqual(self.req("cancel",row),1)
        self.req("delete",dict(self.req("jobs",{})[0],confirmed=True))
        self.assertEqual(self.req("jobs",{}),[])
        self.submit(target="样例项目群",op="add",time=future(),repeat="once",rotate=True,members="小雨\n小雪",cycle=True)
        self.assertEqual(len(self.c.plans),2)
        self.rule()
        self.submit("换账号")
        self.c.tick()
        self.assertFalse(self.c.plans or self.c.watches)
        self.assertEqual([r["status"] for r in self.req("jobs",{})].count("failed"),2)
        self.assertFalse(self.req("replies",{"op":"list"})["rules"][0]["enabled"])
        with self.assertRaises(ValueError):
            self.req("prepare",dict(target="旧名字"))

    def test_change_binding(self):
        self.submit(time=future(),repeat="once",op="add")
        self.submit("更名")
        with self.c.db as db:
            db.execute("UPDATE jobs SET due=? WHERE status='pending'",(int(time.time()),))
        self.c.tick()
        rows=self.req("jobs",{})
        self.assertEqual(rows[-1]["status"],"failed")
        self.assertIn("变化",rows[-1]["last_result"])

    def test_rules(self):
        self.rule()
        self.rule("样例项目群","group","群回复",dry=True)
        time.sleep(1.2)
        self.submit("模拟来信")
        self.c.tick()
        log=self.req("replies",dict(op="list"))["activity"]
        self.assertEqual([x["state"] for x in log],["试运行","已发送","已发送","跳过"])
        self.assertNotIn("咨询",str(log))
        self.c.tick()
        self.assertEqual(log,self.req("replies",dict(op="list"))["activity"])
        self.req("replies",dict(op="stop"))
        self.assertFalse(self.c.watches)
        with closing(agent.database()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0],0)

    def test_cooldown_and_disconnect(self):
        self.rule(cooldown=10)
        time.sleep(1.2)
        self.submit("模拟来信")
        self.c.tick()
        log=self.req("replies",dict(op="list"))["activity"]
        self.assertEqual([x["state"] for x in log],["跳过","已发送","跳过"])
        self.assertIn("冷却",log[0]["detail"])
        self.req("disconnect",{})
        self.assertEqual(self.req("status",{})["state"],"idle")
        self.assertFalse(self.c.watches)
        self.assertEqual(self.req("replies",dict(op="list"))["rules"][0]["enabled"],0)
        with self.assertRaises(ValueError):
            self.submit()


if __name__=="__main__":
    unittest.main()
