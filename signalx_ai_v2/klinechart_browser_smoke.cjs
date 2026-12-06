const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const path = require('node:path');
(async () => {
 const browser = await chromium.launch({headless:true});
 try {
  const page = await browser.newPage({viewport:{width:1200,height:800}});
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.setContent('<div id="lw-chart" style="width:1050px;height:550px"></div><span id="lw-price"></span><span id="lw-signal"></span><span id="lw-live"></span><span id="lw-empty"></span><span id="lw-empty-text"></span><span id="lw-status"></span><span id="lw-legend"></span><label><select id="lw-history"></select></label><button id="lw-fit">Fit</button><button id="lw-all-trends">Trends</button><button id="lw-latest">Latest</button>');
  await page.addScriptTag({path:path.join(__dirname,'vendor','klinecharts.min.js')});
  await page.evaluate(()=>{
   const lib=window.klinecharts;
   window.draws=[];window.charts=[];
   window.klinecharts={...lib,init(...args){
     const c=lib.init(...args);window.charts.push(c);
     const create=c.createOverlay.bind(c);
     c.createOverlay=(o,...rest)=>{const id=create(o,...rest);window.draws.push({id,name:o.name,label:o.extendData?.label,kind:o.extendData?.kind});return id;};
     return c;
   }};
   window.fakeFetch=async url=>{
    const u=new URL(url,'https://test.invalid'),symbol=u.searchParams.get('symbol'),strategy=u.searchParams.get('strategy'),timeframe=u.searchParams.get('timeframe');
    const sec={M1:60,M5:300,M15:900,M30:1800,H1:3600,H4:14400,D1:86400}[timeframe]||300;
    const start=1760000000,base=symbol==='BTC/USD'?90000:3800;
    const bars=Array.from({length:220},(_,i)=>{const v=base+Math.sin(i/8)*12+i*.05;return [start+sec*i,v,v+2,v-2,v+1];});
    const t=bars.at(-4)[0],last=bars.at(-1)[0];
    if(u.pathname.endsWith('/live'))return {ok:true,json:async()=>({symbol,timeframe,status:'LIVE',price:base+5,forming:[last+sec,base+4,base+6,base+3,base+5],server_time:last+sec,ends_at:last+sec*2,missing_bars:0})};
    if(u.pathname.endsWith('/ai-trendlines'))return {ok:true,json:async()=>({status:'NO_STRUCTURE',lines:[]})};
    return {ok:true,json:async()=>({symbol,strategy,timeframe,bars,market_closed:false,candle_close:last+sec,history_key:symbol+timeframe,history:[],setup:{signal:strategy==='chart'?'WAIT':'BUY',candle_open:last,levels:{entry:base+1,sl:base-5,tp1:base+8,tp2:base+12,ob_low:base-2,ob_high:base+2,ob_time:t,fvg_low:base+3,fvg_high:base+6,fvg_time:t,support:base-5,resistance:base+10,ote_low:base-2,ote_high:base+2,'fib_0.618':base+1}},ict_context:{},outcomes:[]})};
   };
  });
  await page.addScriptTag({path:path.join(__dirname,'strategy_charts.js')});
  for(const [symbol,strategy,tf] of [['XAU/USD','ict','M5'],['XAU/USD','ict','M15'],['BTC/USD','technical','M5'],['XAU/USD','fibonacci','M15'],['XAU/USD','snr','H1'],...['M1','M5','M15','M30','H1','H4','D1'].map(x=>['XAU/USD','chart',x])]){
   await page.evaluate(async ([s,k,t])=>{window.draws=[];await window.SignalXStrategyChart.render(s,k,t,window.fakeFetch);},[symbol,strategy,tf]);
   await page.waitForFunction(()=>document.querySelector('#lw-chart canvas') && document.getElementById('lw-empty').hidden,{},{timeout:10000});
   await page.waitForFunction(()=>window.charts.at(-1)?.getDataList().length>=220,{},{timeout:10000});
   const result=await page.evaluate(()=>({bars:window.charts.at(-1).getDataList().length,draws:window.draws,price:document.getElementById('lw-price').textContent}));
   assert(result.bars>=220);assert.notEqual(result.price,'—');
   if(strategy==='ict'){assert(result.draws.some(o=>o.id&&o.label==='ORDER BLOCK'));assert(result.draws.some(o=>o.id&&o.label==='FVG'));}
   if(strategy==='technical')assert(result.draws.some(o=>o.id&&o.label==='ENTRY'));
   await page.click('#lw-fit');await page.click('#lw-latest');
   await page.screenshot({path:'klinechart-'+strategy+'-'+tf+'.png'});
   console.log('PASS',symbol,strategy,tf,result.bars);
  }
  assert.deepEqual(errors,[]);
 } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1;});
