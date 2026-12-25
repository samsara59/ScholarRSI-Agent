'use strict';
const dbkey='scholar-design-local-v4.1';
function seed(){return {papers:structuredClone(papers),chapters:structuredClone(chapters),tasks:structuredClone(exercises),checks:{},edits:{},maps:{2:'A',3:'B',4:'C'},plan:{},replies:{},resolved:{},skills:[],off:[],lessons:[],picked:['A1','B1','C1'],reading:false,proposal:null,idea:false,last:['D',3],tab:'',page:'home',id:'D',sec:3,rt:'assistant',preview:false,chat:{}}}
let st=seed(),local=true;
try{const saved=JSON.parse(localStorage.getItem(dbkey));if(saved?.chapters?.length===6)st=saved}catch{local=false}
function persist(){try{localStorage.setItem(dbkey,JSON.stringify(st))}catch{if(local)notify('浏览器存储不可用，本轮变更仅保留在当前页面');local=false}}
let compact=false,fold=false,fly=false,overlay=false,timeout;
const narrow=()=>matchMedia('(max-width:1090px)').matches;
const mobile=()=>matchMedia('(max-width:840px)').matches;
const find=id=>st.papers.find(p=>p.id===id);
function setupGroups(){
 if(!st.journalSkill){st.off=st.off.map(i=>i>=4?i+1:i);st.journalSkill=true}
 st.projects??=[{id:'G1',title:'医学影像分类与泛化',goal:'比较类别构成与采集中心变化对模型评价的影响。',docs:['D','A','B']}]}
setupGroups();
const isThesis=id=>id==='D'||find(id)?.type==='博士论文';
const isJournal=id=>find(id)?.type==='期刊论文';
const writingSkill=id=>isThesis(id)?0:isJournal(id)?4:1;
const group=id=>st.projects.find(g=>g.id===id);
const allDocs=()=>['D',...st.papers.map(p=>p.id)];
const groupsFor=id=>st.projects.filter(g=>g.docs.includes(id));
const mapOf=(id=st.id)=>id==='D'?st.maps:find(id).maps;
function referencesTo(paperId){
 return allDocs().filter(isThesis).flatMap(id=>
  Object.entries(mapOf(id)).filter(([,source])=>source===paperId).map(([n])=>
   link(editAction(id,n),esc(nameOf(id))+' · 第 '+(+n+1)+' 章','Link2')))
}
const mapIndices=()=>st.id==='D'?[2,3,4]:rows(st.id).map((_,i)=>i);
const isDoc=()=>st.page==='paper'||st.page==='thesis';
const isEditor=()=>isDoc()&&st.tab==='write';
const nameOf=id=>id==='D'?thesisName:find(id).title;
const rows=id=>id==='D'?st.chapters:find(id).sections;
const docRow=()=>rows(st.id)[st.sec];
const versionKey=()=>st.id+'-'+st.sec;
const historyOf=(k=versionKey())=>st.edits[k]||[];
const valueAt=(id,i)=>historyOf(id+'-'+i).at(-1)?.text??rows(id)[i][2];
const current=()=>valueAt(st.id,st.sec);
const shortName=id=>id==='D'?'博士论文':'论文 '+id;
const editAction=(id,i=0)=>'edit:'+id+':'+i;
const docTone=id=>id==='D'?'blue':find(id).tone;
const navs=[['home','研究工作台','House'],['papers','项目与论文','FolderOpen'],['library','文献与选题','BookOpen'],['experiments','实验记录','FlaskConical'],['reviews','审稿与回复','MessagesSquare'],['lessons','跨论文经验','Layers'],['skills','技能库','Boxes']];
function notify(msg){const n=$('#notice');n.textContent=msg;n.className='visible';clearTimeout(timeout);timeout=setTimeout(()=>n.className='',2900)}
function modal(title,html){const d=$('#modal');d.innerHTML=`<div class="dialoginner"><div class="spread"><h2 id="dialog-title">${title}</h2>${ib('close','X','关闭')}</div>${html}</div>`;if(!d.open)d.showModal()}
function form(action,title,body,submit){modal(title,`<form class="stack" data-form="${action}">${body}<div class="controls end">${btn('close','取消')}<button type="submit" class="btn primary">${submit}</button></div></form>`)}
function nav(){
 const key=isDoc()||st.page==='project'?'papers':st.page;
 const title=navs.find(x=>x[0]===key)[1];
 return `<button class="scrim" data-a="menu" aria-label="收起导航"></button><nav class="rail" aria-label="主导航">
 ${btn('go:home',mark+'<div>Scholar<span>RSI</span></div>','','brand')}
 ${navs.map(([id,t,i])=>(id==='papers'?'<div class="navcap">研究</div>':id==='lessons'?'<div class="navcap">经验与技能</div>':'')+btn('go:'+id,t+(id==='reviews'?`<span class="count">${pending().length}</span>`:''),i,'nav'+(id===key?' on':''),id===key?'aria-current="page"':'')).join('')}
  <div class="spacer"></div>
 ${btn('about','原型说明','CircleHelp','nav')}
 <div class="railfoot flex"><span class="user">研</span><div class="grow"><h4 class="s13">个人工作空间</h4><small>${local?'本机保存':'仅本次会话'}</small></div>${ib('settings','Settings2','原型设置')}</div></nav>
 <div class="stage"><header class="toolbar">
 ${ib('menu','PanelLeft','切换导航')}<span class="divider"></span><span class="crumb">${key===st.page?title:btn('go:papers',title,'','textbtn')+'　/　'+(st.page==='project'?'项目':isThesis(st.id)?'博士论文':find(st.id).type)}</span>
 <span class="preview">${tag('交互原型 · 示例数据')}</span><span class="spacer"></span>
 ${btn('search','<span>搜索项目与资料</span><kbd>Ctrl K</kbd>','Search','search','aria-label="搜索"')}
 ${primary('new','新建','Plus')}
 ${ib('toggle',fold?'PanelRight':'PanelRightClose','切换科研助手')}
 </header>`
}
function draw(keep=false){
 const pos=keep?$('main')?.scrollTop||0:0;
 const pages={home,project:projectPage,thesis:documentPage,paper:documentPage,papers:collection,library,experiments,reviews,lessons,skills};
 $('#app').innerHTML=`<div class="shell${compact?' compact':''}${fly?' fly':''}">${nav()}<div class="work ${fold?'focus':''} ${overlay?'show':''}"><main><div class="content">${pages[st.page]()}</div></main><aside class="side" aria-label="科研助手">${side()}</aside></div></div></div>`;
 $('main').scrollTop=pos;persist()
}
function go(page,tab='',id='',sec=0,pane='assistant'){
 fly=overlay=false;
 if(page==='thesis'&&!id)id='D';
 if(page==='paper'||page==='thesis'){
   tab=tab||(page==='thesis'?'outline':'write');
   if(tab==='write'){st.last=[id,sec];pane='review';fold=false}
 }
 Object.assign(st,{page,tab,id,sec,rt:pane,preview:false});draw()
}
const edit=(id,i)=>go(isThesis(id)?'thesis':'paper','write',id,Number(i));
const pending=()=>st.papers.filter(p=>!st.resolved[p.id]&&p.id.length===1);
function home(){
 const [id,k]=st.last,r=rows(id)[k],done=historyOf(id+'-'+k).length>0;
 const items=[];
 if(!historyOf('D-3').length)items.push(line('edit:D:3','核对第 4 章的跨中心泛化结论','博士论文  ·  4.2 节  ·  关联论文 B','FileSearch','amber',tag('待核查','amber')));
 if(pending().length)items.push(line('review:'+pending()[0].id,'回复审稿意见 · '+pending()[0].title,'论文 '+pending()[0].id+'  ·  '+pending()[0].venue,'MessagesSquare','blue',tag('待回复','blue')));
 if(!st.lessons.length)items.push(line('go:lessons','从三篇论文中总结修订经验','合并同稿版本，回看原始意见与修改结果','Layers','purple',tag('待整理','purple')));
 return head('研究工作台','从上次停下的地方，继续推进你的课题。')+`<section class="hero">${terrain()}<div class="copy">
 <div class="path">${ic('History',15)} 继续上次工作<span>·</span>${isThesis(id)?'博士论文':shortName(id)} ${isThesis(id)?' / 第 '+(k+1)+' 章':''}</div>
 <h2>${esc(id==='D'?r[0]:nameOf(id))}</h2>
 <p>${done?'已保留修订记录，可以继续写作或对照旧版。':esc(r[4])}</p>
 <div class="controls">${primary(editAction(id,k),'继续修订 '+ic('ArrowRight',15))}${isThesis(id)?link('thesis:'+id,'查看论文主线','Network'):link('go:papers','项目与论文','FolderOpen')}</div></div></section>`+
 section('待我处理',link('go:reviews','审稿与回复 '+ic('ArrowRight',14)),items.length)+`<div class="list">${items.join('')||empty('这一轮任务已处理，所有修订仍可回看。')}</div>`+
 section('项目与论文',link('go:papers','查看全部 '+ic('ArrowRight',14)))+`<div class="list">${groupLine(st.projects.at(-1))}${line('go:thesis',thesisName,'博士论文  ·  6 章','GraduationCap','blue',tag('统稿中','blue'),'docrow')}${[...st.papers].reverse().filter(x=>x.id.length>1).slice(0,1).concat(st.papers.slice(0,3)).map(p=>paperLine(p)).join('')}</div>`
}
function paperLine(p){
 const ctx=groupsFor(p.id).map(g=>g.title).join('、')||'独立稿件';
 const phd=isThesis(p.id);
 return line(phd?'thesis:'+p.id:editAction(p.id),p.title,ctx+'  ·  '+(phd?rows(p.id).length+' 章':p.venue),phd?'GraduationCap':'FileText',p.tone,tag(p.type,p.tone),'docrow')
}
function groupLine(g){return line('project:'+g.id,g.title,'关联 '+g.docs.length+' 篇论文','Folder','amber',tag('项目','amber'),'docrow')}
const docLine=id=>paperLine(id==='D'?{id,title:thesisName,type:'博士论文',tone:'blue'}:find(id));
const categories=['项目','博士论文','会议论文','期刊论文'];
function collection(){
 const f=st.tab||'all',projects=f==='all'||f==='项目'?[...st.projects].reverse():[];
 const docs=allDocs().filter(id=>f==='all'||f===(id==='D'?'博士论文':find(id).type));
 return head('项目与论文','集中管理课题和稿件。论文可独立撰写，也可关联到项目。')+
 tabs([['all','全部'],...categories.map(x=>[x,x])],f)+`<div class="list">${projects.map(groupLine).join('')+docs.map(docLine).join('')||empty('当前分类为空。')}</div>`
}
function projectPage(){
 const g=group(st.id);
 return link('go:papers','项目与论文','ArrowLeft')+head(esc(g.title),'研究项目',btn('groupedit','编辑项目','Pencil'))+
 `<div class="strip"><h3>研究目标</h3>${esc(g.goal||'暂未填写')}</div>`+section('关联论文',link('attach','管理关联','Link2'),g.docs.length)+
 `<div class="list">${g.docs.map(docLine).join('')||empty('可以关联已有论文，或在此项目中新建。')}</div><div class="mt">${btn('new','在项目中新建论文','Plus')}</div>`+
 section('关联实验')+`<div class="list">${st.tasks.map(([id,t],i)=>g.docs.includes(id)?line('task:'+i,t,shortName(id),'FlaskConical','green'):'').join('')||empty('尚无关联实验。')}</div>`
}
