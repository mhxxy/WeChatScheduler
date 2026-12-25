'use strict';
// Shared desktop / paired-phone presentation. The scheduler remains the source
// of truth for validation, Beijing times and preview dates.
const JobTools=(()=>{
  const parts=[
    ['分钟','0–59','每分钟','分'],
    ['小时','0–23','每小时','时'],
    ['日期','1–31','不限几号','日'],
    ['月份','1–12','全年各月','月'],
    ['星期','0–7','不限星期','']
  ];
  const dow=['周日','周一','周二','周三','周四','周五','周六','周日'];
  const aliases=[[],[],[],'JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC'.split(' '),'SUN MON TUE WED THU FRI SAT'.split(' ')];
  const split=s=>s.trim()?s.trim().split(/\s+/):[];
  function explain(i,v){
    const [,range,all,suffix]=parts[i];
    if(!v)return '待填写';
    if(v==='*')return all;
    const [min,max]=range.split('–').map(Number);
    function number(word){
      const index=aliases[i].indexOf(word.toUpperCase());
      const n=index<0?(/^\d+$/.test(word)?Number(word):NaN):index+min;
      if(!(n>=min&&n<=max))throw Error('范围 '+range);
      return n;
    }
    const fmt=n=>i===4?dow[n]:n+' '+suffix;
    try{
      return v.split(',').map(atom=>{
        const [span,step,extra]=atom.split('/');
        const unit=['分钟','小时','天','个月','天'][i];
        if(extra!==undefined||step!==undefined&&(!/^\d+$/.test(step)||+step<1))throw Error('检查步长');
        const [a,b,c]=span.split('-');
        if(c!==undefined)throw Error('检查范围');
        const first=span==='*'?min:number(a),last=b!==undefined?number(b):step?max:first;
        if(first>last)throw Error('起点应小于终点');
        if(!step&&b===undefined){
          if(i===0)return first===0?'整点（第 0 分）':'第 '+first+' 分';
          if(i===1)return first+' 点（24 小时制）';
          if(i===2)return '每月 '+first+' 日';
        }
        if(step&&span==='*'&&i===0)return '从第 0 分起，每 '+step+' 分钟一次';
        const text=first===last?fmt(first):fmt(first)+'至'+fmt(last);
        return step?text+'，每 '+step+' '+unit+' 一次':text;
      }).join('、');
    }catch(e){return e.message;}
  }
  function summary(fields){
    if(fields.length!==5)return '已填 '+fields.length+' 项，需要 5 项';
    const [m,h,d,mon,w]=fields;
    if(/^\d+$/.test(m)&&+m<=59&&/^\d+$/.test(h)&&+h<=23){
      const time=String(+h).padStart(2,'0')+':'+String(+m).padStart(2,'0');
      if(mon==='*'&&d==='*')return (w==='*'?'每天':explain(4,w))+' '+time;
      if(mon==='*'&&w==='*')return explain(2,d)+' '+time;
    }
    if(m==='*'&&fields.every(v=>v==='*'))return '每分钟一次';
    if(/^\d+$/.test(m)&&+m<=59&&fields.slice(1).every(v=>v==='*'))return +m===0?'每小时整点':'每小时第 '+Number(m)+' 分钟';
    if(/^(\*\/[1-9]\d*)$/.test(m)&&fields.slice(1).every(v=>v==='*'))return '每小时从 0 分起，每 '+m.slice(2)+' 分钟一次';
    const days=[explain(2,d),explain(4,w)].filter((v,i)=>[d,w][i]!=='*');
    const when=days.join(!d.startsWith('*')&&!w.startsWith('*')?' 或 ':' 且 ');
    return [mon==='*'?'':explain(3,mon),when,explain(1,h).replaceAll('（24 小时制）',''),explain(0,m)].filter(Boolean).join(' · ');
  }
  function popup(title,body){
    const dialog=document.createElement('dialog');
    dialog.className='toolsDialog';
    dialog.innerHTML='<div class="toolHeading"><h2></h2><button type="button" class="toolClose" aria-label="关闭">×</button></div>'+body;
    dialog.querySelector('h2').textContent=title;
    dialog.querySelector('.toolClose').onclick=()=>dialog.close();
    dialog.onclose=()=>dialog.remove();
    document.body.append(dialog);
    dialog.showModal();
    return dialog;
  }
  function cronHelp(input,host,expression=''){
    const readFields=()=>split(input?input.value:expression);
    host.innerHTML='<button type="button" class="cronReadout" aria-haspopup="dialog"><span></span><b>字段说明 ›</b></button>';
    const refresh=()=>{
      const fields=readFields();
      const button=host.firstElementChild;
      button.firstElementChild.textContent=summary(fields);
      button.title=parts.map(([label],i)=>label+' '+(fields[i]||'—')+' · '+explain(i,fields[i])).join('\n');
    };
    host.firstElementChild.onclick=()=>{
      const fields=readFields();
      const dialog=popup('Cron 字段说明',
        '<p class="toolHint">北京时间，按顺序填写五项，用空格隔开。第一项是分钟，不含秒。</p>'+
        '<div class="cronGrid"><div><b>字段</b><b>取值</b><b>当前值</b><b>含义</b></div></div>'+
        '<p class="toolHint cronDays"></p>'+
        '<div class="cronLegend"><span><code>*</code>任意值</span><span><code>,</code>列举多个值</span><span><code>-</code>连续范围</span><span><code>/</code>按步长取值</span></div>'+
        (input?'<h3>点选示例填入表达式</h3>':''));
      parts.forEach(([label,range],i)=>{
        const row=document.createElement('div');
        [label,range,fields[i]||'—',explain(i,fields[i])].forEach((v,n)=>{
          const cell=document.createElement(n===2?'code':'span');
          cell.textContent=v;row.append(cell);
        });
        dialog.querySelector('.cronGrid').append(row);
      });
      const or=fields.length===5&&![fields[2],fields[4]].some(f=>f.startsWith('*'));
      dialog.querySelector('.cronDays').textContent='星期 0 和 7 都是周日，1 至 6 是周一至周六。月份可用 JAN–DEC，星期可用 SUN–SAT。'+
        (or?'当前日期和星期均有限制，满足其中一项就执行。':'日期和星期都不以 * 开头时，满足任一项就执行。其余情况两项都要满足。');
      if(!input)return;
      for(const [expr,text] of [['0 9 * * 1-5','周一至周五 09:00'],['*/15 * * * *','每 15 分钟'],['30 8,18 1 * *','每月 1 日 08:30 和 18:30']]){
        const b=document.createElement('button');
        b.className='cronExample';b.type='button';b.innerHTML='<code></code><span></span>';
        b.firstElementChild.textContent=expr;b.lastElementChild.textContent=text;
        b.onclick=()=>{input.value=expr;input.dispatchEvent(new Event('input',{bubbles:true}));dialog.close();input.focus();};
        dialog.append(b);
      }
    };
    input?.addEventListener('input',refresh);refresh();
    return refresh;
  }
  function pageSizes(host,current,change,{auto=true,max=2147483647}={}){
    const options=[5,10,20,100];
    host.innerHTML='<select aria-label="每页条数" class="pageSizes">'+(auto?'<option value="0">自动适应</option>':'')+
      options.map(n=>'<option value="'+n+'">'+n+' 条 / 页</option>').join('')+
      '<option value="custom">自定义…</option></select>';
    const select=host.querySelector('select');
    function sync(){
      const prev=select.querySelector('[data-custom]');
      if(prev)prev.remove();
      if(current&&!options.includes(current)){
        const opt=new Option(current+' 条 / 页',String(current));opt.dataset.custom='1';
        select.add(opt,select.options.length-1);
      }
      select.value=String(current);
    }
    const save=n=>{current=n;sync();change(n);};
    select.onchange=()=>{
      if(select.value!=='custom')return save(Number(select.value));
      sync();
      const dialog=popup('自定义每页条数',
        '<form class="sizeForm"><label>每页显示条数<input required type="number" inputmode="numeric" min="1" step="1"></label><button class="primary">应用</button></form>');
      const field=dialog.querySelector('input');
      field.max=max;field.value=current||10;
      if(max===150)field.parentNode.prepend('1–150 · ');
      field.focus();field.select();
      dialog.querySelector('form').onsubmit=e=>{e.preventDefault();save(Number(field.value));dialog.close();};
    };
    sync();
  }
  const defaults={0:'once',60:'minutely',3600:'hourly',86400:'daily',604800:'weekly'};
  function edit(job,api,completed){
    const rotation=!!job.rotation_id;
    const dialog=popup('编辑任务 #'+job.id,
      '<form class="editForm"><p class="toolHint"></p>'+
      '<label>收件人<input id="editTarget" required maxlength="120" placeholder="完整昵称、备注或群聊全名"></label>'+
      '<button type="button" id="releaseBinding" hidden>解除标题绑定并更换收件人</button>'+
      '<label>@ 群成员<input id="editMention" maxlength="100" placeholder="选填，使用完整群昵称"></label>'+
      '<label>消息内容<input id="editMessage" required maxlength="1000"></label>'+
      '<label>重复规则<select id="editRepeat"><option value="once">仅一次</option><option value="minutely">每分钟</option><option value="hourly">每小时</option><option value="daily">每天</option><option value="weekly">每周</option><option value="monthly">每月</option><option value="cron">Cron 表达式</option></select></label>'+
      '<label>下次发送 · 北京时间<input id="editWhen" type="datetime-local"></label>'+
      '<div hidden class="editCronBlock"><label>分　时　日　月　周<input id="editCron" maxlength="100"></label><div class="editCronTip"></div></div>'+
      '<div class="editResult" role="status" hidden></div><button class="primary" id="editSave">预览修改</button></form>');
    const q=s=>dialog.querySelector(s),form=q('form'),repeat=q('#editRepeat'),when=q('#editWhen'),cron=q('#editCron');
    const target=q('#editTarget'),mention=q('#editMention'),message=q('#editMessage'),status=q('.editResult'),save=q('#editSave');
    q('p').textContent=rotation?'只修改本组这一项，群聊、间隔及其他成员的安排不变。':
      (job.status==='pending'?'保存前原计划仍有效。':'确认保存后，这条记录将重新进入待发送队列。')+'按完整名称核对，保存时不会发送。';
    target.value=job.target;mention.value=job.mention;message.value=job.message;
    let bound=job.title_key||'',pending=null,firstDue='';
    target.readOnly=rotation||!!bound;
    const unlock=q('#releaseBinding');unlock.hidden=!bound||rotation;
    unlock.onclick=()=>{bound='';target.readOnly=false;target.value='';unlock.hidden=true;target.focus();update();};
    mention.required=rotation;
    repeat.value=rotation?'once':job.cron?'cron':defaults[job.repeat_seconds]||'once';
    if(rotation){repeat.disabled=true;repeat.options[0].textContent=job.repeat_seconds?'每 '+job.repeat_seconds/604800+' 周轮换':'轮换一次';}
    const now=new Date(Date.now()+8*3600000).toISOString().slice(0,16);
    when.value=job.due.replace(' ','T')>now?job.due.replace(' ','T'):'';
    cron.value=job.cron||'0 9 * * 1-5';
    const sync=cronHelp(cron,q('.editCronTip'));
    function update(){
      const use=repeat.value==='cron';
      when.parentNode.hidden=use;when.required=!use;q('.editCronBlock').hidden=!use;cron.required=use;
      save.textContent='预览修改';pending=null;status.hidden=true;sync();
    }
    form.oninput=update;form.onchange=update;update();
    function read(){return {id:job.id,version:job.version,target:target.value.trim(),mention:mention.value.trim(),
      message:message.value.trim(),time:when.value.replace('T',' '),repeat:repeat.value,cron:cron.value.trim(),
      titleKey:bound,unbind:!!job.title_key&&!bound};}
    form.onsubmit=async e=>{
      e.preventDefault();if(save.disabled)return;
      const input=read(),signature=JSON.stringify(input);
      save.disabled=true;
      const frozen=pending===signature;
      try{
        if(!frozen){
          if(!input.target||!input.message||/[\r\n]/.test(input.message))throw Error('请填写收件人和单行正文。');
          const result=await api('preview',input);
          if(JSON.stringify(read())!==signature||!dialog.open)return;
          const times=result.preview||result;
          firstDue=times[0].slice(0,16);
          status.textContent='保存后将按此计划发送给「'+input.target+'」'+(input.mention?' @'+input.mention:'')+'\n'+
            times.slice(0,3).join('\n')+(rotation&&job.repeat_seconds?'\n继续原轮换周期':'');
          status.classList.remove('bad');status.hidden=false;
          pending=signature;save.textContent='确认保存修改';
        }else{
          Array.from(form.elements).forEach(el=>el.disabled=true);
          q('.toolClose').disabled=true;dialog.oncancel=ev=>ev.preventDefault();
          await api('edit',{...input,confirmed:true,firstDue});
          dialog.close();await completed();
        }
      }catch(err){
        pending=null;status.textContent=err.message;status.classList.add('bad');status.hidden=false;
        save.textContent='重新预览';
      }finally{
        if(frozen){
          Array.from(form.elements).forEach(el=>el.disabled=false);
          repeat.disabled=rotation;q('.toolClose').disabled=false;dialog.oncancel=null;
        }
        save.disabled=false;
        if(dialog.open)save.scrollIntoView({block:'nearest'});
      }
    };
  }
  function removal(job){
    const impact=job.status==='pending'?'删除后这项计划将停止执行。':'仅删除本地记录，无法撤回已发出的微信。';
    return '删除任务 #'+job.id+'「'+job.target+'」？\n'+job.due+'\n'+impact+
      (job.rotation_id?'其他轮换成员不受影响。':'')+'此操作不可撤销。';
  }
  return {edit,removal,cronHelp,pageSizes};
})();
