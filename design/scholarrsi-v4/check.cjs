// node check.cjs [path to an installed Chromium browser] [optional screenshot directory]
const {chromium}=require('playwright'),path=require('node:path'),assert=require('node:assert/strict'),{pathToFileURL}=require('node:url');
(async()=>{
 const browser=await chromium.launch({executablePath:process.argv[2]||undefined,headless:true});
 try{
 const page=await browser.newPage({viewport:{width:1440,height:920}});
 const errs=[];
 page.on('pageerror',e=>{errs.push(e.message);console.error(e)});
 page.on('console',m=>{if(m.type()==='error')console.log(m.text())});
 await page.route(/^https?:/,r=>r.abort());
 page.setDefaultTimeout(2500);
 const at=a=>page.locator('[data-a="'+a+'"]:visible').first(),hit=a=>at(a).click(),ok=t=>page.getByText(t,{exact:false}).first().waitFor();
 const submit=()=>page.locator('#modal button[type="submit"]').click();
 const snap=async n=>{if(process.argv[3])await page.screenshot({path:path.join(process.argv[3],n+'.png')})};
 await page.goto(pathToFileURL(path.join(__dirname,'index.html')).href);await ok('继续上次工作');
 assert(await page.evaluate(()=>document.querySelector('.send').getBoundingClientRect().bottom<=innerHeight));
 await snap('home');await hit('go:papers');assert.equal(await page.locator('[data-a="new"]:visible').count(),1);
 await snap('collection');await hit('edit:B:0');await ok('引用此稿的章节');await hit('edit:D:3');await ok('跨中心泛化与外部验证');await hit('go:home');
 await hit('edit:D:3');await snap('chapter');await hit('pane:proof');await ok('原始依据');await hit('pane:review');await hit('preview');await hit('accept');await hit('history');await hit('restore:0');await hit('history');await ok('恢复自 v1');await hit('close');
 await hit('go:papers');await hit('thesis:D');await hit('map');await submit();await hit('tab:defend');
 await hit('go:papers');await hit('edit:A:0');await hit('tab:submit');await hit('venue');await page.fill('[name=plan]','示例要求');await submit();await page.locator('[data-check]').first().check();
 await hit('tab:reply');await hit('reply:A');await page.fill('[name=text]','示例回复');await submit();await hit('resolve:A');await hit('tab:write');await hit('manual');await page.fill('[name=text]','Revised');await submit();await hit('tab:reply');await ok('正文已变动');assert(await at('resolve:A').isDisabled());
 await hit('go:lessons');await snap('lessons');
 for (const id of ['A2','B1','C1'])await page.locator('[data-pick="'+id+'"]').click();
 assert(await at('synthesize').isDisabled());await page.locator('[data-pick="B1"]').click();
 await hit('synthesize');await hit('evidence:A1');await hit('close');await hit('approve');await hit('apply:0');await page.locator('[value=D]').check();await submit();await hit('edit:D:3');await ok('已加入自查');await page.reload();await ok('已加入自查');
 await hit('go:lessons');await hit('tab:saved');await hit('unapprove:0');await submit();await hit('tab:choose');await hit('mode:read');await hit('synthesize');await hit('discard');
 await hit('go:library');await hit('tab:idea');await hit('idea');await hit('close');
 await hit('go:experiments');await hit('record:0');await submit();
 await hit('go:skills');await hit('enable:2');await hit('go:lessons');assert(await at('synthesize').isDisabled());await hit('go:skills');await hit('enable:2');
 assert.equal(await page.locator('.rail [data-a="go:thesis"]').count(),0);
 await hit('go:papers');await hit('tab:项目');await hit('new');await page.fill('[name=title]','新课题');await submit();await hit('attach');await page.locator('[value=B]').check();await submit();await ok('关联论文');
 assert(await at('edit:B:0').isVisible());
 await hit('attach');await page.locator('[value=B]').uncheck();await submit();await ok('可以关联已有论文');
 assert.equal(await at('edit:B:0').count(),0);
 await hit('new');await page.selectOption('[name=type]','博士论文');await page.fill('[name=title]','新学位论文');await submit();await hit('chapter');await page.fill('[name=title]','研究设计');await submit();await ok('研究设计');
 await hit('go:papers');await hit('tab:期刊论文');await hit('edit:C:0');await ok('稿件写作');await hit('tab:submit');await ok('新增贡献');
 await page.locator('[data-check]').last().check();await hit('venue');await ok('文章类型、作者指南');await page.fill('[name=plan]','返修第 2 轮');await submit();
 assert.equal(await page.locator('[data-check]:checked').count(),0);
 await hit('tab:reply');await ok('回复草稿');
 await hit('go:papers');await hit('tab:会议论文');assert(await at('edit:B:0').isVisible());
 await hit('new');await page.fill('[name=title]','示例 <article>');await submit();await ok('示例 <article>');
 await hit('go:home');await page.fill('.composer textarea','总结多篇论文的经验');await page.locator('.send').click();await ok('候选经验');
 await hit('settings');await hit('reset');await submit();
 for (const width of [1280,768,390,320]){
 await page.setViewportSize({width,height:844});
 for (const view of ['home','thesis','paper','papers','project','library','experiments','reviews','lessons','skills']){
 await page.evaluate(v=>v==='paper'?edit('B',0):v==='project'?go(v,'','G1'):go(v),view);
 const overflow=await page.evaluate(()=>['body','main','.toolbar'].filter(q=>{const e=document.querySelector(q);return e.scrollWidth>e.clientWidth+1}));
 assert.deepEqual(overflow,[],view+' '+width+' overflow '+overflow);
 if(width===390&&view==='home')await snap('mobile');
 }
 }
 assert.deepEqual(errs,[]);console.log('PASS: shared project and paper list, attach/detach, journal checklist, edit, restore, comparison, stale review, reuse, revoke, skills, responsive layouts');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
