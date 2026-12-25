'use strict';
const freshSection=(title,text)=>[title,'',text||'在这里写下研究问题。','','待人工核对','暂无评审记录。','未关联材料','新稿尚无证据，请先核对实验。'];
function change(text,reason){
 const k=versionKey();if(text===current()){notify('内容没有变化');return}
 (st.edits[k]??=[]).push({text,reason});if(st.sec===0)delete st.resolved[st.id];
 st.preview=false;st.rt='review';overlay=false;draw(true);notify('已保留旧版，新版为 v'+(historyOf().length+1))
}
function query(v){
 const xs=[...st.projects.map(g=>['project:'+g.id,g.title,'项目','Folder']),['go:thesis',thesisName,'博士论文','GraduationCap'],...navs.map(x=>['go:'+x[0],x[1],'工作区',x[2]]),...st.papers.map(p=>[editAction(p.id),p.title,shortName(p.id)+' · '+p.venue,'FileText']),...st.chapters.map((r,i)=>[editAction('D',i),r[0],'博士论文 · 第 '+(i+1)+' 章','GraduationCap']),...refs.map((r,i)=>['ref:'+i,r[1],r[0],'BookOpen']),...st.tasks.map((r,i)=>['task:'+i,r[1],shortName(r[0]),'FlaskConical']),...st.lessons.map(l=>['go:lessons:saved',l.rule,'个人经验库','Layers'])];
 $('#hits').innerHTML=xs.filter(x=>(x[1]+x[2]).toLowerCase().includes(v.trim().toLowerCase())).map(x=>line(...x)).join('')||empty('未找到相符的内容')
}
function respond(a){
 const [cmd,x,y]=a.split(':'),j=Number(x);
 const ui=$('#modal');if(ui.open)ui.close();
 const p=st.page==='paper'?find(st.id):null;
 switch(cmd){
 case 'close':return;
 case 'go':return go(x,y);
 case 'edit':return edit(x,y);
 case 'project':return go('project','',x);
 case 'thesis':return go('thesis','',x);
 case 'groupedit':return form(a,'编辑项目',field('项目名称','title',group(st.id).title)+field('研究目标','text',group(st.id).goal,true,false),'保存项目');
 case 'attach':return form(a,'管理关联论文','<small>取消勾选仅解除关联，原稿和历史版本继续保留。</small>'+allDocs().map(id=>`<label class="check"><input type="checkbox" name="doc" value="${id}" ${group(st.id).docs.includes(id)?'checked':''}><span>${esc(nameOf(id))}</span></label>`).join(''),'保存关联');
 case 'chapter':return form(a,'新增章节',field('章节标题','title')+field('正文段落','text','',true,false),'新增并打开');
 case 'tab':return go(st.page,x,st.id,st.sec);
 case 'menu':if(mobile())fly=!fly;else compact=!compact;break;
 case 'toggle':if(narrow()){fold=false;overlay=!overlay}else fold=!fold;break;
 case 'pane':st.rt=x;overlay=narrow();fold=false;break;
 case 'about':return modal('医学影像研究 · 示例空间',`<div class="stack"><p>独立交互原型。稿件、评审、实验和助手回复均为演示内容，不代表真实研究结果。</p><p>从工作台继续修改第 4 章，或在项目与论文中检查会议论文。跨论文经验允许对照多篇稿件，查看原文、确认、应用和撤回。</p><div class="note">变更只在此浏览器中保存。请勿输入真实的未发表内容。页面不读取项目数据库，不调用模型。</div>${btn('settings','原型设置','Settings2')}</div>`);
 case 'settings':return modal('原型设置',`<p>本机示例数据 · ${local?'浏览器存储':'临时模式'}</p><div class="note mt">恢复示例只清除本原型里的新增稿件、修订和选择，科研数据库不受影响。</div><div class="controls end mt">${btn('reset','恢复示例数据','RotateCcw')}</div>`);
 case 'reset':return form('reset','恢复初始示例？','<p>原型里的所有本地修改将被清除。</p>','确认恢复');
 case 'search':modal('搜索工作空间','<input id="q" aria-label="搜索" placeholder="输入论文、章节或关键词…" autocomplete="off"><div id="hits" class="items mt"></div>');query('');$('#q').oninput=e=>query(e.target.value);$('#q').focus();return;
 case 'new':{
 const defaultType=st.page==='papers'&&categories.includes(st.tab)?st.tab:'会议论文';
 form('new','新建项目或论文',select('类型','type',categories.map(t=>[t,t]),defaultType)+field('名称','title')+'<div class="stack" id="extra"></div>','创建并打开');
 const picker=ui.querySelector('[name=type]');
 picker.onchange=()=>{const kind=picker.value;
 $('#extra').innerHTML=kind==='项目'?field('研究目标','text','',true,false):
 select('关联项目','group',[['','独立稿件'],...st.projects.map(g=>[g.id,g.title])],st.page==='project'?st.id:'')+
 (kind==='博士论文'?field('首章标题','chapter','绪论'):field(kind==='期刊论文'?'目标期刊（可留空）':'目标会议（可留空）','venue','',false,false))+field('起始段落（可留空）','text','',true,false)};
 picker.onchange();return}
 case 'map':return form('map','成果与博士论文章节',`<p class="dim s13">关联仅建立来源线索，原稿、引文和复用许可仍需逐项核对。</p>`+mapIndices().map(i=>select('第 '+(i+1)+' 章 · '+esc(rows(st.id)[i][0]),i,[['','独立撰写'],...st.papers.filter(q=>!isThesis(q.id)).map(q=>[q.id,shortName(q.id)+' · '+q.title])],mapOf()[i])).join(''),'保存关联');
 case 'venue':return form('venue','投稿设置',field(isJournal(p.id)?'目标期刊':'目标会议与年份','venue',p.venue)+field(isJournal(p.id)?'文章类型、作者指南、投稿信与本轮返修要求':'赛道、篇幅、匿名要求及官方来源','plan',st.plan[p.id]||'',true,false)+'<small>更换投稿要求后需重新核对清单。</small>','保存设置');
 case 'preview':if(!docRow()[3]||historyOf().length)return;st.preview=true;overlay=false;break;
 case 'cancel':st.preview=false;break;
 case 'accept':if(st.preview&&!historyOf().length&&docRow()[3])return change(docRow()[3],'采纳段落修改');return;
 case 'manual':return form('manual','编辑当前段落',field('修订文本','text',current(),true)+field('修改说明','reason','手动修改'),'保存新版本');
 case 'history':return modal('当前段落的修订记录',[{text:docRow()[2],reason:'初稿'},...historyOf()].map((h,i)=>`<div class="block mb"><div class="spread"><b>v${i+1} · ${esc(h.reason)}</b>${i===historyOf().length?tag('当前','blue'):link('restore:'+i,'恢复为新版','Undo2')}</div><p>${esc(h.text)}</p></div>`).reverse().join(''));
 case 'restore':return change(j?historyOf()[j-1].text:docRow()[2],'恢复自 v'+(j+1));
 case 'export':{
 const text=['# '+nameOf(st.id),'ScholarRSI 示例稿 · 不作研究证据',...rows(st.id).map((r,i)=>['## '+r[0],r[1],valueAt(st.id,i)].join('\n\n'))].join('\n\n');
 const node=document.createElement('a');node.href=URL.createObjectURL(new Blob([text],{type:'text/markdown;charset=utf-8'}));node.download='ScholarRSI-'+st.id+'-demo.md';node.click();setTimeout(()=>URL.revokeObjectURL(node.href),5000);return}
 case 'review':return go('reviews',x);
 case 'reply':{
 const r=find(x).sections[0],last=st.replies[x],v=historyOf(x+'-0').length+1;
 return form(a,'撰写回复 · '+shortName(x),`<div class="note">${esc(r[4])}</div><p class="dim s13">${esc(r[0])} · v${v} · ${esc(valueAt(x,0))}</p>`+field('逐条回复','text',last?.text||'',true)+field('修改位置与证据','source',last?.source||r[6]),'保存回复草稿')}
 case 'resolve':if(st.replies[x]?.v===historyOf(x+'-0').length+1)st.resolved[x]=!st.resolved[x];break;
 case 'ref':{const [key,t,l,e,id]=refs[j];return modal(t,`<div class="stack"><small>${key} · ${l} · 示例</small><div class="note">${e}</div>${btn(editAction(id),'查看'+shortName(id),'Link2')}</div>`)}
 case 'idea':if(st.idea)return respond('task:1');st.idea=true;persist();notify('已关联论文 B 的验证计划');return respond('task:1');
 case 'undoidea':st.idea=false;break;
 case 'task':{const [id,t,x1,m,r]=st.tasks[j];return modal(esc(t),`<div class="stack"><p>${esc(x1)}</p><div class="note">评价指标 · ${esc(m)}</div><p>当前记录 · ${esc(r)}</p>${j===1&&st.idea?tag('已关联选题 · 类别构成与模型排名','blue'):''}<div class="controls">${btn(editAction(id),'回看'+shortName(id),'FileText')}${primary('record:'+j,'更新记录','Pencil')}</div></div>`)}
 case 'newtask':return form(a,'新建实验方案',select('对应论文','id',st.papers.map(v=>[v.id,v.title]))+field('实验名称','title')+field('比较设置与数据划分','setup','',true)+field('评价指标','metrics'),'保存方案');
 case 'record':return form(a,'更新实验记录',field('观察结果、局限与原始材料位置','note',st.tasks[j][4],true)+'<small>手动记录不会自动验证正文结论或关闭评审意见。</small>','保存记录');
 case 'mode':st.reading=x==='read';st.picked=st.reading?['X1','Y1']:['A1','B1','C1'];break;
 case 'evidence':{
 const v=[...versions,...exemplars].find(v=>v[0]===x);
 return modal(v[2],`<div class="stack"><small>${v[3]} · 示例快照 ${x}</small><div class="note">${v[4]}</div><p>${v[5]}</p>${find(v[1])?btn(editAction(v[1]),'对照当前稿件','FileSearch'):''}</div>`)}
 case 'synthesize':{
 const c=chosen();if(new Set(c.map(v=>v[1])).size<2||st.off.includes(2))return;
 const read=st.reading;
 st.proposal={reading:read,refs:c.map(v=>v[0]),targets:[],rule:read?'写清比较条件，再说明结论的适用范围。':'逐条对照论文结论与实验设计能回答的问题。',scope:read?'含对照组的结果与讨论段':'从有限测试条件外推的实验结论',limit:read?'若协议图已明确标注比较条件，正文可直接引用图号。':'若有覆盖该场景的独立验证，核对证据后可保留较强结论。',test:read?'复用段落功能，独立组织本研究的语言和证据。':'在下一篇未参与总结的稿件中，记录命中的问题和误报，再判断这条经验是否有用。'};break}
 case 'discard':st.proposal=null;break;
 case 'amend':return form(a,'编辑候选经验',field('可执行检查项','rule',st.proposal.rule,true)+field('适用范围','scope',st.proposal.scope)+field('反例或例外条件','limit',st.proposal.limit,true),'更新候选');
 case 'approve':if(st.proposal){st.lessons.push(st.proposal);st.proposal=null;st.tab='saved';notify('已存入个人经验库，尚未应用到其他稿件')}break;
 case 'apply':{const l=st.lessons[j];return form(a,'加入稿件自查清单',`<div class="note">${esc(l.rule)}</div><p>勾选要应用的稿件。取消勾选会移除对应提示，正文保持不变。</p><div>${['D',...st.papers.map(v=>v.id)].map(id=>`<label class="check"><input type="checkbox" name="doc" value="${id}" ${l.targets.includes(id)?'checked':''}><span>${shortName(id)} · ${esc(nameOf(id))}</span></label>`).join('')}</div>`,'保存应用范围')}
 case 'unapprove':return form(a,'撤回个人经验？','<p>同步移除相关稿件的自查提示，保留稿件内容。</p>','撤回');
 case 'enable':st.off=st.off.includes(j)?st.off.filter(v=>v!==j):[...st.off,j];break;
 case 'remove':st.skills.splice(j-skillCatalog.length,1);st.off=st.off.filter(v=>v!==j).map(v=>v>j?v-1:v);break;
 case 'import':return form(a,'登记技能说明','<p class="dim">选取包含单行 name 与 description 的 SKILL.md。只保留两个字段，不执行文件内的内容。</p><input type="file" name="file" aria-label="读取技能说明" required accept=".md"><p id="err" class="amber" role="alert"></p>','登记到示例库');
 default:throw Error('Missing action '+a)
 }
 draw(true)
}
async function submit(e){
 const formEl=e.target,f=new FormData(formEl),[cmd,x]=formEl.dataset.form.split(':'),j=Number(x),v=k=>String(f.get(k)||'').trim();
 for(const input of formEl.querySelectorAll('input[required],textarea[required]'))if(!input.value.trim()){input.focus();input.setCustomValidity('请填写内容');input.reportValidity();input.oninput=()=>input.setCustomValidity('');return}
 if(cmd==='ask')return ask(v('q'));
 if(cmd==='import'){
 const file=f.get('file'),error=t=>$('#err').textContent=t;
 if(!file||file.size>256000)return error('请选择 250 KB 以内的文件。');
 const raw=await file.text();if(!formEl.isConnected)return;
 const yaml=raw.replace(/\r/g,'').match(/^---\n([\s\S]*?)\n---(?:\n|$)/)?.[1]||'';
 const meta=k=>(yaml.split('\n').find(a=>a.startsWith(k+':'))||'').slice(k.length+1).trim().replace(/^['"]|['"]$/g,'');
 const id=meta('name'),d=meta('description');
 if(!/^[a-z0-9-]{1,64}$/.test(id)||!d||/^[>|]/.test(d))return error('需要短横线或小写字母数字组成的名称，以及单行描述。');
 if([...skillCatalog,...st.skills].some(s=>s[1]===id))return error('同名技能已登记。');
 st.skills.push([id,id,d.slice(0,400),'','FileText']);st.off.push(skillCatalog.length+st.skills.length-1);
 }
 $('#modal').close();
 switch(cmd){
 case 'reset':st=seed();setupGroups();compact=fold=false;return go('home');
 case 'new':{
 if(v('type')==='项目'){
 const id='G'+(st.projects.length+1);st.projects.push({id,title:v('title'),goal:v('text'),docs:[]});return go('project','',id)
 }
 const id='P'+(st.papers.length+1),type=v('type');
 st.papers.push({id,title:v('title'),type,venue:v('venue')||'目标待定',tone:type==='博士论文'?'blue':type==='会议论文'?'purple':'green',maps:{},sections:[freshSection(v('chapter')||'Introduction',v('text'))]});
 if(v('group'))group(v('group')).docs.push(id);
 if(isThesis(id))return go('thesis','',id);
 return edit(id,0)}
 case 'chapter':rows(st.id).push(freshSection(v('title'),v('text')));return edit(st.id,rows(st.id).length-1);
 case 'groupedit':Object.assign(group(st.id),{title:v('title'),goal:v('text')});break;
 case 'attach':group(st.id).docs=f.getAll('doc');break;
 case 'map':mapIndices().forEach(n=>mapOf()[n]=v(n));break;
 case 'venue':{const p=find(st.id);if(p.venue!==v('venue')||(st.plan[p.id]||'')!==v('plan'))checklist(p).forEach((_,i)=>delete st.checks['submit-'+p.id+'-'+i]);p.venue=v('venue');st.plan[p.id]=v('plan');break}
 case 'manual':return change(v('text'),v('reason'));
 case 'reply':st.replies[x]={text:v('text'),source:v('source'),v:historyOf(x+'-0').length+1};delete st.resolved[x];break;
 case 'newtask':st.tasks.push([v('id'),v('title'),v('setup'),v('metrics'),'仅有设计，尚未执行。']);draw();$('main').scrollTop=$('main').scrollHeight;return;
 case 'record':st.tasks[j][4]=v('note');break;
 case 'amend':Object.assign(st.proposal,{rule:v('rule'),scope:v('scope'),limit:v('limit')});break;
 case 'apply':st.lessons[j].targets=f.getAll('doc');break;
 case 'unapprove':st.lessons.splice(j,1);break;
 }
 draw(true);notify('已更新本地示例')
}
document.addEventListener('click',e=>{const b=e.target.closest('button[data-a]');if(b&&!b.disabled){e.preventDefault();respond(b.dataset.a)}});
document.addEventListener('submit',e=>{e.preventDefault();submit(e)});
document.addEventListener('change',e=>{
 const b=e.target;
 if(b.dataset.check){st.checks[b.dataset.check]=b.checked;draw(true)}
 if(b.dataset.pick){st.picked=b.checked?[...st.picked,b.dataset.pick]:st.picked.filter(v=>v!==b.dataset.pick);draw(true)}
});
document.addEventListener('keydown',e=>{
 if(e.isComposing)return;
 if(e.key==='Escape'&&!$('#modal').open){overlay=fly=false;draw(true)}
 if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'&&!$('#modal').open){e.preventDefault();respond('search')}
 if(e.key==='Enter'&&!e.shiftKey&&e.target.name==='q'){e.preventDefault();e.target.form.requestSubmit()}
});
draw();
