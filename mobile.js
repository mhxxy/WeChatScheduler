"use strict";
const $ = id => document.getElementById(id);
const show = (id,yes) => { $(id).hidden = !yes; };
const say = msg => { $("feedback").textContent = msg; };
const val = id => $(id).value.trim();
const encode = arr => btoa(String.fromCharCode(...arr)).replace(/\+/g,"-").replace(/\//g,"_").replace(/=+$/,"");
const decode = s => Uint8Array.from(atob(s.replace(/-/g,"+").replace(/_/g,"/")), c=>c.charCodeAt(0));
let route="请检查电脑端发送模式。";
let key, draft, active=false, busy=false, refreshTimer, titleKey="", candidate=null;
let pageNo=1,pageLimit=10,pageCount=1;
const cronHint=JobTools.cronHelp($("cron"),$("cronTip"));
function disconnected(text){
  active=false;
  clearTimeout(refreshTimer);
  try{sessionStorage.removeItem("session");}catch(e){}
  key=null;
  show("controls",false);show("intro",true);show("logout",false);
  $("intro").querySelector("h2").textContent=text;
  $("intro").querySelector("p").textContent="请在电脑助手中生成新的配对码，用手机系统相机扫码。";
  $("jobs").replaceChildren();
  $("replyHost").replaceChildren();
  document.querySelectorAll(".toolsDialog").forEach(d=>d.close());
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
  const buttons=document.querySelectorAll("button:not(#recipientDialog button,.toolsDialog button)");
  buttons.forEach(b=>b.disabled=true);
  try{await fn();}catch(e){say(e.message);}
  finally{busy=false;buttons.forEach(b=>b.disabled=false);$("prevPage").disabled=pageNo<=1;$("nextPage").disabled=pageNo>=pageCount;}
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
      } finally{poll();}
    });
  },8000);
}
async function probeLogin(){
  $("badge").textContent="正在检查";
  const result=await api("status");
  route=result.background?"后台执行，可继续使用其他应用。":"前台兼容模式会占用电脑键鼠。";
  $("badge").textContent=result.ready?(result.background?"后台发送":"前台兼容"):"待检测";
  $("badge").classList.toggle("ok",result.ready);
  $("detail").textContent=result.info;
  show("login",true);show("tip",!result.ready);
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
  show("rule",!rotate);show("timing",!cron);show("expression",cron);if(cron)cronHint();
  $("when").disabled=$("soon").checked;
}
function payload(){
  const mode=val("mode"),rotate=mode==="rotate";
  if(mode==="mention"&&!val("mention"))throw Error("请填写要 @ 的成员。");
  if(candidate)throw Error("请先核对或取消当前查找结果。");
  if(titleKey&&mode!=="normal"&&!titleKey.startsWith("g:"))throw Error("请先取消好友选取并查找群聊。");
  return {target:val("target"),titleKey,message:val("message"),rotate,
    members:rotate?val("members"):"",cycle:rotate&&$("cycle").checked,
    mention:mode==="mention"?val("mention"):"",repeat:rotate?"once":val("repeat"),
    time:$("soon").checked?"now":val("when").replace("T"," "),cron:val("cron")};
}
function tab(records){
  show("replyHost",false);$("replies").classList.remove("active");
  show("compose",!records);show("records",records);
  $("new").classList.toggle("active",!records);
  $("history").classList.toggle("active",records);
}
const names={pending:"待发送",sending:"发送中",sent:"已发送",submitted:"已提交",review:"待核对",failed:"未发送",canceled:"已取消"};
async function confirmRecipient(png,text,yes){
  if(!png)return confirm(text);
  const dialog=$("recipientDialog"),image=$("recipientImage");
  if(!dialog.showModal)throw Error("当前浏览器不支持标题核对，请在新版手机浏览器或电脑端操作。");
  image.src="data:image/png;base64,"+png;
  await image.decode();
  $("recipientText").textContent=text;
  $("acceptRecipient").textContent=yes;
  dialog.returnValue="no";dialog.showModal();
  return new Promise(resolve=>{
    $("declineRecipient").onclick=()=>dialog.close("no");
    $("acceptRecipient").onclick=()=>dialog.close("yes");
    dialog.onclose=()=>{image.removeAttribute("src");resolve(dialog.returnValue==="yes");};
  });
}
async function sendNow(input){
  if(!input.target||!input.message||!input.message.trim())throw Error("请输入完整会话名和单行正文。");
  say("正在匹配收件人，确认前不会发送。");
  const {d:data,png,hint,reselect}=await prepareRecipient(input,api);
  say("");
  if(!data.id&&JSON.stringify(input)!==JSON.stringify(payload()))throw Error("内容已变化，请重新核对。");
  if(reselect&&!await confirmRecipient(png,reselect,"选用本次收件人"))return;
  if(!data.id&&JSON.stringify(input)!==JSON.stringify(payload()))throw Error("内容已变化，请重新核对。");
  const note=data.id?"使用原任务 #"+data.id+"，替换原计划。":"只发一次，不创建定时任务。";
  if(!await confirmRecipient(png,hint+"立即发送给「"+data.target+"」"+(data.mention?" @"+data.mention:"")+
      "\n\n"+data.message+"\n\n"+note+"本次失败不会自动重试。","确认发送"))return;
  if(!data.id&&JSON.stringify(input)!==JSON.stringify(payload()))throw Error("内容已变化，请重新核对。");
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
JobTools.pageSizes($("pageSizes"),pageLimit,n=>{pageLimit=n;pageNo=1;run(list);},{auto:false,max:150});
click("prevPage",async()=>{if(pageNo>1)pageNo--;await list();});
click("nextPage",async()=>{if(pageNo<pageCount)pageNo++;await list();});
async function list(){
  const {jobs,total,page}=await api("list",{page:pageNo,size:pageLimit});
  pageNo=page;pageCount=Math.max(1,Math.ceil(total/pageLimit));
  $("jobPage").textContent=pageNo+" / "+pageCount;
  $("prevPage").disabled=pageNo<=1;$("nextPage").disabled=pageNo>=pageCount;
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
    if(job.cron)JobTools.cronHelp(null,add("div",""),job.cron);
    if(job.last_result)add("small",job.last_result);
    if(job.canSend){
      add("small",job.message);
      add("button","立即发送").onclick=()=>run(()=>sendNow(job));
    }
    if(job.status==="pending"){
      const cancel=(rotation,text)=>add("button",text).onclick=()=>run(async()=>{
        if(!confirm("确定"+text+"？"))return;
        const result=await api("cancel",{id:rotation?job.rotation_id:job.id,rotation,version:job.version});
        say(result.info);await list();
      });
      cancel(false,"取消任务");
      if(job.rotation_id)cancel(true,"取消整组轮换");
    }
    if(job.status!=="sending"){
      const group=add("div","");group.className="phoneManage";
      const operation=(label,fn)=>{
        const b=document.createElement("button");b.textContent=label;
        b.onclick=()=>run(fn);group.append(b);return b;
      };
      const ref={id:job.id,version:job.version};
      if(job.editable)operation("编辑任务",async()=>{
        const {job:record}=await api("editData",ref);
        JobTools.edit(record,api,async()=>{say("任务 #"+job.id+" 已更新。");await list();});
      });
      operation("删除记录",async()=>{
        if(!confirm(JobTools.removal(job)))return;
        await api("delete",{...ref,confirmed:true});say("记录 #"+job.id+" 已删除。");await list();
      }).className="removeRecord";
    }
  }
}
click("logout",async()=>{try{await api("logout");}finally{disconnected("已断开连接");}});
click("launch",async()=>{say((await api("login")).info);poll();});
click("probe",probeLogin);
function clearCandidate(){
  candidate=null;show("found",false);$("foundImg").removeAttribute("src");invalidate();
}
$("target").addEventListener("input",clearCandidate);
click("lookup",async()=>{
  clearCandidate();
  if(titleKey){
    titleKey="";$("target").readOnly=false;$("target").value="";$("lookup").textContent="模糊查找";return;
  }
  const target=val("target");
  say("正在查找当前和最近会话，不会发送消息。");
  const mode=val("mode");
  const info=await api("lookup",{target,allowControls:mode==="normal"});
  const changed=()=>val("target")!==target||val("mode")!==mode||!!titleKey;
  if(changed())throw Error("输入已变化，请重新查找。");
  if(info.controls){
    if(mode!=="normal"||!info.target.includes(target))throw Error("请重新核对聊天名称。");
    say("");
    const source=info.trayProvider==="MSAA"?"已通过 Windows 辅助接口找到":"找到";
    if(!await confirmRecipient(info.png,source+"「"+info.target+"」。仅填入全名，不发送消息。如有重名请取消。","填入全名"))return;
    if(changed())throw Error("输入已变化，请重新查找。");
    $("target").value=info.target;
    clearCandidate();
    say("已填入会话全名，发送时会再次核对。");
    return;
  }
  candidate=info;
  $("foundName").textContent=(info.group?"群聊":"好友")+" · "+info.target+"。请核对标题原图，重名或不完整时请取消。";
  $("foundImg").src="data:image/png;base64,"+info.png;
  show("found",true);say("");
});
click("rejectChat",async()=>clearCandidate());
click("useChat",async()=>{
  if(!candidate||!$("foundImg").naturalWidth)throw Error("标题未加载，请重新查找。");
  $("target").value=candidate.target;titleKey=candidate.titleKey;
  $("target").readOnly=true;$("lookup").textContent="取消选取";clearCandidate();say("已选取，未发送消息。");
});
click("check",async()=>{
  if(candidate)throw Error("请先选取会话或取消查找。");
  if(!val("target"))throw Error("请输入微信聊天顶部显示的名称。");
  say("正在电脑上核对会话。"+route);
  const target=val("target");
  const result=await api("check",{target,titleKey,group:val("mode")!=="normal"});
  say("「"+target+"」"+result.info+" 未发送消息。");
});
click("new",async()=>tab(false));
click("replies",async()=>{
  show("compose",false);show("records",false);show("replyHost",true);
  for(const id of ["new","history","replies"])$(id).classList.toggle("active",id==="replies");
  await replyView($("replyHost"),data=>api("replies",data),
    async(title,body)=>confirm(title+"\n\n"+body),val("target"),val("mode")!=="normal");
});
click("history",async()=>{tab(true);await list();});
click("refresh",list);
$("compose").addEventListener("input",update);
$("compose").addEventListener("change",update);
click("submit",async()=>{
  const data=payload();
  if(!draft){
    const result=await api("preview",data);
    let proposal;
    say("正在核对收件人…");
    try{proposal=await prepareRecipient(data,api,true);}
    catch(e){
      say("");
      if(data.time==="now"||data.titleKey)throw e;
      if(!confirm(e.message+"\n只有已填完整聊天标题时才可继续。按完整名称预览计划？"))return;
      proposal={d:data,png:"",hint:"仅按全名核对。\n"};
    }
    say("");
    const {d,png,hint}=proposal;
    if(png&&!await confirmRecipient(png,hint+"收件人「"+d.target+"」","选用并预览"))return;
    if(JSON.stringify(payload())!==JSON.stringify(data))return;
    draft={...d,idempotency:encode(nacl.randomBytes(16))};
    $("preview").textContent="发送给「"+d.target+"」\n"+data.message+"\n\n北京时间\n"+result.preview.join("\n")+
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
