"use strict";
const $ = id => document.getElementById(id);
const show = (id,yes) => { $(id).hidden = !yes; };
const say = msg => { $("feedback").textContent = msg; };
const val = id => $(id).value.trim();
const encode = arr => btoa(String.fromCharCode(...arr)).replace(/\+/g,"-").replace(/\//g,"_").replace(/=+$/,"");
const decode = s => Uint8Array.from(atob(s.replace(/-/g,"+").replace(/_/g,"/")), c=>c.charCodeAt(0));
let route="请检查电脑端发送模式。";
let key, draft, active=false, busy=false, refreshTimer;
function disconnected(text){
  active=false;
  clearTimeout(refreshTimer);
  try{sessionStorage.removeItem("session");}catch(e){}
  key=null;
  show("controls",false);show("intro",true);show("logout",false);
  $("intro").querySelector("h2").textContent=text;
  $("intro").querySelector("p").textContent="请在电脑助手中生成新的配对码，用手机系统相机扫码。";
  $("jobs").replaceChildren();
  say("");
}
async function api(action, data={}){
  const nonce=nacl.randomBytes(24);
  const raw=new TextEncoder().encode(JSON.stringify({...data,action,direction:"phone"}));
  const body=new Uint8Array(40+raw.length);
  body.set(nonce);body.set(nacl.secretbox(raw,nonce,key),24);
  const abort=new AbortController(), timer=setTimeout(()=>abort.abort(),action==="pair"?9000:95000);
  try{
    const r=await fetch("/api",{method:"POST",body,headers:{"Content-Type":"application/octet-stream"},signal:abort.signal});
    if(!r.ok){disconnected("连接失效或已被使用");throw Error("请重新配对。");}
    const buf=new Uint8Array(await r.arrayBuffer());
    const msg=nacl.secretbox.open(buf.subarray(24),buf.subarray(0,24),key);
    if(!msg)throw Error("回复校验失败，请断开后重新配对。");
    const result=JSON.parse(new TextDecoder().decode(msg));
    if(result.reply!==encode(nonce))throw Error("回复不匹配，请刷新记录。");
    if(result.error)throw Error(result.error);
    return result;
  }catch(e){
    if(e.name==="AbortError"||e.name==="TypeError")throw Error("连接中断，请检查电脑端和网络。若刚提交过任务，请先刷新记录。");
    throw e;
  }finally{clearTimeout(timer);}
}
async function run(fn){
  if(busy)return;
  busy=true;
  const buttons=document.querySelectorAll("button");
  buttons.forEach(b=>b.disabled=true);
  try{await fn();}catch(e){say(e.message);}
  finally{busy=false;buttons.forEach(b=>b.disabled=false);}
}
function click(id,fn){$(id).onclick=()=>run(async()=>{say("");await fn();});}
function poll(){
  clearTimeout(refreshTimer);
  if(!active)return;
  refreshTimer=setTimeout(()=>{
    if(!active)return;
    if(document.hidden||busy){poll();return;}
    run(async()=>{
      try {
        if(!$("records").hidden)await list();
        if(!$("login").hidden)await probeLogin();
      } finally{poll();}
    });
  },8000);
}
async function probeLogin(){
  $("badge").textContent="正在检查";
  const result=await api("status");
  route=result.background?"后台执行，可继续使用其他应用。":"前台兼容模式会占用电脑键鼠。";
  $("badge").textContent=result.ready?(result.background?"后台发送":"前台兼容"):"等待登录";
  $("badge").classList.toggle("ok",result.ready);
  $("detail").textContent=result.ready?"请保持电脑解锁、微信主窗口打开。":result.info;
  show("login",!result.ready);show("tip",!result.ready);
}
function invalidate(){
  draft=null;show("preview",false);
  $("submit").textContent="预览定时计划";
}
function update(){
  invalidate();
  const rotate=val("mode")==="rotate",cron=!rotate&&val("repeat")==="cron";
  show("sendNow",!rotate);show("nowNote",!rotate);
  show("single",val("mode")==="mention");show("rotation",rotate);
  show("rule",!rotate);show("timing",!cron);show("expression",cron);
  $("when").disabled=$("soon").checked;
}
function payload(){
  const mode=val("mode"),rotate=mode==="rotate";
  if(mode==="mention"&&!val("mention"))throw Error("请填写要 @ 的成员。");
  return {target:val("target"),message:val("message"),rotate,
    members:rotate?val("members"):"",cycle:rotate&&$("cycle").checked,
    mention:mode==="mention"?val("mention"):"",repeat:rotate?"once":val("repeat"),
    time:$("soon").checked?"now":val("when").replace("T"," "),cron:val("cron")};
}
function tab(records){
  show("compose",!records);show("records",records);
  $("new").classList.toggle("active",!records);
  $("history").classList.toggle("active",records);
}
const names={pending:"待发送",sending:"发送中",sent:"已发送",submitted:"已提交",review:"待核对",failed:"未发送",canceled:"已取消"};
async function sendNow(data){
  if(!data.target||!data.message)throw Error("请输入完整会话名和单行正文。");
  const note=data.id?"使用原任务 #"+data.id+"，替换原计划。":"只发一次，不创建定时任务。";
  if(!confirm("立即发送给「"+data.target+"」"+(data.mention?" @"+data.mention:"")+
      "\n\n"+data.message+"\n\n"+note+"本次失败不会自动重试。"))return;
  say("正在核对会话并发送。"+route);
  window.scrollTo(0,0);
  const result=await api("now",{...data,idempotency:encode(nacl.randomBytes(16))});
  if(!data.id){
    invalidate();
    if(result.status!=="failed"&&val("message")===data.message)$("message").value="";
  }
  say("任务 #"+result.id+" · "+names[result.status]+" · "+result.info);
  tab(true);await list();
}
click("sendNow",()=>sendNow(payload()));
async function list(){
  const {jobs}=await api("list");
  $("jobs").replaceChildren();
  if(!jobs.length)$("jobs").textContent="暂无任务";
  for(const job of jobs){
    const row=document.createElement("div");
    row.className="row";$("jobs").append(row);
    const add=(tag,text)=>{
      const node=document.createElement(tag);node.textContent=text;row.append(node);return node;
    };
    add("strong",job.target+(job.mention?"  @"+job.mention:"")+" · "+names[job.status]);
    const freq={60:"每分钟",3600:"每小时",86400:"每天",604800:"每周"};
    add("small","#"+job.id+"   "+job.due+" · "+(job.cron||freq[job.repeat_seconds]||(job.repeat_seconds?"每 "+job.repeat_seconds/604800+" 周":"仅一次")));
    if(job.last_result)add("small",job.last_result);
    if(job.canSend){
      add("small",job.message);
      add("button","立即发送").onclick=()=>run(()=>sendNow(job));
    }
    if(job.status==="pending"){
      const cancel=(rotation,text)=>add("button",text).onclick=()=>run(async()=>{
        if(!confirm("确定"+text+"？"))return;
        const result=await api("cancel",{id:rotation?job.rotation_id:job.id,rotation});
        say(result.info);await list();
      });
      cancel(false,"取消任务");
      if(job.rotation_id)cancel(true,"取消整组轮换");
    }
  }
}
click("logout",async()=>{try{await api("logout");}finally{disconnected("已断开连接");}});
click("launch",async()=>{say((await api("login")).info);poll();});
click("probe",probeLogin);
click("check",async()=>{
  if(!val("target"))throw Error("请输入微信聊天顶部显示的名称。");
  say("正在电脑上核对会话。"+route);
  const target=val("target");
  const result=await api("check",{target,group:val("mode")!=="normal"});
  say("「"+target+"」"+result.info+" 未发送消息。");
});
click("new",async()=>tab(false));
click("history",async()=>{tab(true);await list();});
click("refresh",list);
$("compose").addEventListener("input",update);
$("compose").addEventListener("change",update);
click("submit",async()=>{
  const data=payload();
  if(!draft){
    const result=await api("preview",data);
    if(JSON.stringify(payload())!==JSON.stringify(data))return;
    draft={...data,idempotency:encode(nacl.randomBytes(16))};
    $("preview").textContent="发送给「"+data.target+"」\n"+data.message+"\n\n北京时间\n"+result.preview.join("\n")+
      (data.cycle?"\n按名单循环":data.repeat!=="once"?"\n持续重复，直至取消":"");
    show("preview",true);
    $("submit").textContent="确认创建任务";
    $("submit").scrollIntoView({block:"nearest"});
    return;
  }
  const result=await api("add",draft);
  invalidate();$("message").value="";
  tab(true);say("已创建 "+result.ids.length+" 项任务，后台每分钟检查一次。");
  window.scrollTo(0,0);await list();
});
window.addEventListener("hashchange",()=>{if(!active&&location.hash)location.reload();});
run(async()=>{
  const seed=location.hash.slice(1);
  history.replaceState(null,"","/");
  let saved;
  try{saved=sessionStorage.getItem("session");}catch(e){}
  if(!seed&&!saved){disconnected("电脑连接正常，请扫描配对码");return;}
  if(!window.nacl||!window.TextEncoder||!window.AbortController)throw Error("请用新版 Safari 或 Chrome 扫码打开。");
  if(seed){
    if(!/^[A-Za-z0-9_-]{43}$/.test(seed))throw Error("配对码不完整，请使用系统相机重新扫码。");
    key=decode(seed);
    const res=await api("pair");
    try{sessionStorage.setItem("session",res.session);}catch(e){}
    key=decode(res.session);
  }else key=decode(saved);
  $("when").value=new Date(Date.now()+8*3600000+5*60000).toISOString().slice(0,16);
  update();active=true;show("intro",false);show("controls",true);show("logout",true);
  poll();await probeLogin();
});
