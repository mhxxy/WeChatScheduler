'use strict';
// The editor and task table stay in place. All dispatches use an explicit
// channel and the two queues are never merged or automatically retried.
// These actions are always explicit. Merely detecting a login refusal cannot
// launch WeChat, inspect the desktop, bind a window or move any task.
function pcTrayChoices(){
  return '<div class="pcTrayOptions">'+
    '<div><strong>只留右下角图标</strong><p>先打开电脑版微信的聊天页，再切回助手。自检会将微信最小化，确认仍能读取聊天页后才隐藏任务栏按钮。这里用最小化代替点 ×。</p>'+
    '<button id="pcPark" data-op class="primary full">自检并收进托盘</button><button class="flat" data-op id="pcManual">已最小化，仅隐藏任务栏按钮</button></div>'+
    '<div><strong>要点微信的 ×</strong><p>先在微信里双击目标好友或群聊，绑定独立窗口并开启「保持托管」。主窗口收起后点「重新检测」。只支持已绑定且仍可读取的会话。</p>'+
    '<button id="pcLinks" data-op class="outline full">设置托盘会话</button></div></div>'+
    '<div id="pcResult" role="status" hidden></div>'+
    '<button id="pcReturn" data-op class="flat full">返回电脑版编辑区</button>';
}
function wirePCChoices(){
  const enter=async()=>{
    if(locked||$('confirm').open)return false;
    if(webChannel.active)await webChannel.toggle();
    else dismiss();
    return !webChannel.active;
  };
  $('pcReturn').onclick=enter;
  show('pcManual',!trayParked);
  $('pcManual').onclick=async()=>{
    if(await enter()&&!trayParked)await manualTray();
  };
  $('pcLinks').onclick=async()=>{
    const kind=webChannel.choice?.group||rotate||val('mention')?'group':'friend';
    if(await enter())await openLinks(titleKey?'':val('target'),kind);
  };
  $('pcPark').onclick=async()=>{
    if(locked)return;
    const report=$('pcResult');
    if(trayParked){
      report.textContent='微信已由助手收进托盘。请返回电脑版核对会话。';report.hidden=false;return;
    }
    if(!params.background){
      report.textContent='请先返回电脑版，在「微信连接」中启用后台发送。';report.hidden=false;return;
    }
    if(!await ask('自检并收进右下角托盘？',
      '仅检查已打开的电脑版微信。先核对聊天页，再最小化并复查。通过后隐藏底部任务栏按钮，打开微信或正常退出助手时恢复。复查失败时微信仍会最小化。\n\n检查不会打开已隐藏的微信，不会切换聊天或发送消息。已有电脑版任务与规则仍按原设置运行。','自检并收起'))return;
    if(!report.isConnected||!$('panel').open)return;
    report.textContent='正在核对电脑版微信，请稍候…';report.hidden=false;
    report.scrollIntoView({block:'nearest'});
    let parked=false;
    await perform(async()=>{
      try{
        parked=await api('verifiedTray',{confirmed:true});
        if(parked)setMainTray(true);
      }catch(e){report.textContent=e.message;report.scrollIntoView({block:'nearest'});}
    });
    if(parked&&report.isConnected&&$('panel').open&&await enter()){
      note('已收起电脑版微信，最小化后聊天页仍可读取。请核对收件人，尚未发送。');
    }
  };
}
function openTrayChoices(){
  mount('pcTray','电脑版托盘设置',
    '<div id="pcHint">已登录的电脑版微信无需重新扫码。点 × 后微信仍在运行，但聊天页可能停止提供输入框和消息。请选择适合你的方式。</div>'+pcTrayChoices());
  wirePCChoices();
}

const webChannel = {
  active:false, choice:null, last:{state:'idle'}, fetching:false, epoch:0,
  actions:new Set(['prepare','check','lookup','send','preview','add','edit','delete','cancel','jobs','replies']),
  async invoke(op,data={}){
    const result=await window.pywebview.api.request('independent',{op,data});
    if(result.error)throw Error(result.error);
    return result.value;
  },
  apply(s){
    this.last=s;
    const ready=s.state==='ready',blocked=s.state==='blocked';
    const text={idle:'未登录',scan:'等待扫码',loading:'连接中',blocked:'登录受限',expired:'二维码过期',
      lost:'已断开',changed:'登录变化',offline:'网络断开',unavailable:'无法连接',incompatible:'接口不可用',ready:'已连接'}[s.state]||'待检测';
    $('webState').textContent='独立收发 · '+text;
    $('webStatus').classList.toggle('online',ready);
    show('hideAssistant',this.active&&ready);
    show('webMode',this.active||!!s.connected);
    $('webCaption').textContent=this.active?'返回电脑版':ready?'网页版 · 在线':'网页版 · '+text;
    if($('optionalWeb'))$('optionalWeb').textContent=blocked?'网页版登录受限 · 查看原任务':'可选的网页版 · 需单独登录';
    $('webTip').classList.toggle('available',ready);
    $('webTipText').textContent=ready?(s.name||'微信网页版')+' · '+s.scheduled+' 个计划 · '+s.active+' 条监听':
      '网页版'+text+'，点击查看连接';
    if(activePanel!=='webLogin'||!$('webInfo'))return;
    show('webActions',!blocked);show('webSteps',!blocked);
    show('webFallback',blocked);show('webPC',!s.connected&&!blocked);
    show('webNotice',!blocked);
    $('webName').textContent=ready?'已连接'+(s.name?' · '+s.name:''):blocked?'可直接用电脑版微信':text;
    $('webInfo').textContent=s.info;
    $('heading').textContent=blocked?'网页版登录受限':'微信网页版 · 单独登录';
    $('webCard').classList.toggle('warning',['blocked','expired','lost','changed','offline','unavailable','incompatible'].includes(s.state));
    $('webStart').textContent=s.connected?(ready?'查看网页版':'查看登录页'):'打开微信扫码登录';
    $('webStart').className=ready?'outline':'primary';
    show('webHide',s.connected&&!s.hidden);
    show('webStop',s.connected);
    $('webEnter').textContent=ready?'开始使用独立收发':blocked?'查看原独立任务和规则':'管理独立任务和规则';
    $('webEnter').className=(ready?'primary':blocked?'flat':'light')+' full';
    $('webHealth').textContent=ready?'当前会话有 '+s.scheduled+' 个待发计划，正在监听 '+s.active+' 个会话。':'';
  },
  async poll(){
    if(!this.active&&!this.last.connected || this.fetching || document.hidden)return;
    this.fetching=true;
    try{this.apply(await this.invoke('status'));}
    catch(e){$('webState').textContent='连接检查失败';}
    finally{this.fetching=false;}
  },
  login(){
    mount('webLogin','微信网页版 · 单独登录',
      '<div id="webCard"><div class="row">'+icon('qr')+'<strong id="webName"></strong></div>'+
      '<div id="webInfo" role="status"></div><div id="webHealth"></div></div>'+
      '<div class="group" id="webActions"><button id="webStart" class="primary"></button><button id="webHide" class="outline">隐藏窗口</button>'+
      '<button id="webStop" class="danger">断开</button></div>'+
      '<div id="webFallback" hidden>'+pcTrayChoices()+'<p class="webFine">草稿已保留。任务和规则仍分开管理，未转发或补发。</p></div>'+
      '<button id="webPC" class="outline full">已登录电脑版？直接设置托盘</button>'+
      '<div id="webSteps" class="webSteps"><b>1</b><div><strong>登录到独立会话</strong><p>在 wx.qq.com 页面扫码。部分账号无法使用网页版，登录也可能影响其他电脑端会话。</p></div>'+
      '<b>2</b><div><strong>查找好友和群聊</strong><p>按已同步的备注、昵称或群名搜索。Windows 微信点 × 后仍可使用此通道。</p></div>'+
      '<b>3</b><div><strong>保持助手运行</strong><p>点「收起助手」可隐藏到托盘。退出助手或登录失效后，独立任务和规则停止，不会切回电脑版补发。</p></div></div>'+
      '<button id="webEnter"></button><p class="webFine" id="webNotice">电脑版原任务和手机配对保持独立。请避免在两个通道为同一会话启用重复规则。</p>');
    wirePCChoices();
    $('webPC').onclick=async()=>{if(!locked){await this.toggle();if(!this.active)openTrayChoices();}};
    this.apply(this.last);
    const command=async op=>{
      const controls=Array.from($('body').querySelectorAll('button'));
      controls.forEach(x=>x.disabled=true);
      try{
        if(op==='disconnect'&&!await ask('断开独立会话？','将关闭网页版，停止本通道的待发计划和自动回复。重新登录后需再次确认。电脑版不受影响。','断开'))return;
        this.apply(await this.invoke(op));
        if(op==='disconnect')await refresh();
      }catch(e){note(e.message,true);}
      finally{controls.forEach(x=>x.disabled=false);}
    };
    $('webStart').onclick=()=>command('start');
    $('webHide').onclick=()=>command('hide');
    $('webStop').onclick=()=>command('disconnect');
    $('webEnter').onclick=()=>{dismiss();if(this.last.state==='ready')$('target').focus();};
    this.poll();
  },
  async toggle(){
    if(locked||$('confirm').open)return;
    if(activePanel)dismiss();
    const enabled=!this.active;
    if(enabled && titleKey && !await ask('切换到独立收发？','将保留正文和收件人文字，解除编辑区的电脑版标题选择。在网页版中请重新核对收件人。','切换'))return;
    this.active=enabled;this.choice=null;this.epoch++;
    if(enabled)titleKey='';
    document.body.classList.toggle('usingWeb',enabled);
    show('connect',!enabled);show('webStatus',enabled);show('webTip',enabled);
    for(const id of ['phone','mainTray','traySetup'])show(id,!enabled);
    $('historyTitle').textContent=enabled?'独立任务记录':'任务记录';
    $('webMode').setAttribute('aria-pressed',String(enabled));
    $('toast').hidden=true;
    $('search').value='';data=[];index=0;page=1;selected=null;
    this.apply(this.last);update();render();
    try{
      if(enabled && this.last.state!=='ready')this.login();
      await refresh();
      if(!enabled)note(this.last.connected?'已返回电脑版。独立会话仍在运行。':'已返回电脑版任务。');
    }catch(e){note(e.message,true);}
  },
  async prepare(input){
    const expected=input.id?'':this.choice?.peer;
    const info=await this.invoke('prepare',{...input,expected});
    const label=info.group?'群聊':'好友';
    return {d:{...input,target:info.target,webTicket:info.webTicket},hint:'独立收发 · '+label+
      (info.alias?' · 昵称「'+info.alias+'」':'')+'\n'+(input.target!==info.target?'「'+input.target+'」匹配到「'+info.target+'」。\n':'')};
  },
  async find(){
    const target=val('target');
    const result=await this.invoke('lookup',{target});
    if(val('target')!==target||!this.active)return;
    const items=result.items;
    mount('webContacts','选择好友或群聊',
      '<p>已同步 '+result.loaded+' 个会话，匹配 '+result.total+' 个。'+(result.total>items.length?'只显示前 40 个，请缩小搜索范围。':'')+
      '选择后仅填入收件人。</p><div id="webMatches">'+items.map((x,i)=>
      '<button class="webMatch" data-match="'+i+'" '+(x.ambiguous?'disabled':'')+'><span class="avatar '+(x.group?'groupIcon':'person')+'">'+
      icon(x.group?'group':'user')+'</span><span><b>'+esc(x.target)+'</b><small>'+(x.group?'群聊':'好友')+
      (x.alias?' · '+esc(x.alias):'')+'</small></span>'+(x.ambiguous?'重名，请设置备注':icon('right'))+'</button>').join('')+'</div>');
    $('webMatches').onclick=e=>{
      const b=e.target.closest('[data-match]');
      if(!b||b.disabled)return;
      const item=items[+b.dataset.match];
      if((rotate||val('mention'))&&!item.group){note('群成员提醒请选择群聊。',true);return;}
      this.choice=item;
      $('target').value=item.target;dismiss();update();$('message').focus();
    };
  },
  init(){
    $('webMode').onclick=()=>this.toggle();
    $('webTry').onclick=openTrayChoices;
    $('hideAssistant').onclick=()=>perform(async()=>{
      if(!await ask('让助手在系统托盘运行？','双击右下角的「微信定时助手」图标可以重新打开。独立任务和自动回复继续运行。Windows 微信保持原状。','收起助手'))return;
      await this.invoke('hide');
      await api('hideAssistant');
    });
    $('webStatus').onclick=$('webTip').onclick=()=>this.login();
    $('target').addEventListener('input',()=>{this.choice=null;});
    setInterval(()=>this.poll(),2300);
  }
};
