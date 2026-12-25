'use strict';
const $=id=>document.getElementById(id), val=id=>$(id).value.trim(), show=(id,b)=>$(id).hidden=!b;
const paths={
 tray:'M3 14h5l2 3h4l2-3h5M3 14l3-9h12l3 9v6H3zM12 3v9m-3-3 3 3 3-3',
 reply:'M20 11a8 8 0 0 1-8 8H8l-5 3 1.3-6A8 8 0 1 1 20 11ZM8 11h8m-8 0 3-3m-3 3 3 3',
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
let stayState=null,stayFlight=null;
let trayParked=false,trayMonitoring=false;
const api=async(action,obj={})=>{
  if(webChannel.active&&webChannel.actions.has(action))return webChannel.invoke(action,obj);
  if(stayFlight&&!['residentStatus','jobs','preview','phone','tick'].includes(action))await stayFlight.catch(()=>{});
  const r=await window.pywebview.api.request(action,obj);
  if(r.error){
    if(params.background&&/只读到空白画面|窗口未返回画面|微信已隐藏到托盘|微信主窗口保持隐藏|微信保持最小化/.test(r.error))showAvailability(r.error);
    throw Error(r.error);
  }
  if(['prepare','check','lookup','current'].includes(action)&&r.value&&Object.keys(r.value).length)showAvailability('');
  return r.value;
};
let lastWarning='';
function showAvailability(warning){
  lastWarning=warning;
  const status=params.resident&&!trayParked&&!linkedChats.length?stayState?.state:'';
  const labels={tray:'微信在托盘',minimized:'微信已最小化',using:'正在使用微信',unreadable:'聊天页待核对',blocked:'驻留暂停',unknown:'等待微信',checking:'正在核对'};
  $('connection').textContent=labels[status]||(warning?.includes('主窗口保持隐藏')?'微信在托盘':warning?'聊天页待核对':status==='ready'?'微信已驻留':ready?'微信运行中':loginInfo.includes('未启动')?'微信未启动':'微信待检测');
  if(trayParked&&!warning)$('connection').textContent='微信已最小化';
  $('connect').classList.toggle('online',!warning&&!trayParked&&(status?status==='ready':ready));
  $('connect').title=warning||(trayParked?'仅隐藏了任务栏按钮，发送前仍需核对会话。':(params.resident&&stayState?.info)||loginInfo);
}
function note(msg,err=false,hold=false){
  clearTimeout(toastTimer);
  const toast=$('toast');
  const host=$('panel').open?$('panel'):document.body;
  if(toast.parentNode!==host)host.append(toast);
  const unbound=err&&params.background&&/微信已隐藏到托盘/.test(msg)&&!$('panel').open;
  toast.textContent=unbound?'微信主窗口已隐藏，未能核对会话。若最小化时能发，可先最小化，再点「收进托盘」。':msg;
  toast.className=unbound?'trayNotice':err?'error':'';toast.hidden=false;
  if(unbound){
    const setup=document.createElement('button');
    setup.textContent='设置托盘会话';
    setup.onclick=()=>openLinks();
    toast.append(setup);
  }
  if(!hold)toastTimer=setTimeout(()=>toast.hidden=true,unbound?11000:err?6000:3300);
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
  $('panel').classList.toggle('loginPanel',kind==='login');
  $('panel').classList.toggle('centerPanel',['replies','tray'].includes(kind));
  $('heading').textContent=title;
  $('body').innerHTML=html;
  if(!$('panel').open)$('panel').showModal();
  $('panel').scrollTop=0;
}
function dismiss(){
  $('panel').close();activePanel='';selected=null;
  if($('toast').parentNode===$('panel'))document.body.append($('toast'));
}
$('close').onclick=dismiss;
$('panel').addEventListener('cancel',e=>{e.preventDefault();dismiss();});
$('panel').onclick=e=>{if(e.target===$('panel')&&!locked){const b=e.target.getBoundingClientRect();if(e.clientX<b.left||e.clientX>b.right||e.clientY<b.top||e.clientY>b.bottom)dismiss();}};
function ask(title,body,yes='确认',png=''){
  const image=$('confirmTitle');
  show('confirmTitle',!!png);
  $('yes').disabled=!!png;
  image.onload=()=>$('yes').disabled=false;
  if(png)image.src='data:image/png;base64,'+png;
  $('question').textContent=title;$('summary').textContent=body;$('yes').textContent=yes;
  $('confirm').showModal();$('no').focus();
  return new Promise(resolve=>{
    $('no').onclick=()=>$('confirm').close('no');
    $('yes').onclick=()=>$('confirm').close('yes');
    $('confirm').oncancel=e=>{e.preventDefault();$('confirm').close('no');};
    $('confirm').onclose=()=>{image.removeAttribute('src');resolve($('confirm').returnValue==='yes');};
  });
}
const china=ms=>new Date(Date.now()+8*3600000+ms).toISOString();
function dayLabel(s){
  const day=s.slice(0,10);
  const w='日一二三四五六'[new Date(day+'T00:00Z').getUTCDay()];
  return (day===china(0).slice(0,10)?'今天':day===china(86400000).slice(0,10)?'明天':day.slice(5).replace('-','月')+'日')+'   周'+w;
}
let titleKey='',fixedSize=0;
const updateCron=JobTools.cronHelp($('cron'),$('cronTip'));
const looksLikeId=s=>/^(?:[a-zA-Z][a-zA-Z0-9_-]{5,19}|\+?\d{7,15})$/.test(s);
function model(){
  return {target:val('target'),titleKey,mention:rotate?'':val('mention'),message:val('message'),rotate,
    members:rotate?val('members'):'',cycle:rotate&&$('cycle').checked,repeat:rotate?'once':val('repeat'),
    time:$('soon').checked?'now':val('when').replace('T',' '),cron:val('cron')};
}
function update(){
  show('trayHelp',false);
  const cron=!rotate&&val('repeat')==='cron';
  $('modes').classList.toggle('rotating',rotate);
  $('fixed').setAttribute('aria-pressed',String(!rotate));$('rotate').setAttribute('aria-pressed',String(rotate));
  show('single',!rotate);show('many',rotate);show('send',!rotate);
  const linked=trayTarget();
  show('mainOption',!!linked);
  if(!linked||$('viaMain').dataset.binding!==linked.ticket)$('viaMain').checked=false;
  $('viaMain').dataset.binding=linked?.ticket||'';
  if(webChannel.choice?.target!==val('target'))webChannel.choice=null;
  routeLabel();
  $('targetTitle').textContent=rotate?'群聊全名':titleKey?'收件人 · 已选标题':linked&&$('viaMain').checked?'收件人 · 主窗口':linked?.onsite?'收件人 · 独立窗口':linked?'收件人 · 托盘':'收件人';
  $('target').placeholder=rotate?'输入完整群名':'备注、昵称或群聊全名';
  $('target').readOnly=!!titleKey;
  $('mention').disabled=$('rotate').disabled=!!titleKey&&!titleKey.startsWith('g:');
  $('readChat').textContent=titleKey?'取消选取':'读取当前会话';
  show('readChat',!rotate||!!titleKey);show('lookup',!titleKey);
  const hint=linked&&$('viaMain').checked?'选中微信主窗口里的聊天，再切回助手。定时任务不变。':
    linked?.state==='sendonly'?'可发普通文字，暂时无法读取新消息。':
    linked&&linked.state!=='readable'?'独立窗口待核对。主窗口已打开时，可勾选上方选项。':
    !linked&&!rotate&&!titleKey&&looksLikeId(val('target'))?'请填聊天标题。微信号、手机号不能用于查找好友。':
    !linked&&linkedChats.length&&val('target')&&params.background?
      titleKey?'优先核对原图，改用其他会话前会请你确认。':
      rotate||val('mention')?'群内 @ 需要主窗口。':'立即发送会查找独立聊天或后台控件。定时任务使用主窗口。':'';
  $('targetHint').textContent=hint;show('targetHint',!!hint);
  if(webChannel.active){
    show('readChat',false);show('lookup',true);show('targetHint',false);
    $('targetTitle').textContent=webChannel.choice?(webChannel.choice.group?'收件人 · 群聊':'收件人 · 好友'):'收件人';
    $('target').placeholder='备注、昵称、群名或拼音';
  }
  show('freq',!rotate);show('asap',!cron);show('dateInput',!cron);show('cronInput',cron);
  $('scheduleTitle').textContent=cron?'Cron · 分 时 日 月 周':rotate?'首次轮换时间':'发送时间';
  $('scheduleTitle').htmlFor=cron?'cron':'when';
  show('cronTip',cron);if(cron)updateCron();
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
  webChannel.choice=null;titleKey='';
  rotate=false;
  for(const id of ['target','mention','members','message'])$(id).value='';
  $('cycle').checked=$('soon').checked=false;$('repeat').value='once';
  $('cron').value='0 9 * * 1-5';$('when').value=china(300000).slice(0,16);
  update();
}
function showTrayIssue(e,action){
  const minimized=e.message?.startsWith('微信保持最小化。');
  const prefix=minimized?'微信保持最小化。':'微信主窗口保持隐藏。';
  if(!e.message?.startsWith(prefix)||$('panel').open)return false;
  $('toast').hidden=true;
  const [reason,...counts]=e.message.slice(prefix.length).split(/\r?\n/);
  $('trayReason').textContent=reason;
  $('trayDiagnostics').open=false;
  $('trayCounts').textContent=counts.join('\n');
  show('trayDiagnostics',!!counts.length);
  $('trayHeading').textContent=({lookup:'暂时无法查找',check:'未核对会话',send:'未发送'})[action]+(minimized?' · 微信已最小化':' · 微信保持隐藏');
  const noControls=/只读到了窗口结构|找不到文本框|没有找到可供辅助接口|无法识别可写入/.test(reason);
  $('trayGuide').textContent=minimized?'只隐藏任务栏按钮无法恢复聊天页。可用托管的独立聊天核对收件人。':'可在「电脑版托盘设置」中自检，或为需要收发的会话绑定独立窗口。';
  show('trayGuide',noControls&&(minimized||!trayParked));
  $('trayKeep').textContent=action==='send'?'正文已保留，本次没有发送，也不会自动重试。':'没有切换会话，也没有发送消息。';
  $('trayRetry').dataset.action=action;
  $('trayRetry').textContent=({lookup:'重新查找',check:'重新检查',send:'重新核对'})[action];
  show('trayHelp',true);
  $('trayHelp').scrollIntoView({block:'nearest'});
  return true;
}
function selectChat(lookup){return perform(async()=>{
  if(webChannel.active)return webChannel.find();
  show('trayHelp',false);
  if(titleKey){titleKey='';$('target').value='';update();$('target').focus();return;}
  if(!lookup&&val('mention'))throw Error('读取仅适用于单人聊天。群聊请使用模糊查找。');
  if(!params.background)throw Error('请先在「微信连接」切换为后台发送。');
  const before=val('target');
  if(lookup&&!before)throw Error('先在收件人栏输入至少两个字，例如「小林」。');
  note(lookup?'正在查找托盘会话和最近聊天，不发送消息。':'正在读取聊天标题，不发送消息。',false,true);
  const allowControls=!rotate&&!val('mention');
  let info;
  try{info=lookup?await api('lookup',{target:before,allowControls}):await api('current',{allowControls});}
  catch(e){
    if(lookup&&val('target')===before&&showTrayIssue(e,'lookup'))return;
    throw e;
  }
  if(val('target')!==before)throw Error('收件人设置已变化，请重新读取。');
  if(info.controls){
    if(!allowControls||rotate||val('mention'))throw Error('群聊提醒需要核对标题原图。');
    if(!await ask(info.independent||info.trayRoute?'核对托盘会话':'核对当前会话全名',
      (info.trayProvider==='MSAA'?'已通过 Windows 辅助接口找到「'+info.target+'」。':info.independent?'已核对独立窗口「'+info.target+'」。':'找到「'+info.target+'」。')+
      '若有重名请取消。仅填入收件人，不发送消息。','填入全名',info.png))return;
    if(val('target')!==before||titleKey||rotate||val('mention'))throw Error('收件人设置已变化，请重新读取。');
    $('target').value=info.target;update();
    note('已填入会话全名，发送时会再次核对。');
    return;
  }
  if((rotate||val('mention'))&&!info.group)throw Error('本次找到的是好友，请输入群名重新查找。');
  const kind=info.group?'群聊':'好友';
  mount('current','核对'+kind+'标题',
    '<p>请以微信原图为准，核对完整名称和表情。重名、标题不全或会话类型不符时请取消。</p>'+
    '<img id="chatPreview" alt="微信聊天标题原图">'+
    '<div class="line"><span>识别文字</span><b>'+esc(info.target)+'</b></div>'+
    '<p>'+(before?'将替换编辑区的「'+esc(before)+'」。':'')+'未验证微信号。表情可能未转成文字，执行时还会比对标题原图。请保持该会话打开或在可见列表中。</p>'+
    '<div class="group"><button class="outline" id="rejectChat">取消</button><button class="primary" id="useChat" disabled>选用此'+kind+'</button></div>');
  const preview=$('chatPreview');
  preview.onload=()=>{if(preview.isConnected)$('useChat').disabled=false;};
  preview.src='data:image/png;base64,'+info.png;
  const closePreview=()=>{preview.removeAttribute('src');dismiss();};
  $('rejectChat').onclick=closePreview;
  $('useChat').onclick=()=>{
    titleKey=info.titleKey;$('target').value=info.target;closePreview();update();
    note('已选取'+kind+'。仅更新编辑区，未发送消息。');
  };
});}
$('readChat').onclick=()=>selectChat(false);
$('lookup').onclick=()=>selectChat(true);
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
let lastPage='';
function render(){
  const q=val('search').toLowerCase();
  const all=data.filter(j=>!q||[j.target,j.mention,j.message].some(t=>t.toLowerCase().includes(q)));
  const sets=tabs.map(([name,values])=>values?all.filter(j=>values.includes(j.status)):all);
  $('tabs').innerHTML=tabs.map(([name],i)=>'<button class="'+(index===i?'active':'')+'" data-tab="'+i+'" aria-pressed="'+(index===i)+'">'+name+'<b>'+sets[i].length+'</b></button>').join('');
  const jobs=sets[index],pages=Math.max(1,Math.ceil(jobs.length/per));
  $('table').classList.toggle('five',per===5);
  page=Math.min(page,pages);
  const pageKey=JSON.stringify([q,index,page,per]);
  if(pageKey!==lastPage){$('table').scrollTop=0;lastPage=pageKey;}
  $('rows').innerHTML=jobs.slice((page-1)*per,page*per).map(jobRow).join('');
  $('total').textContent='共 '+jobs.length+' 条记录';
  $('page').textContent=page+' / '+pages;
  $('prev').disabled=page===1;$('next').disabled=page===pages;
  show('empty',!jobs.length);
  $('empty').innerHTML=icon('calendar')+(data.length?'<b>没有符合条件的任务</b>试试其他关键词或状态':'<b>还没有任务</b>创建消息后，发送记录会显示在这里。');
}
function resize(){
  if(fixedSize)return;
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
  const job=data.find(j=>j.id===id);if(!job){if(activePanel==='detail')dismiss();return;}
  selected=id;
  mount('detail','任务详情  #'+id,
    '<div class="line"><span>任务状态</span>'+badge(job.status)+'</div>'+
    [['收件人',job.target],['群成员',job.mention?'@'+job.mention:''],['发送时间',job.due],['重复规则',rule(job)]].filter(i=>i[1]).map(([k,v])=>'<div class="line"><span>'+k+'</span><b>'+esc(v)+'</b></div>').join('')+
    (job.cron?'<div class="savedCron"></div>':'')+
    '<h3>消息正文</h3><div class="box">'+esc(job.message)+'</div>'+
    (job.status!=='sending'?'<div class="group manageJob">'+
      (job.editable?'<button class="light" id="editJob" data-op>'+icon('edit')+'编辑任务</button>':'')+
      '<button class="danger" id="deleteJob" data-op>删除记录</button></div>':'')+
    (job.last_result?'<h3>上次执行结果</h3><p>'+esc(job.last_result)+'</p>':'')+
    '<div id="checkResult" hidden role="status" class="banner"></div>'+
    (job.title_key?'<p>按已选标题核对。备注、缩放或主题变化后，请重新读取。</p>':
     !job.web&&job.status==='failed'&&looksLikeId(job.target)?'<p class="banner">如果这是微信号，请点「填入编辑区」，打开好友聊天后切回此处，点「读取当前会话」。直接重试仍会用原名称。</p>':'')+
    (!job.web&&job.status==='failed'&&!job.title_key&&params.background?
      '<div class="group retryOptions"><button id="findAgain" data-op class="light">模糊查找</button>'+
      (!job.mention?'<button id="readInstead" data-op class="light">读取当前会话</button>':'')+'</div>'+
      '<p class="retryHelp">以上操作不发送。若查找不到，请先在微信中打开目标聊天，关闭资料卡，切回助手后读取当前会话。</p>':'')+
    '<div class="group"><button class="outline" id="copy">填入编辑区</button>'+(job.canSend?'<button class="primary" id="retry" data-op>立即发送选中项</button>':'')+'</div>'+
    (job.status==='pending'?'<button class="full danger" id="cancel" data-op>取消这项任务</button>':'')+
    (job.rotation_id&&data.some(j=>j.rotation_id===job.rotation_id&&j.status==='pending')?'<button class="full danger" id="cancelAll" data-op>取消整组轮换</button>':''),true);
  if(job.cron)JobTools.cronHelp(null,$('body').querySelector('.savedCron'),job.cron);
  if($('editJob'))$('editJob').onclick=()=>JobTools.edit(job,api,async()=>{
    dismiss();await refresh();focusJob(job.id);note('已保存任务 #'+job.id+'，原编号不变。');
  });
  if($('deleteJob'))$('deleteJob').onclick=()=>perform(async()=>{
    if(!await ask('删除这条记录？',JobTools.removal(job),'确认删除'))return;
    await api('delete',{id:job.id,version:job.version,confirmed:true});
    dismiss();await refresh();note('已删除记录 #'+job.id);
  });
  if(!job.editable&&job.status!=='sending')$('copy').textContent='复制为新任务';
  $('copy').onclick=async()=>{
    if((val('message')||val('target')||val('members'))&&!await ask('替换编辑区内容？','将填入这条消息的收件人、群成员和正文，并重置定时设置。','填入'))return;
    reset();titleKey=job.title_key||'';$('target').value=job.target;$('mention').value=job.mention;$('message').value=job.message;update();dismiss();$('message').focus();
  };
  if($('findAgain'))$('findAgain').onclick=async()=>{
    await $('copy').onclick();
    if(!$('panel').open)await selectChat(true);
  };
  if($('readInstead'))$('readInstead').onclick=async()=>{
    await $('copy').onclick();
    if(!$('panel').open)await selectChat(false);
  };
  if($('retry'))$('retry').onclick=()=>send(job);
  const cancel=async rotation=>{
    if(!await ask(rotation?'取消整组轮换？':'取消这项任务？',rotation?'取消本组剩余的所有待发任务。':job.target+' · '+job.due+'\n'+job.message,'确认取消'))return;
    perform(async()=>{
      const n=await api('cancel',{id:rotation?job.rotation_id:job.id,rotation,version:job.version});
      dismiss();note('已取消 '+n+' 项任务。');await refresh();
    });
  };
  if($('cancel'))$('cancel').onclick=()=>cancel(false);
  if($('cancelAll'))$('cancelAll').onclick=()=>cancel(true);
}
async function refresh(){
  const epoch=webChannel.epoch;
  if(refreshing===epoch+1)return;
  refreshing=epoch+1;
  try{
    const list=await api('jobs');
    if(webChannel.epoch!==epoch)return;
    if(JSON.stringify(list)!==JSON.stringify(data)){
      const changed=selected&&JSON.stringify(list.find(j=>j.id===selected))!==JSON.stringify(data.find(j=>j.id===selected));
      data=list;render();
      if(activePanel==='detail'&&changed&&!$('confirm').open)detail(selected);
    }
  }finally{if(refreshing===epoch+1)refreshing=false;}
}
function validate(d){
  if(!d.target){$('target').focus();throw Error('请填写好友昵称、备注或群聊全名。');}
  if(!d.message||/[\r\n]/.test(d.message)){$('message').focus();throw Error('请填写一行非空的消息。');}
}
function focusJob(id){
  $('search').value='';index=0;page=Math.max(1,Math.floor(data.findIndex(j=>j.id===id)/per)+1);render();detail(id);
}
const routeTip=()=>webChannel.active?'通过独立网页会话提交，Windows 微信保持原状。':params.background?'后台执行，可继续使用其他应用。':'前台兼容模式会使用键鼠和剪贴板。';
function trayTarget(){
  if(webChannel.active||!params.background||rotate||titleKey||val('mention'))return null;
  return linkedChats.find(r=>r.target===val('target'));
}
function routeLabel(){
  const linked=trayTarget();
  $('route').textContent=linked&&$('viaMain').checked?'· 本次主窗口':linked?(linked.state==='sendonly'?'· 托盘仅发送':linked.state==='readable'?(linked.onsite?'· 独立窗口':'· 托盘会话'):'· 托盘待核对'):
    trayParked?'· 托盘驻留':
    val('target')&&linkedChats.length&&params.background&&(rotate||titleKey||val('mention'))?'· 主窗口':
    params.resident?'· 窗口置底':params.background?'· 后台发送':'· 前台兼容';
}
function setMainTray(active){
  trayParked=active;
  $('mainTray').textContent=active?'恢复任务栏':'收进托盘';
  $('mainTray').setAttribute('aria-pressed',String(active));
  $('mainTray').title=active?'恢复微信的任务栏按钮，保留原窗口状态':'沿用电脑版登录，检查最小化后的聊天页或设置托盘会话';
  show('trayGuide',!active);
  if(active)show('trayHelp',false);
  showAvailability(active?'':lastWarning);routeLabel();loginState();
}
$('mainTray').onclick=()=>trayParked?manualTray():openTrayChoices();
const manualTray=()=>perform(async()=>{
  const enable=!trayParked;
  if(enable&&!params.background)throw Error('请先在微信连接中启用后台发送。');
  if(enable&&!await ask('将最小化的微信收进托盘？',
    '请先点微信右上角的「—」最小化，保留主窗口。点 × 可能使聊天页无法读取。\n\n确认后只隐藏底部任务栏按钮，保留右下角微信图标。若最小化时聊天页已不可读，隐藏按钮也无法恢复发送。打开微信或正常退出助手时恢复按钮。此操作不打开聊天，也不发送消息。','收进托盘'))return;
  const state=await api('mainTray',{enabled:enable,confirmed:true});
  setMainTray(state);
  note(state?'已隐藏微信任务栏按钮。发送时仍会核对收件人。':'已结束托盘驻留。');
});
async function monitorTray(){
  if(!trayParked||locked||trayMonitoring||probing)return;
  trayMonitoring=true;
  try{if(!await api('mainTrayStatus'))setMainTray(false);}
  catch(e){$('mainTray').title=e.message;}
  finally{trayMonitoring=false;}
}
function setStay(result){
  const changed=stayState?.state!==result.state;
  stayState=result;params.resident=result.enabled;
  if(result.enabled)params.background=true;
  if(result.state==='ready'&&changed){ready=true;lastWarning='';}
  showAvailability(lastWarning);routeLabel();loginState();
}
async function monitorStay(force=false){
  if(webChannel.active||!params.resident||probing||stayFlight||(!force&&(locked||linkedChats.length)))return;
  stayFlight=api('residentStatus',{force});
  try{setStay(await stayFlight);}
  catch(e){if(force)throw e;}
  finally{stayFlight=null;}
}
async function verifiedPreview(d){
  const key=d.titleKey||d.title_key;
  if(!key)return '';
  note('正在复核已选会话的标题。',false,true);
  const info=await api('current',{target:d.target,titleKey:key});
  $('toast').hidden=true;
  if(info.titleKey!==key||info.target!==d.target)throw Error('当前会话与选取时不同，请先打开原会话。');
  return info.png;
}
async function mainProposal(input){
  const info=await api('prepareMain',{target:input.target,message:input.message});
  if(!info.png||!info.trayTicket||info.trayRoute!=='main'||info.target!==input.target)throw Error('未能确认微信主窗口，请重新核对。');
  return {d:{...input,trayTicket:info.trayTicket},png:info.png,
          hint:'仅使用微信主窗口当前聊天。请核对标题原图和完整名称，若不符或重名，请返回。\n'};
}
function send(job){
  const input=job||model();
  perform(async()=>{
    validate(input);
    if(!job)show('trayHelp',false);
    note('正在匹配收件人，确认前不会发送。',false,true);
    let proposal,image;
    const linked=!job&&trayTarget(), main=linked&&$('viaMain').checked;
    try{
      if(main)proposal=await mainProposal(input);
      else if(webChannel.active)proposal=await webChannel.prepare(input);
      else{
        try{proposal=await prepareRecipient(input,api);}
        catch(e){
          // Preflight only. Never offer another channel once a submission has begun.
          if(!linked||trayTarget()?.ticket!==linked.ticket||JSON.stringify(model())!==JSON.stringify(input)
            ||!/独立窗口|独立聊天|独立会话|托管位置/.test(e.message))throw e;
          $('toast').hidden=true;
          if(!await ask('独立窗口未通过核对',e.message+'\n\n如果微信主窗口已打开并选中「'+input.target+'」，可只核对主窗口。不会自动打开微信或发送消息。','核对主窗口'))return;
          if(trayTarget()?.ticket!==linked.ticket||JSON.stringify(model())!==JSON.stringify(input))throw Error('收件人或正文已改变，请重新核对。');
          proposal=await mainProposal(input);
        }
      }
      image=proposal.png||await verifiedPreview(proposal.d);
    }catch(e){
      if(!job&&JSON.stringify(model())===JSON.stringify(input)&&showTrayIssue(e,'send'))return;
      if(!job||selected!==job.id||!$('checkResult'))throw e;
      $('toast').hidden=true;
      $('checkResult').textContent='本次核对未通过，未发送。'+e.message;
      show('checkResult',true);
      $('checkResult').scrollIntoView({block:'nearest'});
      return;
    }
    const {d,hint,reselect}=proposal;
    if(job&&$('checkResult'))show('checkResult',false);
    $('toast').hidden=true;
    const changed=()=>job?selected!==job.id:JSON.stringify(model())!==JSON.stringify(input);
    if(changed())throw Error('内容或选中任务已变化，请重新核对。');
    if(reselect&&!await ask('请重新确认托盘收件人',reselect,'选用本次收件人',image))return;
    if(changed())throw Error('内容或选中任务已变化，请重新核对。');
    const noteText=job?'使用原任务 #'+job.id+'，替换原计划。':'只发送一次，忽略定时设置。';
    if(!await ask('确认立即发送？',hint+'发给「'+d.target+'」'+(d.mention?'  @'+d.mention.replace(/^@/,''):'')+'\n\n'+d.message+'\n\n'+noteText+routeTip(),'立即发送',image))return;
    if(changed())throw Error('内容或选中任务已变化，请重新核对。');
    note('正在核对会话并发送。'+routeTip(),false,true);
    const res=await api('send',!webChannel.active&&job&&!d.original?{id:job.id,version:job.version,...(d.trayTicket?{trayTicket:d.trayTicket}:{})}:d);
    if(main){$('viaMain').checked=false;update();}
    if(!job&&res.status!=='failed'&&val('message')===d.message&&val('target')===input.target){$('message').value='';update();}
    await refresh();focusJob(res.id);note(states[res.status]+' · '+res.info,res.status==='failed');
  });
}
$('send').onclick=()=>send();
$('trayRetry').onclick=()=>{
  const action=$('trayRetry').dataset.action;
  if(['lookup','check','send'].includes(action))$(action).click();
};
$('trayDismiss').onclick=()=>show('trayHelp',false);
$('create').onclick=()=>perform(async()=>{
  const input=model();validate(input);
  const slots=await api('preview',input);
  note('正在匹配定时任务的收件人…',false,true);
  let proposal;
  try{proposal=webChannel.active?await webChannel.prepare(input):await prepareRecipient(input,api,true);}
  catch(e){
    $('toast').hidden=true;
    if(webChannel.active||input.time==='now'||input.titleKey)throw e;
    if(!await ask('尚未核对收件人',e.message+'\n\n若「'+input.target+'」是完整聊天标题，可按全名创建。到时只核对全名，不会按简称发送。','继续按全名预览'))return;
    proposal={d:input,png:'',hint:'仅按填写的全名核对。\n'};
  }
  const {d,png,hint}=proposal;
  const image=png||await verifiedPreview(d);
  $('toast').hidden=true;
  if(JSON.stringify(model())!==JSON.stringify(input))throw Error('内容已变化，请重新核对。');
  const rule=d.rotate?(d.cycle?'按周循环轮换':'按周轮换一轮'):$('repeat').selectedOptions[0].text+(d.repeat==='cron'?' '+d.cron:'');
  if(!await ask('确认添加定时任务？',hint+'发给「'+d.target+'」'+(d.mention?'  @'+d.mention:'')+'\n'+d.message+'\n\n'+rule+' · 北京时间\n'+slots.slice(0,4).join('\n')+(slots.length>4?'\n共 '+slots.length+' 个时间点':'')+(webChannel.active?'\n独立任务仅在助手运行且网页版登录有效时执行。':''),'确认添加',image))return;
  if(JSON.stringify(model())!==JSON.stringify(input))throw Error('编辑区内容已变化，请再次核对。');
  note('正在创建定时任务…',false,true);
  const ids=await api('add',d);
  if(val('message')===d.message&&val('target')===input.target){$('message').value='';update();}
  await refresh();$('search').value='';index=0;page=Math.max(1,Math.floor(data.findIndex(j=>j.id===ids[0])/per)+1);render();
  note('已创建 '+ids.length+' 项任务。');
});
$('check').onclick=()=>{
  const query=val('target');
  if(!webChannel.active&&!titleKey&&!rotate&&!val('mention')&&query.length>=2&&!linkedChats.some(r=>r.target===query)
     &&linkedChats.some(r=>r.target.includes(query)))return selectChat(true);
  return perform(async()=>{
    const d=model();if(!d.target)throw Error('请先填写会话名称。');
    show('trayHelp',false);
    note('仅核对会话。'+routeTip(),false,true);
    try{
      if(trayTarget()&&$('viaMain').checked){
        note(await api('checkMain',{target:d.target}));return;
      }
      const info=await api('check',{target:d.target,titleKey:d.titleKey,group:rotate||!!d.mention,mention:d.mention});
      note('「'+d.target+'」'+info+' 未发送消息。');
    }catch(e){
      if(val('target')===d.target&&showTrayIssue(e,'check'))return;
      throw e;
    }
  });
};
function loginState(){
  if(activePanel!=='login')return;
  $('loginState').textContent=probing?'正在检测电脑版微信…':loginInfo||'微信未就绪';
  show('loginHelp',!ready&&!probing);
  $('routeToggle').textContent=params.background?'切换到前台兼容模式':'启用后台发送';
  $('routeInfo').textContent=params.background?(trayParked?'微信已最小化，任务栏按钮已隐藏。':'已登录的电脑版微信无需再次扫码。可点「收进托盘」自检。')+'点微信的 × 可能导致聊天页不可读。立即发送会查找可用控件或独立聊天。需要长期托管单个聊天时，请设置「托盘会话」。':'请先启用后台发送，再设置托盘会话。';
  show('stayCard',params.background);
  show('minimizeTest',params.background&&!params.resident);
  show('routeToggle',!params.resident);show('launch',!params.resident);
  show('stayCheck',params.resident);
  $('stayToggle').textContent=params.resident?'关闭窗口置底':'开启窗口置底';
  $('stayToggle').className=params.resident?'outline':'primary';
  $('stayToggle').disabled=$('stayCheck').disabled=locked||probing;
  show('legacyStay',params.background&&!linkedChats.length);
  if(linkedChats.length)show('routeToggle',false);
  $('stayInfo').textContent=params.resident?stayState?.info||'正在检查窗口…':'旧版选项仅将打开的主窗口放到底层。使用托盘会话无需开启。';
  $('stayCard').classList.toggle('paused',!!params.resident&&stayState?.state!=='ready');
  $('minimizeTest').disabled=$('inspect').disabled=probing||locked||!ready;
  $('workerVersion').textContent=params.worker||'';
  $('launch').textContent=ready?'手动打开微信':'打开微信登录';
  $('launch').className=ready?'outline':'primary';
  $('launch').disabled=probing||locked;
  $('probe').disabled=probing||locked;
  const last=data.filter(j=>j.selfTest).sort((a,b)=>b.id-a.id)[0];
  $('last').textContent=last?'上次测试  '+last.due+' · '+states[last.status]:'尚未发送测试消息';
  show('verify',!!last&&last.status==='submitted'&&last.recent);
  for(const id of ['test','only','verify'])$(id).disabled=locked||probing||!ready;
}
function login(){
  mount('login','微信连接',
    '<div class="banner" id="loginState"></div><p id="loginHelp">请在电脑版微信扫码或确认登录。</p>'+
    '<div class="group"><button id="launch" class="primary" data-op>打开微信登录</button><button class="outline" id="probe" data-op>重新检测</button></div>'+
    '<h3>托盘会话</h3><p id="routeInfo"></p><div class="group"><button class="light" id="openLinks">管理托盘会话</button><button class="outline" id="pcOptions">电脑版托盘设置</button></div>'+
    '<details id="legacyStay"><summary>旧版窗口置底设置</summary>'+
    '<div id="stayCard"><div id="stayInfo" role="status"></div><div class="group"><button id="stayToggle" class="primary" data-op>开启后台驻留</button><button id="stayCheck" class="outline" data-op>重新检查</button></div></div>'+
    '</details><div class="group"><button class="light" id="inspect" data-op>主窗口自检</button><button class="outline" id="minimizeTest" data-op>最小化自检</button></div>'+
    '<p id="inspection" class="banner" role="status" hidden></p>'+
    '<p id="workerVersion"></p><div class="group"><button id="routeToggle" class="outline" data-op></button><button id="updateWorker" class="outline" data-op>更新后台程序</button></div>'+
    '<h3>文件传输助手</h3><p>可以先核对会话，也可以发送一条「'+esc(params.test)+'」。</p>'+
    '<div class="group"><button class="outline" id="only" data-op>仅核对会话</button><button class="light" id="test" data-op>发送测试消息</button></div>'+
    '<p id="last"></p><button id="verify" hidden class="outline full" data-op>仅复核上次测试</button>'+
    '<button class="primary full" id="enter">进入任务管理</button>'+
    '<button class="flat full" id="optionalWeb" data-op></button>');
  $('optionalWeb').textContent=webChannel.last.state==='blocked'?'网页版登录受限 · 查看原任务':'可选的网页版 · 需单独登录';
  $('optionalWeb').onclick=()=>webChannel.toggle();
  $('launch').onclick=()=>perform(async()=>{note(await api('open'));setTimeout(probe,1800);});
  $('openLinks').onclick=()=>openLinks();
  $('pcOptions').onclick=openTrayChoices;
  $('probe').onclick=probe;
  $('stayToggle').onclick=()=>perform(async()=>{
    const enable=!params.resident;
    $('stayInfo').textContent=enable?'正在核对聊天页，不会发送消息…':'正在关闭驻留…';
    setStay(await api('resident',{enabled:enable}));
    show('inspection',false);
  }).finally(loginState);
  $('stayCheck').onclick=()=>perform(async()=>{
    $('stayInfo').textContent='正在重新检查…';await monitorStay(true);
  }).finally(loginState);
  if(lastWarning){
    $('inspection').textContent='上次检查 · '+lastWarning;
    $('inspection').classList.add('warning');
    show('inspection',true);
  }
  for(const id of ['inspect','minimizeTest'])$(id).onclick=()=>perform(async()=>{
    const minimize=id==='minimizeTest';
    if(minimize&&!await ask('最小化微信并自检？','先检查当前聊天页。通过后将微信最小化到任务栏，再检查一次，结束时保持最小化。不会打开托盘窗口、切换聊天或发送消息。','最小化并检查'))return;
    const output=$('inspection');
    output.hidden=false;
    output.classList.remove('warning');
    output.textContent='正在检查后台画面和控件，不切换会话、不发送消息…';
    try {output.textContent=await api(id,minimize?{confirmed:true}:{});}
    catch(e){output.textContent=e.message;}
    const ok=output.textContent.includes('能识别聊天页');
    output.classList.toggle('warning',!ok);
    showAvailability(ok?'':output.textContent);
  }).finally(loginState);
  $('updateWorker').onclick=()=>perform(async()=>{
    if(!await ask('将新版用于已有任务？','更新后，定时任务将使用当前发送模式。已启用的计划和自动回复会继续执行，包括每分钟重复的任务。请先核对任务记录。','确认更新'))return;
    note(await api('updateWorker'));setTimeout(probe,100);
  });
  $('routeToggle').onclick=()=>perform(async()=>{
    if(params.background&&!await ask('启用前台兼容模式？','电脑、手机和定时任务都会切换到前台操作，发送时需留出键鼠。','启用兼容模式'))return;
    params.background=await api('background',{enabled:!params.background});
    if(!params.background)setMainTray(false);
    routeLabel();loginState();setTimeout(probe,100);
  });
  $('only').onclick=()=>perform(async()=>{
    const info=await api('check',{target:params.target});note(info+' 本次未发送消息。');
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
  if(probing||locked||webChannel.active)return;
  probing=true;loginState();
  try{
    const r=await api('probe');ready=r.ready;loginInfo=r.info;params.background=r.background;params.worker=r.worker;params.resident=r.resident;routeLabel();
  }catch(e){ready=false;loginInfo=e.message;}
  finally{
    probing=false;showAvailability(ready&&params.background?lastWarning:'');loginState();
  }
  monitorStay();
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
function openReplies(target=titleKey?'':val('target'),group=rotate||!!val('mention'),newRule=false){
  mount('replies',webChannel.active?'独立收发 · 自动回复':'自动回复','<div id="replyHost"></div>');
  if(webChannel.active)return replyView($('replyHost'),d=>webChannel.invoke('replies',d),ask,target,group||!!webChannel.choice?.group,{newRule,web:true});
  replyView($('replyHost'),data=>api('replies',data),ask,target,group,{newRule,links:linkedChats,setup:openLinks,
    attach:async request=>{
      const result=await api('ruleWindow',request);
      if(result.links)recordLinks(result.links);
      return result;
    },
    recover:async r=>{
      if(!await confirmRecovery(r))return;
      recordLinks(await api('trayChat',{op:'recover',target:r.target,ticket:r.ticket,kind:r.kind,confirmed:true}));
      if(activePanel==='replies')openReplies();
      note(r.onsite?'已解除独立窗口绑定，位置保持不变。':'已找回独立窗口并解除托管，回复规则未改动。');
    }});
}
function confirmRecovery(r){
  if(r.onsite)return ask('解除「'+r.target+'」的独立窗口绑定？','窗口位置不变。后续普通文字任务将使用主窗口。若有启用中的自动回复，请先暂停。','解除窗口绑定');
  return ask('找回「'+r.target+'」的独立窗口？',
    '将该窗口移回桌面并解除这一项托管。该会话的普通文字任务将改用主窗口。不会发送消息或修改规则。\n\n如有使用此绑定的自动回复，请先暂停。','找回窗口');
}
$('replies').onclick=()=>openReplies();
let linkedChats=[];
function recordLinks(records){
  linkedChats=records;
  $('linkCount').textContent=records.length||'按需查找';
  $('traySetup').title='立即发送可自动查找会话。点击设置长期托管。';
  $('linkCount').classList.toggle('none',!records.length);
  show('linkCount',true);
  routeLabel();
  update();
  if(records.some(r=>r.state==='readable'))showAvailability('');
}
async function openLinks(initial=titleKey?'':val('target'),initialKind=rotate||val('mention')?'group':'friend'){
  mount('tray','托盘会话',
    '<div class="linkIntro"><div class="linkSteps">'+
    '<div><b>1</b><strong>打开独立聊天</strong><p>首次设置请打开微信，双击左侧会话，保留弹出的聊天窗口。</p></div>'+
    '<div><b>2</b><strong>核对标题原图</strong><p>输入名称的一部分，核对完整名称和表情后确认托管。</p></div>'+
    '<div><b>3</b><strong>配置自动回复</strong><p>「保持托管」只负责在屏幕外恢复窗口。要回复新消息，还需启用规则。</p></div></div></div>'+
    '<p class="linkRecovery">双击微信里的会话没反应？托管的独立窗口可能仍在屏幕外。暂停自动回复不会把它移回，请在下方点「找回窗口」。</p>'+
    '<div class="linkInputs"><select aria-label="托盘会话类型" id="linkKind"><option value="friend">好友</option><option value="group">群聊</option></select><input id="linkName" maxlength="120" placeholder="完整名称，或输入连续两个字以上"><button id="linkBind" class="primary">查找独立窗口</button></div>'+
    '<div id="linkMessage" role="status"></div><div id="linkCards"></div>'+
    '<p class="linkFoot">请保留微信托盘图标并保持电脑解锁。微信重启后需重新绑定。每个会话单独设置，仅支持普通文字，暂不支持群内 @。核对时不发送消息。</p>');
  $('linkName').value=initial;
  $('linkKind').value=initialKind;
  const area=$('linkCards'),message=$('linkMessage');
  const display=records=>{
    recordLinks(records);
    if(!area.isConnected)return;
    area.innerHTML=records.length?'':'<div class="linkEmpty"><strong>尚未绑定独立聊天</strong><p>主窗口收进托盘后可能只返回空白画面。先绑定要回复的会话，才能从独立窗口读取新消息。</p></div>';
    for(const r of records){
      const card=document.createElement('article');
      const pass=r.state==='readable',sendOnly=r.state==='sendonly';
      card.innerHTML='<div class="linkName"><i>'+icon(r.kind==='group'?'group':'user')+'</i><strong>'+esc(r.target)+'</strong><span class="'+(pass?'pass':'')+'">'+(pass?'上次检查可读':sendOnly?'仅可发送文字':'待检查')+'</span></div>'+
        '<p>'+esc(r.checkedInfo)+'</p><div class="linkActions"><button data-next="recover">找回窗口</button><button data-next="keep" role="switch" aria-checked="'+!!r.keep+'">保持托管</button><button data-next="inspect">重新检测</button><button data-next="review">重新核对标题</button><button data-next="park">重新托管</button><button data-next="forget" hidden>清理失效绑定</button><button data-next="use">选为收件人</button><button data-next="rule">配置自动回复 '+icon('right')+'</button></div>';
      if(r.onsite){
        card.querySelector('[data-next=recover]').textContent='解除窗口绑定';
        card.querySelector('[data-next=keep]').hidden=true;
        card.querySelector('[data-next=park]').textContent='移到屏幕外';
        card.querySelector('.linkName span').textContent=pass?'独立窗口 · 原位可读':'独立窗口 · 待检查';
      }
      card.querySelectorAll('button').forEach(b=>b.onclick=()=>operate(b.dataset.next,r,card));
      area.append(card);
    }
  };
  let working=false;
  async function operate(op,r={},card=null){
    if(working)return;
    if(op==='rule'){openReplies(r.target,r.kind==='group',true);return;}
    let target=r.target||val('linkName'),kind=r.kind||val('linkKind'),proof;
    if(op==='bind'&&!target){$('linkName').focus();message.textContent='请输入独立窗口名称或其中连续两个字。';return;}
    working=true;
    try{
      if(op==='use'){
        if(!params.background)throw Error('请先切换到后台发送模式。');
        if((rotate||titleKey||val('mention'))&&!await ask('改用普通文字发送？','保留消息内容，取消编辑区的轮换、群内 @ 和主窗口标题选取。已有任务不会改变。','改用托盘会话'))return;
        message.textContent='正在核对该独立窗口，不发送消息…';
        const records=await api('trayChat',{op:'inspect',target,kind,ticket:r.ticket,confirmed:true});
        if(!area.isConnected||activePanel!=='tray')return;
        display(records);
        const current=records.find(l=>l.ticket===r.ticket&&l.target===target);
        if(!current||!['readable','sendonly'].includes(current.state)){
          message.textContent=current?.checkedInfo||'独立窗口已变化，请重新核对。';return;
        }
        titleKey='';rotate=false;$('mention').value='';$('target').value=target;
        dismiss();update();$('message').focus();
        note('已选「'+target+'」的托盘会话，只填入收件人，尚未发送。');
        return;
      }
      if(op==='bind'){
        message.textContent='正在匹配独立窗口，只预览标题，不移动或发送…';
        const view=await api('trayChat',{op:'preview',target,kind,confirmed:true});
        if(!area.isConnected)return;
        message.textContent='';
        if(target!==val('linkName')||kind!==val('linkKind'))throw Error('输入已变化，请重新查找。');
        if(!await ask('确认托管此'+(kind==='group'?'群聊':'好友')+'？',
          '独立窗口全名为「'+view.target+'」。请核对上方原图、表情和会话类型。若重名、截断或不符，请返回。\n\n确认后，独立窗口会移出屏幕和任务栏。微信双击该聊天时可能仍看不见窗口。可随时在「托盘会话」点「找回窗口」。已有普通文字任务将使用这个窗口。','绑定并托管',view.png))return;
        proof=view.proof;target=view.target;
      }
      if(op==='review'){
        message.textContent='正在读取已绑定窗口的当前标题，不发送消息…';
        const view=await api('trayChat',{op,target,kind,ticket:r.ticket,confirmed:true});
        if(!area.isConnected)return;
        message.textContent='';
        if(!await ask('更新这个窗口的标题原图？','请核对上方标题与「'+target+'」完全相符，包含表情。若不符或重名，请返回。\n\n只更新原来的独立窗口，不会移动窗口或补发消息。同名任务到点会按新标题检查。','确认更新',view.png))return;
        proof=view.proof;op='renew';
      }
      if(op==='keep'&&!r.keep&&!await ask('为「'+target+'」保持托管？',
        '若主窗口收起时也隐藏了这个独立聊天，助手可在检查和执行任务时让它在屏幕外恢复绘制。仅限这次绑定，不打开微信主窗口。\n\n已有任务和已启用的规则可能恢复发送。关闭开关可停止自动恢复。','开启并检测'))return;
      if(op==='park'&&!await ask('托管「'+target+'」的独立窗口？',
        '将独立窗口移出屏幕并从任务栏移除。需要恢复时，先暂停对应规则，再点「找回窗口」。'+
        (r.onsite?'同时开启「保持托管」，主窗口点 × 后，助手可以在屏幕外恢复该独立窗口。现有任务和已启用的规则会继续执行。':'不会创建回复规则或发送消息。'),'确认托管'))return;
      if(op==='recover'&&!await confirmRecovery(r))return;
      if(op==='forget'&&!await ask('清理「'+target+'」的失效绑定？','只清理这个已失效的绑定。保留回复规则和任务，不移动任何窗口。','清理失效绑定'))return;
      if(!area.isConnected)return;
      message.textContent=op==='forget'?'正在检查失效绑定…':'正在核对独立窗口，不发送消息…';
      const records=await api('trayChat',{op,target,kind,proof,ticket:r.ticket,confirmed:true,confirmMove:op==='park'&&!!r.onsite,...(op==='keep'?{enabled:!r.keep}:{})});
      if(!area.isConnected)return;
      if(records.find(r=>r.target===target)?.state==='readable')lastWarning='';
      display(records);
      if(op==='bind'&&area.isConnected)$('linkName').value='';
      if(op==='bind'&&!titleKey&&!rotate&&!val('mention')&&initial===val('target')&&target.includes(initial)
          &&initial&&records.some(r=>r.target===target&&['readable','sendonly'].includes(r.state))){
        $('target').value=target;update();
      }
      message.textContent=op==='renew'?'已更新标题并通过核对，未发送消息。':op==='recover'?(r.onsite?'已解除独立窗口绑定，位置保持不变。':'已找回独立窗口并解除托管，回复规则未改动。'):op==='forget'?'已清理失效绑定。':op==='keep'&&r.keep?'已关闭自动恢复，保留原绑定。':'';
    }catch(e){
      if(op==='recover'&&card&&e.message.includes('原独立窗口已失效'))card.querySelector('[data-next=forget]').hidden=false;
      message.textContent=e.message;
    }finally{working=false;}
  }
  $('linkBind').onclick=()=>operate('bind');
  try{display(await api('trayChat',{op:'list'}));}catch(e){message.textContent=e.message;}
}
$('traySetup').onclick=()=>openLinks();
async function start(){
  if(started||!window.pywebview?.api?.request)return;
  started=true;
  webChannel.init();
  try{
    params=await api('init');routeLabel();$('when').value=params.when;
    fixedSize=params.pageSize||0;
    if(fixedSize)per=fixedSize;
    JobTools.pageSizes($('pageSizes'),fixedSize,n=>{
      fixedSize=n;page=1;
      if(n)per=n;else resize();
      render();api('pageSize',{size:n}).catch(e=>note(e.message,true));
    });
    update();render();await refresh();
    recordLinks(await api('trayChat',{op:'list'}));
    setInterval(()=>{if(!locked)refresh().catch(()=>{});},3500);
    setInterval(()=>monitorStay(),3500);
    setInterval(()=>monitorTray(),2500);
    setInterval(()=>{if(!locked&&paired)pairing('tick').catch(()=>{});},1000);
    setInterval(()=>{if(!document.hidden&&$('trayHelp').hidden)update();},30000);
    if(params.phone){
      await $('phone').onclick();
      $('phoneIP').value=params.phone;
      $('ip').value=await api('phoneRoute',{phone:params.phone});
      await pairing('pair');
    }
    await probe();
  }catch(e){note(e.message,true);}
}
window.addEventListener('pywebviewready',start);
start();
