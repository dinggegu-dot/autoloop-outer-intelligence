import {test} from 'node:test';
import assert from 'node:assert/strict';
import {markdown,lifecycle,graph,stepState,modelFor} from './task_presentation.js';

test('目标工单登记后自动规划，阻塞时引导核对证据',async()=>{
 const {nextAction}=await import('./task_presentation.js');
 const task={workflow:'goal',cards:[],status:'created'};
 assert.match(nextAction(task),/自动开始规划/);
 assert.match(nextAction({...task,status:'blocked'}),/阻塞与已有证据/);
 assert.match(nextAction({...task,status:'completed'}),/已通过最终验收/);
});
const task={version:1,model:'gpt-6-astra',phase:'execute',status:'executing',step:0,paused:false,decisions:[{version:1,kind:'plan',approved:true}],plan:{steps:[{title:'<img onerror=x>',state:'running',objective:'目的',verification:'检查'}]}};
test('已登记与已派发不误称正在规划',async()=>{
 const {nextAction}=await import('./task_presentation.js');
 assert.match(nextAction({...task,status:'created'}),/尚未派发/);
 assert.match(nextAction({...task,status:'queued'}),/已排队/);
});
test('成果预览转义HTML与代码，不产生可执行标签或外部加载',()=>{
 const result=markdown('# 标题\n<script>alert(1)</script>\n![外部](https://example.test/x)\n```html\n<img src=x onerror=alert(1)>\n```');
 assert.ok(result.includes('<h2>标题</h2>'));assert.ok(!result.includes('<script>'));assert.ok(!result.includes('<img '));assert.ok(result.includes('&lt;script&gt;'));
});
test('Markdown表格与长文结构可阅读',()=>{const result=markdown('| 项目 | 状态 |\n| --- | --- |\n| A | 完成 |\n\n- **证据**\n> 原始记录');assert.ok(result.includes('<table>'));assert.ok(result.includes('<strong>证据</strong>'));assert.ok(result.includes('<blockquote>'));});
test('断线或暂停不呈现运行动画，图形步骤不会注入HTML',()=>{assert.equal(stepState({...task,observation_stale:true},0),'unknown');assert.equal(stepState({...task,paused:true},0),'blocked');assert.ok(!lifecycle({...task,observation_stale:true}).some(s=>s.state==='running'));assert.ok(!graph(task).includes('<img '));});
test('新角色配置覆盖旧通用模型且不会提前点亮交付',()=>{assert.equal(modelFor({...task,role_models:{execute:'gpt-6.1-terra'}},'execute'),'gpt-6.1-terra');assert.equal(lifecycle(task).at(-1).state,'pending');assert.equal(lifecycle({...task,status:'completed'}).at(-1).state,'done');});
test('审批之前的实施步骤保持待开始，完成后执行入口指向存在的最后步骤',()=>{
 assert.equal(stepState({...task,status:'awaiting_approval',decisions:[]},0),'pending');
 const row=lifecycle({...task,phase:'review',step:1,status:'reviewing'})[3];assert.equal(row.anchor,'step-0');
});

test('审核阻塞不显示待开始，且提供审核续办提示',async()=>{
 const {nextAction}=await import('./task_presentation.js');
 const waiting={...task,phase:'review',status:'awaiting_approval',cards:[{state:'open'}]};
 assert.equal(lifecycle(waiting)[4].state,'blocked');
 assert.match(nextAction(waiting),/验收阻塞/);
});

test('DeepSeek角色显示引擎且部分用量不冒充完整',async()=>{
 const {roles,usageSummary}=await import('./task_presentation.js');
 const record={...task,calls:2,role_models:{plan:'gpt-6-astra',execute:'deepseek-dsh',review:'gpt-6-astra'},role_routes:{execute:{engine:'dsh',model:'deepseek-flash'}},usage_by_role:{execute:{input:20,output:10,reported_calls:[1,2],partial_calls:[2]}}};
 assert.match(roles(record),/DeepSeek · DSH/);assert.match(roles(record),/deepseek-flash/);
 assert.match(usageSummary(record),/已收到 2\/2/);assert.match(usageSummary(record),/1 次有缺项/);assert.match(usageSummary(record),/缺项未知/);assert.match(usageSummary(record),/费用未知/);
 assert.doesNotMatch(usageSummary({...record,status:'executing'}),/完整上报/);
 assert.match(usageSummary({...record,versions:[{version:1}]}),/^累计含历史版本/);
});

test('队列区分待我处理、等待系统与未知，核对优先于上次的完成态',async()=>{
 const {queueFor}=await import('./task_presentation.js');
 for(const status of ['created','blocked','paused','budget_exhausted'])assert.equal(queueFor({status}),'attention');
 for(const status of ['queued','planning','executing','reviewing','stopping'])assert.equal(queueFor({status}),'running');
 assert.equal(queueFor({status:'awaiting_approval',cards:[]}),'unknown');
 assert.equal(queueFor({status:'awaiting_approval',cards:[{state:'open'}]}),'attention');
 assert.equal(queueFor({status:'completed'}),'delivered');
 assert.equal(queueFor({status:'completed'},false),'unknown');
 assert.equal(queueFor({status:'completed',runs:[{state:'unknown'}]}),'unknown');
 assert.equal(queueFor({status:'paused',pending_resume:{}}),'running');
 assert.equal(queueFor({status:'completed',revision_pending:{state:'blocked_dispatch'}}),'attention');
});

test('原单只在有当前动作时进入等你拍板队列', async()=>{
 const {projectGoalRow}=await import('./goal_team.js');
 const row={id:'wb-same',workbench_name:'情感样例',status:'AUTHORIZED',journey:{station:'decision',label:'待人工签收',artifact_review:true}};
 const pending={assignment:'candidate-1',sequence:2,state:'pending'};
 const ticket={...row,execution:{status:'awaiting_artifact_review',goal_execution:{artifact_reviews:[pending]}}};
 assert.equal(projectGoalRow(ticket).anchor,'artifacts');
 assert.equal(projectGoalRow(ticket).label,'交付 v2 · 待签收');
 assert.equal(projectGoalRow({...ticket,execution:{...ticket.execution,observation_stale:true}}).station,'unknown');
 assert.equal(projectGoalRow({...row,journey:{station:'decision',label:'预算用完'}}).station,'unknown');
});

test('偏好、正在停止和交付的入口始终绑定同一工单', async()=>{
 const {projectGoalRow}=await import('./goal_team.js');
 const row={id:'wb-same',status:'AUTHORIZED'};
 const pref={id:'q-1',revision:1,prompt:'哪组样例更贴切？'};
 const pending=projectGoalRow({...row,execution_status:'awaiting_preference',pending_preference:pref,journey:{station:'decision'}});
 assert.deepEqual([pending.id,pending.station,pending.label,pending.reason],['wb-same','decision','待选样例',pref.prompt]);
 const stopping=projectGoalRow({...row,execution_status:'stopping',journey:{station:'dock'}});
 assert.deepEqual([stopping.id,stopping.station,stopping.label],['wb-same','flight','正在停止']);
 const approved=projectGoalRow({...row,status:'AWAITING_APPROVAL',journey:{station:'decision',approve:true}});
 assert.equal(approved.action,'查看本版授权');
 const delivery=projectGoalRow({...row,delivery_sequence:3,delivery_at:'2026-11-24T12:00:00Z',journey:{station:'delivery'}});
 assert.deepEqual([delivery.id,delivery.anchor,delivery.label,delivery.at],['wb-same','artifacts','v3 已交付','2026-11-24T12:00:00Z']);
});

test('第二步方向沿用同一张原单的待决定入口，旧样例卡文字保持兼容', async()=>{
 const {projectGoalRow}=await import('./goal_team.js');
 const row={id:'wb-handoff',status:'AUTHORIZED',journey:{station:'decision'}};
 const pending={id:'question',revision:1,step:1,prompt:'希望保留哪种表达？',draft_sha256:'draft',candidate_digest:'binding'};
 const view=projectGoalRow({...row,pending_preference:pending});
 assert.deepEqual([view.id,view.anchor,view.label,view.action,view.reason],
  [row.id,'decision','第 2 步待定方向','查看修改方向',pending.prompt]);
 assert.equal(projectGoalRow({...row,pending_preference:{...pending,step:0}}).label,'待选样例');
 assert.equal(projectGoalRow({...row,pending_preference:pending,observation_stale:true}).station,'unknown');
});

test('Router 第一步有实质取舍时在首页显示待定方向',async()=>{
 const {projectGoalRow}=await import('./goal_team.js');
 const id='wb-'+'a'.repeat(32);
 const row={id,status:'AUTHORIZED',ticket_team:{id},journey:{station:'decision'},
  pending_preference:{id:'first',step:0,requires_option:true,prompt:'核对样例后选择方向'}};
 const result=projectGoalRow(row);
 assert.equal(result.label,'第 1 步待定方向');
 assert.equal(result.anchor,'decision');
 assert.equal(result.routerTeam,true);
 assert.equal(projectGoalRow({...row,ticket_team:undefined,pending_preference:{...row.pending_preference,requires_option:false}}).label,'待选样例');
});
test('沿用现稿时提醒清空意见，改选可修改方向后允许保留输入', async()=>{
 const {preferenceDirectionConflict}=await import('./goal_team.js');
 assert.match(preferenceDirectionConflict({mode:'keep'},' 保留这句之外再补一句 '),/清空意见.*选择可修改的方向/);
 assert.equal(preferenceDirectionConflict({mode:'keep'},'  '),'');
 assert.equal(preferenceDirectionConflict({mode:'edit'},'仍然用这条意见'),'');
 assert.equal(preferenceDirectionConflict({id:'legacy'},'旧卡允许意见'),'');
});

test('团队审稿记录显示真实初稿与三份摘要，锁票前隐藏工作记录', async()=>{
 const {projectTeamHandoffs}=await import('./goal_team.js');
 const observations=[{path:'invite.html',excerpt:'旧版说明',issue:'待确认事项难以定位'}];
 const handoff={comparison:{summary:'采用右栏方案'},draft_review:{summary:'核对 invite.html 的标题',observations},
  instruction:{summary:'保留标题，改末行',retain:['标题'],verify:['末行']},draft_sha256:'draft'};
 const checked={before_sha256:'draft',artifact_sha256:'revised',passed:true,changed_files:['invite.html']};
 const assignments=[{id:'early'},{id:'middle',step:1,run:5,report:{team_handoff:handoff}},
  {id:'accepted',step:1,report:{handoff_verification:{verification:checked}}},
  {id:'rejected',step:1,report:{handoff_verification:{verification:{...checked,artifact_sha256:'rejected'}}}}];
 const row={execution:{goal_execution:{assignments,decisions:[{kind:'checkpoint_saved',assignment:'accepted'}]}}};
 assert.deepEqual(projectTeamHandoffs(row),[{id:'middle',step:'第 2 步',run:5,comparison:handoff.comparison.summary,
  review:handoff.draft_review.summary,instruction:handoff.instruction.summary,retain:['标题'],verify:['末行'],draft:'draft',
  observations,checked}]);
 assert.deepEqual(projectTeamHandoffs({...row,acceptance_contract:{criteria:[{required:true,verifier_id:'blind-projection'}]}}),[]);
 assert.deepEqual(projectTeamHandoffs({execution:{}}),[]);
});

test('普通表单仅在启用目标模式时开放团队审稿，切回时保留已选项', async()=>{
 const {mountTeamReviewControl}=await import('./goal_team.js');
 const previous=globalThis.document;
 const createElement=tag=>({tag,children:[],setAttribute(key,value){this[key]=value;},append(...nodes){this.children.push(...nodes);}});
 globalThis.document={createElement};
 try {
  const anchor={after(node){this.next=node;}};
  const sync=mountTeamReviewControl(anchor,'review_and_decide');
  const control=anchor.next, select=control.children[0];
  assert.deepEqual(select.children.map(option=>option.value),['','review','review_and_decide']);
  assert.equal(select.name,'team_review_mode');
  assert.equal(control.hidden,true);
  assert.equal(select.disabled,true);
  sync(true);
  assert.equal(control.hidden,false);
  assert.equal(select.disabled,false);
  assert.equal(select.value,'review_and_decide');
  assert.equal(control.children[1].hidden,false);
  select.value='review'; select.onchange();
  assert.equal(control.children[1].hidden,true);
  select.value='review_and_decide'; select.onchange();
  sync(false); sync(true);
  assert.equal(select.value,'review_and_decide');
 } finally { globalThis.document=previous; }
});

test('原单区分执行者返修、负责人复验与外层独立核验', async()=>{
 const {projectGoalRow}=await import('./goal_team.js');
 const row={id:'wb-same',journey:{station:'flight',label:'正在执行'}};
 const ticket=(repair,state='dispatched',status='executing')=>({...row,execution:{status,
  goal_execution:{assignments:[{state,inner_repairs:[{status:repair}]}]}}});
 const repairing=projectGoalRow(ticket('repairing'));
 assert.deepEqual([repairing.id,repairing.station,repairing.anchor,repairing.label],['wb-same','flight','progress','执行者正在返修']);
 assert.equal(projectGoalRow(ticket('rechecking')).label,'负责人正在复验新版');
 assert.equal(projectGoalRow(ticket('rechecking','cancelled')).label,'正在执行');
 assert.equal(projectGoalRow(ticket('passed','settled','reviewing')).label,'正在独立核验');
 const blind={criteria:[{required:true,verifier_id:'blind-projection'}]};
 assert.equal(projectGoalRow({...ticket('rechecking'),acceptance_contract:blind}).label,'正在执行');
});

test('首页按原单当前可用操作分流，优先处理仍在运行的旧版', async()=>{
 const {projectGoalRow}=await import('./goal_team.js');
 const row={id:'wb-projection',status:'AUTHORIZED',execution_status:'blocked',
  journey:{station:'decision',label:'协调后受阻',modify:true,next:'修改要求后重新核对批准版本。'}};
 assert.deepEqual([projectGoalRow(row).station,projectGoalRow(row).anchor],['decision','revisions']);
 const fixed=projectGoalRow(row,{allowFreeText:false});
 assert.deepEqual([fixed.station,fixed.anchor],['unknown','criteria']);
 assert.doesNotMatch(fixed.next,/修改要求/);
 const exhausted=projectGoalRow({...row,status:'VERIFICATION_GAP',journey:{...row.journey,modify:false,next:'已达到外层模型预算。'}});
 assert.equal(exhausted.next,'已达到外层模型预算。');
 assert.notEqual(exhausted.anchor,'revisions');
 const pause=projectGoalRow({...row,status:'AWAITING_APPROVAL',journey:{...row.journey,pause:true}});
 assert.deepEqual([pause.label,pause.anchor],['待暂停旧版','decision']);
});

test('协调、复验及隐藏的阶段采用同一份公开状态', async()=>{
 const {projectGoalRow}=await import('./goal_team.js');
 const row={id:'wb-coordination',status:'AUTHORIZED',execution_status:'reviewing',
  journey:{station:'flight',phase:'coordinate',label:'正在协调返工'}};
 assert.equal(projectGoalRow(row).label,'正在协调返工');
 assert.equal(projectGoalRow({...row,journey:{...row.journey,phase:null,label:'正在核对回执'}}).label,'正在核对回执');
 const hidden={...row,execution:{status:'executing',goal_execution:{assignments:[{state:'dispatched',inner_repairs:[{status:'repairing'}]}]}},
  journey:{station:'flight',label:'正在执行',inner_repair_status:null}};
 assert.equal(projectGoalRow(hidden).label,'正在执行');
});

test('待办先按已确认截止时间排序，再按等待起点和工单号排序', async()=>{
 const {sortQueue}=await import('./goal_team.js');
 const queue=[
  {id:'d',due:'',waitingSince:'2026-11-24T09:00:00Z'},
  {id:'b',due:'2026-11-25T10:00:00Z',waitingSince:'2026-11-24T10:00:00Z'},
  {id:'a',due:'2026-11-25T10:00:00Z',waitingSince:'2026-11-24T10:00:00Z'},
  {id:'c',due:'2026-11-26T10:00:00Z',waitingSince:'2026-11-24T08:00:00Z'},
 ];
 assert.deepEqual(sortQueue(queue,'decision').map(row=>row.id),['a','b','c','d']);
 assert.deepEqual(queue.map(row=>row.id),['d','b','a','c']);
});

class GoalElement {
  constructor(tag) {
   this.tag=tag; this.children=[]; this.dataset={}; this.value='';
   this.classList={add(){},toggle(){}};
  }
  get firstElementChild(){return this.children[0];}
  get childElementCount(){return this.children.length;}
  get isConnected(){return this.parent ? this.parent.isConnected : this.tag==='root';}
  append(...children){for(const child of children){child.parent=this;this.children.push(child);}}
  replaceChildren(...children){for(const child of this.children)child.parent=null;this.children=[];this.append(...children);}
  contains(node){return node===this || Boolean(node?.parent && this.contains(node.parent));}
  closest(){return null;}
  setAttribute(){}
  addEventListener(){}
  focus(){}
  showModal(){this.open=true;}
  close(){this.open=false;}
  querySelectorAll(selector){
   const matches=selector==='details[data-disclosure]' ? node=>node.tag==='details' && node.dataset.disclosure :
    selector==='[data-goal-write]' ? node=>Object.hasOwn(node.dataset,'goalWrite') :
    selector.startsWith('#') ? node=>node.id===selector.slice(1) :
    selector.startsWith('.') ? node=>node.className?.split(' ').includes(selector.slice(1)) : node=>node.tag===selector;
   return this.children.flatMap(node=>[...(matches(node)?[node]:[]),...node.querySelectorAll(selector)]);
  }
  querySelector(selector){return this.querySelectorAll(selector)[0];}
}
const flushGoalUI=()=>new Promise(resolve=>setImmediate(resolve));

test('初稿读取被明确拒绝后先撤下旧决定，普通故障保留重试',async t=>{
 const {mountGoalTeam}=await import('./goal_team.js');
 for(const status of [409,403,503]) await t.test(String(status),async t=>{
  const root=new GoalElement('root');
  const previous={window:globalThis.window,document:globalThis.document,location:globalThis.location,
   requestAnimationFrame:globalThis.requestAnimationFrame,fetch:globalThis.fetch};
  t.after(()=>Object.assign(globalThis,previous));
  Object.assign(globalThis,{
   window:{addEventListener(){}},
   document:{createElement:tag=>new GoalElement(tag),addEventListener(){}},
   location:{search:'?goal=wb-draft',hash:''},
   requestAnimationFrame:()=>{},
  });
  t.mock.method(globalThis,'setInterval',()=>0);
  const question={id:'first',revision:1,step:1,candidate_digest:'candidate-first',draft_sha256:'initial',
   options:[{id:'edit',label:'调整初稿'}]};
  let row={id:'wb-draft',revision:1,status:'AUTHORIZED',pending_preference:question,journey:{station:'decision'}};
  let reads=0, sessionRenewals=0, fileReads=0, readRejectedBody=false;
  let finishRefresh;
  const refreshed=new Promise(resolve=>{finishRefresh=resolve;});
  globalThis.fetch=async input=>{
   const params=new URL(input,'http://localhost').searchParams;
   if(!params.has('path')) return Response.json({files:[{path:'a.txt',kind:'text'},{path:'b.txt',kind:'text'}]});
   if(++fileReads===1) return Response.json({path:'a.txt',kind:'text',content:'封存原文'});
   return {
    status,ok:false,json:async()=>{readRejectedBody=true;return {error:'模拟读取错误'};},
   };
  };
  const team=mountGoalTeam(root,{
   initial:{drafts:[]},
   request:async path=>path==='/api/outer'?{drafts:[]}:(++reads===2?refreshed:row),
   renewSession:async()=>{sessionRenewals++;},
  });
  await flushGoalUI();
  const disclosure=root.querySelector('.goal-draft-disclosure');
  disclosure.open=true; disclosure.ontoggle();
  await flushGoalUI();
  assert.equal(root.querySelector('pre').textContent,'封存原文');
  const submit=root.querySelector('#goal-submit-preference');
  assert.ok(submit && !submit.disabled);
  const picker=root.querySelector('#goal-draft-file');
  picker.value='b.txt'; picker.onchange();
  await flushGoalUI();
  if(status===503){
   assert.equal(reads,1);
   assert.equal(root.querySelector('#goal-submit-preference'),submit);
   assert.ok(root.querySelectorAll('button').some(node=>node.textContent==='重试读取文件' && !node.hidden));
   assert.equal(readRejectedBody,true);
   return;
  }
  assert.equal(reads,2);
  assert.equal(sessionRenewals,status===403?1:0);
  assert.equal(readRejectedBody,false);
  assert.equal(root.querySelector('.goal-draft-preview'),undefined);
  assert.equal(root.querySelector('#goal-submit-preference'),undefined);
  assert.equal(root.querySelector('pre'),undefined);
  // 原单仍返回同一个已拒绝的绑定时也不能把旧决定放回来。
  row={...row,revision:2};
  finishRefresh(row);
  await flushGoalUI();
  assert.equal(root.querySelector('#goal-submit-preference'),undefined);
  row={...row,pending_preference:{...question,id:'second',candidate_digest:'candidate-second'}};
  await team.refresh();
  assert.ok(root.querySelector('#goal-submit-preference'));
 });
});

test('正式原单逐次确认自由文本，预算独立确认',async t=>{
 const {mountGoalTeam}=await import('./goal_team.js');
 const ticket={id:'wb-test',status:'AUTHORIZED',revision:5,goal_revision:3,acceptance_revision:2,
  allow_model_input:true,journey:{station:'decision'}};
 const fixed={...ticket,allow_model_input:undefined};
 const question={id:'first',revision:1,step:0,candidate_digest:'sample-digest',options:[{id:'edit',label:'修改'}]};
 async function mount(test,row,{panel='',formalModelInputConsent=true,failFirst=false,eventReceipt}={}) {
  const root=new GoalElement('root'), events=[];
  const previous={window:globalThis.window,document:globalThis.document,location:globalThis.location,
   history:globalThis.history,requestAnimationFrame:globalThis.requestAnimationFrame};
  test.after(()=>Object.assign(globalThis,previous));
  const location=new URL('http://localhost/?goal='+row.id);
  if(panel) location.searchParams.set('goal_panel',panel);
  if(eventReceipt) {
   location.searchParams.delete('goal');
   location.searchParams.set('outer_event','evt-selection');
  }
  Object.assign(globalThis,{
   window:{addEventListener(){}},
   document:{createElement:tag=>new GoalElement(tag),addEventListener(){}},
   location,history:{replaceState(){}},requestAnimationFrame:()=>{},
  });
  test.mock.method(globalThis,'setInterval',()=>0);
  const state={drafts:[row]};
  const team=mountGoalTeam(root,{initial:state,formalModelInputConsent,request:async(path,body)=>{
   if(path==='/api/outer') return state;
   if(path==='/api/outer/get') return row;
   if(path==='/api/outer/event' && eventReceipt) return eventReceipt;
   events.push({path,body:JSON.parse(JSON.stringify(body))});
   if(failFirst && events.length===1) throw new Error('暂不可用');
   return {};
  }});
  await team.refresh();
  const dialog=root.querySelector('dialog');
  const [cancel,confirm]=dialog.querySelectorAll('button');
  const control=id=>root.querySelector('#goal-'+id);
  const fill=(id,value)=>{const field=control(id);field.value=value;field.oninput();};
  return {root,team,events,dialog,cancel,confirm,control,fill};
 }
 await t.test('正式团队工单可回原工作台或团队工单簿',async t=>{
  const ui=await mount(t,{...ticket,ticket_team:{id:ticket.id}});
  const nav=ui.root.querySelector('.goal-nav-links');
  assert.ok(nav);
  assert.equal(ui.control('back').textContent,'← 返回团队工单簿');
  assert.equal(nav.querySelector('a').href,'/#tasks');
  assert.equal(nav.querySelector('a').textContent,'返回工单工作台');
  assert.equal(ui.events.length,0);
 });
 await t.test('已交付原单先呈现文件，文件校验值随归档摘要展开',async t=>{
  const row={...ticket,workbench_name:'展览预约表',journey:{station:'delivery',label:'已交付'},
   execution:{status:'completed',goal_delivery:{assignment:'test-file',sequence:1,
    artifact_sha256:'archive-digest',files:{'预约表.txt':'file-digest'}}}};
  const ui=await mount(t,row,{panel:'artifacts'});
  const ticketPage=ui.root.querySelector('.goal-ticket');
  assert.ok(ticketPage.children.indexOf(ui.control('section-artifacts'))<ticketPage.children.indexOf(ui.root.querySelector('.goal-now')));
  const section=ui.control('section-artifacts');
  const file=section.querySelector('.goal-file');
  const digest=section.querySelectorAll('details').find(node=>node.dataset.disclosure==='summary-test-file');
  assert.ok(section.children.indexOf(file)<section.children.indexOf(digest));
  assert.deepEqual(digest.querySelectorAll('code').map(node=>node.textContent),['archive-digest','file-digest']);
  assert.equal(ui.events.length,0);
 });
 await t.test('只选方向直接提交，空白不作为外发意见',async t=>{
  const ui=await mount(t,{...ticket,pending_preference:question});
  ui.control('option-edit').onchange();
  ui.fill('preference-text','  ');
  ui.control('submit-preference').onclick();
  await flushGoalUI();
  assert.equal(ui.dialog.open,undefined);
  assert.equal(ui.events.length,1);
  const [{path,body}]=ui.events;
  assert.equal(path,'/api/outer/answer_preference');
  assert.deepEqual(body.answer,{option_id:'edit',text:''});
  assert.equal(Object.hasOwn(body,'allow_model_input'),false);
 });
 await t.test('复杂单列出两种方案，只向当前问题提交负责人推荐的选项',async t=>{
  const proposal={...question,requires_option:true,decision_kind:'proposal_choice',
   recommended_option_id:'overview',options:[{id:'depth',label:'深度解读',text:'围绕一个主题展开'},
    {id:'overview',label:'全书导览',text:'先了解全书主题'}]};
  const ui=await mount(t,{...ticket,pending_preference:proposal,ticket_team:{id:ticket.id}});
  assert.equal(ui.root.querySelector('.goal-proposal-badge').textContent,'团队推荐');
  assert.equal(ui.root.querySelector('legend').textContent,'你想采用哪个方案？');
  ui.control('use-recommendation').onclick();
  await flushGoalUI();
  assert.equal(ui.events.length,1);
  assert.deepEqual(ui.events[0].body.answer,{option_id:'overview',text:''});
  assert.equal(ui.events[0].body.question_id,question.id);
  assert.equal(ui.events[0].body.candidate_digest,question.candidate_digest);
 });
 await t.test('等批准、等选方案或等签收时能直接在原单取消',async t=>{
  const states=[
   {status:'DRAFT',goal_revision:0,acceptance_revision:0,journey:{station:'flight',stop:true}},
   {status:'AWAITING_CLARIFICATION',acceptance_revision:0,journey:{station:'decision',stop:true}},
   {status:'AWAITING_APPROVAL',journey:{station:'decision',approve:true,stop:true}},
   {status:'AUTHORIZED',execution_status:'awaiting_preference',pending_preference:question,
    journey:{station:'decision',pause:true,stop:true}},
   {status:'AUTHORIZED',execution_status:'awaiting_artifact_review',
    journey:{station:'decision',artifact_review:true,stop:true}},
   {status:'AUTHORIZED',execution_status:'executing',journey:{station:'flight',stop:true}},
  ];
  for(const state of states){
   const ui=await mount(t,{...ticket,...state});
   const cancel=ui.control('stop');
   assert.equal(cancel.textContent,'取消工单');
   cancel.onclick(); assert.equal(ui.cancel.textContent,'保留工单'); ui.cancel.onclick();
   assert.deepEqual(ui.events,[]);
   cancel.onclick(); assert.equal(ui.confirm.textContent,'确认取消');
   ui.confirm.onclick(); await flushGoalUI();
   assert.equal(ui.events.length,1);
   assert.equal(ui.events[0].path,'/api/outer/stop');
   assert.equal(ui.events[0].body.ticket_id,ticket.id);
   assert.equal(ui.events[0].body.revision,ticket.revision);
   assert.ok(!Object.hasOwn(ui.events[0].body,'goal_revision'));
   assert.ok(!Object.hasOwn(ui.events[0].body,'acceptance_revision'));
  }
 });
 await t.test('取消后的工单留在暂停或取消，记录仍可打开',async t=>{
  const {projectGoalRow}=await import('./goal_team.js');
  const stopped={...ticket,status:'STOPPED',journey:{station:'dock',label:'已取消',stop:false}};
  const ui=await mount(t,stopped);
  assert.equal(ui.control('stop'),undefined);
  assert.equal(ui.control('resume'),undefined);
  assert.equal(ui.root.querySelector('.goal-detail-head').querySelector('.goal-chip').textContent,'已取消');
  const quitting=projectGoalRow({...stopped,execution_status:'stopping',observation_stale:true});
  assert.equal(quitting.station,'dock');
  assert.equal(quitting.label,'正在取消');
 });
 await t.test('旧验收缺口可沿用原话重新研判，实际提交仍需发送许可',async t=>{
  const ui=await mount(t,{...ticket,status:'VERIFICATION_GAP',journey:{station:'decision',modify:true},
   ticket_team:{id:ticket.id}});
  ui.control('request-team-plan').onclick();
  assert.equal(ui.events.length,0);
  ui.confirm.onclick(); await flushGoalUI();
  assert.equal(ui.events[0].body.intent,'proposal');
  assert.equal(ui.events[0].body.allow_model_input,true);
  assert.equal(ui.events[0].body.ticket_id,ticket.id);
  assert.equal(ui.events[0].body.direction_owner,'owner');
  assert.equal(Object.hasOwn(ui.events[0].body,'text'),false);
  ui.control('delegate-team-plan').onclick(); ui.confirm.onclick(); await flushGoalUI();
  assert.equal(ui.events[1].body.direction_owner,'team');
  assert.equal(ui.events[1].body.ticket_id,ticket.id);
 });
 await t.test('目标确认只展开要交付的结果，可选偏好和建议能分别查阅',async t=>{
  const required={description:'一页导览'}, suggestion={description:'使用横向排版',acceptance_role:'advisory'};
  const preference={requirement_id:'opt',description:'尽量使用可打印格式'};
  const row={...ticket,status:'AWAITING_APPROVAL',ticket_team:{id:ticket.id},journey:{station:'decision',approve:true},
   approval_terms:{budget_seconds:900},goal_contract:{deliverables:[required,suggestion],preferences:[preference]},
   acceptance_contract:{preference_notes:[{requirement_id:'opt',reason:'导出条件允许时提供'}]}};
  const ui=await mount(t,row);
  const now=ui.root.querySelector('.goal-now');
  assert.deepEqual(now.children.find(node=>node.tag==='ul').children.map(node=>node.textContent),['一页导览']);
  const scope=ui.control('section-scope');
  assert.equal(scope.open,false);
  assert.ok(scope.querySelectorAll('li').some(item=>item.textContent==='使用横向排版'));
  assert.ok(scope.querySelectorAll('li').some(item=>item.textContent==='尽量使用可打印格式 · 导出条件允许时提供'));
  assert.equal(ui.control('approve').textContent,'确认并交给团队');
 });
 await t.test('已交付原单的下一轮绑定实际版本，取消后保留输入',async t=>{
  const base={assignment:'abc',artifact_sha256:'digest1',files:{'手册.md':'file1'}};
  const row={...ticket,ticket_team:{id:ticket.id},journey:{station:'delivery'},
   continuation:{round:1,can_start:true,base},execution:{status:'completed',goal_delivery:{...base,sequence:1}}};
  const ui=await mount(t,row,{panel:'continue'});
  assert.ok(ui.control('open-continuation'));
  assert.ok(ui.control('section-continue').open);
  ui.fill('continue-text','再补一段亲子路线');
  ui.control('start-round').onclick(); ui.cancel.onclick();
  assert.equal(ui.events.length,0);
  assert.equal(ui.control('continue-text').value,'再补一段亲子路线');
  ui.control('start-round').onclick(); ui.confirm.onclick(); await flushGoalUI();
  const {request_id,...payload}=ui.events[0].body;
  assert.ok(request_id);
  assert.deepEqual(payload,{ticket_id:ticket.id,revision:ticket.revision,intent:'continue',
   text:'再补一段亲子路线',candidate:base.assignment,artifact_sha256:base.artifact_sha256,allow_model_input:true});
 });
 await t.test('第二轮正在整理时第一轮的交付可回看，不能误认作新成果',async t=>{
  const base={assignment:'abc',artifact_sha256:'digest1',sequence:1,state:'accepted',files:{'手册.md':'file1'}};
  const row={...ticket,ticket_team:{id:ticket.id},status:'ASSESSING',journey:{station:'flight'},
   continuation:{round:2,execution_round:1,source_round:1,can_start:false,base,request:'补充交通'},
   execution:{status:'completed',goal_delivery:base,goal_execution:{artifact_reviews:[base]}}};
  const ui=await mount(t,row,{panel:'artifacts'});
  assert.equal(ui.control('open-continuation'),undefined);
  assert.ok(ui.root.querySelectorAll('p').some(node=>node.textContent==='第 2 轮尚未交付。'));
  assert.ok(ui.control('section-versions').querySelectorAll('summary').some(node=>node.textContent==='第 1 轮 · 交付 v1'));
  assert.deepEqual(ui.events,[]);
 });
 await t.test('正式固定试单显示预设样例，提交只带选项',async t=>{
  const ui=await mount(t,{...fixed,pending_preference:question});
  assert.equal(ui.control('preference-text'),undefined);
  assert.ok(ui.root.querySelector('.goal-now').querySelectorAll('p').some(node=>node.textContent==='选择一组样例。'));
  ui.control('option-edit').onchange();
  ui.control('submit-preference').onclick();
  await flushGoalUI();
  assert.equal(ui.events.length,1);
  assert.deepEqual(ui.events[0].body.answer,{option_id:'edit',text:''});
  assert.equal(Object.hasOwn(ui.events[0].body,'allow_model_input'),false);
 });
 await t.test('自由意见取消保留，失败重试仍需确认且复用原请求编号',async t=>{
  const ui=await mount(t,{...ticket,pending_preference:question},{failFirst:true});
  ui.fill('preference-text','保留标题，调整示例');
  ui.control('submit-preference').onclick();
  assert.match(ui.dialog.querySelector('h3').textContent,/发送本次内容给 Codex/);
  ui.cancel.onclick();
  await ui.team.refresh();
  assert.equal(ui.events.length,0);
  assert.equal(ui.control('preference-text').value,'保留标题，调整示例');
  ui.control('submit-preference').onclick();
  ui.confirm.onclick();
  await flushGoalUI();
  assert.equal(ui.control('preference-text').value,'保留标题，调整示例');
  assert.match(ui.root.querySelector('.goal-feedback').textContent,/已保留填写内容/);
  ui.control('submit-preference').onclick();
  assert.equal(ui.events.length,1);
  ui.confirm.onclick();
  await flushGoalUI();
  assert.equal(ui.events.length,2);
  assert.deepEqual(ui.events[0],ui.events[1]);
  const {body}=ui.events[0];
  assert.deepEqual(body.answer,{text:'保留标题，调整示例'});
  assert.deepEqual([body.ticket_id,body.revision,body.question_id,body.question_revision,body.candidate_digest,body.allow_model_input],
   [ticket.id,ticket.revision,question.id,question.revision,question.candidate_digest,true]);
 });
 await t.test('补充或替换条件只发当前工单版本',async t=>{
  const goal_contract={constraints:[{source:'USER_EXPLICIT',requirement_id:'previous',description:'原要求'}]};
  const ui=await mount(t,{...ticket,goal_contract},{panel:'revisions'});
  const replacement=ui.control('section-revisions').querySelector('input');
  replacement.checked=true; replacement.onchange();
  ui.fill('revision-text','本次改用新的验收样例');
  ui.control('submit-revision').onclick();
  assert.match(ui.dialog.querySelector('p').textContent,/替换选中的 1 项要求/);
  assert.equal(ui.events.length,0);
  ui.confirm.onclick();
  await flushGoalUI();
  const [{path,body:{request_id,...payload}}]=ui.events;
  assert.equal(path,'/api/outer/submit');
  assert.ok(request_id);
  assert.deepEqual(payload,{ticket_id:ticket.id,revision:ticket.revision,text:'本次改用新的验收样例',
   allow_model_input:true,replace_requirement_ids:['previous']});
 });
 await t.test('Router 原单区分补充回执与改约，发送前逐次确认',async t=>{
  const row={...ticket,ticket_team:{id:ticket.id,workflow_profile:'router-team-v1'},subscription:{
   bindings:[{source:'feishu',thread_id:'synthetic'}],
   entries:[{source:'feishu',received_at:'2026-11-25T08:00:00Z',text:'上一轮测试通过'}],
  }};
  const ui=await mount(t,row,{panel:'feedback',failFirst:true});
  const feedback=ui.control('section-feedback');
  assert.ok(feedback.children.some(child=>child.textContent?.includes('已关联飞书会话')));
  assert.ok(feedback.querySelector('article').children.some(child=>child.textContent==='上一轮测试通过'));
  ui.fill('supplement-text','第二轮测试通过');
  ui.control('submit-supplement').onclick();
  assert.equal(ui.confirm.textContent,'同意并补充');
  assert.equal(ui.events.length,0);
  ui.cancel.onclick();
  assert.equal(ui.control('supplement-text').value,'第二轮测试通过');
  ui.control('submit-supplement').onclick();
  ui.confirm.onclick();
  await flushGoalUI();
  assert.equal(ui.control('supplement-text').value,'第二轮测试通过');
  ui.control('submit-supplement').onclick();
  ui.confirm.onclick();
  await flushGoalUI();
  const first=ui.events[0];
  assert.equal(first.path,'/api/outer/submit');
  const {request_id,...payload}=first.body;
  assert.ok(request_id);
  assert.deepEqual(payload,{ticket_id:ticket.id,revision:ticket.revision,
   intent:'supplement',text:'第二轮测试通过',allow_model_input:true});
  assert.deepEqual(ui.events[1],first);
  ui.fill('revision-text','新增验收的边界样例');
  ui.control('submit-revision').onclick();
  assert.equal(ui.events.length,2);
  ui.confirm.onclick();
  await flushGoalUI();
  assert.equal(ui.events[2].body.intent,'change');
 });
 await t.test('Router 没有匹配工单时仍可从原消息新建',async t=>{
  const ui=await mount(t,ticket,{eventReceipt:{state:'DONE',router_selection:true,choices:[]}});
  const choice=ui.root.querySelectorAll('button').find(button=>button.textContent==='新建工单');
  assert.ok(choice);
  await choice.onclick();
  const [{path,body:{request_id,...payload}}]=ui.events;
  assert.equal(path,'/api/outer/select');
  assert.ok(request_id);
  assert.deepEqual(payload,{event_id:'evt-selection',ticket_id:null});
 });
 await t.test('进度按已登记计划显示路线，模型来自完成回执',async t=>{
  const execution={status:'executing',plan:{execution_route:'compare',route_reason:'单页效率和首次填写存在取舍',
   steps:[{title:'设计报名表',state:'running',execution_route:'compare'},{title:'归档 JSON',state:'pending',execution_route:'direct'}]},
   team_activity:[{role:'advisor',status:'completed',model:'gpt-6.2-astra'},
    {role:'implementer',status:'reserved',model:'gpt-6.2-sol'}]};
  const ui=await mount(t,{...ticket,ticket_team:{id:ticket.id},execution},{panel:'progress'});
  assert.ok(ui.root.querySelectorAll('h4').some(item=>item.textContent==='已定路线 · 比较双方案'));
  assert.ok(ui.root.querySelectorAll('small').some(item=>item.textContent==='直接实施'));
  const actual=ui.root.querySelectorAll('p').find(item=>item.textContent?.startsWith('已完成的角色调用'));
  assert.match(actual.textContent,/只读顾问 gpt-6.2-astra/);
  assert.doesNotMatch(actual.textContent,/gpt-6.2-sol/);
 });
 await t.test('已有渠道原话须经单独授权才交给团队',async t=>{
  const row={...fixed,status:'DRAFT',needs_model_consent:true,ticket_team:{id:ticket.id},
   journey:{station:'flight'},original_request:{text:'测试渠道的原话'}};
  const ui=await mount(t,row);
  ui.control('authorize-model-input').onclick();
  assert.equal(ui.events.length,0);
  ui.confirm.onclick();
  await flushGoalUI();
  const {request_id,...payload}=ui.events[0].body;
  assert.ok(request_id);
  assert.equal(ui.events[0].path,'/api/outer/authorize_model_input');
  assert.deepEqual(payload,{ticket_id:ticket.id,revision:ticket.revision,allow_model_input:true});
 });
 await t.test('Router 原单可明确撤回模型建议，保留本人原要求',async t=>{
  const row={...ticket,ticket_team:{id:ticket.id},goal_contract:{constraints:[
   {source:'MODEL_PROPOSED',requirement_id:'suggestion',description:'模型建议开展联网验证'},
   {source:'USER_EXPLICIT',requirement_id:'user',description:'本人要求保留标题'},
  ]}};
  const ui=await mount(t,row,{panel:'revisions'});
  const form=ui.control('withdraw-requirements');
  assert.deepEqual(form.querySelectorAll('input').map(option=>option.value),['suggestion']);
  const [suggestion]=form.querySelectorAll('input');
  suggestion.checked=true;suggestion.onchange();
  ui.control('submit-withdrawal').onclick();
  assert.equal(ui.events.length,0);
  assert.equal(ui.confirm.textContent,'同意并撤回');
  ui.confirm.onclick();
  await flushGoalUI();
  const {request_id,...payload}=ui.events[0].body;
  assert.ok(request_id);
  assert.deepEqual(payload,{ticket_id:ticket.id,revision:ticket.revision,text:'撤回所选模型建议',
   intent:'change',withdraw_requirement_ids:['suggestion'],allow_model_input:true});
 });
 await t.test('本人可用同单已授权补充答复当前问题，并在发送前确认',async t=>{
  const row={...ticket,status:'AWAITING_CLARIFICATION',ticket_team:{id:ticket.id},
   question:{question_id:'q-first',question_text:'对接人是谁？',options:[]},
   subscription:{entries:[{event_id:'evt-public',text:'对接人是周老师',allow_model_input:true},
    {event_id:'evt-local',text:'仅保存在本机',allow_model_input:false}]}};
  const ui=await mount(t,row);
  assert.equal(ui.control('answer-with-evt-local'),undefined);
  ui.control('answer-with-evt-public').onclick();
  assert.equal(ui.events.length,0);
  assert.equal(ui.confirm.textContent,'同意并提交');
  ui.confirm.onclick();
  await flushGoalUI();
  const [{path,body:{request_id,...payload}}]=ui.events;
  assert.ok(request_id);
  assert.equal(path,'/api/outer/submit');
  assert.deepEqual(payload,{ticket_id:row.id,revision:row.revision,question_id:'q-first',
   text:'对接人是周老师',allow_model_input:true});
 });
 await t.test('直启工作台的 Router 原单也逐次确认补充外发',async t=>{
  const ui=await mount(t,{...ticket,ticket_team:{id:ticket.id}},{panel:'feedback',formalModelInputConsent:false});
  ui.fill('supplement-text','隔离测试补充');
  ui.control('submit-supplement').onclick();
  assert.equal(ui.confirm.textContent,'同意并补充');
  assert.equal(ui.events.length,0);
  ui.confirm.onclick();
  await flushGoalUI();
  assert.equal(ui.events[0].body.allow_model_input,true);
 });
 await t.test('补充发送返回失败时保留本机摘录和原请求编号',async t=>{
  const ui=await mount(t,{...ticket,ticket_team:{id:ticket.id}},{panel:'feedback',failFirst:true});
  const picker=ui.control('supp-ref-file-input');
  picker.files=[new File(['合成参考摘录'],'notes.md',{type:'text/plain'})];
  picker.onchange();
  await flushGoalUI();
  ui.fill('supplement-text','需要保留的补充');
  ui.control('submit-supplement').onclick();
  ui.confirm.onclick();
  await flushGoalUI();
  assert.equal(ui.events.length,1);
  assert.match(ui.events[0].body.text,/合成参考摘录/);
  assert.equal(ui.control('supp-ref-clear').hidden,false);
  ui.control('submit-supplement').onclick();
  ui.confirm.onclick();
  await flushGoalUI();
  assert.deepEqual(ui.events[1],ui.events[0]);
  assert.equal(ui.control('supp-ref-clear').hidden,true);
 });
 await t.test('开发发布回执仅在已有合并与 Ship 证据时显示上线验证',async t=>{
  const authorization={repo:'example/project',number:7,head:'a'.repeat(40),mode:'release'};
  const ui=await mount(t,{...ticket,development_delivery:{status:'live',authorization,
   receipt:{source:'agent-autoloop-delivery',status:'live',merge:'b'.repeat(40),ship:27}}},{panel:'artifacts'});
  const release=ui.control('section-development-delivery');
  assert.equal(release.querySelector('small').textContent,'该 PR 已上线，线上验证通过');
  assert.ok(release.querySelectorAll('p').some(item=>item.textContent.includes('人工绑定')));
  assert.equal(release.querySelector('button'),undefined);
 });
 await t.test('单有上线状态缺少 Ship 时标为待核对',async t=>{
  const ui=await mount(t,{...ticket,development_delivery:{status:'live',receipt:{merge:'a'.repeat(40)}}},{panel:'artifacts'});
  assert.equal(ui.control('section-development-delivery').querySelector('small').textContent,'线上验证待核对');
 });
 await t.test('另签的额外文件与缺少独立审查的回执都可在原单核对',async t=>{
  const authorization={repo:'example/project',number:7,head:'a'.repeat(40),mode:'release',
   artifact_match:{mapping:'same_path',files_checked:1,additional_pr_files:['build.sh','about.md'],
    approved_additional_files:['build.sh']}};
  const ui=await mount(t,{...ticket,development_delivery:{status:'blocked',authorization,
   receipt:{detail:'missing_independent_review'}}},{panel:'artifacts'});
  const release=ui.control('section-development-delivery');
  assert.equal(release.querySelector('small').textContent,'缺少独立审查回执，合并已暂停');
  const labels=release.querySelectorAll('li').map(item=>item.textContent);
  assert.ok(labels.includes('build.sh · 已另行授权'));
  assert.ok(labels.includes('about.md · 未纳入本单验收'));
 });
 await t.test('退回理由绑定当前候选并单独确认',async t=>{
  const candidate={assignment:'a'.repeat(32),sequence:2,state:'pending',artifact_sha256:'b'.repeat(64)};
  const row={...ticket,journey:{...ticket.journey,artifact_review:true},execution:{status:'awaiting_artifact_review',
   goal_execution:{artifact_reviews:[candidate]}}};
  const ui=await mount(t,row,{panel:'artifacts'});
  ui.fill('return-reason','补齐附录的来源');
  ui.control('return-artifact').onclick();
  assert.equal(ui.confirm.textContent,'同意并退回');
  assert.equal(ui.events.length,0);
  ui.confirm.onclick();
  await flushGoalUI();
  const [{path,body:{request_id,...payload}}]=ui.events;
  assert.equal(path,'/api/outer/return_artifact');
  assert.ok(request_id);
  assert.deepEqual(payload,{ticket_id:ticket.id,revision:ticket.revision,goal_revision:ticket.goal_revision,
   acceptance_revision:ticket.acceptance_revision,candidate:candidate.assignment,artifact_sha256:candidate.artifact_sha256,
   reason:'补齐附录的来源',allow_model_input:true});
 });
 await t.test('正式固定试单的候选仍可签收',async t=>{
  const candidate={assignment:'a'.repeat(32),sequence:2,state:'pending',artifact_sha256:'b'.repeat(64)};
  const row={...fixed,journey:{...ticket.journey,artifact_review:true},execution:{status:'awaiting_artifact_review',
   goal_execution:{artifact_reviews:[candidate]}}};
  const ui=await mount(t,row,{panel:'artifacts'});
  assert.equal(ui.control('return-reason'),undefined);
  assert.equal(ui.control('return-artifact'),undefined);
  ui.control('accept-artifact').onclick();
  ui.confirm.onclick();
  await flushGoalUI();
  assert.equal(ui.events[0].path,'/api/outer/accept_artifact');
  assert.equal(ui.events[0].body.candidate,candidate.assignment);
 });
 await t.test('正式固定试单的条件页只展示记录',async t=>{
  const ui=await mount(t,{...fixed,status:'VERIFICATION_GAP'},{panel:'revisions'});
  assert.equal(ui.control('section-revisions'),undefined);
  assert.equal(ui.root.querySelectorAll('button').some(node=>node.textContent==='补充条件'),false);
 });
 await t.test('预算先核对总额，确认后按原授权版本续办',async t=>{
  const mandate={budget_seconds:3600,team_role_limit:16,execution_profile:{}};
  const ui=await mount(t,{...ticket,mandate,mandate_revision:2,execution:{status:'budget_exhausted'}});
  const time=ui.control('budget-minutes');
  assert.equal(ui.control('extend-budget').disabled,true);
  time.value='15'; time.onchange();
  ui.control('extend-budget').onclick();
  assert.match(ui.dialog.querySelector('p').textContent,/75 分钟、16 个角色轮次/);
  assert.equal(ui.events.length,0);
  ui.confirm.onclick();
  await flushGoalUI();
  const [{path,body:{request_id,...payload}}]=ui.events;
  assert.equal(path,'/api/outer/extend_team_budget');
  assert.ok(request_id);
  assert.deepEqual(payload,{ticket_id:ticket.id,revision:ticket.revision,mandate_revision:2,additional_minutes:15,additional_roles:0});
 });
 await t.test('实验路径仍按原方式提交文字',async t=>{
  const ui=await mount(t,{...fixed,pending_preference:question},{formalModelInputConsent:false});
  ui.fill('preference-text','沿用实验流程');
  ui.control('submit-preference').onclick();
  await flushGoalUI();
  assert.equal(ui.dialog.open,undefined);
  assert.equal(ui.events.length,1);
  assert.deepEqual(ui.events[0].body.answer,{text:'沿用实验流程'});
  assert.equal(Object.hasOwn(ui.events[0].body,'allow_model_input'),false);
 });
});

test('协调原单展开真实脱敏回执即可读到修法、保留版本、复验与四项工具', async()=>{
 const {callHistory}=await import('./outer.js');
 const {readFile}=await import('node:fs/promises');
 const {call_trace:receipt}=JSON.parse(await readFile(new URL('../evidence/goal-team/regression-real-api.json',import.meta.url),'utf8'));
 class Element {
  children=[]; isConnected=true;
  constructor(tag){this.tag=tag;}
  append(...children){this.children.push(...children);}
  after(element){this.next=element;}
  setAttribute(name,value){this[name]=value;}
  replaceChildren(...children){this.children=children;}
 }
 const previous={document:globalThis.document,location:globalThis.location};
 try {
  globalThis.document={createElement:tag=>new Element(tag)};
  globalThis.location={hash:''};
  const row={id:receipt.call,role:'goal_coordinator',state:'accepted',started_at:'2026-11-25T00:00:00Z'};
  const article=new Element('article'), requests=[];
  const panel=callHistory(article,async(name,args)=>{
   requests.push([name,args]);
   return name==='calls'?[row]:{...row,...receipt};
  });
  await panel.refresh('example',()=>true);
  const entry=article.next.children.find(item=>item.tag==='details');
  assert.match(entry.children[0].textContent,/目标协调/);
  entry.open=true; await entry.ontoggle();
  const body=entry.children[1];
  const direct=body.children.map(item=>item.textContent||'').join('\n');
  assert.ok(direct.includes(receipt.trace.decision.plan_change));
  assert.ok(direct.includes(receipt.trace.decision.retained_artifacts[0].sha256));
  assert.ok(direct.includes(receipt.trace.decision.verification_items[0]));
  const tools=body.children.find(item=>item.tag==='ul');
  assert.deepEqual(tools.children.map(item=>item.textContent),['读取失败证据 · 已返回','读取剩余预算 · 已返回','读取计划版本 · 已返回','读取已验文件版本 · 已返回']);
  const technical=body.children.find(item=>item.tag==='details');
  assert.equal(Boolean(technical.open),false);
  assert.ok(technical.children.some(item=>item.textContent?.includes(receipt.tools[0].evidence_sha256)));
  assert.deepEqual(requests,[['calls',{ticket_id:'example'}],['call',{ticket_id:'example',call_id:receipt.call}]]);
 } finally {
  globalThis.document=previous.document; globalThis.location=previous.location;
 }
});

test('小队摘要正确展示默认分工与自定义配置',async()=>{
 const {summarizeTeamChoices}=await import('./goal_team.js');
 const def=summarizeTeamChoices(null);
 assert.equal(def.customized,false);
 assert.equal(def.usesGoogle,false);
 assert.match(def.label,/默认小队/);
 const custom=summarizeTeamChoices({
  implementer:{runtime:'antigravity-cli',model:'gemini-4-neon',effort:'xhigh'},
  reviewer:{runtime:'codex-app-server',model:'gpt-6.2-astra',effort:'high'},
 },{
  roles:{implementer:'执行者',reviewer:'复核者'},
  efforts:{xhigh:'超高',high:'高'},
  agents:{
   'antigravity-cli':{models:{'gemini-4-neon':'Gemini 4 Neon'}},
   'codex-app-server':{models:{'gpt-6.2-astra':'GPT-6.2 Astra'}},
  },
 });
 assert.equal(custom.customized,true);
 assert.equal(custom.usesGoogle,true);
 assert.equal(custom.label,'已自定义小队（2 项）');
 assert.match(custom.detail,/执行者：Antigravity · Gemini 4 Neon（超高）/);
 assert.match(custom.detail,/复核者：GPT-6.2 Astra（高）/);
});

test('单页内嵌模式支持打开工单簿与无刷新返回首页，同时保留渐进增强链接',async t=>{
 const {mountGoalTeam}=await import('./goal_team.js');
 const root=new GoalElement('root');
 const listeners=new WeakMap();
 const origAdd=GoalElement.prototype.addEventListener;
 t.after(()=>{GoalElement.prototype.addEventListener=origAdd;});
 GoalElement.prototype.addEventListener=function(type,fn){
  const list=listeners.get(this) || [];
  list.push([type,fn]);
  listeners.set(this,list);
 };
 const previous={window:globalThis.window,document:globalThis.document,location:globalThis.location,
  history:globalThis.history,requestAnimationFrame:globalThis.requestAnimationFrame};
 t.after(()=>Object.assign(globalThis,previous));
 const pushed=[];
 const loc=new URL('http://localhost/?goal=wb-inline#tasks');
 Object.assign(globalThis,{
  window:{addEventListener(){}},
  document:{createElement:tag=>new GoalElement(tag),addEventListener(){}},
  location:loc,
  history:{
   state:null,
   pushState(_s,_t,u){pushed.push(String(u));loc.href=String(u);},
   replaceState(_s,_t,u){pushed.push(String(u));loc.href=String(u);},
  },
  requestAnimationFrame:()=>{},
 });
 t.mock.method(globalThis,'setInterval',()=>0);
 const row={id:'wb-inline',workbench_name:'内嵌工单测试',status:'AUTHORIZED',journey:{station:'flight',label:'正在推进'}};
 let returned=0, newClicked=0, syncedDrafts=0;
 const team=mountGoalTeam(root,{
  initial:{drafts:[row]},
  formalModelInputConsent:true,
  inlineShell:true,
  onReturnHome:()=>{returned++;},
  onNewTicket:()=>{newClicked++;},
  onDraftsChange:()=>{syncedDrafts++;},
  request:async path=>path==='/api/outer'?{drafts:[row]}:row,
 });
 await team.refresh();
 assert.equal(syncedDrafts,1);
 const homeLink=root.querySelector('#goal-home-return');
 assert.equal(homeLink.href,'/#tasks');
 assert.equal(homeLink.textContent,'返回工单工作台');
 // 普通左键点击触发同页返回首页，不刷新页面
 let prevented=false;
 const clickHandler=(listeners.get(homeLink) || []).find(([type])=>type==='click')?.[1];
 assert.ok(clickHandler);
 clickHandler({button:0,metaKey:false,ctrlKey:false,shiftKey:false,altKey:false,preventDefault(){prevented=true;}});
 assert.equal(prevented,true);
 assert.equal(returned,1);
 assert.ok(!loc.searchParams.has('goal'));
 // 工单簿上的新建工单按钮直接调用内嵌弹窗回调
 team.openLedger('flight');
 assert.equal(loc.searchParams.get('ledger'),'1');
 assert.equal(loc.searchParams.get('station'),'flight');
 root.querySelector('#goal-ledger-new').onclick();
 assert.equal(newClicked,1);
});

test('小队设置区分未配置服务端与显式重置，并保留本地升级前的自定义配置',async t=>{
 const {mountTeamProfileControl}=await import('./goal_team.js');
 const previous={document:globalThis.document,Option:globalThis.Option,Event:globalThis.Event};
 t.after(()=>Object.assign(globalThis,previous));
 class SelectElement extends GoalElement {
  constructor(tag){super(tag); this.options=[];}
  replaceChildren(...children){super.replaceChildren(...children); this.options=children.filter(c=>c.tag==='option'); if(this.options.length && !this.options.some(o=>o.value===this.value)) this.value=this.options[0].value;}
 }
 globalThis.document={createElement:tag=>tag==='select'?new SelectElement(tag):new GoalElement(tag)};
 globalThis.Option=class extends GoalElement {constructor(text,value){super('option'); this.textContent=text; this.value=value;}};
 globalThis.Event=class {constructor(type){this.type=type;}};
 const baseOptions={
  roles:{lead:'负责人',implementer:'执行者'},
  role_descriptions:{lead:'拆分任务',implementer:'编码实现'},
  efforts:{high:'高',max:'最高'},
  defaults:{runtime:'codex-app-server',roles:{lead:'gpt-6.2-sol',implementer:'gpt-6.2-sol'},efforts:{lead:'high',implementer:'high'}},
  agents:{'codex-app-server':{label:'Codex',roles:['lead','implementer'],models:{'gpt-6.2-sol':'GPT-6.2 Sol','gpt-6.2-astra':'GPT-6.2 Astra'},efforts:['high','max']}},
 };
 const localCustom={implementer:{runtime:'codex-app-server',model:'gpt-6.2-astra',effort:'max'}};
 const unconfigured=mountTeamProfileControl(
  {after(){}},
  async()=>({...baseOptions,saved_defaults:null,saved_defaults_configured:false}),
  {initial:localCustom},
 );
 await unconfigured.load({force:true});
 assert.deepEqual(unconfigured.choices(),localCustom);

 const explicitReset=mountTeamProfileControl(
  {after(){}},
  async()=>({...baseOptions,saved_defaults:null,saved_defaults_configured:true}),
  {initial:localCustom},
 );
 await explicitReset.load({force:true});
 assert.equal(explicitReset.choices(),null);
});

test('内嵌模式忽略非 tasks 哈希的后退路由，且后台轮询不会在请求未完成时重叠发送',async t=>{
 const {mountGoalTeam}=await import('./goal_team.js');
 const root=new GoalElement('root');
 const winHandlers=new Map();
 const previous={window:globalThis.window,document:globalThis.document,location:globalThis.location,
  history:globalThis.history,requestAnimationFrame:globalThis.requestAnimationFrame};
 t.after(()=>Object.assign(globalThis,previous));
 const loc=new URL('http://localhost/?goal=wb-slow#tasks');
 Object.assign(globalThis,{
  window:{addEventListener(type,fn){winHandlers.set(type,fn);}},
  document:{hidden:false,createElement:tag=>new GoalElement(tag),addEventListener(){}},
  location:loc,
  history:{state:null,pushState(_s,_t,u){loc.href=String(u);},replaceState(_s,_t,u){loc.href=String(u);}},
  requestAnimationFrame:()=>{},
 });
 let tickFn=null;
 t.mock.method(globalThis,'setInterval',fn=>{tickFn=fn; return 1;});
 let draftsCalls=0;
 let releaseFirst;
 const firstGate=new Promise(resolve=>{releaseFirst=resolve;});
 const row={id:'wb-slow',workbench_name:'慢响应工单',status:'AUTHORIZED',journey:{station:'flight',label:'正在推进'}};
 let viewChanges=0, returnedHome=0;
 const api=mountGoalTeam(root,{
  formalModelInputConsent:true,
  inlineShell:true,
  viewChanged:()=>{viewChanges++;},
  onReturnHome:()=>{returnedHome++;},
  request:async path=>{
   if (path==='/api/outer') {
    draftsCalls++;
    if (draftsCalls===1) await firstGate;
    return {drafts:[row]};
   }
   return row;
  },
 });
 await flushGoalUI();
 assert.equal(draftsCalls,1);
 tickFn();
 tickFn();
 await flushGoalUI();
 assert.equal(draftsCalls,1);
 loc.href='http://localhost/?goal=wb-slow#agents';
 const beforeChanges=viewChanges;
 winHandlers.get('popstate')?.();
 assert.equal(viewChanges,beforeChanges);
 releaseFirst();
 await flushGoalUI();
 await flushGoalUI();
 tickFn();
 await flushGoalUI();
 assert.equal(draftsCalls,2);
 // 完整模拟：带 #artifacts 锚点打开 -> 返回工单工作台 -> 浏览器后退恢复带锚点内嵌工单
 loc.href='http://localhost/?goal=wb-slow#artifacts';
 winHandlers.get('popstate')?.();
 const afterAnchorOpen=viewChanges;
 assert.equal(afterAnchorOpen,beforeChanges+1);
 api.closeToHome();
 assert.equal(returnedHome,1);
 assert.equal(loc.href,'http://localhost/#tasks');
 loc.href='http://localhost/?goal=wb-slow#artifacts';
 winHandlers.get('popstate')?.();
 assert.equal(viewChanges,afterAnchorOpen+1);
});

test('保存默认小队期间冻结控件，且中途修改版本变化时不会误标为已保存',async t=>{
 const {mountTeamProfileControl}=await import('./goal_team.js');
 const previous={document:globalThis.document,Option:globalThis.Option,Event:globalThis.Event};
 t.after(()=>Object.assign(globalThis,previous));
 const listeners=new WeakMap();
 const origAdd=GoalElement.prototype.addEventListener;
 t.after(()=>{GoalElement.prototype.addEventListener=origAdd;});
 GoalElement.prototype.addEventListener=function(type,fn){
  const list=listeners.get(this) || [];
  list.push([type,fn]);
  listeners.set(this,list);
 };
 class SelectElement extends GoalElement {
  constructor(tag){super(tag); this.options=[];}
  replaceChildren(...children){super.replaceChildren(...children); this.options=children.filter(c=>c.tag==='option'); if(this.options.length && !this.options.some(o=>o.value===this.value)) this.value=this.options[0].value;}
 }
 globalThis.document={createElement:tag=>tag==='select'?new SelectElement(tag):new GoalElement(tag)};
 globalThis.Option=class extends GoalElement {constructor(text,value){super('option'); this.textContent=text; this.value=value;}};
 globalThis.Event=class {constructor(type){this.type=type;}};
 const baseOptions={
  roles:{lead:'负责人',implementer:'执行者'},
  role_descriptions:{lead:'拆分任务',implementer:'编码实现'},
  efforts:{high:'高',max:'最高'},
  defaults:{runtime:'codex-app-server',roles:{lead:'gpt-6.2-sol',implementer:'gpt-6.2-sol'},efforts:{lead:'high',implementer:'high'}},
  agents:{'codex-app-server':{label:'Codex',roles:['lead','implementer'],models:{'gpt-6.2-sol':'GPT-6.2 Sol','gpt-6.2-astra':'GPT-6.2 Astra'},efforts:['high','max']}},
 };
 let panelNode=null;
 let releaseSave;
 const saveGate=new Promise(resolve=>{releaseSave=resolve;});
 const ctrl=mountTeamProfileControl(
  {after(node){panelNode=node;}},
  async()=>({...baseOptions,saved_defaults:null,saved_defaults_configured:true}),
  {
   async onSave(){ await saveGate; return '已保存。'; },
  },
 );
 await ctrl.load({force:true});
 const selects=panelNode.querySelectorAll('select');
 const saveBtn=panelNode.querySelector('.team-profile-save');
 const feedback=panelNode.querySelector('.team-profile-feedback');
 const clickSave=(listeners.get(saveBtn) || []).find(([type])=>type==='click')?.[1];
 assert.ok(clickSave);
 const pending=clickSave();
 // 保存期间全部下拉框应被冻结
 assert.ok(selects.every(s=>s.disabled===true));
 // 即使有脚本强行触发了输入变更，editVersion 变化后也不会误清 isDirty 或提示“已保存。”
 const modelInput=(listeners.get(selects[1]) || []).find(([type])=>type==='input')?.[1];
 selects[1].value='gpt-6.2-astra';
 modelInput();
 releaseSave();
 await pending;
 assert.equal(ctrl.isDirty(),true);
 assert.match(feedback.textContent,/仍有未保存/);
 assert.ok(selects.every(s=>s.disabled===false));
});

test('小队控件 reload 在未手动修改时同步其他窗口保存的新默认，手动修改后保留本单覆盖',async t=>{
 const {mountTeamProfileControl}=await import('./goal_team.js');
 const previous={document:globalThis.document,Option:globalThis.Option,Event:globalThis.Event};
 t.after(()=>Object.assign(globalThis,previous));
 const listeners=new WeakMap();
 const origAdd=GoalElement.prototype.addEventListener;
 t.after(()=>{GoalElement.prototype.addEventListener=origAdd;});
 GoalElement.prototype.addEventListener=function(type,fn){
  const list=listeners.get(this) || [];
  list.push([type,fn]);
  listeners.set(this,list);
 };
 class SelectElement extends GoalElement {
  constructor(tag){super(tag); this.options=[];}
  replaceChildren(...children){super.replaceChildren(...children); this.options=children.filter(c=>c.tag==='option'); if(this.options.length && !this.options.some(o=>o.value===this.value)) this.value=this.options[0].value;}
 }
 globalThis.document={createElement:tag=>tag==='select'?new SelectElement(tag):new GoalElement(tag)};
 globalThis.Option=class extends GoalElement {constructor(text,value){super('option'); this.textContent=text; this.value=value;}};
 globalThis.Event=class {constructor(type){this.type=type;}};
 const baseOptions={
  roles:{lead:'负责人',implementer:'执行者'},
  role_descriptions:{lead:'拆分任务',implementer:'编码实现'},
  efforts:{high:'高',max:'最高'},
  defaults:{runtime:'codex-app-server',roles:{lead:'gpt-6.2-sol',implementer:'gpt-6.2-sol'},efforts:{lead:'high',implementer:'high'}},
  agents:{
   'codex-app-server':{label:'Codex',roles:['lead','implementer'],models:{'gpt-6.2-sol':'GPT-6.2 Sol','gpt-6.2-astra':'GPT-6.2 Astra'},efforts:['high','max']},
   'antigravity-cli':{label:'Google Antigravity',roles:['implementer'],models:{},unavailable_models:{'gemini-4-neon':'Gemini 4 Neon'},efforts:['high']},
  },
 };
 let unlocked=false;
 let serverSaved=null;
 let panelNode=null;
 const ctrl=mountTeamProfileControl(
  {after(node){panelNode=node;}},
  async()=>({
   ...baseOptions,
   agents:{
    ...baseOptions.agents,
    'antigravity-cli':unlocked
     ? {label:'Google Antigravity',roles:['implementer'],models:{'gemini-4-neon':'Gemini 4 Neon'},efforts:['high','max']}
     : baseOptions.agents['antigravity-cli'],
   },
   saved_defaults:serverSaved,
   saved_defaults_configured:true,
  }),
 );
 await ctrl.load({force:true});
 assert.equal(ctrl.choices(),null);
 // 另一浏览器解锁了 Antigravity 并保存为新默认：reload 必须按新目录重建控件并正确应用新默认
 unlocked=true;
 serverSaved={implementer:{runtime:'antigravity-cli',model:'gemini-4-neon',effort:'high'}};
 await ctrl.reload();
 assert.deepEqual(ctrl.choices(),serverSaved);
 // 用户在当前弹窗手动修改本单覆盖后，再次 reload 不应覆盖本单选择
 const selects=panelNode.querySelectorAll('select');
 const leadModelInput=(listeners.get(selects[1]) || []).find(([type])=>type==='input')?.[1];
 selects[1].value='gpt-6.2-astra';
 leadModelInput();
 serverSaved=null;
 await ctrl.reload();
 assert.equal(ctrl.choices().lead.model,'gpt-6.2-astra');
});

test('默认小队徽标按读取、失败、未保存、保存中和已确认状态准确更新',async t=>{
 const {mountTeamProfileControl}=await import('./goal_team.js');
 const previous={document:globalThis.document,Option:globalThis.Option,Event:globalThis.Event};
 t.after(()=>Object.assign(globalThis,previous));
 const listeners=new WeakMap();
 const origAdd=GoalElement.prototype.addEventListener;
 t.after(()=>{GoalElement.prototype.addEventListener=origAdd;});
 GoalElement.prototype.addEventListener=function(type,fn){
  const list=listeners.get(this) || [];
  list.push([type,fn]);
  listeners.set(this,list);
 };
 class SelectElement extends GoalElement {
  constructor(tag){super(tag); this.options=[];}
  replaceChildren(...children){super.replaceChildren(...children); this.options=children.filter(c=>c.tag==='option'); if(this.options.length && !this.options.some(o=>o.value===this.value)) this.value=this.options[0].value;}
 }
 globalThis.document={createElement:tag=>tag==='select'?new SelectElement(tag):new GoalElement(tag)};
 globalThis.Option=class extends GoalElement {constructor(text,value){super('option'); this.textContent=text; this.value=value;}};
 globalThis.Event=class {constructor(type){this.type=type;}};
 const baseOptions={
  roles:{lead:'负责人'},
  role_descriptions:{lead:'拆分任务'},
  efforts:{high:'高'},
  defaults:{runtime:'codex-app-server',roles:{lead:'gpt-6.2-sol'},efforts:{lead:'high'}},
  agents:{'codex-app-server':{label:'Codex',roles:['lead'],models:{'gpt-6.2-sol':'GPT-6.2 Sol','gpt-6.2-astra':'GPT-6.2 Astra'},efforts:['high']}},
  saved_defaults:null,
  saved_defaults_configured:true,
 };
 let failLoad=true, releaseSave=null, panelNode=null;
 const ctrl=mountTeamProfileControl(
  {after(node){panelNode=node;}},
  async()=>{ if(failLoad) throw Error('offline'); return baseOptions; },
  {
   onSave:async()=>new Promise(resolve=>{releaseSave=()=>resolve('ok');}),
  },
 );
 const badge=panelNode.querySelector('.team-profile-badge');
 assert.equal(badge.textContent,'正在读取本机配置…');
 await ctrl.load({force:true});
 assert.equal(badge.textContent,'暂未同步 · 请重试');
 failLoad=false;
 await ctrl.load({force:true});
 assert.equal(badge.textContent,'本机已同步 · 跨浏览器通用');
 const selects=panelNode.querySelectorAll('select');
 const modelInput=(listeners.get(selects[1]) || []).find(([type])=>type==='input')?.[1];
 selects[1].value='gpt-6.2-astra';
 modelInput();
 assert.equal(badge.textContent,'有未保存修改');
 const saveBtn=panelNode.querySelector('.team-profile-save');
 const saveClick=(listeners.get(saveBtn) || []).find(([type])=>type==='click')?.[1];
 const pending=saveClick();
 assert.equal(badge.textContent,'保存中…');
 releaseSave();
 await pending;
 assert.equal(badge.textContent,'本机已同步 · 跨浏览器通用');
});

test('离开内嵌工单视图后，迟到的收件终态回执不得改写当前地址',async t=>{
 const {mountGoalTeam}=await import('./goal_team.js');
 const previous={window:globalThis.window,document:globalThis.document,location:globalThis.location,
  history:globalThis.history,requestAnimationFrame:globalThis.requestAnimationFrame};
 t.after(()=>Object.assign(globalThis,previous));
 const replacedUrls=[];
 const root=new GoalElement('root');
 root.closest=selector=>selector==='[hidden]' && root.hidden ? root : null;
 Object.assign(globalThis,{
  window:{addEventListener(){}},
  document:{hidden:false,createElement:tag=>new GoalElement(tag),addEventListener(){}},
  location:{origin:'http://127.0.0.1:8765',href:'http://127.0.0.1:8765/#tasks',pathname:'/',search:'',hash:'#tasks'},
  history:{
   state:null,
   pushState(_s,_t,u){globalThis.location.href=String(u);},
   replaceState(_s,_t,u){replacedUrls.push(String(u)); globalThis.location.href=String(u);},
  },
  requestAnimationFrame:()=>{},
 });
 t.mock.method(globalThis,'setInterval',()=>0);
 let resolveEvent;
 const team=mountGoalTeam(root,{
  initial:{drafts:[]},
  inlineShell:true,
  formalModelInputConsent:true,
  request:async(path,body)=>{
   if(path==='/api/outer') return {drafts:[]};
   if(path==='/api/outer/event') return new Promise(resolve=>{resolveEvent=resolve;});
   return {id:body?.ticket_id || 'wb-late',status:'AUTHORIZED',journey:{station:'flight'}};
  },
 });
 team.register({event_id:'evt-late-1'});
 await flushGoalUI();
 assert.ok(resolveEvent,'event polling should be in flight');
 const countBeforeLeave=replacedUrls.length;
 // 用户切至其他视图（如 #settings），外部工作台隐藏内嵌区并调用 deactivate
 globalThis.location.href='http://127.0.0.1:8765/#settings';
 globalThis.location.hash='#settings';
 root.hidden=true;
 team.deactivate();
 resolveEvent({event_id:'evt-late-1',state:'DONE',ticket_id:'wb-late'});
 await flushGoalUI();
 assert.equal(replacedUrls.length,countBeforeLeave,'delayed event poll must not rewrite route after deactivate');
 assert.equal(globalThis.location.hash,'#settings');
});

test('打开确认框后浏览器后退关闭模态框并清除回调，旧刷新悬挂不阻断新工单后台轮询',async t=>{
 const {mountGoalTeam}=await import('./goal_team.js');
 const previous={window:globalThis.window,document:globalThis.document,location:globalThis.location,
  history:globalThis.history,requestAnimationFrame:globalThis.requestAnimationFrame};
 t.after(()=>Object.assign(globalThis,previous));
 const windowListeners=new Map();
 const root=new GoalElement('root');
 root.closest=selector=>selector==='[hidden]' && root.hidden ? root : null;
 Object.assign(globalThis,{
  window:{addEventListener(type,fn){ (windowListeners.get(type) || windowListeners.set(type,[]).get(type)).push(fn); }},
  document:{hidden:false,createElement:tag=>new GoalElement(tag),addEventListener(){}},
  location:{origin:'http://127.0.0.1:8765',href:'http://127.0.0.1:8765/?goal=wb-t1#tasks',pathname:'/',search:'?goal=wb-t1',hash:'#tasks'},
  history:{
   state:null,
   pushState(_s,_t,u){
    const parsed=new URL(String(u),'http://127.0.0.1:8765');
    globalThis.location.href=parsed.href; globalThis.location.search=parsed.search; globalThis.location.hash=parsed.hash;
   },
   replaceState(_s,_t,u){
    const parsed=new URL(String(u),'http://127.0.0.1:8765');
    globalThis.location.href=parsed.href; globalThis.location.search=parsed.search; globalThis.location.hash=parsed.hash;
   },
  },
  requestAnimationFrame:()=>{},
 });
 let pollFn=null;
 t.mock.method(globalThis,'setInterval',fn=>{pollFn=fn; return 1;});
 let outerCalls=0, stopCalls=0, returnedHome=false;
 const t1={id:'wb-t1',status:'AUTHORIZED',revision:1,goal_revision:1,acceptance_revision:1,
  allow_model_input:true,journey:{station:'decision',stop:true},pending_preference:null};
 const t2={id:'wb-t2',status:'AUTHORIZED',revision:1,goal_revision:1,acceptance_revision:1,
  allow_model_input:true,journey:{station:'flight'}};
 let hangGetT1=true;
 const team=mountGoalTeam(root,{
  initial:{drafts:[t1,t2]},
  inlineShell:true,
  formalModelInputConsent:true,
  onReturnHome:()=>{returnedHome=true; root.hidden=true;},
  request:async(path,body)=>{
   if(path==='/api/outer') { outerCalls++; return {drafts:[t1,t2]}; }
   if(path==='/api/outer/stop') { stopCalls++; return {ok:true}; }
   if(path==='/api/outer/get' && body?.ticket_id==='wb-t1') {
    if(hangGetT1) return new Promise(()=>{});
    return t1;
   }
   return t2;
  },
 });
 await flushGoalUI();
 // 1) wb-t1 的 get 请求永远悬挂时，切到 wb-t2 并触发后台定时器轮询必须正常发起新请求（不被旧请求锁死）
 team.open('wb-t2','progress');
 await flushGoalUI();
 const beforePoll=outerCalls;
 pollFn();
 await flushGoalUI();
 assert.ok(outerCalls>beforePoll,'background poll must run for new ticket even if prior ticket refresh hung');

 // 2) 切回 wb-t1 打开取消确认框，然后触发浏览器后退回到首页：确认框必须关闭且确认回调被清除
 hangGetT1=false;
 team.open('wb-t1','progress');
 await flushGoalUI();
 const stopBtn=root.querySelector('#goal-stop');
 assert.ok(stopBtn,'stop button should render');
 stopBtn.onclick();
 const dialog=root.querySelector('dialog');
 assert.equal(dialog.open,true);
 // 模拟浏览器后退到首页（无 goal/station/ledger 参数）
 globalThis.location.href='http://127.0.0.1:8765/#tasks';
 globalThis.location.search='';
 globalThis.location.hash='#tasks';
 for(const fn of (windowListeners.get('popstate') || [])) fn();
 assert.equal(returnedHome,true);
 assert.equal(dialog.open,false,'popstate back to home must close modal confirm dialog');
 // 即使旧确认按钮被再次触发，也不得执行已失效的取消回调
 const confirmBtn=dialog.querySelectorAll('button')[1];
 confirmBtn.onclick();
 await flushGoalUI();
 assert.equal(stopCalls,0,'stale confirm callback must be cleared on popstate');
});

test('提交 Router 选单后离开内嵌视图，迟到的选单回执不得覆盖当前路由',async t=>{
 const {mountGoalTeam}=await import('./goal_team.js');
 const previous={window:globalThis.window,document:globalThis.document,location:globalThis.location,
  history:globalThis.history,requestAnimationFrame:globalThis.requestAnimationFrame};
 t.after(()=>Object.assign(globalThis,previous));
 const replacedUrls=[];
 const root=new GoalElement('root');
 root.closest=selector=>selector==='[hidden]' && root.hidden ? root : null;
 Object.assign(globalThis,{
  window:{addEventListener(){}},
  document:{hidden:false,createElement:tag=>new GoalElement(tag),addEventListener(){}},
  location:{origin:'http://127.0.0.1:8765',href:'http://127.0.0.1:8765/?outer_event=evt-sel-1#tasks',pathname:'/',search:'?outer_event=evt-sel-1',hash:'#tasks'},
  history:{
   state:null,
   pushState(_s,_t,u){globalThis.location.href=String(u);},
   replaceState(_s,_t,u){replacedUrls.push(String(u)); globalThis.location.href=String(u);},
  },
  requestAnimationFrame:()=>{},
 });
 t.mock.method(globalThis,'setInterval',()=>0);
 let resolveSelect;
 const team=mountGoalTeam(root,{
  initial:{drafts:[]},
  inlineShell:true,
  formalModelInputConsent:true,
  request:async(path)=>{
   if(path==='/api/outer') return {drafts:[]};
   if(path==='/api/outer/event') return {
    event_id:'evt-sel-1', state:'NEEDS_SELECTION', router_selection:true,
    choices:[{id:'wb-existing', summary:'归入已有工单'}],
   };
   if(path==='/api/outer/select') return new Promise(resolve=>{resolveSelect=resolve;});
   return {};
  },
 });
 await flushGoalUI();
 const pickBtn=root.querySelectorAll('button').find(b=>b.textContent==='归入已有工单');
 assert.ok(pickBtn,'router selection choice button should render');
 pickBtn.onclick();
 await flushGoalUI();
 assert.ok(resolveSelect,'select request should be in flight');
 const countBeforeLeave=replacedUrls.length;
 // 用户切至其他视图并停用内嵌工单舞台
 globalThis.location.href='http://127.0.0.1:8765/#settings';
 globalThis.location.hash='#settings';
 root.hidden=true;
 team.deactivate();
 resolveSelect({ticket_id:'wb-existing', event_id:'evt-sel-2'});
 await flushGoalUI();
 assert.equal(replacedUrls.length,countBeforeLeave,'delayed select response must not overwrite route after leaving stage');
 assert.equal(globalThis.location.hash,'#settings');
});

test('签收回执尚未返回时退出并重开同一工单的进度面板，旧回执不得覆盖新面板路由',async t=>{
 const {mountGoalTeam}=await import('./goal_team.js');
 const previous={window:globalThis.window,document:globalThis.document,location:globalThis.location,
  history:globalThis.history,requestAnimationFrame:globalThis.requestAnimationFrame};
 t.after(()=>Object.assign(globalThis,previous));
 const root=new GoalElement('root');
 root.closest=selector=>selector==='[hidden]' && root.hidden ? root : null;
 Object.assign(globalThis,{
  window:{addEventListener(){}},
  document:{hidden:false,createElement:tag=>new GoalElement(tag),addEventListener(){}},
  location:{origin:'http://127.0.0.1:8765',href:'http://127.0.0.1:8765/?goal=wb-sign1#artifacts',pathname:'/',search:'?goal=wb-sign1',hash:'#artifacts'},
  history:{
   state:null,
   pushState(_s,_t,u){
    const parsed=new URL(String(u),'http://127.0.0.1:8765');
    globalThis.location.href=parsed.href; globalThis.location.search=parsed.search; globalThis.location.hash=parsed.hash;
   },
   replaceState(_s,_t,u){
    const parsed=new URL(String(u),'http://127.0.0.1:8765');
    globalThis.location.href=parsed.href; globalThis.location.search=parsed.search; globalThis.location.hash=parsed.hash;
   },
  },
  requestAnimationFrame:()=>{},
 });
 t.mock.method(globalThis,'setInterval',()=>0);
 const candidate={assignment:'a'.repeat(32),sequence:1,state:'pending',artifact_sha256:'b'.repeat(64)};
 const row={
  id:'wb-sign1',status:'AUTHORIZED',revision:3,goal_revision:1,acceptance_revision:1,
  allow_model_input:true,
  journey:{station:'decision',anchor:'artifacts',artifact_review:true},
  execution:{status:'awaiting_artifact_review',goal_execution:{artifact_reviews:[candidate]}},
 };
 let resolveAccept, outerRefreshes=0;
 const team=mountGoalTeam(root,{
  initial:{drafts:[row]},
  inlineShell:true,
  formalModelInputConsent:true,
  request:async(path)=>{
   if(path==='/api/outer') { outerRefreshes++; return {drafts:[row]}; }
   if(path==='/api/outer/get') return row;
   if(path==='/api/outer/accept_artifact') return new Promise(resolve=>{resolveAccept=resolve;});
   return {};
  },
 });
 await flushGoalUI();
 const acceptBtn=root.querySelectorAll('button').find(b=>b.id==='goal-accept-artifact');
 assert.ok(acceptBtn,'accept artifact button should render');
 acceptBtn.onclick();
 const dialog=root.querySelector('dialog');
 assert.equal(dialog.open,true);
 dialog.querySelectorAll('button')[1].onclick();
 await flushGoalUI();
 assert.ok(resolveAccept,'accept_artifact request should be in flight');

 // 退出工单并重新打开同一张工单的 progress 面板（内嵌模式用 goal_panel 标识面板）
 team.openLedger('');
 team.open('wb-sign1','progress');
 assert.equal(new URL(globalThis.location.href).searchParams.get('goal_panel'),'progress');
 const refreshesBefore=outerRefreshes;
 resolveAccept({ok:true});
 await flushGoalUI();
 assert.equal(new URL(globalThis.location.href).searchParams.get('goal_panel'),'progress','stale accept_artifact receipt must not overwrite reopened progress panel route');
 assert.ok(outerRefreshes>refreshesBefore,'stale perform completion should still refresh ticket status');
});

test('调用 deactivate 离开后重新打开同一张未变化工单，写操作仍可正常执行',async t=>{
 const {mountGoalTeam}=await import('./goal_team.js');
 const previous={window:globalThis.window,document:globalThis.document,location:globalThis.location,
  history:globalThis.history,requestAnimationFrame:globalThis.requestAnimationFrame};
 t.after(()=>Object.assign(globalThis,previous));
 const root=new GoalElement('root');
 root.closest=selector=>selector==='[hidden]' && root.hidden ? root : null;
 Object.assign(globalThis,{
  window:{addEventListener(){}},
  document:{hidden:false,createElement:tag=>new GoalElement(tag),addEventListener(){}},
  location:{origin:'http://127.0.0.1:8765',href:'http://127.0.0.1:8765/?goal=wb-reopen#tasks',pathname:'/',search:'?goal=wb-reopen',hash:'#tasks'},
  history:{
   state:null,
   pushState(_s,_t,u){
    const parsed=new URL(String(u),'http://127.0.0.1:8765');
    globalThis.location.href=parsed.href; globalThis.location.search=parsed.search; globalThis.location.hash=parsed.hash;
   },
   replaceState(_s,_t,u){
    const parsed=new URL(String(u),'http://127.0.0.1:8765');
    globalThis.location.href=parsed.href; globalThis.location.search=parsed.search; globalThis.location.hash=parsed.hash;
   },
  },
  requestAnimationFrame:()=>{},
 });
 t.mock.method(globalThis,'setInterval',()=>0);
 const row={
  id:'wb-reopen',status:'AUTHORIZED',revision:2,goal_revision:1,acceptance_revision:1,
  allow_model_input:true,journey:{station:'decision',stop:true},
 };
 let stopCalls=0;
 const team=mountGoalTeam(root,{
  initial:{drafts:[row]},
  inlineShell:true,
  formalModelInputConsent:true,
  request:async(path)=>{
   if(path==='/api/outer') return {drafts:[row]};
   if(path==='/api/outer/get') return row;
   if(path==='/api/outer/stop') { stopCalls++; return {ok:true}; }
   return {};
  },
 });
 await flushGoalUI();
 // 侧栏切换停用工单舞台，随后重新打开完全相同的工单和分区
 root.hidden=true;
 team.deactivate();
 root.hidden=false;
 team.open('wb-reopen','progress');
 await flushGoalUI();
 const stopBtn=root.querySelector('#goal-stop');
 assert.ok(stopBtn,'stop button must re-render after deactivate + reopen');
 stopBtn.onclick();
 const dialog=root.querySelector('dialog');
 assert.equal(dialog.open,true);
 dialog.querySelectorAll('button')[1].onclick();
 await flushGoalUI();
 assert.equal(stopCalls,1,'write action must succeed after deactivate + reopen of unchanged ticket');
});

test('服务端尚未配置默认小队但存在本机旧自定义配置时，徽标明确提示待保存同步并在保存后切换为已同步',async t=>{
 const {mountTeamProfileControl}=await import('./goal_team.js');
 const previous={document:globalThis.document,Option:globalThis.Option,Event:globalThis.Event};
 t.after(()=>Object.assign(globalThis,previous));
 const listeners=new WeakMap();
 const origAdd=GoalElement.prototype.addEventListener;
 t.after(()=>{GoalElement.prototype.addEventListener=origAdd;});
 GoalElement.prototype.addEventListener=function(type,fn){
  const list=listeners.get(this) || [];
  list.push([type,fn]);
  listeners.set(this,list);
 };
 class SelectElement extends GoalElement {
  constructor(tag){super(tag); this.options=[];}
  replaceChildren(...children){super.replaceChildren(...children); this.options=children.filter(c=>c.tag==='option'); if(this.options.length && !this.options.some(o=>o.value===this.value)) this.value=this.options[0].value;}
 }
 globalThis.document={createElement:tag=>tag==='select'?new SelectElement(tag):new GoalElement(tag)};
 globalThis.Option=class extends GoalElement {constructor(text,value){super('option'); this.textContent=text; this.value=value;}};
 globalThis.Event=class {constructor(type){this.type=type;}};
 const baseOptions={
  roles:{lead:'负责人',implementer:'执行者'},
  role_descriptions:{lead:'拆分任务',implementer:'编码实现'},
  efforts:{high:'高',max:'最高'},
  defaults:{runtime:'codex-app-server',roles:{lead:'gpt-6.2-sol',implementer:'gpt-6.2-sol'},efforts:{lead:'high',implementer:'high'}},
  agents:{'codex-app-server':{label:'Codex',roles:['lead','implementer'],models:{'gpt-6.2-sol':'GPT-6.2 Sol','gpt-6.2-astra':'GPT-6.2 Astra'},efforts:['high','max']}},
  saved_defaults:null,
  saved_defaults_configured:false,
 };
 const legacyLocal={implementer:{runtime:'codex-app-server',model:'gpt-6.2-astra',effort:'max'}};
 let panelNode=null;
 const ctrl=mountTeamProfileControl(
  {after(node){panelNode=node;}},
  async()=>baseOptions,
  {initial:legacyLocal, onSave:async()=>'已保存为本机默认小队。'},
 );
 await ctrl.load({force:true});
 const badge=panelNode.querySelector('.team-profile-badge');
 assert.deepEqual(ctrl.choices(),legacyLocal);
 assert.equal(badge.textContent,'仅本机旧配置 · 点保存同步到服务端');
 await ctrl.reload();
 assert.equal(badge.textContent,'仅本机旧配置 · 点保存同步到服务端');
 const saveBtn=panelNode.querySelector('.team-profile-save');
 const saveClick=(listeners.get(saveBtn) || []).find(([type])=>type==='click')?.[1];
 await saveClick();
 assert.equal(badge.textContent,'本机已同步 · 跨浏览器通用');
});

test('重复刷新目录时持续保留用户未保存的推理强度草稿，不因下拉框回退清除不可用标记',async t=>{
 const {mountTeamProfileControl}=await import('./goal_team.js');
 const previous={document:globalThis.document,Option:globalThis.Option,Event:globalThis.Event};
 t.after(()=>Object.assign(globalThis,previous));
 const listeners=new WeakMap();
 const origAdd=GoalElement.prototype.addEventListener;
 t.after(()=>{GoalElement.prototype.addEventListener=origAdd;});
 GoalElement.prototype.addEventListener=function(type,fn){
  const list=listeners.get(this) || [];
  list.push([type,fn]);
  listeners.set(this,list);
 };
 class SelectElement extends GoalElement {
  constructor(tag){super(tag); this.options=[];}
  replaceChildren(...children){super.replaceChildren(...children); this.options=children.filter(c=>c.tag==='option'); if(this.options.length && !this.options.some(o=>o.value===this.value)) this.value=this.options[0].value;}
 }
 globalThis.document={createElement:tag=>tag==='select'?new SelectElement(tag):new GoalElement(tag)};
 globalThis.Option=class extends GoalElement {constructor(text,value){super('option'); this.textContent=text; this.value=value;}};
 globalThis.Event=class {constructor(type){this.type=type;}};
 let allowXhigh=true;
 const loadOptions=async()=>({
  roles:{implementer:'执行者'},
  role_descriptions:{implementer:'编码实现'},
  efforts:{high:'高',xhigh:'超高'},
  defaults:{runtime:'codex-app-server',roles:{implementer:'gpt-6.2-sol'},efforts:{implementer:'high'}},
  agents:{
   'codex-app-server':{label:'Codex',roles:['implementer'],models:{'gpt-6.2-sol':'GPT-6.2 Sol'},efforts:['high']},
   'antigravity-cli':{label:'Google Antigravity',roles:['implementer'],models:{'gemini-4-neon':'Gemini 4 Neon'},efforts:allowXhigh?['high','xhigh']:['high']},
  },
  saved_defaults:null,
  saved_defaults_configured:true,
 });
 let panelNode=null;
 const ctrl=mountTeamProfileControl({after(node){panelNode=node;}},loadOptions,{onSave:async()=>'ok'});
 await ctrl.load({force:true});
 const selects=()=>panelNode.querySelectorAll('select');
 const saveBtn=panelNode.querySelector('.team-profile-save');
 // 用户选择 Antigravity + gemini-4-neon + xhigh，暂不保存
 selects()[0].value='antigravity-cli';
 (listeners.get(selects()[0]) || []).find(([type])=>type==='input')[1]();
 selects()[1].value='gemini-4-neon';
 (listeners.get(selects()[1]) || []).find(([type])=>type==='input')[1]();
 selects()[2].value='xhigh';
 (listeners.get(selects()[2]) || []).find(([type])=>type==='input')[1]();
 assert.equal(saveBtn.disabled,false);
 // 目录失去 xhigh 后连续两次 reload，必须持续维持不可用标记并禁用保存，不得静默改选为 high
 allowXhigh=false;
 await ctrl.reload();
 assert.equal(saveBtn.disabled,true,'first reload without xhigh must disable save');
 await ctrl.reload();
 assert.equal(saveBtn.disabled,true,'second reload must STILL remember user draft xhigh and keep save disabled');
 // xhigh 恢复后自动恢复原草稿并重新允许保存
 allowXhigh=true;
 await ctrl.reload();
 assert.equal(saveBtn.disabled,false,'restored xhigh must clear unavailable state');
 assert.equal(selects()[2].value,'xhigh');
});

test('内嵌工单提交补充后在回执前返回并重开输入新草稿，旧回执不得清空新输入的补充内容',async t=>{
 const {mountGoalTeam}=await import('./goal_team.js');
 const previous={window:globalThis.window,document:globalThis.document,location:globalThis.location,
  history:globalThis.history,requestAnimationFrame:globalThis.requestAnimationFrame,sessionStorage:globalThis.sessionStorage};
 t.after(()=>Object.assign(globalThis,previous));
 const storage=new Map();
 const root=new GoalElement('root');
 root.closest=selector=>selector==='[hidden]' && root.hidden ? root : null;
 Object.assign(globalThis,{
  window:{addEventListener(){}},
  document:{hidden:false,createElement:tag=>new GoalElement(tag),addEventListener(){}},
  location:{origin:'http://127.0.0.1:8765',href:'http://127.0.0.1:8765/?goal=wb-draft1&goal_panel=feedback#tasks',pathname:'/',search:'?goal=wb-draft1&goal_panel=feedback',hash:'#tasks'},
  history:{
   state:null,
   pushState(_s,_t,u){
    const parsed=new URL(String(u),'http://127.0.0.1:8765');
    globalThis.location.href=parsed.href; globalThis.location.search=parsed.search; globalThis.location.hash=parsed.hash;
   },
   replaceState(_s,_t,u){
    const parsed=new URL(String(u),'http://127.0.0.1:8765');
    globalThis.location.href=parsed.href; globalThis.location.search=parsed.search; globalThis.location.hash=parsed.hash;
   },
  },
  sessionStorage:{
   getItem:k=>storage.get(k) ?? null,
   setItem:(k,v)=>storage.set(k,String(v)),
   removeItem:k=>storage.delete(k),
  },
  requestAnimationFrame:()=>{},
 });
 t.mock.method(globalThis,'setInterval',()=>0);
 const row={
  id:'wb-draft1',status:'AUTHORIZED',revision:2,goal_revision:1,acceptance_revision:1,
  allow_model_input:true,ticket_team:{id:'wb-draft1'},journey:{station:'flight'},
 };
 let resolveSubmit;
 const team=mountGoalTeam(root,{
  initial:{drafts:[row]},
  inlineShell:true,
  formalModelInputConsent:true,
  request:async(path)=>{
   if(path==='/api/outer') return {drafts:[row]};
   if(path==='/api/outer/get') return row;
   if(path==='/api/outer/submit') return new Promise(resolve=>{resolveSubmit=resolve;});
   return {};
  },
 });
 await flushGoalUI();
 const field1=root.querySelector('#goal-supplement-text');
 assert.ok(field1,'supplement textarea should render');
 field1.value='第一次提交的补充';
 field1.oninput();
 root.querySelector('#goal-submit-supplement').onclick();
 root.querySelector('dialog').querySelectorAll('button')[1].onclick();
 await flushGoalUI();
 assert.ok(resolveSubmit,'submit request should be in flight');
 // 回执尚未返回时退出并重新打开同一工单，在同草稿键下写入新的补充内容
 root.hidden=true;
 team.deactivate();
 root.hidden=false;
 team.open('wb-draft1','feedback');
 await flushGoalUI();
 const field2=root.querySelector('#goal-supplement-text');
 assert.ok(field2);
 field2.value='重新打开后输入的新补充内容';
 field2.oninput();
 // 旧提交回执到达：必须清除旧请求指纹，但绝不能清空新草稿内容
 resolveSubmit({event_id:'evt-old-1'});
 await flushGoalUI();
 const saved=JSON.parse(storage.get('autoloop-goal-draft:wb-draft1/router-feedback') || '{}');
 assert.equal(saved.text,'重新打开后输入的新补充内容');
 assert.equal(saved.requests,undefined);
});

test('默认小队迁移保存进行中收到另一窗口的新版重载时，保留待迁移本地配置与编辑态不被静默覆盖',async t=>{
 const {mountTeamProfileControl}=await import('./goal_team.js');
 const previous={document:globalThis.document,Option:globalThis.Option,Event:globalThis.Event};
 t.after(()=>Object.assign(globalThis,previous));
 const listeners=new WeakMap();
 const origAdd=GoalElement.prototype.addEventListener;
 t.after(()=>{GoalElement.prototype.addEventListener=origAdd;});
 GoalElement.prototype.addEventListener=function(type,fn){
  const list=listeners.get(this) || [];
  list.push([type,fn]);
  listeners.set(this,list);
 };
 class SelectElement extends GoalElement {
  constructor(tag){super(tag); this.options=[];}
  replaceChildren(...children){super.replaceChildren(...children); this.options=children.filter(c=>c.tag==='option'); if(this.options.length && !this.options.some(o=>o.value===this.value)) this.value=this.options[0].value;}
 }
 globalThis.document={createElement:tag=>tag==='select'?new SelectElement(tag):new GoalElement(tag)};
 globalThis.Option=class extends GoalElement {constructor(text,value){super('option'); this.textContent=text; this.value=value;}};
 globalThis.Event=class {constructor(type){this.type=type;}};
 const base={
  roles:{implementer:'执行者'},
  role_descriptions:{implementer:'编码实现'},
  efforts:{high:'高',max:'最高'},
  defaults:{runtime:'codex-app-server',roles:{implementer:'gpt-6.2-sol'},efforts:{implementer:'high'}},
  agents:{'codex-app-server':{label:'Codex',roles:['implementer'],models:{'gpt-6.2-sol':'GPT-6.2 Sol','gpt-6.2-astra':'GPT-6.2 Astra'},efforts:['high','max']}},
 };
 const legacyLocal={implementer:{runtime:'codex-app-server',model:'gpt-6.2-astra',effort:'max'}};
 let serverConfigured=false;
 let serverSaved=null;
 let rejectSave;
 let panelNode=null;
 const ctrl=mountTeamProfileControl(
  {after(node){panelNode=node;}},
  async()=>({...base,saved_defaults:serverSaved,saved_defaults_configured:serverConfigured}),
  {
   initial:legacyLocal,
   onSave:()=>new Promise((_,reject)=>{rejectSave=reject;}),
  },
 );
 await ctrl.load({force:true});
 assert.deepEqual(ctrl.choices(),legacyLocal);
 assert.equal(ctrl.isDirty(),true,'unmigrated local config must be treated as dirty until saved');
 const saveBtn=panelNode.querySelector('.team-profile-save');
 const savePending=(listeners.get(saveBtn) || []).find(([type])=>type==='click')[1]();
 // 另一窗口抢先保存了服务端默认（清空为系统默认），同时本页触发目录 reload
 serverConfigured=true;
 serverSaved=null;
 await ctrl.reload();
 assert.deepEqual(ctrl.choices(),legacyLocal,'in-flight save reload must keep migrating local config');
 assert.equal(ctrl.isDirty(),true);
 // 收到 409 冲突报错后仍保留待迁移配置，不回退到服务端配置
 rejectSave(Error('409 冲突'));
 await savePending;
 assert.deepEqual(ctrl.choices(),legacyLocal);
 assert.equal(panelNode.querySelector('.team-profile-badge').textContent,'仅本机旧配置 · 点保存同步到服务端');
});

test('工单 SSE 提示核对当前服务端状态，时钟、确认框和后退互不覆盖',async t=>{
 const {mountGoalTeam}=await import('./goal_team.js');
 const previous=Object.fromEntries(['window','document','location','history','EventSource','requestAnimationFrame'].map(key=>[key,globalThis[key]]));
 t.after(()=>Object.assign(globalThis,previous));
 const root=new GoalElement('root');
 const windowHandlers=new Map(), sources=[];
 class TestStream {
  constructor(url){this.url=url;this.listeners=new Map();sources.push(this);}
  addEventListener(type,fn){this.listeners.set(type,fn);}
  emit(type,data){this.listeners.get(type)?.({data:JSON.stringify(data)});}
  close(){this.closed=true;}
 }
 const location=new URL('http://localhost/?goal=wb-first#tasks');
 Object.assign(globalThis,{
  window:{addEventListener(type,fn){windowHandlers.set(type,fn);}},location,history:{replaceState(){},pushState(){}},
  document:{hidden:false,createElement(tag){
   const node=new GoalElement(tag);
   if(tag==='dialog'){
    const events=new Map();
    node.addEventListener=(event,fn)=>events.set(event,fn);
    node.close=()=>{node.open=false;events.get('close')?.();};
   }
   return node;
  },addEventListener(){}},
  EventSource:TestStream,requestAnimationFrame:()=>{},
 });
 const ticks=[];
 t.mock.method(globalThis,'setInterval',fn=>{ticks.push(fn);return ticks.length;});
 const first={id:'wb-first',name:'服务端第一版',status:'AUTHORIZED',revision:1,allow_model_input:true,
  journey:{station:'flight',stop:true},live_activity:{active:true,phase:'execute',role_elapsed_seconds:1}};
 const second={...first,id:'wb-second',name:'下一张工单'};
 let current=first, requests=0;
 const team=mountGoalTeam(root,{initial:{drafts:[first,second]},request:async(path,body)=>{
  requests++;
  if(path==='/api/outer')return {enabled:true,drafts:[current,second]};
  return body.ticket_id==='wb-first'?current:second;
 }});
 await flushGoalUI();
 assert.match(sources[0].url,/ticket_id=wb-first$/);

 current={...first,name:'手动核对的新状态',revision:2};
 await team.refresh();
 sources[0].emit('snapshot',{enabled:true,drafts:[first,second],ticket:first});
 assert.equal(root.querySelector('#goal-ticket-title').textContent,current.name);
 await flushGoalUI();
 assert.equal(root.querySelector('#goal-ticket-title').textContent,current.name);
 const heading=root.querySelector('#goal-ticket-title');
 const beforeClock=requests;
 sources[0].emit('snapshot',{enabled:true,drafts:[first,second],ticket:{...first,live_activity:{...first.live_activity,role_elapsed_seconds:2}}});
 await flushGoalUI();
 assert.equal(requests,beforeClock);
 assert.equal(root.querySelector('#goal-ticket-title'),heading);

 root.querySelector('#goal-stop').onclick();
 const dialog=root.querySelector('dialog');
 const beforeConfirm=requests;
 current={...current,name:'确认期间的更新',revision:3};
 sources[0].emit('snapshot',{enabled:true,drafts:[current,second],ticket:current});
 await flushGoalUI();
 assert.equal(requests,beforeConfirm);
 assert.equal(dialog.open,true);
 dialog.close();
 await flushGoalUI();
 assert.equal(root.querySelector('#goal-ticket-title').textContent,current.name);

 location.search='?goal=wb-second';
 windowHandlers.get('popstate')();
 assert.equal(sources[0].closed,true);
 assert.match(sources[1].url,/ticket_id=wb-second$/);
 sources[0].emit('snapshot',{enabled:true,drafts:[current,second],ticket:current});
 await flushGoalUI();
 assert.equal(root.querySelector('#goal-ticket-title').textContent,second.name);
 windowHandlers.get('pagehide')();
 assert.equal(sources[1].closed,true);
 for(const tick of [...ticks])tick();
 assert.equal(sources.length,2);
 team.deactivate();
});
