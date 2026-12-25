"use strict";
// Shared by the desktop and the paired phone. Only return a proposed recipient.
// The caller must show the preview and wait for confirmation before submitting.
async function prepareRecipient(data,invoke,scheduled=false){
  const d={...data};
  const selected=d.titleKey||d.title_key;
  if(selected){
    if(scheduled||d.id||d.rotate||d.mention||selected.startsWith("g:"))return {d,png:"",hint:""};
    const view=await invoke("prepare",{target:d.target,titleKey:selected,immediate:true});
    if(view.titleKey===selected&&view.target===d.target&&view.png)return {d,png:view.png,hint:""};
    if(!view.reselect||!view.trayTicket||!view.trayRoute||!view.target)throw Error("未能重新核对原会话。");
    const reselect="原先选取的标题「"+d.target+"」无法用原图复核。\n新找到的完整名称为「"+view.target+"」。请检查表情、备注和重名，确认是同一人后再继续。仅本次使用，不改动原选取或规则。";
    delete d.title_key;
    d.titleKey="";d.trayTicket=view.trayTicket;d.target=view.target;
    return {d,png:view.png||"",reselect,hint:"仅本次使用重新确认的托盘会话。\n"+
      (view.trayRoute==="recent"?"确认发送后会选中该聊天，可能标记为已读。\n":"")};
  }
  const info=await invoke("prepare",{target:d.target,group:!!(d.rotate||d.mention),immediate:!scheduled});
  if(info.controls){
    if(!info.target.includes(d.target)||d.rotate||d.mention)throw Error("请重新核对收件人。");
    const changed=info.target!==d.target;
    if(changed&&d.id)throw Error("当前会话全名为「"+info.target+"」。请在编辑区按全名新建，未重发旧任务。");
    if(info.trayTicket){
      if(scheduled)throw Error("本次托盘核对仅用于立即发送。");
      const labels={current:"托盘中的当前会话",recent:"托盘中的最近会话",picture:"独立聊天窗口",independent:"独立聊天控件"};
      const hint=(info.trayProvider==="MSAA"?"已通过 Windows 辅助接口核对":"已核对")+labels[info.trayRoute]+(info.trayMinimized?"。微信保持最小化。\n":"。微信主窗口保持隐藏。\n")+
        (changed?"输入「"+d.target+"」，匹配到完整名称「"+info.target+"」。\n":"")+
        (info.trayRoute==="recent"?"确认后会在后台选中该会话，可能标记为已读。\n":"")+
        "如有重名或会话不符，请取消。\n";
      d.trayTicket=info.trayTicket;d.target=info.target;
      return {d,png:info.png||"",hint};
    }
    const hint=(changed?"输入「"+d.target+"」，当前会话为「"+info.target+"」。\n":"")+
      (info.independent?"已核对独立聊天的完整标题，发送时会再次核对。若有重名，请取消。\n":
      "已通过后台控件核对当前会话全名，无标题原图。若有重名，请取消。\n");
    d.target=info.target;
    return {d,png:"",hint};
  }
  if(!info.titleKey)return {d,png:"",hint:""};
  const changed=info.target!==d.target;
  const hint=(changed?"输入「"+d.target+"」，匹配到":"已核对")+(info.group?"群聊":"好友")+"。请核对上方微信标题原图，重名或不符请返回。\n";
  if(changed||!scheduled){
    if(d.id)d.original=d.target;
    d.target=info.target;d.titleKey=info.titleKey;
  }
  return {d,png:info.png,hint};
}
async function replyView(host,request,confirmAction,initial="",group=false,options={}){
  if(host._cancelRefresh)host._cancelRefresh();
  let busy=false,refresh,tab="rules";
  const stopRefresh=()=>clearTimeout(refresh);
  host._cancelRefresh=stopRefresh;
  const el=id=>host.querySelector("#"+id);
  const make=(parent,tag,text,style="")=>{
    const node=document.createElement(tag);
    node.textContent=text;node.className=style;parent.append(node);return node;
  };
  function status(text,error=false){
    if(!el("raStatus"))return;
    el("raStatus").textContent=text;
    el("raStatus").className=error?"ra-error":"ra-ok";
    if(text)el("raStatus").scrollIntoView({block:"nearest"});
  }
  async function run(fn){
    if(busy)return;
    busy=true;
    const buttons=host.querySelectorAll("button");
    buttons.forEach(b=>b.disabled=true);
    try{await fn();}catch(e){status(e.message,true);}
    finally{busy=false;buttons.forEach(b=>{b.disabled=b.dataset.fixed==="1";});}
  }
  function button(parent,label,fn,style=""){
    const b=make(parent,"button",label,style);
    b.onclick=()=>run(fn);
    return b;
  }
  const stamp=t=>new Date(t*1000+28800000).toISOString().slice(5,16).replace("T"," ");
  const title=r=>(r.kind==="group"?"群聊":"好友")+" · "+r.target;
  const condition=r=>r.keyword?"收到包含「"+r.keyword+"」的文字":"收到任意可识别文字";
  const cooldownLabel=(kind,minutes)=>minutes===0?(options.web?"0 分钟 · 不冷却，逐条处理新文字":"0 分钟 · 不冷却，仍约每分钟检查一次"):
    (kind==="group"?"整个群":"同一好友")+"每 "+minutes+" 分钟最多自动回复一次";
  const cooldownEnd=r=>r.enabled&&!r.dry&&r.cooldown>0&&r.attempted?r.attempted+60*r.cooldown:0;
  const cooling=r=>cooldownEnd(r)>Date.now()/1000;
  const listState=(rules,activity)=>JSON.stringify([rules,activity,rules.map(cooling)]);
  const identity=r=>({id:r.id,revision:r.revision});
  const load=async()=>list(await request({op:"list"}));
  function list({rules,activity=[]},message=""){
    if(host._cancelRefresh!==stopRefresh)return;
    stopRefresh();
    const live=rules.filter(r=>r.enabled&&!r.dry).length,trial=rules.filter(r=>r.dry).length;
    host.innerHTML='<div class="ra-intro"><div><div class="ra-kicker">'+(options.web?'独立会话 · 监听新文字':'指定会话 · 每分钟检查')+'</div><h3>只回复选中的好友和群聊</h3>'+
      '<div class="ra-nums"><span><b>'+live+'</b> 已启用</span><span><b>'+trial+'</b> 试运行</span><span><b>'+rules.length+'</b> 全部规则</span></div></div>'+
      '<div class="ra-mini" aria-hidden="true"><span>下午几点开会？</span><span>收到，稍后回复你。</span></div></div>'+
      '<div class="ra-toolbar"><div id="raTabs"></div><div id="raTools" class="ra-actions"></div></div><div id="raStatus" role="status"></div>';
    const bar=el("raTools"),count=rules.filter(r=>r.enabled).length;
    for(const [id,label] of [["rules","会话规则"],["events","运行日志"]]){
      const b=button(el("raTabs"),label,()=>{tab=id;list({rules,activity});},tab===id?"ra-active":"");
      b.setAttribute("aria-pressed",String(tab===id));
    }
    if(options.setup)button(bar,"托盘会话",()=>options.setup());
    button(bar,"＋ 新建规则",()=>form(),"ra-main").id="raNew";
    button(bar,"刷新",load);
    if(count)button(bar,"全部暂停",async()=>{
      if(await confirmAction("暂停全部自动回复？","定时发送任务不受影响。","全部暂停"))
        list(await request({op:"stop"}),"已全部暂停");
    },"ra-warn");
    if(tab==="events"){
      make(host,"small","最近 50 条状态变化 · 北京时间 · 不保存来信正文");
      if(!activity.length)make(host,"div","暂无日志。规则开始检查后，结果会显示在这里。","ra-answer");
      for(const a of activity){
        const rule=rules.find(r=>r.id===a.rule_id);
        const row=make(host,"div","","ra-event");
        make(row,"time",stamp(a.stamp));make(row,"strong",rule?.target||"规则 #"+a.rule_id);
        make(row,"b",a.state);make(row,"span",a.detail);
      }
    }else if(!rules.length){
      const empty=make(host,"div","","ra-empty");
      make(empty,"strong","先选一个会话试运行");
      make(empty,"small","设置关键词和回复内容，收到新文字后只记录匹配结果。");
      button(empty,"创建第一条规则",()=>form(),"ra-main");
    }
    for(const r of tab==="rules"?rules:[]){
      const card=make(host,"article","","ra-rule");
      make(card,"span",r.dry?"试运行":r.enabled?"已启用":"已关闭","ra-state"+(r.dry?" trial":r.enabled?" on":""));
      make(card,"strong",title(r));
      const matches=options.links?.filter(l=>l.target.replace(/^[\x7f ]+/,"")===r.target.replace(/^[\x7f ]+/,"")&&l.kind===r.kind);
      const bound=matches?.length===1?matches[0]:null;
      const route=r.route||(bound?"托盘会话":"主窗口");
      make(card,"span",route,"ra-linked"+(["托盘会话","独立窗口"].includes(route)?"":" ra-local"));
      if(options.attach&&route==="主窗口"){
        make(card,"small","只检查微信主窗口里的完整名称。若已单独打开这个聊天，点下方「使用独立窗口」核对全名和表情。","ra-source");
      }else if(bound&&options.recover){
        make(card,"small",bound.onsite?"保持窗口打开并切回其他应用。需要隐藏时，到「托盘会话」点「移到屏幕外」。":"独立窗口由助手托管。暂停规则后，需点「找回窗口」才能移回桌面。","ra-policy");
      }
      if(r.title_key)make(card,"small","已绑定微信标题原图 · 变化时停止回复");
      make(card,"small",condition(r));
      make(card,"small",cooldownLabel(r.kind,r.cooldown),"ra-policy");
      if(cooling(r)){
        const end=new Date((cooldownEnd(r)+28800)*1000).toISOString().slice(5,19).replace("T"," ");
        make(card,"small","冷却至 "+end+"（北京时间）· 期间检测到的消息会跳过，不补发。","ra-wait");
      }
      make(card,"div",r.answer,"ra-answer");
      const waiting=!options.web&&r.enabled&&r.observed===0;
      const stateText=waiting&&!r.checked?"首次检查还没完成，现有消息会跳过。":r.info;
      make(card,"small",(r.checked?stamp(r.checked)+" 检查 · ":"")+stateText,waiting?"ra-pending":"");
      if(r.attempted)make(card,"small",stamp(r.attempted)+" 上次尝试 · "+r.result);
      const actions=make(card,"div","","ra-actions");
      const toggle=async(enabled,dry)=>{
        if(enabled&&!await confirmAction(dry?"开始试运行？":"开启真实自动回复？",title(r)+"\n"+condition(r)+"\n\n"+r.answer+
          (options.web?"\n\n独立收发仅在助手运行且网页版在线时生效。请确保电脑版没有重复规则。":route==="主窗口"?"\n\n此规则依赖微信主窗口，收进托盘后可能无法读取。":route==="独立窗口"?"\n\n保留独立窗口原位置，切到其他应用后检查。":"\n\n使用已绑定的独立窗口。")+
          (dry?"\n\n只检测新文字并记录结果，不写入或发送。":"\n\n"+cooldownLabel(r.kind,r.cooldown)+"。"+
            (r.cooldown===0?(options.web?"每条新文字可触发一次。重复事件和与回复相同的文字会跳过。":"每轮只看最新文字，仍会过滤重复消息。"):"从尝试回复时开始计时，期间检测到的消息跳过，不补发。")+
            (options.web?"\n请核对网页版中唯一的完整名称。":"\n关闭助手后仍生效。请确认没有同名会话。"))+
          (options.web?"\n启用前和启用当秒的消息会跳过。":"\n检查时可能将消息标为已读。"),dry?"开始试运行":"确认启用"))return;
        const updated=await request({op:"toggle",...identity(r),enabled,dry});
        const ready=updated.rules.find(rule=>rule.id===r.id)?.checked;
        list(updated,!enabled?"已暂停":(dry?"试运行已开启。":"已启用。")+(options.web?"已开始监听，此前的消息会跳过。":ready?"已核对初始画面，等待下一条新文字。":"等待首次有效检查，旧消息不会补发。"));
      };
      if(!r.enabled)button(actions,"试运行",()=>toggle(true,true),"ra-main");
      if(!r.enabled||r.dry)button(actions,"启用",()=>toggle(true,false),r.dry?"ra-main":"");
      if(r.enabled)button(actions,"暂停",()=>toggle(false,false));
      button(actions,"编辑",()=>form(r));
      if(options.attach)button(actions,bound?"重新核对独立窗口":"使用独立窗口",async()=>{
        status("正在查找独立窗口，只读取标题供你核对…");
        const view=await options.attach({op:"preview",...identity(r)});
        if(!host.isConnected||!el("raTabs")||host.closest("dialog:not([open])"))return;
        const kind=r.kind==="group"?"群聊":"好友";
        const mode=!r.enabled?"规则保持关闭。之后可试运行或启用。":
          (r.dry?"继续试运行，只记录匹配结果。":"继续自动回复「"+r.answer+"」。")+
          "\n将更新本机后台程序并跳过旧消息。"+condition(r)+"时，"+cooldownLabel(r.kind,r.cooldown)+"。";
        const description=(view.target!==r.target?"原规则「"+r.target+"」将改为":"使用")+kind+"「"+view.target+"」。请核对上方标题、表情和重名。\n\n"+
          (view.onsite?"独立窗口留在原位，保持打开即可。":"保留原来的屏幕外托管。")+
          "同名普通文字任务也会使用此窗口。\n"+mode;
        if(!await confirmAction("使用这个独立窗口？",description,r.enabled&&!r.dry?"确认并继续自动回复":"确认使用",view.png)){
          status("已取消，保留原规则。");return;
        }
        status("正在核对窗口并检查现有消息，不回复旧消息…");
        const result=await options.attach({op:"attach",...identity(r),target:view.target,proof:view.proof,
          binding:view.binding,enabled:r.enabled,confirmed:true});
        options.links=result.links;
        list(await request({op:"list"}),"已关联「"+result.target+"」。"+result.info+"。");
      },"ra-connect");
      if(bound&&options.recover)button(actions,bound.onsite?"解除窗口绑定":"找回窗口",()=>options.recover(bound));
      if(options.setup&&!bound&&route!=="托盘会话")button(actions,"设置托盘会话",async()=>{
        if(r.enabled){
          if(!await confirmAction("先暂停这条规则？","保留「"+r.target+"」的关键词、正文和冷却时间。绑定后请确认完整会话名称，再试运行或启用。","暂停并设置"))return;
          await request({op:"toggle",...identity(r),enabled:false});
        }
        await options.setup(r.target,r.kind);
      });
      button(actions,"删除",async()=>{
        if(await confirmAction("删除这条规则？",title(r)+"\n"+r.answer,"删除"))
          list(await request({op:"delete",...identity(r)}),"已删除规则");
      },"ra-warn");
    }
    if(tab==="rules")make(host,"small",options.web?"仅处理启用后网页版收到的新文字，忽略自己的消息。退出助手或会话失效后自动暂停。":"每轮检查最新一条消息，只回复对方发来的可识别文字。首次检查会跳过旧消息。使用微信时会暂缓，检查可能将消息标为已读。","ra-note");
    status(message);
    if(count){
      const signature=listState(rules,activity);
      const poll=async()=>{
        if(host._cancelRefresh!==stopRefresh||!host.isConnected||host.hidden||!el("raTabs")||host.closest("dialog:not([open])"))return;
        if(!busy&&!document.hidden){
          try{
            const next=await request({op:"list"});
            if(!busy&&el("raTabs")&&signature!==listState(next.rules,next.activity||[])){
              list(next);return;
            }
          }catch(e){status(e.message,true);}
        }
        refresh=setTimeout(poll,10000);
      };
      refresh=setTimeout(poll,10000);
    }
  }
  function form(r){
    stopRefresh();tab="rules";
    host.innerHTML='<div class="ra-compose"><section><div class="ra-grid"><div><label for="raKind">会话类型</label><select id="raKind"><option value="friend">好友</option><option value="group">群聊</option></select></div>'+
      '<div><label for="raCooldown">冷却时间（分钟）</label><div class="ra-timefield">'+
      '<input id="raCooldown" type="number" min="0" max="1440" step="1" required placeholder="0–1440" inputmode="numeric" aria-describedby="raCooldownHelp">'+
      '<button type="button" id="raNoCooldown" aria-label="设为 0 分钟，不冷却">0 · 不冷却</button></div></div></div>'+
      '<div id="raCooldownHelp" aria-live="polite"><b id="raCooldownRule"></b><span id="raCooldownExample"></span></div>'+
      '<div class="ra-target"><label for="raTarget">聊天顶部的完整名称</label><button id="raFind">模糊查找</button></div><input id="raTarget" maxlength="120" placeholder="好友备注、昵称或群聊全名"><div id="raFound"></div>'+
      '<label for="raKeyword">包含关键词时回复（选填）</label><input id="raKeyword" maxlength="80" placeholder="留空表示任意可识别文字">'+
      '<label for="raAnswer">自动回复内容</label><input id="raAnswer" maxlength="1000" placeholder="例如，收到，我晚点回复你。">'+
      '</section><section class="ra-sandbox"><div class="ra-kicker">聊天预览 · 仅模拟</div><div class="ra-chat"><span id="raWho"></span><div id="raQuestion"></div><div id="raBubble"></div></div>'+
      '<details><summary>模拟测试 · 不发送消息</summary><label for="raSample">模拟收到的消息</label><input maxlength="1000" id="raSample" placeholder="输入一条模拟消息"><div id="raTest" class="ra-actions"></div><div id="raResult" role="status"></div></details></section></div>'+
      '<small>冷却只影响这个会话的自动回复。立即发送和定时任务不受影响。保存后需手动启用。</small>'+
      '<div class="ra-actions" id="raEditor"></div><div id="raStatus" role="status"></div>';
    if(options.web)host.querySelector('label[for="raTarget"]').textContent="网页版中的完整名称";
    el("raKind").value=r?.kind||(group?"group":"friend");
    el("raCooldown").value=r?.cooldown??10;
    el("raTarget").value=r?.target??initial;
    el("raAnswer").value=r?.answer??"";
    el("raKeyword").value=r?.keyword??"";
    let titleKey=r?.title_key||"",mainOnly="";
    const duration=el("raCooldown");
    function explainCooldown(){
      const minutes=duration.valueAsNumber;
      const valid=Number.isInteger(minutes)&&minutes>=0&&minutes<=1440;
      duration.setAttribute("aria-invalid",String(!valid));
      el("raNoCooldown").classList.toggle("selected",minutes===0);
      el("raCooldownHelp").classList.toggle("invalid",!valid);
      const label=el("raCooldownRule"),example=el("raCooldownExample");
      if(!valid){
        label.textContent="请输入 0 至 1440 的整数，单位为分钟。";
        example.textContent="填 0 表示不冷却。留空无法保存。";
        return;
      }
      label.textContent=cooldownLabel(el("raKind").value,minutes);
      if(minutes===0){
        example.textContent=options.web?"不限制间隔。重复事件、自己发出的消息和与回复相同的文字会跳过。":"符合条件的新消息可在下一轮触发回复。每轮只看最新文字，仍会过滤重复消息。";
        return;
      }
      const end=600+minutes;
      const hhmm=(end>=1440?"次日 ":"")+String(Math.floor(end/60)%24).padStart(2,"0")+":"+String(end%60).padStart(2,"0");
      example.textContent="例如 10:00 尝试自动回复，"+hhmm+" 起才可再次触发。期间检测到的消息直接跳过，不补发。";
    }
    el("raNoCooldown").onclick=()=>{
      duration.value="0";
      duration.dispatchEvent(new Event("input",{bubbles:true}));
    };
    function preview(){
      el("raWho").textContent=el("raTarget").value.trim()||"对方";
      el("raQuestion").textContent=el("raSample").value.trim()||el("raKeyword").value.trim()||"收到新消息";
      el("raBubble").textContent=el("raAnswer").value.trim()||"你的自动回复";
    }
    const sync=()=>{
      preview();
      explainCooldown();
      el("raKind").disabled=el("raTarget").readOnly=!!titleKey;
      el("raFind").textContent=titleKey?"取消选取":"模糊查找";
      el("raFound").replaceChildren();
    };
    sync();
    const pickLink=info=>{
      mainOnly="";
      el("raTarget").value=info.target;
      el("raKind").value=info.group?"group":"friend";
      titleKey="";sync();
      status("已选用托盘会话全名。保存后先试运行，再查看运行日志。");
    };
    el("raFind").onclick=()=>run(async()=>{
      status("");
      if(titleKey){titleKey="";el("raTarget").value="";sync();return;}
      const target=el("raTarget").value.trim();
      const result=await request({op:"lookup",target});
      if(el("raTarget").value.trim()!==target)throw Error("输入已变，请重新查找。");
      const area=el("raFound");area.replaceChildren();
      if(options.web){
        make(area,"small","找到 "+result.total+" 个会话，显示前 40 个。请选择完整名称。");
        const buttons=make(area,"div","","ra-actions");
        for(const item of result.items){
          const text=(item.group?"群聊 · ":"好友 · ")+item.target+(item.alias?"（"+item.alias+"）":"");
          if(item.ambiguous){make(buttons,"small",text+" · 重名，请设置备注");continue;}
          button(buttons,text,()=>{
            el("raTarget").value=item.target;
            el("raKind").value=item.group?"group":"friend";
            sync();
          },"ra-main");
        }
        button(buttons,"取消",sync);
        return;
      }
      if(result.independent){
        make(area,"small","已核对托盘会话「"+result.target+"」。请确认完整名称。");
        const actions=make(area,"div","","ra-actions");
        button(actions,"取消",sync);
        button(actions,result.group?"选用此群聊":"选用此好友",()=>pickLink(result),"ra-main");
        return;
      }
      make(area,"small","请核对完整标题。重名、内容截断或类型不符时请取消。");
      const image=make(area,"img","");
      image.alt="微信聊天标题";image.src="data:image/png;base64,"+result.png;
      const actions=make(area,"div","","ra-actions");
      button(actions,"取消",sync);
      button(actions,result.group?"选用此群聊":"选用此好友",()=>{
        if(!image.naturalWidth)throw Error("请先等待标题加载。");
        el("raTarget").value=result.target;
        el("raKind").value=result.group?"group":"friend";
        titleKey=result.titleKey;sync();
      },"ra-main");
    });
    el("raTarget").addEventListener("input",()=>{mainOnly="";el("raFound").replaceChildren();});
    const values=()=>{
      if(!duration.validity.valid){
        explainCooldown();
        duration.focus();
        throw Error("请填写 0 至 1440 的整数。填 0 表示不冷却。");
      }
      return {target:el("raTarget").value.trim(),titleKey,kind:el("raKind").value,keyword:el("raKeyword").value.trim(),
        answer:el("raAnswer").value.trim(),cooldown:duration.valueAsNumber};
    };
    host.querySelectorAll("input,select").forEach(node=>node.oninput=()=>{
      if(node===duration||node===el("raKind"))explainCooldown();
      preview();el("raResult").textContent="";status("");
    });
    button(el("raTest"),"模拟匹配",async()=>{
      const result=await request({...values(),op:"simulate",sample:el("raSample").value});
      el("raResult").textContent="仅模拟 · "+result.preview;
    });
    button(el("raEditor"),"返回",load);
    button(el("raEditor"),"保存规则",async()=>{
      if(el("raFound").childElementCount)throw Error("请先选取或取消查找结果。");
      const cfg=values();
      if(!titleKey&&cfg.target!==mainOnly&&cfg.target.length>=2&&options.links&&!options.links.some(l=>l.target===cfg.target)){
        const matches=options.links.filter(l=>l.target.includes(cfg.target));
        if(matches.length){
          const area=el("raFound");
          make(area,"small","请选择托盘会话，核对后再保存。原名称只适用于主窗口。");
          for(const link of matches){
            button(area,title(link),()=>pickLink({target:link.target,group:link.kind==="group"}),"ra-main");
          }
          button(area,"按原名使用主窗口",()=>{
            mainOnly=cfg.target;
            sync();
            status("已选择主窗口，收进托盘时可能无法读取。请确认名称后保存。");
          });
          button(area,"取消",sync);
          area.scrollIntoView({block:"nearest"});
          return;
        }
      }
      if(r?.enabled&&!await confirmAction("保存并暂停？","编辑后需要重新启用。","保存"))return;
      list(await request({...values(),op:"save",...(r?identity(r):{})}),"已保存，尚未启用");
    },"ra-main").id="raSave";
    el("raTarget").focus();
  }
  host.innerHTML='<div id="raStatus" role="status">正在读取规则…</div>';
  await run(async()=>{
    const data=await request({op:"list"});
    const existing=data.rules.find(r=>r.target===initial);
    if(options.newRule&&!existing){
      const previous=data.rules.filter(r=>r.target.length>=2&&initial.includes(r.target)&&(r.kind==="group")===group);
      if(previous.length===1){
        const r=previous[0];
        if(await confirmAction("沿用「"+r.target+"」的回复设置？","将完整名称「"+initial+"」填入原规则编辑区。保留关键词、回复内容和冷却时间。保存时才替换原名称，保存后需要重新启用。","编辑原规则")){
          form({...r,target:initial,title_key:""});
          status("请核对完整名称和回复内容，保存后再试运行。");
        }else list(data);
      }else form();
    }
    else list(data,options.newRule&&existing?"此会话已有规则，可直接试运行或编辑。":"");
  });
}
