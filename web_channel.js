function webChannel(d) {
  "use strict";
  // This function runs only in the isolated browser. It returns plain data, never
  // credentials, raw account IDs, images or the contacts of an unselected chat.
  const key=Symbol.for("scheduler.private.web.v1");
  function reset(){
    const old=window[key];
    if(old){old.detach();delete window[key];}
  }
  function loginState(){
    // A refusal may be a plain document, without Angular, a QR code or a
    // login container. Only inspect rendered text before login. Never return it.
    if (!document.body || Array.from(document.querySelectorAll('#chatArea, .chat_list, #editArea')).some(n=>n.getClientRects().length)) return 'loading';
    const panels=Array.from(document.querySelectorAll('.login_box,.login,.error,.login_error,pre'))
      .filter(n=>n.getClientRects().length);
    const text=panels.map(n=>n.innerText||'').join(' ').slice(0,1500);
    const message=(document.body.innerText||text).slice(0,2500).normalize('NFKC')
      .replace(/[\s\u200b-\u200d\ufeff]/gu,'');
    if(/(?:暂不支持|暫不支援|不支持|不能|无法|無法|限制)(?:使用|登录|登陆|登入)?(?:网页版微信|微信网页版|网页微信|網頁版微信|微信網頁版)|(?:网页版微信|微信网页版|网页微信)(?:暂时|暂)?(?:不支持|不能|无法)(?:使用|登录)|(?:unableto(?:use|loginto)|cannot(?:use|loginto)|notsupportedon)(?:webwechat|wechatforweb|wechatweb)/i.test(message))return 'blocked';
    if(/暂不能|暂时无法登录|无法登录|不能登录|限制登录|not (?:allowed|supported)|unable to use wechat|unable to log|cannot log/i.test(text))return 'blocked';
    if(/二维码.*失效|过期|expired/i.test(text))return 'expired';
    return document.querySelector('.qrcode,.login_box,[ng-controller="loginController"]')?'scan':'loading';
  }
  const token=()=>Array.from(crypto.getRandomValues(new Uint8Array(16)),n=>n.toString(16).padStart(2,'0')).join('');
  const fold=v=>v.normalize('NFKC').toLowerCase().replace(/[\s\u200b\ufe0e\ufe0f]/gu,'');
  function plain(v){
    if(typeof v!=='string')return '';
    if(!/[<&]/.test(v))return v.trim();
    const t=document.createElement('textarea');
    t.innerHTML=v.replace(/<span[^>]*?class=["'][^"']*?\bemoji([a-f\d]{4,6})\b[^"']*["'][^>]*><\/span>/gi,
      (_,code)=>parseInt(code,16)<=0x10ffff?String.fromCodePoint(parseInt(code,16)):'')
      .replace(/<br\s*\/?>/ig,'\n').replace(/<[^>]*>/g,'');
    return t.value.trim();
  }
  function encode(v){
    return v.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
  }
  const fail=reason=>({error:reason});
  let inj;
  try{inj=window.angular?.element(document).injector();}catch{}
  if(!inj){reset();return {state:loginState()};}
  try{
    const account=inj.get('accountFactory'), me=account.getUserName();
    if(!me){reset();return {state:loginState()};}
    const people=inj.get('contactFactory'), chat=inj.get('chatFactory'), config=inj.get('confFactory'), root=inj.get('$rootScope');
    if(![people.getAllFriendContact,people.getAllChatroomContact,chat.createMessage,chat.appendMessage,chat.sendMessage,root.$on]
        .every(fn=>typeof fn==='function')||config.MSGTYPE_TEXT!==1||!Number.isInteger(config.MSG_SEND_STATUS_SUCC)
        ||!Number.isInteger(config.MSG_SEND_STATUS_FAIL))return {state:'incompatible'};
    if(window[key]?.me!==me||window[key]?.root!==root){
      reset();
      const s={me,root,session:token(),picks:new Map(),members:new Map(),watches:new Map(),sent:new Map(),seen:new Set(),queue:[],dropped:0};
      s.detach=root.$on('message:add:success',(_,m)=>{
        if(window[key]!==s||account.getUserName()!==me||!m||m.MsgType!==config.MSGTYPE_TEXT||m.MMIsSend||
           m.sendByLocal||m.ToUserName!==me||m.FromUserName===me||m.MMActualSender===me||!m.MsgId)return;
        const rule=s.watches.get(m.FromUserName),ts=Number(m.CreateTime);
        if(!rule||!Number.isFinite(ts)||ts<=rule.since||Math.abs(Date.now()/1000-ts)>90)return;
        if(rule.group&&(!m.MMActualSender||m.MMActualSender===m.FromUserName))return;
        const id=String(m.MsgId);
        if(s.seen.has(id))return;
        s.seen.add(id);
        if(s.seen.size>4096)s.seen.delete(s.seen.values().next().value);
        const text=plain(m.MMActualContent||m.Content);
        if(!text||text.length>2000)return;
        if(s.queue.length>=100){s.queue.shift();s.dropped++;}
        s.queue.push({id:token(),tag:rule.tag,text,ts});
      });
      window[key]=s;
    }
    const s=window[key];
    const ready={state:'ready',session:s.session};
    if(!navigator.onLine)return {state:'offline'};
    if(d.op==='status')return {...ready,name:plain(account.getUserInfo()?.NickName).slice(0,100)};
    if(d.session!==s.session)return {state:'changed'};
    if(d.op==='poll'){
      const queue=s.queue.splice(0,30),dropped=s.dropped;
      s.dropped=0;
      return {...ready,queue,dropped};
    }
    if(d.op==='unwatch'){
      for(const [peer,rule] of s.watches)if(rule.tag===d.tag)s.watches.delete(peer);
      s.queue=s.queue.filter(m=>m.tag!==d.tag);
      return {ok:true};
    }
    function receipt(id){
      const m=s.sent.get(id);
      if(!m)return {status:'unknown'};
      const status=m.MMStatus===config.MSG_SEND_STATUS_SUCC&&m.MsgId&&m.MsgId!==m.LocalID?'sent':
        m.MMStatus===config.MSG_SEND_STATUS_FAIL?'failed':'submitted';
      if(status!=='submitted')s.sent.delete(id);
      return {status};
    }
    if(d.op==='receipt')return receipt(d.ref);
    const contacts=new Map();
    function add(c,group){
      if(!c?.UserName||c.UserName===me||contacts.has(c.UserName)||c.UserName.startsWith('@@')!==group)return;
      if(!group&&((c.VerifyFlag&8)||c.isBrandContact?.()||c.isShieldUser?.()))return;
      const nick=plain(c.NickName),label=plain(c.RemarkName)||nick||plain(c.getDisplayName?.());
      if(!label||label.length>120||/[\x00-\x1f]/.test(label))return;
      contacts.set(c.UserName,{c,group,label,nick});
    }
    for(const person of people.getAllFriendContact({isNewArray:true,isWithoutBrand:true}))add(person,false);
    for(const group of people.getAllChatroomContact({isNewArray:true}))add(group,true);
    const helper=people.getContact?.('filehelper',null,true);
    if(helper?.UserName==='filehelper'&&!contacts.has('filehelper'))
      contacts.set('filehelper',{c:helper,group:false,label:'文件传输助手',nick:'File Transfer'});
    const names=new Map();
    for(const item of contacts.values()){
      const name=fold(item.label);
      names.set(name,(names.get(name)||0)+1);
    }
    function identify(item){
      const {c,group,label,nick}=item;
      let old=s.picks.get(c.UserName);
      if(!old||old.label!==label||old.nick!==nick||old.group!==group){
        old={label,nick,group,peer:token()};
        s.picks.set(c.UserName,old);
      }
      return {target:label,alias:nick===label?'':nick,group,peer:old.peer,ambiguous:names.get(fold(label))>1};
    }
    if(d.op==='lookup'){
      const q=fold(d.target);
      const hits=[];
      for(const item of contacts.values()){
        const names=[fold(item.label),fold(item.nick)];
        const c=item.c;
        const aliases=[c.Alias,c.RemarkPYQuanPin,c.RemarkPYInitial,c.PYQuanPin,c.PYInitial]
          .filter(v=>typeof v==='string'&&v.length>0).map(fold);
        if(!q||names.some(n=>n.includes(q))||aliases.some(n=>n.includes(q))){
          const rank=names[0]===q?0:names[1]===q?1:names.some(n=>n.startsWith(q))?2:names.some(n=>n.includes(q))?3:4;
          hits.push({...identify(item),rank});
        }
      }
      hits.sort((a,b)=>a.rank-b.rank||a.target.localeCompare(b.target,'zh-CN'));
      return {items:hits.slice(0,40),total:hits.length,loaded:contacts.size};
    }
    let item;
    for(const [peer,value] of contacts)if(s.picks.get(peer)?.peer===d.peer){item=value;break;}
    if(!item)return fail('missing');
    const found=identify(item);
    if(found.ambiguous||found.peer!==d.peer||found.target!==d.target)return fail('changed');
    const peer=item.c.UserName;
    if(d.op==='watch'){
      if(peer==='filehelper')return fail('helper');
      s.watches.set(peer,{tag:d.tag,group:item.group,since:Math.floor(Date.now()/1000)});
      return {ok:true};
    }
    let member='',prefix='',memberId='';
    if(d.mention){
      const members=item.c.MemberList;
      if(!item.group||!Array.isArray(members)||!members.length||Number(item.c.MemberCount)>members.length)return fail('members');
      const matches=members.filter(m=>plain(m.DisplayName||m.NickName)===d.mention&&m.UserName!==me);
      if(matches.length!==1||!/^@[a-z0-9_-]+$/i.test(matches[0].UserName)||/[<>"&]/.test(d.mention))return fail('member');
      member=matches[0].UserName;
      prefix='@'+d.mention+' ';
      memberId=s.members.get(member);
      if(!memberId){
        memberId=token();
        s.members.set(member,memberId);
      }
      if(d.member&&memberId!==d.member)return fail('member');
    }
    if(d.op==='verify')return {ok:true,member:memberId};
    if(d.op!=='send'||!d.text?.trim()||d.text.length>1000||/[\x00-\x1f]/.test(d.text)||memberId!==(d.member||''))return fail('invalid');
    const content=(member?'<input un="'+member+'" value="'+prefix+'">':'')+encode(d.text);
    const m=chat.createMessage({ToUserName:peer,MsgType:config.MSGTYPE_TEXT,Content:content});
    if(m?.ToUserName!==peer||m.FromUserName!==me||m.MMSendContent!==prefix+d.text||
       (m.MMAtContacts||'')!==member||m.MsgType!==config.MSGTYPE_TEXT||account.getUserName()!==me)return fail('format');
    const ref=token();
    s.sent.set(ref,m);
    if(s.sent.size>200)s.sent.delete(s.sent.keys().next().value);
    chat.appendMessage(m);
    if(m.ToUserName!==peer||m.FromUserName!==me||m.MMSendContent!==prefix+d.text||(m.MMAtContacts||'')!==member||account.getUserName()!==me)return fail('format');
    chat.sendMessage(m);
    return {...receipt(ref),ref};
  }catch{return {state:'incompatible'};}
}
