'use strict';
const ALLOW_PLAIN_CREATION=true;
const byId=id=>document.getElementById(id);
const scriptURL=document.currentScript.src;
const form=byId('new'), selector=byId('tasks'), detail=byId('detail');
let goalTeam, syncTeamReview, teamProfile, syncConsentRecipient, savedDefaults=null, routerEnabled=false, outerMounted=false, deferExecutionRefresh=false, teamDefaultsLoaded=false, teamDefaultsError=false, useSystemDefaultFallback=false, formVersion=0;
let selected=new URLSearchParams(location.search).get('task')||'', csrf='', creation='', busy=false;
const node=(tag,text)=>Object.assign(document.createElement(tag),{textContent:text});
const notice=text=>{byId('notice').textContent=text;};
async function request(path,body){
  const send=()=>{
    const options=body?{method:'POST',headers:{'Content-Type':'application/json','X-Odyssey-CSRF':csrf},body:JSON.stringify(body),credentials:'same-origin'}:{cache:'no-store',credentials:'same-origin'};
    return fetch(path,options);
  };
  let response=await send();
  if(response.status===403 && path!=='/api/session'){
    const sRes=await fetch('/api/session',{cache:'no-store',credentials:'same-origin'});
    if(sRes.ok){
      let sData=null;
      try{sData=await sRes.json();}catch{}
      if(sData?.csrf){
        csrf=sData.csrf;
        response=await send();
      }
    }
  }
  let data=null, parseFailed=false;
  try{data=await response.json();}catch{parseFailed=true;}
  if(!response.ok)throw new Error(data?.error||'请求结果未确认');
  const cleanPath=String(path||'').split('?',1)[0];
  const allowArray=cleanPath==='/api/outer/calls'||cleanPath==='/api/outer-canary/calls';
  if(parseFailed||!data||typeof data!=='object'||(!allowArray&&Array.isArray(data)))throw new Error('响应未完整送达，操作结果待核对，请重试或刷新核对。');
  return data;
}
function button(label,handler){
  const element=node('button',label);
  element.onclick=async()=>{if(busy)return;busy=true;element.disabled=true;try{await handler();await refresh();}catch(error){notice(error.message);}finally{busy=false;element.disabled=false;}};
  return element;
}
function render(task,tasks){
  detail.replaceChildren();
  if(!task){detail.append(node('p',selected?'指定工单不可用，不会改开其他工单。':'还没有工单。'));return;}
  const base='/api/tasks/'+encodeURIComponent(task.id);
  detail.append(node('h3',task.name),node('p',task.id+' · v'+task.version+' · '+task.status_label),
    node('p',task.goal),node('p','完成标准：'+(task.acceptance||'待方案定义')));
  const researchURL='http://127.0.0.1:8767/research/'+encodeURIComponent(task.id);
  if((task.inbox_notes||[]).some(note=>note.body==='AFR 研究入口 '+researchURL)){
    const research=node('a','打开本单知识库研究');research.href=researchURL;detail.append(research);
  }
  if(task.goal_execution?.outer){
    const link=node('a','查看本工单的外层模型调用');
    link.href='?task='+encodeURIComponent(task.id)+'&goal='+encodeURIComponent(task.id)+'#outer-history';
    detail.append(link);
  }
  if(task.role_routes)detail.append(node('p','本版实际模型：'+['plan','execute','review'].map(role=>task.role_routes[role]?.model||'未固定').join(' → ')));
  if(task.plan){
    detail.append(node('h3','当前方案'),node('p',task.plan.summary),node('p','范围：'+task.plan.scope));
    const steps=node('ol','');
    for(const step of task.plan.steps)steps.append(node('li',step.title+'：'+step.objective+'；验收：'+step.verification));
    detail.append(steps);
  }
  for(const card of task.cards.filter(item=>item.state==='open')){
    detail.append(node('h3',card.title),node('p',card.text));
    if(task.observation_stale||task.paused||task.revision_pending)continue;
    card.options.forEach((label,choice)=>detail.append(button(label,async()=>{
      if(!confirm('对当前方案选择：'+label+'？'))return;
      await request(base+'/answer',{card:card.id,version:card.version,choice});notice('决定已送达，等待续办。');
    })));
  }
  if(!task.goal_execution?.outer){
  detail.append(node('h3','跨端接续'),node('p','来源：'+(task.source==='feishu'?'本人飞书私聊':'看板')));
  for(const note of task.inbox_notes)detail.append(node('p',note.at+' · '+(note.source==='board'?'看板':'本人飞书')+' · '+note.body));
  detail.append(button('补充资料或纠正归属',async()=>{
    const {editIntake}=await import('./intake_dialog.js');
    editIntake(task,tasks,request,refresh);
  }));
  detail.append(node('p','投递状态：'+({sent:'已送达',pending:'待投递',unknown:'结果未知'}[task.handoff_state]||'尚未请求')),
    button('转到本人飞书',async()=>{if(confirm('向已连接的本人私聊发送接续卡？不含文件。')){await request(base+'/handoff',{request_id:crypto.randomUUID()});notice('已登记切换请求，需要飞书桥在线。');}}));
  if(['created','paused','blocked'].includes(task.status))detail.append(button('开始或继续',async()=>{
    if(!confirm('按现有执行预算派发此任务？'))return;
    const result=await request(base+'/resume',{request_id:crypto.randomUUID()});notice(result.dispatch_error||'已请求继续。');
  }));
  if(['queued','planning','executing','reviewing','awaiting_approval'].includes(task.status))detail.append(button('暂停此任务',async()=>{
    if(confirm('暂停这张工单？')){await request(base+'/pause',{});notice('已请求暂停，请核对实际状态。');}
  }));
  }
  detail.append(node('h3','成果与验收'),node('p',task.review?.summary||'尚无验收结论'));
  for(const path of task.artifacts){const link=node('a',path);link.href=base+'/artifact?path='+encodeURIComponent(path)+'&version='+task.version;detail.append(link,node('br',''));}
  if(task.events?.length){
    detail.append(node('h3','工单时间线'));
    const list=node('ol','');
    for(const event of [...task.events].sort((a,b)=>a.at.localeCompare(b.at))){
      list.append(node('li',new Date(event.at).toLocaleString('zh-CN')+' · '+event.title));
    }
    detail.append(list);
  }
}
async function refresh(){
  const current=selected;
  try{
    const state=await request('/api/tasks'+(current?'?task='+encodeURIComponent(current):''));
    if(current!==selected)return;
    byId('connection').textContent=state.capability.message;
    if(!selected&&state.tasks.length)selected=state.tasks[0].id;
    selector.replaceChildren(...state.tasks.map(task=>new Option(task.name+' · '+task.status_label,task.id)));
    selector.value=selected;render(state.tasks.find(task=>task.id===selected),state.tasks);
    syncRegular(state,true);
  }catch(error){if(current===selected){byId('connection').textContent='状态待核对：'+error.message;detail.replaceChildren();syncRegular(null,false);}}
}
selector.onchange=()=>{
  selected=selector.value;
  detail.replaceChildren(node('p','正在读取所选工单…'));
  history.replaceState(null,'','?task='+encodeURIComponent(selected));
  refresh();
};
let frozenCreation=null;
function syncTeamFallbackUI(){
  const box=byId('router-team-fallback');
  if (!box) return;
  const isOuter=routerEnabled && form.elements.workflow?.checked && !form.elements.workflow?.disabled;
  box.hidden=!(isOuter && teamDefaultsError && !teamProfile?.isDirty() && !frozenCreation);
}
function clearFrozenAndResetFallback(){
  const hadFrozen=Boolean(frozenCreation);
  creation='';
  frozenCreation=null;
  if(hadFrozen && !teamDefaultsError && useSystemDefaultFallback){
    useSystemDefaultFallback=false;
    const cb=byId('router-use-system-default');
    if(cb)cb.checked=false;
    const consent=byId('router-consent');
    if(consent)consent.checked=false;
  }
}
form.oninput=event=>{formVersion+=1;if(event.target?.id!=='router-consent')clearFrozenAndResetFallback();syncConsentRecipient?.();syncTeamFallbackUI();};
form.addEventListener('change',event=>{formVersion+=1;if(event.target?.id!=='router-consent')clearFrozenAndResetFallback();syncConsentRecipient?.();syncTeamFallbackUI();});
form.addEventListener('reset',()=>setTimeout(()=>{formVersion+=1;creation='';frozenCreation=null;useSystemDefaultFallback=false;const cb=byId('router-use-system-default');if(cb)cb.checked=false;teamProfile?.apply(savedDefaults);syncConsentRecipient?.();syncTeamFallbackUI();},0));
byId('router-use-system-default')?.addEventListener('change',event=>{
  useSystemDefaultFallback=Boolean(event.target.checked);
  const consent=byId('router-consent');
  if (consent) consent.checked=false;
  syncConsentRecipient?.();
  notice(useSystemDefaultFallback ? '本单已切换为系统 Codex 默认分工，请重新核对资料接收方并勾选发送许可后再登记。' : '');
});
byId('router-retry-team-sync')?.addEventListener('click',async()=>{
  if (!teamProfile) return;
  const btn=byId('router-retry-team-sync');
  if (btn) btn.disabled=true;
  const wasFallback=useSystemDefaultFallback;
  notice('正在重新同步本机默认小队…');
  try{
    const loaded=await teamProfile.reload();
    if (loaded) {
      teamDefaultsLoaded=true;
      teamDefaultsError=false;
      if (frozenCreation) {
        syncConsentRecipient?.();
        syncTeamFallbackUI();
        notice('已同步最新本机默认小队（将用于下一张新工单）；当前未确认请求的原分工、接收方与请求编号已保留。');
      } else {
        useSystemDefaultFallback=false;
        const cb=byId('router-use-system-default');
        if (cb) cb.checked=false;
        if (wasFallback) {
          const consent=byId('router-consent');
          if (consent) consent.checked=false;
        }
        syncConsentRecipient?.();
        syncTeamFallbackUI();
        notice(wasFallback ? '已重新同步本机默认小队，请重新核对资料接收方并勾选发送许可后再登记。' : '已重新同步本机默认小队配置。');
      }
    } else {
      teamDefaultsError=true;
      syncTeamFallbackUI();
      notice('仍未读取到本机默认小队，可稍后重试，或勾选「本单使用系统 Codex 默认分工」后登记。');
    }
  }finally{
    if (btn) btn.disabled=false;
  }
});
form.onsubmit=async event=>{
  event.preventDefault();if(busy)return;busy=true;
  try{
    let body;
    if (frozenCreation) {
      const consent=byId('router-consent');
      if (consent && !consent.disabled && !consent.checked) {
        notice('登记前请确认是否同意发送本单填写的文字。');
        consent.focus();
        return;
      }
      body=frozenCreation;
    } else {
      const submitVersion=formVersion;
      const isOuter=routerEnabled && form.elements.workflow?.checked && !form.elements.workflow?.disabled;
      const explicitSystemDefault=Boolean(useSystemDefaultFallback && !teamProfile?.isDirty());
      if (isOuter && teamProfile && !teamProfile.isDirty() && !explicitSystemDefault) {
        let beforeDigest='invalid';
        try { beforeDigest=JSON.stringify(teamProfile.choices()); } catch {}
        const wasLoaded=teamDefaultsLoaded;
        const loaded=await teamProfile.reload();
        if (formVersion!==submitVersion) {
          notice('同步默认小队期间表单内容有变化，已保留草稿，请核对后重新提交。');
          return;
        }
        if (!loaded) {
          teamDefaultsError=true;
          syncTeamFallbackUI();
          notice('暂未读取到本机默认小队配置，请点击「重新同步默认小队」，或勾选「本单使用系统 Codex 默认分工」确认后再登记。');
          return;
        }
        teamDefaultsLoaded=true;
        teamDefaultsError=false;
        syncConsentRecipient?.();
        syncTeamFallbackUI();
        const afterDigest=JSON.stringify(teamProfile.choices());
        if (wasLoaded && beforeDigest!==afterDigest) {
          notice('本机默认小队已在其他窗口更新，请核对最新分工后再提交。');
          return;
        }
      }
      body=Object.fromEntries(new FormData(form));
      if (routerEnabled && body.workflow==='outer') {
        const choices=explicitSystemDefault ? null : teamProfile?.choices();
        syncConsentRecipient?.();
        const consent=byId('router-consent');
        if (!consent.checked) {
          notice('登记前请确认是否同意发送本单填写的文字。');
          consent.focus();
          return;
        }
        body.allow_model_input=true;
        if (choices) body.team_roles=choices;
        if (Object.values(choices || {}).some(choice=>choice.runtime==='antigravity-cli')) body.allow_antigravity_input=true;
      }
      if(body.workflow!=='outer' || !body.team_review_mode)delete body.team_review_mode;
      body.name=body.name.trim() || Array.from(body.goal.trim()).slice(0,80).join('');
      body.request_id=creation||=crypto.randomUUID();
      if (body.workflow==='outer') {
        frozenCreation=JSON.parse(JSON.stringify(body));
        syncTeamFallbackUI();
      }
    }
    const postFormVersion=formVersion;
    const result=await request('/api/tasks',body);
    if(body.workflow==='outer' && (!result.ticket_id && !result.event_id)){
      throw new Error('登记回执缺少工单或事件编号，原请求编号已保留，请重试或刷新核对。');
    }
    if(body.workflow!=='outer' && !result.task?.id){
      throw new Error('登记回执缺少工单编号，原请求编号已保留，请重试或刷新核对。');
    }
    if(frozenCreation?.request_id===body.request_id){creation='';frozenCreation=null;}
    if(formVersion!==postFormVersion){
      const doneId=result.ticket_id || result.event_id || result.task?.id || '';
      notice('上一条工单已登记（'+doneId+'），您正在编辑的新草稿已保留。');
      await refresh();
      return;
    }
    if(result.workflow==='outer' && goalTeam){
      creation='';frozenCreation=null;useSystemDefaultFallback=false;const cb=byId('router-use-system-default');if(cb)cb.checked=false;form.reset();syncGoalMode();form.hidden=true;goalTeam.register(result);
      return;
    }
    if(result.workflow==='outer'){
      creation='';frozenCreation=null;useSystemDefaultFallback=false;
      const target=new URL('/workbench',location.origin);
      if(result.ticket_id)target.searchParams.set('goal',result.ticket_id);
      else target.searchParams.set('outer_event',result.event_id);
      location.assign(target);
      return;
    }
    selected=result.task.id;
    history.replaceState(null,'','?task='+encodeURIComponent(selected));creation='';frozenCreation=null;form.reset();
    notice(result.dispatch_error||'已登记。');await refresh();
  }catch(error){notice(error.message);}finally{busy=false;}
};
let currentRegular=[];
function syncRegular(data,fresh){
  if(!goalTeam)return;
  if(data)currentRegular=data.tasks;
  const projected=currentRegular.map(task=>{
    const card=task.cards?.find(item=>item.state==='open');
    const station=!fresh || task.observation_stale || task.runs?.some(row=>row.state==='unknown')?'unknown':
      task.paused || ['paused','rejected'].includes(task.status)?'dock':
      card?'decision':task.status==='completed'?'delivery':
      ['created','queued','planning','executing','reviewing','stopping'].includes(task.status)?'flight':'unknown';
    return {...task,station,reason:card?.title || task.error};
  });
  goalTeam.setRegular(projected,fresh);
}
function syncGoalMode(){
  if(!goalTeam)return;
  const marked=form.elements.workflow.checked && !form.elements.workflow.disabled;
  syncTeamReview?.(marked);
  teamProfile?.show(marked && routerEnabled);
  const consent=byId('router-consent');
  const showConsent=marked && routerEnabled;
  byId('router-consent-field').hidden=!showConsent;
  consent.disabled=!showConsent;
  consent.required=showConsent;
  if (!showConsent) consent.checked=false;
  byId('goal-entry-message').hidden=!marked;
  byId('create-task-submit').textContent=marked?'登记目标':'登记任务';
  syncTeamFallbackUI();
}
form.elements.workflow.addEventListener('change',syncGoalMode);
async function renewSession(){csrf=(await request('/api/session')).csrf;}
async function renderDegradedGoalView(outer){
  const host=byId('goal-team');
  if(!host)return;
  host.hidden=false;
  host.replaceChildren();
  const section=document.createElement('section');
  section.id='goal-degraded-view';
  const head=node('h2','团队工单降级视图');
  const tip=node('p','完整团队界面脚本暂时未能加载，已切换为独立只读降级视图以保障查单与交付核对。');
  const actions=document.createElement('p');
  const retry=node('button','重新加载完整工作台');
  retry.type='button';
  retry.onclick=()=>location.reload();
  const homeLink=node('a','返回工作台首页');
  homeLink.href='/#tasks';
  actions.append(retry,document.createTextNode(' '),homeLink);
  if(!ALLOW_PLAIN_CREATION){
    const plainLink=node('a','新建普通工单（返回主工作台）');
    plainLink.href='/?new=plain#tasks';
    actions.append(document.createTextNode(' '),plainLink);
  }
  section.append(head,tip,actions);
  const params=new URLSearchParams(location.search);
  const goalId=params.get('goal') || '';
  const eventId=params.get('outer_event') || '';
  const station=params.get('station') || '';
  const drafts=Array.isArray(outer?.drafts) ? outer.drafts : [];
  const sameBlindCandidate=(review,cand)=>Boolean(review && cand && review.candidate===cand.assignment && review.artifact_sha256===cand.artifact_sha256);
  const blindRequired=(r,cand)=>sameBlindCandidate(r.blind_review,cand) ||
    Boolean(r.acceptance_contract?.criteria?.some(item=>item.required && item.verifier_id==='blind-projection')) ||
    Boolean(r.blind_review) || Boolean(r.blind_status);
  const currentBlindStatus=(r,cand)=>r.execution
    ? (sameBlindCandidate(r.blind_review,cand) && r.blind_review.current!==false && r.blind_review.status)
    : r.blind_status;
  const blindLocked=(r,cand)=>currentBlindStatus(r,cand)==='locked';
  const isProtectedBlindCandidate=(r,cand)=>{
    if(!blindRequired(r,cand)) return false;
    if(r.execution?.status==='completed') return false;
    return !blindLocked(r,cand);
  };
  if(goalId){
    let row=drafts.find(item=>item?.id===goalId) || null;
    try{row=await request('/api/outer/get',{ticket_id:goalId});}catch{}
    if(row){
      const title=row.title || row.name || row.goal_contract?.goal_statement || row.summary || goalId;
      section.append(node('h3',title),node('p','工单号：'+row.id+' · 状态：'+(row.status || '待核对')));
      if(row.summary)section.append(node('p',row.summary));
      const progressText=row.journey?.instruction || row.journey?.reason;
      if(progressText)section.append(node('p','当前进展：'+progressText));
      if(row.journey?.next)section.append(node('p','下一步：'+row.journey.next));
      const currentCandidates=[];
      const seenKeys=new Set();
      const addCandidate=cand=>{
        if(!cand || typeof cand!=='object') return;
        const key=(cand.assignment || '')+'|'+(cand.artifact_sha256 || '');
        if(key!=='|' && seenKeys.has(key)) return;
        if(key!=='|') seenKeys.add(key);
        currentCandidates.push(cand);
      };
      for(const cand of (row.execution?.goal_execution?.artifact_reviews || [])) addCandidate(cand);
      if(row.execution?.goal_delivery) addCandidate(row.execution.goal_delivery);
      const canReadPrior=!blindRequired(row,null) || row.execution?.status==='completed';
      if(canReadPrior){
        for(const cand of (row.prior_deliveries || [])) addCandidate(cand);
      }
      for(const cand of currentCandidates){
        const seq=cand?.sequence!=null ? ('交付 v'+cand.sequence) : '交付候选';
        if(isProtectedBlindCandidate(row,cand)){
          section.append(node('p',seq+'：当前处于盲评锁票前保护状态，已隐藏原始文件与归档摘要；请重新加载完整工作台完成匿名对照并锁票后再查看。'));
          continue;
        }
        const fileEntries=Object.entries(cand?.files || {});
        if(fileEntries.length){
          for(const [fpath,sha] of fileEntries){
            section.append(node('p',seq+' 文件：'+fpath+(typeof sha==='string'?'（摘要 '+sha.slice(0,16)+'）':'')));
          }
        }else if(cand?.artifact_sha256){
          section.append(node('p',seq+' 归档摘要：'+String(cand.artifact_sha256).slice(0,16)));
        }
      }
    }else{
      section.append(node('p','未找到指定团队工单：'+goalId));
    }
    const ledgerLink=node('a','查看全部团队工单');
    ledgerLink.href='/workbench';
    section.append(ledgerLink);
  }else if(eventId){
    let receipt=null;
    try{receipt=await request('/api/outer/event',{event_id:eventId});}catch{}
    if(receipt){
      section.append(node('h3','收件回执 '+eventId),node('p','状态：'+(receipt.state || '处理中')));
      if(receipt.ticket_id){
        const openLink=node('a','打开已关联工单 '+receipt.ticket_id);
        openLink.href='?goal='+encodeURIComponent(receipt.ticket_id);
        section.append(openLink);
      }
    }else{
      section.append(node('p','暂无法读取收件回执：'+eventId));
    }
  }else{
    const listTitle=node('h3',station ? ('团队工单（筛选：'+station+'）') : '团队工单列表');
    section.append(listTitle);
    const degradedStation=item=>{
      if(item?.needs_model_consent===true && !['PAUSED','STOPPED'].includes(item?.status)) return 'decision';
      return item?.journey?.station || '';
    };
    const filtered=station ? drafts.filter(item=>degradedStation(item)===station) : drafts;
    if(station){
      const clearLink=node('a','清除筛选 · 查看全部团队工单');
      clearLink.href=location.pathname || '/workbench';
      section.append(clearLink);
    }
    if(!filtered.length){
      section.append(node('p','当前没有可展示的团队工单。'));
    }else{
      const ul=document.createElement('ul');
      for(const item of filtered){
        const li=document.createElement('li');
        const link=node('a',(item.title || item.name || item.summary || item.id)+' · '+(item.status || ''));
        link.href='?goal='+encodeURIComponent(item.id);
        li.append(link);
        ul.append(li);
      }
      section.append(ul);
    }
  }
  host.append(section);
  const workflowEl=form?.elements?.workflow;
  if(workflowEl){workflowEl.checked=false;workflowEl.disabled=true;}
  const optIn=byId('outer-opt-in');if(optIn)optIn.hidden=true;
  const consentField=byId('router-consent-field');if(consentField)consentField.hidden=true;
  const consent=byId('router-consent');if(consent){consent.checked=false;consent.disabled=true;consent.required=false;}
  const goalMsg=byId('goal-entry-message');if(goalMsg)goalMsg.hidden=true;
  const fallbackBox=byId('router-team-fallback');if(fallbackBox)fallbackBox.hidden=true;
  const submitBtn=byId('create-task-submit');if(submitBtn)submitBtn.textContent='登记任务';
  const executionBox=byId('execution');
  const launch=byId('launch');
  const isDeepLink=Boolean(goalId || eventId);
  const canCreatePlain=ALLOW_PLAIN_CREATION && outer?.workbench_entry!==false;
  if(isDeepLink && !params.has('task')){
    deferExecutionRefresh=true;
    if(executionBox){
      executionBox.hidden=false;
      executionBox.open=false;
      executionBox.ontoggle=()=>{if(executionBox.open && deferExecutionRefresh){deferExecutionRefresh=false;refresh();}};
    }
  }else{
    deferExecutionRefresh=false;
    if(canCreatePlain && executionBox){executionBox.hidden=false;executionBox.open=true;}
  }
  if(canCreatePlain){
    if(launch){
      launch.hidden=false;
      launch.textContent='＋ 新建普通工单';
      launch.onclick=()=>{form.hidden=false;form.elements?.goal?.focus?.();};
    }
    form.hidden=isDeepLink;
    if(!form.hidden && params.has('new'))form.elements?.goal?.focus?.();
    notice('完整团队脚本暂不可用，已以独立降级视图展示团队工单；普通工单仍可正常新建与查看。');
  }else{
    if(launch)launch.hidden=true;
    form.hidden=true;
    notice(ALLOW_PLAIN_CREATION
      ? '完整团队脚本暂不可用，已以独立降级视图展示团队工单；当前入口未开放建单。'
      : '完整团队脚本暂不可用，已以独立降级视图展示团队工单；如需新建普通工单请返回主工作台。');
  }
}
async function start(){try{await renewSession();
  const outer=outerMounted ? null : await request('/api/outer');
  if(outer?.enabled && (outer.goal_team_enabled || outer.drafts?.some(row=>row.approval_terms?.execution_profile))){
    let goalTeamMod, outerMod;
    try{
      [goalTeamMod,outerMod]=await Promise.all([import('./goal_team.js'),import('./outer.js')]);
    }catch{
      routerEnabled=false;
      await renderDegradedGoalView(outer);
      if(!deferExecutionRefresh) await refresh();
      return;
    }
    deferExecutionRefresh=false;
    const {mountGoalTeam,mountTeamReviewControl,mountTeamProfileControl,teamUsesAntigravity,teamRecipient}=goalTeamMod;
    const {callHistory}=outerMod;
    const sheet=node('link','');sheet.rel='stylesheet';sheet.href=new URL('goal_team.css',scriptURL);document.head.append(sheet);
    goalTeam=mountGoalTeam(byId('goal-team'),{
      request,renewSession,initial:outer,callHistory,
      regularOpen:async id=>{selected=id;await refresh();detail.scrollIntoView({block:'start'});},
      regularVisibility:visible=>{byId('execution').hidden=!visible;byId('execution').open=visible;},
    });
    const launch=byId('launch');launch.hidden=!ALLOW_PLAIN_CREATION;launch.textContent='＋ 新建工单';
    launch.onclick=()=>{form.hidden=false;form.elements.goal.focus();};
    form.hidden=true;
    byId('execution').hidden=true;
    const enabled=outer.workbench_entry;
    byId('outer-opt-in').hidden=!enabled;form.elements.workflow.disabled=!enabled;
    routerEnabled=enabled && outer.goal_team_enabled===true;
    form.elements.workflow.defaultChecked=routerEnabled;
    byId('outer-opt-in-label').textContent=routerEnabled?'由 Router 分派独立团队':'目标模式';
    if(routerEnabled) {
      syncTeamReview=mountTeamReviewControl(byId('outer-opt-in'));
      teamProfile=mountTeamProfileControl(byId('team-review-field'),()=>request('/api/outer/team-options').then(opts=>{
        teamDefaultsError=false;
        return opts;
      }).catch(err=>{
        if (!teamDefaultsLoaded) teamDefaultsError=true;
        syncTeamFallbackUI();
        throw err;
      }),{
        onLoaded:(opts)=>{
          teamDefaultsLoaded=Boolean(opts);
          if (opts) {
            teamDefaultsError=false;
            if (!frozenCreation) {
              const wasFallback=useSystemDefaultFallback;
              useSystemDefaultFallback=false;
              const cb=byId('router-use-system-default');
              if (cb) cb.checked=false;
              if (wasFallback && byId('router-consent')) byId('router-consent').checked=false;
            }
          }
          if (opts && (opts.saved_defaults_configured === true || opts.saved_defaults != null))
            savedDefaults=opts.saved_defaults ?? null;
          syncConsentRecipient?.();
          syncTeamFallbackUI();
        },
      });
      syncConsentRecipient=()=>{
        let google=false;
        if (frozenCreation) {
          google=teamUsesAntigravity(frozenCreation.team_roles);
        } else if (useSystemDefaultFallback && !teamProfile?.isDirty()) {
          google=false;
        } else {
          try { google=teamUsesAntigravity(teamProfile.choices()); } catch {}
        }
        const label=byId('router-consent-label');
        const title='允许把本单填写的名称、目标和完成标准发送给 '+teamRecipient(google);
        if (label && label.textContent!==title) {
          byId('router-consent').checked=false;
          label.textContent=title;
        }
      };
      teamProfile.load({force:true});
    }
    syncGoalMode();
    if(ALLOW_PLAIN_CREATION && new URLSearchParams(location.search).has('new'))launch.click();
    outerMounted=true;
  }else if(outer?.enabled){
    try{
      const {mountOuter}=await import('./outer.js');
      if(ALLOW_PLAIN_CREATION){
        form.hidden=!outer.workbench_entry;
        byId('outer-opt-in').hidden=!outer.workbench_entry;
      }
      mountOuter(request,notice,async id=>{selected=id;byId('execution').open=true;await refresh();detail.scrollIntoView();});outerMounted=true;
    }catch{
      routerEnabled=false;
      await renderDegradedGoalView(outer);
      if(!deferExecutionRefresh) await refresh();
      return;
    }
  }
  if(!outerMounted&&new URLSearchParams(location.search).has("new")){form.elements.goal.focus();}
  await refresh();}catch(error){notice(error.message);}}
byId('refresh').onclick=start;start();
setInterval(()=>{if(!busy&&!document.hidden&&csrf&&!deferExecutionRefresh)refresh();},5000);
