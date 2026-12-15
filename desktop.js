'use strict';
const $=id=>document.getElementById(id), val=id=>$(id).value.trim(), show=(id,b)=>$(id).hidden=!b;
const paths={
 phone:'M7 2h10q2 0 2 2v16q0 2-2 2H7q-2 0-2-2V4q0-2 2-2M11 18h2',
 down:'m6 9 6 6 6-6',right:'m9 6 6 6-6 6',left:'m15 6-6 6 6 6',x:'M6 6l12 12M18 6 6 18',
 edit:'M13 4H5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h13a2 2 0 0 0 2-2v-7M9 15l1-4 9-9 3 3-9 9-4 1',
 reset:'M3 10a9 9 0 1 1 2 8M3 4v6h6',
 user:'M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21a8 7 0 0 1 16 0',
 group:'M13 8a3.7 3.7 0 1 1-7.4 0A3.7 3.7 0 1 1 13 8M2 20a7 6 0 0 1 14 0M16 5a3.5 3.5 0 0 1 0 6.7M18 14a6 6 0 0 1 4 6',
 repeat:'m16 2 4 4-4 4M20 6H8q-5 0-5 6m5 10-4-4 4-4M4 18h12q5 0 5-6',
 clock:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2',
 search:'M18 10a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0m-2 5.5 5.5 5.5',
 at:'M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0m0-4v6a3 3 0 0 0 6 0v-2a10 10 0 1 0-5 8.66',
 send:'M2 10 22 2l-8 20-3.5-8.5L2 10Zm8.5 3.5L22 2',plus:'M5 12h14M12 5v14',
 history:'M3 11a9 9 0 1 1 2.5 7.5M3 5v6h6M12 7v5l4 2',
 file:'M3 4h18v13H3zM9 21h6m-3-4v4',calendar:'M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2M3 10h18M8 3v4m8-4v4',
 qr:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h3v3h-3zM21 14v7h-7'
};
const glyph=n=>'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="'+paths[n]+'"/></svg>';
const icon=n=>'<i>'+glyph(n)+'</i>';
document.querySelectorAll('[data-icon]').forEach(el=>el.innerHTML=glyph(el.dataset.icon));
const esc=s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const states={sent:'已发送',pending:'待发送',sending:'发送中',submitted:'已提交',review:'待核对',failed:'未发送',canceled:'已取消'};
const tabs=[['全部',null],['待发送',['pending','sending']],['已发送',['sent']],['需处理',['failed','review','submitted']],['已取消',['canceled']]];
let data=[],index=0,page=1,per=6,rotate=false,lines=[],started=false,locked=false,probing=false,ready=false,loginInfo='',activePanel='',selected=null,params={},toastTimer,previewTimer,revision=0,refreshing=false,watchPhone,paired=false;
const api=async(action,obj={})=>{
  const r=await window.pywebview.api.request(action,obj);
  if(r.error)throw Error(r.error);
  return r.value;
};
function note(msg,err=false,hold=false){
  clearTimeout(toastTimer);
  const toast=$('toast');
  const host=$('panel').open?$('panel'):document.body;
  if(toast.parentNode!==host)host.append(toast);
  toast.textContent=msg;toast.className=err?'error':'';toast.hidden=false;
  if(!hold)toastTimer=setTimeout(()=>toast.hidden=true,err?6000:3300);
}
async function perform(fn,text){
  if(locked)return;
  locked=true;
  const buttons=document.querySelectorAll('[data-op]');
  buttons.forEach(x=>x.disabled=true);
  if(text)note(text,false,true);
  try{await fn();}
  catch(e){note(e.message,true);}
  finally{locked=false;buttons.forEach(x=>x.disabled=false);}
}
function mount(kind,title,html,drawer=false){
  $('toast').hidden=true;
  activePanel=kind;
  $('panel').classList.toggle('drawer',drawer);
  $('heading').textContent=title;
  $('body').innerHTML=html;
  if(!$('panel').open)$('panel').showModal();
}
function dismiss(){
  $('panel').close();activePanel='';selected=null;
  if($('toast').parentNode===$('panel'))document.body.append($('toast'));
}
$('close').onclick=dismiss;
$('panel').addEventListener('cancel',e=>{e.preventDefault();dismiss();});
$('panel').onclick=e=>{if(e.target===$('panel')&&!locked){const b=e.target.getBoundingClientRect();if(e.clientX<b.left||e.clientX>b.right||e.clientY<b.top||e.clientY>b.bottom)dismiss();}};
function ask(title,body,yes='确认'){
  $('question').textContent=title;$('summary').textContent=body;$('yes').textContent=yes;
  $('confirm').showModal();$('no').focus();
  return new Promise(resolve=>{
    $('no').onclick=()=>$('confirm').close('no');
    $('yes').onclick=()=>$('confirm').close('yes');
    $('confirm').oncancel=e=>{e.preventDefault();$('confirm').close('no');};
    $('confirm').onclose=()=>resolve($('confirm').returnValue==='yes');
  });
}
const china=ms=>new Date(Date.now()+8*3600000+ms).toISOString();
function dayLabel(s){
  const day=s.slice(0,10);
  const w='日一二三四五六'[new Date(day+'T00:00Z').getUTCDay()];
  return (day===china(0).slice(0,10)?'今天':day===china(86400000).slice(0,10)?'明天':day.slice(5).replace('-','月')+'日')+'   周'+w;
}
function model(){
  return {target:val('target'),mention:rotate?'':val('mention'),message:val('message'),rotate,
    members:rotate?val('members'):'',cycle:rotate&&$('cycle').checked,repeat:rotate?'once':val('repeat'),
    time:$('soon').checked?'now':val('when').replace('T',' '),cron:val('cron')};
}
function update(){
  const cron=!rotate&&val('repeat')==='cron';
  $('modes').classList.toggle('rotating',rotate);
  $('fixed').setAttribute('aria-pressed',String(!rotate));$('rotate').setAttribute('aria-pressed',String(rotate));
  show('single',!rotate);show('many',rotate);show('send',!rotate);
  $('targetTitle').textContent=rotate?'群聊全名':'收件人';
  $('target').placeholder=rotate?'输入完整群名':'好友昵称、备注或群聊全名';
  show('freq',!rotate);show('asap',!cron);show('dateInput',!cron);show('cronInput',cron);
  $('scheduleTitle').textContent=cron?'Cron · 分 时 日 月 周':rotate?'首次轮换时间':'发送时间';
  $('when').disabled=$('soon').checked;
  $('create').querySelector('span').textContent=rotate?'添加轮换任务':$('soon').checked&&!cron?'加入发送队列':'添加定时任务';
  $('count').textContent=$('message').value.length+' / 1000';
  const version=++revision;
  clearTimeout(previewTimer);
  previewTimer=setTimeout(async()=>{
    const cfg=model();
    try{
      const preview=await api('preview',cfg);
      if(version!==revision)return;
      lines=preview;
      $('upcoming').title='';
      document.querySelector('.hero').classList.remove('invalid');
      $('hour').textContent=cfg.time==='now'&&!cron?'尽快':lines[0].slice(11,16);
      $('day').textContent=dayLabel(lines[0]);
      const name=cfg.target||'未选择收件人';
      const rule=rotate?'按周轮换':$('repeat').selectedOptions[0].text;
      $('upcoming').textContent=name+(lines[0].slice(16)||'')+'  ·  '+rule+'  ·  查看计划';
    }catch(e){
      if(version!==revision)return;
      lines=[];document.querySelector('.hero').classList.add('invalid');
      $('hour').textContent=rotate?'请检查轮换计划':'请检查时间';$('day').textContent='';
      $('upcoming').textContent=e.message;$('upcoming').title=e.message;
    }
  },120);
}
function reset(){
  rotate=false;
  for(const id of ['target','mention','members','message'])$(id).value='';
  $('cycle').checked=$('soon').checked=false;$('repeat').value='once';
  $('cron').value='0 9 * * 1-5';$('when').value=china(300000).slice(0,16);
  update();
}
$('fixed').onclick=()=>{rotate=false;update();};$('rotate').onclick=()=>{rotate=true;update();};
$('presets').onclick=()=>{
  const tomorrow=china(86400000).slice(0,10)+'T09:00';
  const presets=[['10 分钟后',china(600000).slice(0,16)],['明天上午',tomorrow]];
  if(!rotate)presets.push(['周一至周五','17:00','0 17 * * 1-5'],['每周一','09:00','0 9 * * 1'],['每月 1 日','09:00','0 9 1 * *']);
  mount('presets','常用时间','<p>北京时间 · 选择后可以继续调整</p>'+presets.map(([name,stamp],i)=>
    '<button class="choice" data-choice="'+i+'">'+name+'<span>'+stamp.slice(-5)+'</span></button>').join(''));
  document.querySelectorAll('[data-choice]').forEach(button=>button.onclick=()=>{
    const [,date,cron]=presets[+button.dataset.choice];
    $('soon').checked=false;
    if(cron){$('repeat').value='cron';$('cron').value=cron;}
    else{$('when').value=date;if(!rotate)$('repeat').value='once';}
    dismiss();update();
  });
};
$('reset').onclick=async()=>{if(!(val('target')||val('message')||val('members')||val('mention'))||await ask('重置编辑区？','当前填写的内容会清空，已创建的任务不受影响。','重置'))reset();};
document.querySelector('.compose').addEventListener('input',update);
$('details').onclick=async()=>{
  const cfg=model();
  try{
    const plan=await api('preview',cfg);
    mount('preview','发送计划','<p>北京时间 · '+(rotate?'轮换名单':plan.length>1?'接下来三次':'首次发送')+'</p>'+plan.map((v,i)=>'<div class="line"><span>'+String(i+1).padStart(2,'0')+'</span><b>'+esc(v)+'</b></div>').join('')+'<div class="box">'+esc(cfg.target||'未选择收件人')+'\n'+esc(cfg.message||'未填写消息')+'</div>');
  }catch(e){note(e.message,true);if(!rotate&&!val('when'))$('when').focus();}
};
function badge(s){return '<span class="badge '+s+'">'+states[s]+'</span>';}
function jobRow(job){
  const file=job.target===params.target;
  const type=file?'file':job.mention?'groupIcon':'person';
  const who=esc(job.target);
  return '<button class="tr job" data-id="'+job.id+'"><span class="recipient"><span class="avatar '+type+'">'+icon(file?'file':job.mention?'group':'user')+'</span><span class="clip" title="'+who+'">'+who+(job.mention?'<small class="clip">@'+esc(job.mention)+'</small>':'')+'</span></span><span class="clip subtle">'+esc(job.message)+'</span><time title="'+esc(job.due)+'">'+job.due.slice(5)+'</time>'+badge(job.status)+icon('right')+'</button>';
}
function render(){
  const q=val('search').toLowerCase();
  const all=data.filter(j=>!q||[j.target,j.mention,j.message].some(t=>t.toLowerCase().includes(q)));
  const sets=tabs.map(([name,values])=>values?all.filter(j=>values.includes(j.status)):all);
  $('tabs').innerHTML=tabs.map(([name],i)=>'<button class="'+(index===i?'active':'')+'" data-tab="'+i+'" aria-pressed="'+(index===i)+'">'+name+'<b>'+sets[i].length+'</b></button>').join('');
  const jobs=sets[index],pages=Math.max(1,Math.ceil(jobs.length/per));
  page=Math.min(page,pages);
  $('rows').innerHTML=jobs.slice((page-1)*per,page*per).map(jobRow).join('');
  $('total').textContent='共 '+jobs.length+' 条记录';
  $('page').textContent=page+' / '+pages;
  $('prev').disabled=page===1;$('next').disabled=page===pages;
  show('empty',!jobs.length);
  $('empty').innerHTML=icon('calendar')+(data.length?'<b>没有符合条件的任务</b>试试其他关键词或状态':'<b>还没有任务</b>创建消息后，发送记录会显示在这里。');
}
function resize(){
  const count=Math.max(1,Math.floor(($('table').clientHeight-36)/parseInt(getComputedStyle(document.documentElement).getPropertyValue('--line'))));
  if(count!==per){page=Math.floor((page-1)*per/count)+1;per=count;render();}
}
new ResizeObserver(resize).observe($('table'));
$('search').oninput=()=>{page=1;render();};
$('tabs').onclick=e=>{const t=e.target.closest('[data-tab]');if(t){index=+t.dataset.tab;page=1;render();}};
$('prev').onclick=()=>{page--;render();};$('next').onclick=()=>{page++;render();};
$('rows').onclick=e=>{const el=e.target.closest('[data-id]');if(el)detail(+el.dataset.id);};
const rule=j=>j.rotation_id?'按周轮换 #'+j.rotation_id:j.cron?'Cron  '+j.cron:({0:'仅一次',60:'每分钟',3600:'每小时',86400:'每天',604800:'每周'})[j.repeat_seconds]||'周期执行';
function detail(id){
  const job=data.find(j=>j.id===id);if(!job)return;
  selected=id;
  mount('detail','任务详情  #'+id,
    '<div class="line"><span>任务状态</span>'+badge(job.status)+'</div>'+
    [['收件人',job.target],['群成员',job.mention?'@'+job.mention:''],['发送时间',job.due],['重复规则',rule(job)]].filter(i=>i[1]).map(([k,v])=>'<div class="line"><span>'+k+'</span><b>'+esc(v)+'</b></div>').join('')+
    '<h3>消息正文</h3><div class="box">'+esc(job.message)+'</div>'+
    (job.last_result?'<h3>最近结果</h3><p>'+esc(job.last_result)+'</p>':'')+
    '<div class="group"><button class="outline" id="copy">填入编辑区</button>'+(job.canSend?'<button class="primary" id="retry" data-op>立即发送选中项</button>':'')+'</div>'+
    (job.status==='pending'?'<button class="full danger" id="cancel" data-op>取消这项任务</button>':'')+
    (job.rotation_id&&data.some(j=>j.rotation_id===job.rotation_id&&j.status==='pending')?'<button class="full danger" id="cancelAll" data-op>取消整组轮换</button>':''),true);
  $('copy').onclick=async()=>{
    if((val('message')||val('target')||val('members'))&&!await ask('替换编辑区内容？','将填入这条消息的收件人、群成员和正文，并重置定时设置。','填入'))return;
    reset();$('target').value=job.target;$('mention').value=job.mention;$('message').value=job.message;update();dismiss();$('message').focus();
  };
  if($('retry'))$('retry').onclick=()=>send(job);
  const cancel=async rotation=>{
    if(!await ask(rotation?'取消整组轮换？':'取消这项任务？',rotation?'取消本组剩余的所有待发任务。':job.target+' · '+job.due+'\n'+job.message,'确认取消'))return;
    perform(async()=>{
      const n=await api('cancel',{id:rotation?job.rotation_id:job.id,rotation});
      dismiss();note('已取消 '+n+' 项任务。');await refresh();
    });
  };
  if($('cancel'))$('cancel').onclick=()=>cancel(false);
  if($('cancelAll'))$('cancelAll').onclick=()=>cancel(true);
}
async function refresh(){
  if(refreshing)return;
  refreshing=true;
  try{
    const list=await api('jobs');
    if(JSON.stringify(list)!==JSON.stringify(data)){
      const changed=selected&&JSON.stringify(list.find(j=>j.id===selected))!==JSON.stringify(data.find(j=>j.id===selected));
      data=list;render();
      if(activePanel==='detail'&&changed&&!$('confirm').open)detail(selected);
    }
  }finally{refreshing=false;}
}
function validate(d){
  if(!d.target){$('target').focus();throw Error('请填写好友昵称、备注或群聊全名。');}
  if(!d.message||/[\r\n]/.test(d.message)){$('message').focus();throw Error('请填写一行非空的消息。');}
}
function focusJob(id){
  $('search').value='';index=0;page=Math.max(1,Math.floor(data.findIndex(j=>j.id===id)/per)+1);render();detail(id);
}
const routeTip=()=>params.background?'后台执行，可继续使用其他应用。':'前台兼容模式会使用键鼠和剪贴板。';
function routeLabel(){
  $('route').textContent=params.background?'· 后台发送':'· 前台兼容';
}
function send(job){
  const d=job||model();
  perform(async()=>{
    validate(d);
    const noteText=job?'使用原任务 #'+job.id+'，替换原计划。':'只发送一次，忽略定时设置。';
    if(!await ask('确认立即发送？','发给「'+d.target+'」'+(d.mention?'  @'+d.mention.replace(/^@/,''):'')+'\n\n'+d.message+'\n\n'+noteText+routeTip(),'立即发送'))return;
    note('正在核对会话并发送。'+routeTip(),false,true);
    const res=await api('send',job?{id:job.id}:d);
    if(!job&&res.status!=='failed'&&val('message')===d.message&&val('target')===d.target){$('message').value='';update();}
    await refresh();focusJob(res.id);note(states[res.status]+' · '+res.info,res.status==='failed');
  });
}
$('send').onclick=()=>send();
$('create').onclick=()=>perform(async()=>{
  const d=model();validate(d);
  const slots=await api('preview',d);
  const rule=d.rotate?(d.cycle?'按周循环轮换':'按周轮换一轮'):$('repeat').selectedOptions[0].text+(d.repeat==='cron'?' '+d.cron:'');
  if(!await ask('确认添加定时任务？','发给「'+d.target+'」\n'+d.message+'\n\n'+rule+' · 北京时间\n'+slots.slice(0,4).join('\n')+(slots.length>4?'\n共 '+slots.length+' 个时间点':''),'确认添加'))return;
  note('正在创建定时任务…',false,true);
  const ids=await api('add',d);
  if(val('message')===d.message&&val('target')===d.target){$('message').value='';update();}
  await refresh();$('search').value='';index=0;page=Math.max(1,Math.floor(data.findIndex(j=>j.id===ids[0])/per)+1);render();
  note('已创建 '+ids.length+' 项任务。');
});
$('check').onclick=()=>perform(async()=>{
  const d=model();if(!d.target)throw Error('请先填写会话名称。');
  note('仅核对会话。'+routeTip(),false,true);
  await api('check',{target:d.target,group:rotate||!!d.mention});note('已核对「'+d.target+'」，未发送消息。');
});
function loginState(){
  if(activePanel!=='login')return;
  $('loginState').textContent=probing?'正在检测电脑版微信…':loginInfo||'微信未就绪';
  $('routeToggle').textContent=params.background?'切换到前台兼容模式':'启用后台发送';
  $('routeInfo').textContent=params.background?'后台发送已开启。请打开或置顶目标会话，切回其他应用即可。使用微信时任务会等待。':'前台兼容模式已开启，执行时会占用键鼠并切换窗口。';
  $('launch').textContent=ready?'切换到微信':'打开微信登录';
  $('probe').disabled=probing||locked;
  const last=data.filter(j=>j.selfTest).sort((a,b)=>b.id-a.id)[0];
  $('last').textContent=last?'上次测试  '+last.due+' · '+states[last.status]:'尚未发送测试消息';
  show('verify',!!last&&last.status==='submitted'&&last.recent);
  for(const id of ['test','only','verify'])$(id).disabled=locked||probing||!ready;
}
function login(){
  mount('login','微信连接',
    '<div class="banner" id="loginState"></div><p>在电脑版微信的官方窗口扫码或使用手机确认登录。发送期间请保持桌面解锁。</p>'+
    '<div class="group"><button id="launch" class="primary" data-op>打开微信登录</button><button class="outline" id="probe" data-op>重新检测</button></div>'+
    '<p id="routeInfo"></p><button id="routeToggle" class="outline full" data-op></button>'+
    '<h3>文件传输助手</h3><p>可以先核对会话，也可以发送一条「'+esc(params.test)+'」。</p>'+
    '<div class="group"><button class="outline" id="only" data-op>仅核对会话</button><button class="light" id="test" data-op>发送测试消息</button></div>'+
    '<p id="last"></p><button id="verify" hidden class="outline full" data-op>仅复核上次测试</button>'+
    '<button class="primary full" id="enter">进入任务管理</button>');
  $('launch').onclick=()=>perform(async()=>{note(await api('open'));setTimeout(probe,1800);});
  $('probe').onclick=probe;
  $('routeToggle').onclick=()=>perform(async()=>{
    if(params.background&&!await ask('启用前台兼容模式？','电脑、手机和定时任务都会切换到前台操作，发送时需留出键鼠。','启用兼容模式'))return;
    params.background=await api('background',{enabled:!params.background});
    routeLabel();loginState();setTimeout(probe,100);
  });
  $('only').onclick=()=>perform(async()=>{
    await api('check',{target:params.target});note('已核对文件传输助手，本次未发送消息。');
  },'正在核对会话。'+routeTip());
  for(const id of ['test','verify'])$(id).onclick=()=>perform(async()=>{
    if(id==='test'&&!await ask('向文件传输助手发送一条消息？',params.test+'\n\n'+routeTip(),'确认发送'))return;
    note(id==='test'?'正在发送测试消息…':'正在复核现有消息…',false,true);
    const r=await api(id);await refresh();note(states[r.status]+' · '+r.info,r.status==='failed');
    setTimeout(loginState,0);
  });
  $('enter').onclick=dismiss;
  loginState();
}
async function probe(){
  if(probing||locked)return;
  probing=true;loginState();
  try{
    const r=await api('probe');ready=r.ready;loginInfo=r.info;params.background=r.background;routeLabel();
  }catch(e){ready=false;loginInfo=e.message;}
  finally{
    probing=false;$('connection').textContent=ready?'微信已连接':'微信未就绪';
    $('connect').classList.toggle('online',ready);$('connect').title=loginInfo;loginState();
  }
}
$('connect').onclick=()=>{login();probe();};
async function pairing(action){
  const r=await api(action,{ip:$('ip')?.value});
  paired=r.ttl>0;show('paired',!!r.peer);
  if(activePanel!=='phone')return;
  if(r.ips){
    $('ip').replaceChildren(...r.ips.map(ip=>new Option(ip,ip)));
    if(r.ip)$('ip').value=r.ip;
  }
  $('ip').disabled=paired;
  if(r.peer)$('qr').textContent='已连接手机 · '+r.peer;
  else if(r.qr){const img=new Image();img.src=r.qr;img.alt='一次性手机配对码';$('qr').replaceChildren(img);}
  else if(!paired)$('qr').innerHTML=icon('qr');
  $('pairInfo').textContent=paired?(r.peer?'手机已连接，剩余 '+Math.ceil(r.ttl/60)+' 分钟':'配对码将在 '+Math.floor(r.ttl/60)+':'+String(r.ttl%60).padStart(2,'0')+' 后失效'):($('ip').value?'生成配对码后，请使用手机相机扫码。':'请连接局域网后重试。');
  $('pair').textContent=paired?'刷新配对码':'生成配对码';
  $('netStatus').textContent=!paired?'不确定选哪个地址？展开下方帮助，输入手机 IP 检测网卡。':r.peer?'已完成配对。':
    !r.localOK?'电脑自检未通过，请断开后更换网卡。':
    ['本机页面正常，未收到外部访问。','已收到页面请求，等待加载脚本。','脚本已请求，等待配对验证。','已收到验证请求，请刷新配对码再扫。'][r.stage];
  $('lanUrl').textContent=paired?'用手机浏览器打开 '+r.url+' 测试连通性，再扫码配对。':'';
  show('pair',!r.peer);show('disconnect',paired);
}
$('phone').onclick=()=>{
  mount('phone','手机配对','<p>连接可信局域网，选择手机可访问的电脑地址。支持跨网段路由。</p><select id="ip" aria-label="局域网地址"></select><div id="qr"></div><p id="pairInfo"></p>'+
    '<div class="group"><button class="primary" id="pair" data-op>生成配对码</button><button class="outline" id="disconnect" data-op>断开</button></div>'+
    '<p id="netStatus" class="banner" role="status"></p>'+
    '<details><summary>扫码白屏或无法连接</summary><p id="lanUrl"></p>'+
    '<p>请使用系统相机和 Safari 或 Chrome，允许访问本地网络。若无请求，请检查 Wi-Fi 设备隔离、VPN 或虚拟机网络。</p>'+
    '<p>如 Windows 防火墙拦截，可仅放行手机的 Wi-Fi IPv4 地址。需要管理员确认。</p>'+
    '<input id="phoneIP" placeholder="手机 Wi-Fi IPv4 地址" inputmode="decimal">'+
    '<button id="phoneRoute" class="outline full" data-op>检测适用网卡</button>'+
    '<div class="group"><button id="allowPhone" class="outline" data-op>允许此手机</button><button id="removePhone" class="outline" data-op>移除放行</button></div></details>'+
    '<p>请勿分享配对码。关闭电脑助手将断开手机。</p>');
  for(const id of ['pair','disconnect'])$(id).onclick=()=>perform(()=>pairing(id));
  $('phoneRoute').onclick=()=>perform(async()=>{
    const source=await api('phoneRoute',{phone:val('phoneIP')});
    if(paired&&val('ip')!==source)throw Error('检测到可用地址 '+source+'，请先断开并选择此地址。');
    $('ip').value=source;
    note('系统建议使用 '+source+'。请生成配对码后扫码。');
  });
  for(const id of ['allowPhone','removePhone'])$(id).onclick=()=>perform(async()=>{
    const ip=val('ip'),phone=val('phoneIP'),allow=id==='allowPhone';
    if(allow&&!phone)throw Error('先填写手机 Wi-Fi 地址。');
    if(!await ask(allow?'允许此手机访问助手？':'移除本机放行规则？',
      allow?'仅对 '+phone+' 放行本程序在 '+ip+' 的 TCP 47826 端口。规则会替换该网卡之前的放行，并保留至手动移除。请仅在可信网络中使用。':'将移除本助手为 '+ip+' 创建的手机入站规则。','继续'))return;
    note(await api(id,{ip,phone}));
  });
  return pairing('phone').catch(e=>note(e.message,true));
};
async function start(){
  if(started||!window.pywebview?.api?.request)return;
  started=true;
  try{
    params=await api('init');routeLabel();$('when').value=params.when;
    update();render();await refresh();
    setInterval(()=>{if(!locked)refresh().catch(()=>{});},3500);
    setInterval(()=>{if(!locked&&paired)pairing('tick').catch(()=>{});},1000);
    setInterval(()=>{if(!locked&&!ready&&activePanel==='login')probe();},5000);
    setInterval(()=>{if(!document.hidden)update();},30000);
    if(params.phone){
      await $('phone').onclick();
      $('phoneIP').value=params.phone;
      $('ip').value=await api('phoneRoute',{phone:params.phone});
      await pairing('pair');
    }
    await probe();
    if(!ready&&!activePanel&&!val('target')&&!val('message')&&!locked)login();
  }catch(e){note(e.message,true);}
}
window.addEventListener('pywebviewready',start);
start();
