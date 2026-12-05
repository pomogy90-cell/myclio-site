// Browser smoke test with synthetic data; no requests to production.
const fs=require('fs'),assert=require('assert'),puppeteer=require('puppeteer');
(async()=>{
 const browser=await puppeteer.launch({executablePath:process.env.KLIO_TEST_CHROME,headless:true,args:['--disable-gpu']});
 try{
 const page=await browser.newPage();await page.setViewport({width:411,height:850});
 let errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.setContent('<div id="klioManage"><div id="mngBody"></div></div>');
 let js=fs.readFileSync(process.argv[2],'utf8');
 const pos=js.lastIndexOf('/* ================= INIT ================= */');
 assert(pos>0);
 js=js.slice(0,pos)+'window.klioTest={S:S,openCard:openCard,openCashOperation:openCashOperation,cashHtml:cashHtml,bindCash:bindCash};})();';
 await page.addScriptTag({content:js});
 await page.evaluate(()=>{
  const t=window.klioTest; t.S.meta.specialists=['Test']; t.S.dirs=[];
  t.S.items.b1={id:'b1',v:1,date:'2026-12-05',start:'10:00',end:'11:00',client:'Synthetic',phone:'',dir:'Test',service:'Test',services:['Test'],spec:'Test',comment:'',done:1,amount:5000,pay:'sbp',reward:2000,reward_pay:'cash',state:'',history:[]};
  t.openCard('b1',true);
 });
 assert.equal(await page.$$eval('input[name="mcRewardPay"]',a=>a.length),2);
 assert.equal(await page.$eval('input[name="mcRewardPay"]:checked',e=>e.value),'cash');
 await page.click('input[name="mcRewardPay"][value="transfer"]');
 assert.equal(await page.$eval('input[name="mcRewardPay"]:checked',e=>e.value),'transfer');
 assert.equal(await page.$eval('input[name="mcPay"]:checked',e=>e.value),'sbp');
 await page.click('#mcNoRew');assert(await page.$$eval('input[name="mcRewardPay"]',a=>a.every(x=>x.disabled)));
 await page.click('#mcX');
 console.log('OK reward radio chips, independent selection and zero disabling');
 await page.evaluate(()=>{
  let t=window.klioTest, ts=Math.floor(new Date('2026-12-01T12:00:00').getTime()/1000);
  t.S.cash={opening_set:true,balance:5000,history:[{id:'p1',kind:'payout',t:ts,amount:800,cat:'cost',article:'Офисные расходы',receiver:'Test',comment:'Edited',by:'First',revision:1,original:{amount:1000,cat:'cost',article:'Офисные расходы',receiver:'Test',comment:'Original'},changes:[{action:'cash_edit',t:ts+86400,by:'Second',before:{amount:1000,cat:'cost'},after:{amount:800,cat:'cost'},delta:200}]}]};
  document.getElementById('mngBody').innerHTML=t.cashHtml(['2026-12-01','2026-12-05']);t.bindCash(document.getElementById('mngBody'));
  window.fetch=async(url,opt)=>{window.lastRequest=JSON.parse(opt.body);return {status:200,json:async()=>({ok:true,cash:t.S.cash})};};
 });
 await page.click('[data-cash-id="p1"]');
 assert.equal(await page.$eval('#cxSum',e=>e.value),'800');
 assert((await page.$eval('#mngOvl',e=>e.textContent)).includes('Second'));
 await page.$eval('#cxSum',e=>{e.value='500';e.dispatchEvent(new Event('input'));});
 assert((await page.$eval('#cxAfter',e=>e.textContent)).includes('5 300'));
 await page.click('#cxSave');await page.click('#mngAskYes');
 await page.waitForFunction(()=>window.lastRequest);
 let body=await page.evaluate(()=>window.lastRequest);assert.equal(body.action,'cash_edit');assert.equal(body.amount,500);assert.equal(body.expected_revision,1);
 await page.waitForFunction(()=>!document.getElementById('mngOvl'));
 console.log('OK open expense, prior state, delta preview, edit confirmation and request');
 await page.evaluate(()=>window.klioTest.openCashOperation('p1'));
 await page.click('#cxCancel');await page.click('#mngAskYes');await page.waitForFunction(()=>window.lastRequest.action==='cash_cancel');
 console.log('OK cancellation confirmation and request');
 assert.deepEqual(errors,[]);console.log('BROWSER SMOKE PASSED');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
