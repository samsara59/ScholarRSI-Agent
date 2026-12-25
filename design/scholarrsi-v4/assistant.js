'use strict';
function advice(){
 const view=st.page,has=historyOf('D-3').length;
 const actions=[
 ['edit:D:3','核对第 4 章的结论','FileSearch',0],
 ['go:lessons','总结多篇论文的经验','Layers',2],
 ['go:experiments','设计补充实验','FlaskConical',1],
 ['go:library:idea','对照文献构思选题','Lightbulb',3],
 ['go:thesis:defend','准备博士论文答辩','GraduationCap',0],
 [view==='paper'?'tab:reply':'go:reviews','检查审稿回复','MessagesSquare',writingSkill(st.id)]
 ];
 const spec={
 home:[has?'回看这次修订':'先核对一个关键结论',has?'第 4 章已有修订记录。下一步可核对中心划分，再设计补充验证。':'第 4 章提到了对新中心的泛化，但关联的论文 B 只按患者划分了数据。建议先核对两处表述。',[0,2,1]],
 thesis:['检查研究贡献','小论文与章节的关系只是起点。建议先明确每章回答的问题，再核对几项研究之间共享的样本和独立贡献。',[0,4,1]],
 paper:isJournal(st.id)?['核对本轮返修','先确认编辑决定和当前送审版本。如果由会议稿扩展，建议单列新增贡献、复用部分与证据。',[5,1]]:['检查投稿证据','先把目标会议要求和数据分开核对。回复审稿人时，请标出修改位置及尚未完成的验证。',[5,2,1]],
 project:['项目进展','在这里汇集同一课题的论文和实验。移除关联不会删除稿件。',[1,3,2]],
 papers:['从哪里开始？','直接打开论文继续写作。进入项目可集中查看关联的稿件和实验，或把已有论文加入项目。',[1,5,3]],
 experiments:['先确定要验证的结论','对于论文 B，可以完整留出一个中心。先检查训练、调参和测试的患者是否重叠。',[0,3,1]],
 reviews:['保留审稿人的原意','将回复分成已完成的修改与计划中的补充实验，逐条绑定版本和位置。',[1,2,0]],
 library:['核对选题的反例','先看最近邻工作与可能的替代解释，记录仍然需要验证的问题。',[3,2,1]],
 lessons:['怎样判断经验值得复用？','回看原文，分清同一篇的多个版本与独立的研究。选择适用范围，再尝试应用到另一篇稿件。',[0,5,3]],
 skills:['按任务使用技能','项目中的技能定义可直接查阅。外部扩展只提供来源链接，本次不会下载、调用或上传论文。',[1,3,4]]
 }[view];
 const act=spec[2].map(n=>actions[n]).filter(v=>!st.off.includes(v[3]));
 return `<div class="scope">${ic('Link2',15)} ${isDoc()?esc(shortName(st.id)+' · '+docRow()[0]):view==='project'?esc(group(st.id).title):navs.find(v=>v[0]===view)[1]}</div><div class="as-title">${spec[0]}</div><p>${spec[1]}</p>
 ${view==='home'?`<div class="wrap">${btn('evidence:B1','论文 B · § 3.1','Quote','chip')}${btn('edit:D:3','第 4 章','FileText','chip')}</div>`:''}
 <hr><div class="meta mb">建议操作</div>${act.map(([a,t,i])=>btn(a,t+ic('ArrowUpRight',14),i,'prompt')).join('')||link('go:skills','管理技能')}`
}
function side(){
 const show=isEditor(),mode=show?st.rt:'assistant',chat=st.chat[context()];
 let b='';
 if(mode==='review'){
 const r=docRow(),done=historyOf().length,id=st.id;
 const disabled=st.off.includes(writingSkill(id));
 b=`<div class="scope">${ic('MessageSquareText',15)} ${shortName(id)} · ${esc(r[0])}</div>`;
 if(isNew(id)||disabled)b+=`<p>${disabled?'关联技能已停用。':'新建内容暂不提供自动评审，示例模型未连接。'}</p>${disabled?link('go:skills','管理技能'):link('manual','手动修订')}`;
 else b+=`<div class="mt">${tag(done?'已修改 · 待复核':'证据待核查',done?'blue':'amber')}</div><div class="as-title">${esc(r[4])}</div><p>${esc(r[5])}</p>
 ${btn('pane:proof',esc(r[6]),'Quote','prompt')}
 <div class="controls mt">${done?btn('history','查看历史','History')+link('manual','继续修改'):st.preview?primary('accept','采纳修改','Check')+link('cancel','取消'):primary('preview','预览修改','FilePenLine')}</div><hr>
 <div class="meta">${id==='D'?'博士论文统稿':'稿件评审'} · 预设示例</div>
 ${id==='B'||id==='D'&&st.sec===3?link('task:1','查看补充实验方案','FlaskConical'):''}`
 }else if(mode==='proof'){
 const r=docRow(),src=isThesis(st.id)?mapOf()[st.sec]:null;
 b=`<div class="scope">${ic('BookOpen')} 原始依据 · 示例</div><div class="as-title">${esc(r[6])}</div><div class="note mt8">${esc(r[7])}</div><p>${esc(r[5])}</p>${src?btn(editAction(src),'打开关联稿件 · '+shortName(src),'Link2','prompt'):''}${link('pane:review','返回评审','ArrowLeft')}`
 }else b=advice()+(chat?`<div class="answer"><div class="bubble">${esc(chat.q)}</div><p>${esc(chat.text)}</p>${link(chat.a,chat.label,'ArrowRight')}</div>`:'');
 return `<div class="assistanthead"><strong><span class="blue">${ic('Sparkles',18)}</span>科研助手</strong>${tag('示例模式','blue')}<span class="spacer"></span>${ib('toggle','X','关闭侧栏')}</div>
 ${show?tabs([['review','评审'],['proof','证据'],['assistant','助手']],mode,'pane').replace('class="tabs"','class="panes"'):''}
 <div class="sidebody">${b}</div>
 ${mode==='assistant'?`<div class="chatfooter"><form class="composer" data-form="ask"><textarea name="q" rows="2" aria-label="向科研助手提问" maxlength="550" required placeholder="试试“总结多篇论文的经验”"></textarea><div class="spread"><span class="scope">${ic('Paperclip',14)} ${isDoc()?esc(shortName(st.id)):'当前课题'}</span><button type="submit" class="send" aria-label="发送">${ic('ArrowUp',17)}</button></div></form><div class="meta mt8">本地示例回复 · 未连接模型</div></div>`:''}`
}
const context=()=>[st.page,st.tab,st.id,st.sec].join('/');
function ask(q){
 const flows=[[/经验|总结|多篇|复盘/,'可选择论文与修订稿，生成带出处和例外条件的候选经验。','go:lessons','选择论文',2],
 [/答辩/,'可以从研究主线、独立验证与个人贡献三个方面演练。','go:thesis:defend','查看答辩问题',0],
 [/文献|选题|想法/,'可以从支持证据和相反解释两方面检查候选选题。','go:library:idea','进入选题论证',3],
 [/实验|验证|中心/,'可对照具体协议核对现有记录与待补实验。','go:experiments','查看实验记录',1],
 [/期刊|返修|投稿信/,'核对作者指南、版本差异、编辑决定与回复依据。','go:papers:期刊论文','查看期刊论文',4],
 [/审稿|回复|会议|投稿/,'对照原始意见与修改位置，再确认回复。','go:reviews','查看审稿与回复',1],
 [/博士|大论文|主线/,'可检查研究主线、章节贡献和每篇成果的关联。','go:thesis','查看博士论文',0],
 [/修改|证据|改稿|写作/,'定位原句后可以对照证据，预览段落差异。',editAction(...st.last),'打开最近稿件',writingSkill(st.last[0])]];
 let [,text,a,label,key]=flows.find(([re])=>re.test(q))||[null,'此处只演示任务分流。可试试“检查证据”“总结经验”或“准备答辩”。','about','了解演示范围',-1];
 if(st.off.includes(key)){text='对应技能已停用。';a='go:skills';label='管理技能'}
 st.chat[context()]={q,text,a,label};draw(true);$('.sidebody').scrollTop=$('.sidebody').scrollHeight
}
