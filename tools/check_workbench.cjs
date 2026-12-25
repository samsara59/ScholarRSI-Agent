/* Invoked by smoke_workbench.py on a disposable loopback instance. */
const {chromium}=require('playwright'), assert=require('node:assert/strict'),path=require('node:path');
(async()=>{
 const [, ,url,pdf,executablePath,out]=process.argv;
 const b=await chromium.launch({executablePath:executablePath||undefined,headless:true});
 const page=await b.newPage({viewport:{width:1440,height:920}});
 const errors=[];
 page.on('pageerror',e=>{errors.push(e.message); console.error(e.message)});
 page.on('console',m=>{if(m.type()==='error')console.error(m.text())});
 await page.route(/^https?:/,r=>r.request().url().startsWith(url+'/')?r.continue():r.abort());
 page.setDefaultTimeout(3200);
 const visible=a=>page.locator('[data-a="'+a+'"]:visible').first();
 const hit=a=>visible(a).click(), fill=(k,v)=>page.locator('#modal [name="'+k+'"]').fill(v);
 const ok=t=>page.getByText(t,{exact:false}).first().waitFor();
 const submit=()=>page.locator('#modal button:not([type])').last().click();
 const snap=async n=>{if(out)await page.screenshot({path:path.join(out,n+'.png')})};
 try{
  await page.goto(url);await ok('第一篇论文');await hit('new');
  await page.selectOption('#modal [name=type]','project');await fill('title','跨场景识别研究');await submit();
  await ok('研究目标');
  for(const [idx,type] of ['CONFERENCE_PAPER','JOURNAL_ARTICLE','DISSERTATION'].entries()){
   await hit('new');await page.selectOption('#modal [name=type]',type);
   await fill('title',['小样本条件下的跨场景识别','领域偏移下的模型验证','跨场景识别的理论与方法'][idx]);
   await fill('text','文稿 '+idx+'。我们在不同采集环境下分析模型的表现。');await submit();
   await visible('edit').waitFor();
   if(idx<2){
    await hit('review');await page.selectOption('#modal [name=category]','证据不足');await fill('comment','缺少对照组 '+idx);await submit();
    await page.waitForSelector('#modal[open]',{state:'hidden'});
    await hit('go:papers');await page.locator('[data-a^="group:"]').first().click()
   }
  }
  await hit('edit');await fill('content','待核对实验依据的一段论述。');await submit();await hit('accept');await ok('本节 v2');
  await page.locator('#manuscript-text').selectText();await hit('selection');await ok('仅所选文字');await hit('close');
  await hit('tab:formula');await hit('formulaEdit');await fill('question','怎样检验跨场景表现？');await fill('formula','R = E[L(f(x), y)]');
  await fill('symbol','R · 评价目标');await fill('gap','随机划分无法衡量未见场景');await hit('addPart');
  await page.locator('#modal [name=symbol]').last().fill('模型选择');await page.locator('#modal [data-a=removePart]').last().click();
  await submit();await ok('4 处待填写');await hit('formulaAsk');await ok('确认发送');await hit('close');
  await hit('tab:outline');await hit('thesisPlan');await fill('research_question','模型离开采集环境后是否仍然可靠？');await submit();await ok('模型离开采集环境后');
  await hit('synthesis');await ok('确认发送');await hit('close');await hit('tab:');
  await hit('critique');await ok('确认发送');await submit();await ok('已完成离线评审');
  await hit('section');await fill('title','方法');await submit();await ok('本节 v0');
  await hit('go:lessons');await ok('待确认');
  await hit('scan');await ok('扫描完成');await hit('topic:0');await page.locator('#modal input[name=ids]').first().check();
  await hit('recap');await ok('确认发送');await submit();await ok('单篇修订复盘');await fill('text','下一版核实对照组与相应证据。');await submit();await ok('单篇复盘笔记');
  await page.locator('[data-a^="memo:"]').first().click();await ok('下一版核实');await hit('close');
  await hit('localRecap');await page.locator('[data-a^="reportFor:"]').first().click();await ok('本机整理');await fill('text','逐段检查关键结论对应的实验或引文。');
  await page.locator('#modal details summary').first().click();
  await page.locator('#modal [data-a^="inlineTrace:"]').first().click();
  assert((await page.locator('#modal [name=text]').inputValue()).includes('逐段检查'));
  await page.locator('#modal [id^="excerpt-"] .note').first().waitFor();await snap('recap');await fill('text','');await hit('study');await ok('确认发送');await submit();
  await ok('明确比较对象和条件');await fill('title','核对实验结论');await submit();await ok('核对实验结论');
  await page.locator('[data-a^="memo:"]').filter({hasText:'核对实验结论'}).click();await ok('本稿自查');
  await page.locator('.paper-check>summary').first().click();await snap('paper-check');
  await page.locator('[data-a^="recheck:"]').first().click();await ok('核查当前稿');await submit();await ok('确认发送');await submit();await ok('本稿核查');
  await page.locator('#modal [data-a^="memo:"]').click();await page.locator('.paper-check>summary').first().click();
  await page.locator('[data-a^="judgeCheck:"]').first().click();await fill('note','原始记录没有相同条件');await submit();await ok('仍有问题');await hit('close');
  await hit('topic:0');await page.locator('#modal [data-a^="trace:"]').first().click();await ok('修改依据');
  await page.locator('#modal [data-a^="snapshot:"]').first().click();await ok('不同采集环境');await hit('close');
  await page.locator('[data-a^="lesson:"]').first().click();
  await submit();await ok('应用到指定稿件');await page.locator('#modal input[name=targets]').first().check();await submit();await ok('已用于 1 篇');
  await hit('go:papers');await page.locator('[data-a^="doc:"]').first().click();
  await page.locator('[data-a^="trial:"]').first().click();await ok('确认发送');await submit();await ok('本节核查');await hit('close');await hit('go:lessons');
  await page.locator('[data-a^="lesson:"]').first().click();await page.locator('#modal [data-a^="feedback:"]').click();
  await page.selectOption('#modal [name=verdict]','误报');await fill('condition','复述已有工作的假设');await submit();await ok('已用于 0 篇');
  await page.waitForSelector('#notice.visible',{state:'hidden',timeout:6500});await snap('lessons');
  await page.locator('[data-a^="lesson:"]').first().click();
  await page.locator('#modal [data-a^="pending:"]').click();await ok('修订经验');
  assert((await page.locator('#modal [name=exception]').inputValue()).includes('复述已有工作的假设'));
  await snap('proposal');await submit();await ok('第 2 版');await hit('close');
  await hit('summarize');for(const item of (await page.locator('#choices input').all()).slice(-2))await item.check();
  await submit();await ok('指定总结依据');await submit();await ok('确认发送');await submit();await ok('核对跨论文经验');await hit('close');
  await hit('go:skills');await hit('skill:cross-paper-lessons');await page.waitForSelector('#notice.visible');
  await hit('go:lessons');await ok('随技能暂停');assert(await visible('summarize').isDisabled());
  await hit('go:skills');await hit('skill:cross-paper-lessons');await hit('go:home');await page.waitForSelector('#notice.visible',{state:'hidden',timeout:6000});await snap('live');await hit('go:papers');await snap('papers-live');
  await hit('go:library');await hit('idea');await fill('title','数据划分');await fill('content','按采集区域分组');await submit();await ok('按采集区域分组');
  await page.locator('[data-a^="readIdea:"]').first().click();await page.locator('[data-a^="experiment:"]').first().click();
  await fill('hypothesis','按区域分组会降低测试表现');await fill('metrics','准确率，召回率');await submit();await ok('准确率、召回率');
  await ok('尚未记录结果');await fill('text','实验待复核，位置为表一');await submit();await page.waitForSelector('#modal[open]',{state:'hidden'});
  await page.locator('[data-a^="readIdea:"]').first().click();await page.locator('[data-a^="record:"]').first().click();await ok('位置为表一');await hit('close');
  await hit('import');await page.setInputFiles('#modal input[type=file]',{name:'study.txt',mimeType:'text/plain',buffer:Buffer.from('A controlled comparative study.')});
  await submit();await ok('comparative');await hit('close');
  await hit('go:papers');await page.locator('[data-a^="doc:"]').first().click();
  await hit('tab:reply');await hit('importReviews');await page.setInputFiles('#modal input[type=file]',pdf);
  await submit();await ok('待核实');await page.locator('[data-a^="reply:"]').filter({hasText:'Figure needs labels'}).click();
  await ok('核实导入批注');await submit();await ok('逐条回复');await hit('close');
  await hit('go:lessons');await page.locator('[data-a^="topic:"]').filter({hasText:'图表说明'}).first().click();
  await hit('firstBatch');await hit('suggestTopics');await submit();await ok('逐项核对');
  await page.locator('#modal input[name=approved]').first().check();await submit();await ok('单篇观察');
  await page.waitForSelector('#notice.visible',{state:'hidden',timeout:6500});
  await page.setViewportSize({width:390,height:820});await hit('menu');await hit('go:skills');await ok('重新扫描');
  assert(await page.evaluate(()=>document.querySelector('main').scrollWidth<=document.querySelector('main').clientWidth+1));
  await hit('menu');await hit('go:lessons');await ok('按主题复盘');await snap('mobile-lessons');
  assert(await page.evaluate(()=>document.querySelector('main').scrollWidth<=document.querySelector('main').clientWidth+1));
  assert.deepEqual(errors,[]);console.log('Live desktop + mobile flows OK')
 }catch(e){
  console.error((await page.locator('body').innerText()).slice(-400));await snap('error-live');throw e
 }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
