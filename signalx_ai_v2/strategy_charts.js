/* SignalX strategy-only charts. Lightweight Charts v5, TradingView (Apache-2.0).
   All candles and analysis coordinates are supplied by the authenticated server.
   The original dashboard TradingView embed is not modified. */
(function(){
'use strict';
const $=id=>document.getElementById(id);
const finite=Number.isFinite;
const fmt=v=>finite(v)?v.toFixed(2):'—';
const stamp=t=>t?new Date(typeof t==='number'?t*1000:t).toLocaleString('uz-UZ',{timeZone:'Asia/Tashkent',hour12:false}):'—';
const clock=t=>new Date(t*1000).toLocaleString('en-GB',{timeZone:'Asia/Tashkent',month:'short',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false});
const tick=(t,type)=>{const d=new Date(t*1000),z={timeZone:'Asia/Tashkent'};return type===0?d.toLocaleString('en-GB',{...z,year:'numeric'}):type===1?d.toLocaleString('en-GB',{...z,month:'short'}):type===2?d.toLocaleString('en-GB',{...z,day:'2-digit',month:'short'}):d.toLocaleString('en-GB',{...z,hour:'2-digit',minute:'2-digit',hour12:false});};
let library,chart,candle,primitive,markerApi,emaSeries=[],scope='',generation=0,busy=false,lastRequest=0,lastPayload=null,lastBarsKey='',lastDrawKey='',picked='current',requestFrame='',hadBars=false;
let retryTimer=null,activeRequest=null,aiTrend=null,aiRequest=null,aiRequestedAt=0;
let liveTimer=null,liveRequest=null,liveSnapshot=null,liveBarTime=null;
let trendStructure=[],trendAutoFit=true;
function trendRange(bars,lines,group=null){
 const indices=new Map(bars.map((b,i)=>[b.time,i]));
 const chosen=lines.filter(t=>(!group||t.group===group)&&indices.has(t.start)&&indices.has(t.end));
 if(!chosen.length)return null;
 const first=Math.min(...chosen.map(t=>indices.get(t.start)));
 const last=group?Math.max(...chosen.map(t=>indices.get(t.end))):bars.length-1;
 const pad=Math.max(5,Math.ceil((last-first+1)*.03));
 return {from:Math.max(-2,first-pad),to:last+pad};
}
function fitTrendlines(group=null){
 if(!chart||lastPayload?.strategy!=='trendline'||picked!=='current')return false;
 const range=trendRange(barsOf(lastPayload),trendStructure,group);
 if(!range)return false;
 chart.timeScale().applyOptions({minBarSpacing:.1});
 chart.priceScale('right').applyOptions({autoScale:true});
 chart.timeScale().setVisibleLogicalRange(range);
 return true;
}
function liveLabel(text,color){const el=$('lw-live');if(el){el.hidden=false;el.textContent=text;el.style.color=color;}}
function applyLive(p){
 if(!p||!candle)return;
 const bars=barsOf(p),last=bars.at(-1),v=liveSnapshot;
 const current=picked==='current'&&!p.market_closed;
 const fresh=['LIVE','STREAMING_MINUTE'].includes(v?.status)&&finite(v.receivedAt)&&Date.now()-v.receivedAt<10000;
 const a=current&&fresh?v.forming:null;
 const valid=Array.isArray(a)&&a.length===5&&a.every(finite)&&last&&a[0]>last.time&&a[3]<=Math.min(a[1],a[4])&&a[2]>=Math.max(a[1],a[4]);
 if(liveBarTime!==null&&(!valid||liveBarTime!==a[0])){candle.setData(bars);liveBarTime=null;}
 if(valid){if(liveBarTime===null&&p.symbol==='BTC/USD'&&v.missing_bars>0&&v.missing_bars<=300){const sec=frameSeconds(p.timeframe);for(let t=last.time+sec;t<a[0];t+=sec)candle.update({time:t});}candle.update({time:a[0],open:a[1],high:a[2],low:a[3],close:a[4]});liveBarTime=a[0];}
 $('lw-price').textContent=fmt(current&&fresh&&finite(v.price)?v.price:last?.close);
 if(p.market_closed){liveLabel('MARKET CLOSED',chartColors.muted);return;}
 if(!current){liveLabel('TARIXIY REJA',chartColors.muted);return;}
 if(fresh){const left=finite(v.ends_at)?Math.max(0,v.ends_at-v.server_time-Math.floor((Date.now()-v.receivedAt)/1000)):null;
   const countdown=left===null?'':' · '+String(Math.floor(left/3600)).padStart(2,'0')+':'+String(Math.floor(left/60)%60).padStart(2,'0')+':'+String(left%60).padStart(2,'0');
   liveLabel((v.status==='STREAMING_MINUTE'?'STREAM · 1 min vaqt belgisi':'LIVE')+' · '+(valid?'joriy sham (tick qismi)':'jonli narx')+countdown+(v.missing_bars>0?' · '+v.missing_bars+' yopilgan sham yetishmaydi':''),v.status==='STREAMING_MINUTE'?chartColors.gold:chartColors.green);return;}
 const label=v?.status==='UNAVAILABLE'?'WS RUXSAT YO‘Q':v?.status==='DELAYED'?'DELAYED':v?.status==='RECONNECTING'?'QAYTA ULANISH':v?.status==='MARKET_CLOSED'?'MARKET CLOSED':'TICK KUTILMOQDA';
 liveLabel(label+' · yopilgan sham narxi',chartColors.gold);
}
function stopLive(){clearTimeout(liveTimer);liveTimer=null;liveRequest?.abort();liveRequest=null;liveSnapshot=null;liveBarTime=null;const el=$('lw-live');if(el)el.hidden=true;}
function startLive(p,fetcher,g){
 if(liveTimer||liveRequest)return;
 const loop=async()=>{liveTimer=null;if(g!==generation||lastPayload?.strategy!==p.strategy)return;
   const started=performance.now();const controller=new AbortController();liveRequest=controller;const timeout=setTimeout(()=>controller.abort(),6000);
   try{const res=await fetcher('/api/strategy-chart/live?symbol='+encodeURIComponent(p.symbol)+'&timeframe='+encodeURIComponent(p.timeframe)+'&strategy='+encodeURIComponent(p.strategy),{signal:controller.signal});if(!res.ok)throw Error('Live feed unavailable');const v=await res.json();if(g===generation&&v.symbol===p.symbol&&v.timeframe===p.timeframe)liveSnapshot={...v,receivedAt:Date.now()};}
   catch(e){if(g===generation)liveSnapshot=null;}
   finally{clearTimeout(timeout);if(liveRequest===controller)liveRequest=null;if(g===generation&&lastPayload){applyLive(lastPayload);liveTimer=setTimeout(loop,Math.max(0,1000-(performance.now()-started)));}}
 };loop();
}
function refreshAITrend(p,L,fetcher,g){
 if(p.strategy!=='trendline'||!p.bars?.length||!p.candle_close)return;
 if(aiTrend?.history_key===p.history_key&&aiTrend?.candle_close===p.candle_close&&['AI_OK','NO_STRUCTURE'].includes(aiTrend.status))return;
 if(aiRequest||Date.now()-aiRequestedAt<20000)return;
 aiRequestedAt=Date.now();const controller=new AbortController();aiRequest=controller;
 const timeout=setTimeout(()=>controller.abort(),65000);
 (async()=>{try{
   const res=await fetcher('/api/strategy-chart/ai-trendlines?symbol='+encodeURIComponent(p.symbol)+'&timeframe='+encodeURIComponent(p.timeframe),{method:'POST',signal:controller.signal});
   if(!res.ok)throw Error('AI request failed');const result=await res.json();
   if(g!==generation||lastPayload?.history_key!==p.history_key||lastPayload?.candle_close!==p.candle_close)return;
   aiTrend=result.candle_close===p.candle_close&&result.history_key===p.history_key?result:{status:result.status==='AI_UNAVAILABLE'?'AI_UNAVAILABLE':'AI_WAIT',candle_close:p.candle_close,history_key:p.history_key,lines:[]};
 }catch(e){if(g===generation&&lastPayload?.history_key===p.history_key&&lastPayload?.candle_close===p.candle_close)aiTrend={status:'AI_UNAVAILABLE',candle_close:p.candle_close,history_key:p.history_key,lines:[]};}
 finally{clearTimeout(timeout);if(aiRequest===controller)aiRequest=null;if(g===generation&&lastPayload)draw(lastPayload,L);}})();
}
const chartColors={gold:'#e7c270',green:'#30d59a',red:'#f27886',blue:'#72a5ff',purple:'#b79aff',muted:'#95a4b5'};
function libraryLoad(){
 if(window.LightweightCharts)return Promise.resolve(window.LightweightCharts);
 if(!library)library=new Promise((resolve,reject)=>{
   const tag=document.createElement('script');tag.src='/assets/lightweight-charts.js';tag.async=true;
   tag.onload=()=>window.LightweightCharts?resolve(window.LightweightCharts):reject(Error('Kutubxona mavjud emas'));
   tag.onerror=()=>reject(Error('Grafik kutubxonasi yuklanmadi'));document.head.append(tag);
 }).catch(e=>{library=null;throw e;});
 return library;
}
class AnalysisPrimitive{
 constructor(){this.items=[];this.indices=new Map();this.att=null;this.views=[{zOrder:()=> 'normal',renderer:()=>({drawBackground:t=>this.paint(t,true),draw:t=>this.paint(t,false)})}];}
 attached(info){this.att=info;}
 detached(){this.att=null;}
 paneViews(){return this.views;}
 updateAllViews(){}
 setBars(bars){this.indices=new Map(bars.map((b,i)=>[b.time,i]));}
 setItems(items){this.items=items;this.att?.requestUpdate();}
 autoscaleInfo(from,to){
   let low=Infinity,high=-Infinity;
   for(const it of this.items){
     if(!it.trendGroup||!finite(it.price)||!finite(it.price2))continue;
     const a=this.indices.get(it.start),b=this.indices.get(it.end);
     if(!finite(a)||!finite(b)||b<a||b<from||a>to)continue;
     const at=x=>b===a?it.price:it.price+(it.price2-it.price)*(x-a)/(b-a);
     const p=at(Math.max(a,from)),q=at(Math.min(b,to));low=Math.min(low,p,q);high=Math.max(high,p,q);
   }
   return finite(low)&&finite(high)?{priceRange:{minValue:low,maxValue:high}}:null;
 }
 paint(target,background){
   if(!this.att)return;
   target.useMediaCoordinateSpace(({context:ctx,mediaSize:size})=>{
     const xs=this.att.chart.timeScale(),series=this.att.series;
     const X=t=>t==null?null:(this.indices.has(t)?xs.logicalToCoordinate(this.indices.get(t)):xs.timeToCoordinate(t));
     const Y=p=>finite(p)?series.priceToCoordinate(p):null;
     ctx.save();ctx.beginPath();ctx.rect(0,0,size.width,size.height);ctx.clip();
     ctx.font='11px system-ui, sans-serif';ctx.textBaseline='middle';
     for(const it of this.items){
       if(background!== (it.kind==='zone'))continue;
       const y=Y(it.price),y2=Y(it.price2);
       if(y===null||!finite(y))continue;
       const x1=it.start==null?0:X(it.start),x2=it.end==null?size.width:X(it.end);
       if(x1===null||x2===null||!finite(x1)||!finite(x2))continue;
       if(it.kind==='zone'){
         if(y2===null||!finite(y2))continue;
         const top=Math.min(y,y2),height=Math.max(2,Math.abs(y-y2)),left=Math.min(x1,x2),width=Math.max(2,Math.abs(x2-x1));
         ctx.fillStyle=it.fill||'#e7c27018';ctx.fillRect(left,top,width,height);
         ctx.strokeStyle=it.color;ctx.lineWidth=.7;ctx.strokeRect(left,top,width,height);
         if(it.label&&top>=0&&top<size.height){ctx.fillStyle=it.color;ctx.fillText(it.label,Math.max(4,Math.min(size.width-70,left+5)),Math.max(9,top+9));}
         continue;
       }
       const endY=it.kind==='slope'?y2:y;
       if(endY===null||!finite(endY))continue;
       ctx.beginPath();ctx.strokeStyle=it.color;ctx.lineWidth=it.width||1.2;ctx.setLineDash(it.dash?[5,4]:[]);
       ctx.moveTo(x1,y);ctx.lineTo(x2,endY);ctx.stroke();ctx.setLineDash([]);
       if(it.label&&(it.kind==='slope'?endY:y)>=0&&(it.kind==='slope'?endY:y)<=size.height){
         const label=it.label+(it.value?' '+fmt(it.price):'');
         const labelW=ctx.measureText(label).width+10;
         const lx=it.kind==='slope'?Math.max(4,Math.min(size.width-labelW-3,x2-labelW)):Math.max(4,size.width-labelW-5);
         const ly=Math.max(9,Math.min(size.height-9,endY-8));
         ctx.fillStyle='#0b1622e8';ctx.fillRect(lx,ly-7,labelW,15);ctx.fillStyle=it.color;ctx.fillText(label,lx+5,ly);
       }
     }
     ctx.restore();
   });
 }
}
function clean(){
 if(chart){chart.remove();chart=null;}
 trendStructure=[];trendAutoFit=true;const button=$('lw-all-trends');if(button){button.hidden=true;button.disabled=true;}
 candle=null;primitive=null;markerApi=null;emaSeries=[];lastPayload=null;lastBarsKey='';lastDrawKey='';requestFrame='';picked='current';hadBars=false;
}
function leave(){generation++;stopLive();scope='';busy=false;lastRequest=0;aiRequest?.abort();aiRequest=null;aiTrend=null;aiRequestedAt=0;clearTimeout(retryTimer);retryTimer=null;activeRequest?.abort();activeRequest=null;clean();}
function create(L){
 const node=$('lw-chart');node.replaceChildren();
 chart=L.createChart(node,{autoSize:true,layout:{background:{type:'solid',color:'#0b1622'},textColor:'#b9c9da',fontSize:11,attributionLogo:true},grid:{vertLines:{color:'#25364666'},horzLines:{color:'#25364666'}},rightPriceScale:{borderColor:'#506276',scaleMargins:{top:.14,bottom:.14}},timeScale:{borderColor:'#506276',timeVisible:true,secondsVisible:false,rightOffset:7,barSpacing:8,tickMarkFormatter:tick},localization:{timeFormatter:clock},crosshair:{mode:0},handleScroll:true,handleScale:true});
 candle=chart.addSeries(L.CandlestickSeries,{upColor:chartColors.green,downColor:chartColors.red,borderVisible:false,wickUpColor:chartColors.green,wickDownColor:chartColors.red,priceFormat:{type:'price',precision:2,minMove:.01}});
 primitive=new AnalysisPrimitive();candle.attachPrimitive(primitive);
 markerApi=L.createSeriesMarkers(candle,[]);
 for(const [n,color] of [[20,'#e5b959'],[50,'#7ca8ff'],[200,'#c6a0f8']]){
   emaSeries.push([n,chart.addSeries(L.LineSeries,{color,lineWidth:1,lastValueVisible:false,priceLineVisible:false,crosshairMarkerVisible:false,title:'EMA '+n,visible:false})]);
 }
}
function barsOf(p){
 let prev=-Infinity;const result=[];
 for(const b of p.bars||[]){if(!Array.isArray(b)||b.length!==5||!b.every(finite)||b[0]<=prev||b[3]>Math.min(b[1],b[4])||b[2]<Math.max(b[1],b[4]))continue;prev=b[0];result.push({time:b[0],open:b[1],high:b[2],low:b[3],close:b[4]});}
 return result;
}
function draw(p,L){
 if(!chart)create(L);
 const bars=barsOf(p);$('lw-empty').hidden=bars.length>0;$('lw-empty-text').textContent='Sham ma’lumotlari tayyorlanmoqda. Avtomatik yangilanadi.';const last=bars.at(-1),first=bars[0],times=new Set(bars.map(x=>x.time)),st=p.setup||{},history=(p.history||[]).filter(x=>x&&['BUY','SELL'].includes(x.side)&&x.timeframe===p.timeframe);
 const barKey=p.timeframe+':'+(p.history_key||p.updated||'')+':'+(last?.time||'')+':'+bars.length;
 if(barKey!==lastBarsKey){
   const initial=!hadBars;
   const priorRange=!initial?chart.timeScale().getVisibleRange():null;
   candle.setData(bars);primitive.setBars(bars);liveBarTime=null;
   if(priorRange&&finite(priorRange.from)&&finite(priorRange.to)&&priorRange.from<priorRange.to&&first&&last){const from=Math.max(first.time,priorRange.from),to=Math.min(last.time,priorRange.to);if(from<to)chart.timeScale().setVisibleRange({from,to});}
   for(const [n,series] of emaSeries){
     const pts=p.strategy==='technical'?(p.ema?.[String(n)]||[]).filter(x=>Array.isArray(x)&&times.has(x[0])&&finite(x[1])).map(x=>({time:x[0],value:x[1]})):[];
     series.applyOptions({visible:pts.length>0});series.setData(pts);
   }
   lastBarsKey=barKey;
   if(initial&&bars.length){chart.timeScale().setVisibleLogicalRange({from:Math.max(-2,bars.length-180),to:bars.length+6});hadBars=true;}
 }
 const select=$('lw-history');select.parentElement.hidden=p.strategy==='chart';const old=picked;select.replaceChildren(new Option('Joriy tahlil','current'));
 for(const h of history.slice().reverse())select.add(new Option(h.side+' · '+stamp(h.candle_close||h.time)+((p.strategy==='trendline'&&h.engine!=='strict-ai-trendline-v4')||(p.strategy==='ict'&&h.engine!=='ict-smart-v5')||(p.strategy==='technical'&&h.engine!=='technical-breakout-retest-v3')?' · OLD':''),h.id));
 picked=old==='current'||history.some(h=>h.id===old)?old:'current';select.value=picked;
 const historical=picked!=='current'?history.find(h=>h.id===picked):null;
 const active=historical||st,within=!historical||times.has(historical.time),levels=within?(active.levels||{}):{},items=[];
 const line=(price,label,color,start=null,end=null,dash=true)=>{if(finite(price))items.push({kind:'line',price,label,color,start,end,dash,value:true});};
 const zone=(low,high,label,color,fill,start=null,end=null)=>{if(finite(low)&&finite(high))items.push({kind:'zone',price:low,price2:high,label,color,fill,start,end});};
 const anchor=t=>times.has(t)?t:null;
 const latest=last?.time||null;
 const scopeStart=anchor(historical?.time||st.candle_open)||latest;
 if(p.strategy==='ict'){
   const c=p.ict_context||{};
   if(!historical){
     line(c.buy_liquidity,'BSL · '+p.timeframe,chartColors.red,anchor(c.buy_liquidity_time));
     line(c.sell_liquidity,'SSL · '+p.timeframe,chartColors.green,anchor(c.sell_liquidity_time));
     if(!finite(levels.equilibrium))line(c.equilibrium,'EQ 50% · '+p.timeframe,chartColors.gold);
     for(const [k,color,fill] of [['bull',chartColors.green,'#30d59a21'],['bear',chartColors.red,'#ed6a7021']]){
       if(!finite(levels.fvg_low))zone(c[k+'_fvg_low'],c[k+'_fvg_high'],k.toUpperCase()+' FVG · context',color,fill,anchor(c[k+'_fvg_time']));
       if(!finite(levels.ob_low))zone(c[k+'_ob_low'],c[k+'_ob_high'],k.toUpperCase()+' OB · context',color,fill,anchor(c[k+'_ob_time']));
     }
   }
   const start=anchor(levels.sweep_time);
   zone(levels.ob_low,levels.ob_high,'ORDER BLOCK',chartColors.green,'#30d59a21',anchor(levels.ob_time)||start);
   zone(levels.fvg_low,levels.fvg_high,'FVG',chartColors.blue,'#72a5ff20',anchor(levels.fvg_time)||start);
   line(levels.sweep_price,'LIQUIDITY SWEEP',chartColors.gold,start);
   line(levels.mss,'MSS',chartColors.purple,anchor(levels.mss_time)||start);
   line(levels.equilibrium,'M15 EQ 50%',chartColors.gold);line(levels.equilibrium_m30,'M30 EQ 50%',chartColors.muted);
   line(levels.sweep_extreme,'SWEEP EXTREME',chartColors.red,start);
 }
 if(p.strategy==='classic'||p.strategy==='technical'){
   line(levels.pivot,'PIVOT',chartColors.gold);line(levels.breakout_level,'BREAKOUT / RETEST',chartColors.gold,anchor(levels.breakout_time));
   line(levels.support,'SUPPORT',chartColors.green);line(levels.resistance,'RESISTANCE',chartColors.red);
 }
 let activeTrendDrawn=false,activeTrendUp=null,structure=[];
 if(p.strategy==='trendline'&&historical&&historical.engine!=='strict-ai-trendline-v4'){
   const a=anchor(levels.anchor1_time),b=anchor(levels.anchor2_time),current=historical?anchor(historical.time):anchor(st.candle_open)||latest;
   const color=levels.anchor2_price>levels.anchor1_price?chartColors.green:chartColors.red;
   if(a!==null&&b!==null&&finite(levels.anchor1_price)&&finite(levels.anchor2_price)){
     activeTrendDrawn=true;activeTrendUp=levels.anchor2_price>levels.anchor1_price;
     items.push({kind:'slope',start:a,end:b,price:levels.anchor1_price,price2:levels.anchor2_price,color,width:2});
     if(current!==null&&finite(levels.trendline_now))items.push({kind:'slope',start:b,end:current,price:levels.anchor2_price,price2:levels.trendline_now,color,width:2,label:'TRENDLINE'});
   }
 }
 // The exact geometrically validated line behind the worker's AI signal.
 if(p.strategy==='trendline'&&active.engine==='strict-ai-trendline-v4'&&levels.body_crosses===0&&
    (historical||(!p.market_closed&&!p.halted&&st.candle_close===p.candle_close&&['BUY','SELL'].includes(st.signal)))){
   const a=anchor(levels.anchor1_time),end=anchor(levels.line_end_time);
   if(a!==null&&end!==null&&finite(levels.anchor1_price)&&finite(levels.line_end_price)){
     items.push({kind:'slope',start:a,end,price:levels.anchor1_price,price2:levels.line_end_price,color:'#e7c270',width:3,dash:levels.line_status==='BROKEN',label:'AI '+(historical?historical.side:st.signal)+' · '+(levels.trade_event||'TRENDLINE')});
   }
 }
 // Structural overlays are not signals and remain available in WAIT.
 if(p.strategy==='trendline'&&!historical){
   structure=aiTrend?.history_key===p.history_key&&aiTrend?.candle_close===p.candle_close&&aiTrend.status==='AI_OK'?(aiTrend.lines||[]).filter(t=>times.has(t.start)&&times.has(t.end)&&finite(t.price)&&finite(t.price2)):[];
   for(const t of structure){
     const color=t.up?'#32e7a7':'#ff6377';
     items.push({kind:'slope',start:t.start,end:t.end,price:t.price,price2:t.price2,trendGroup:t.group,color,width:t.scope==='GLOBAL'?3:2,dash:t.touches<3||t.status==='BROKEN',label:'AI '+(t.scope||'')+' '+(t.up?'ASC':'DESC')+' '+(p.timeframe||'')+' · '+t.touches+' touch'+(t.status==='BROKEN'?' · BROKEN':'')+(t.historical_only?' · OLD':'')});
   }
 }
 if(p.strategy==='fibonacci'){
   const start=anchor(levels.swing_start_time);
   zone(levels.ote_low,levels.ote_high,historical&&historical.engine!=='pro-shared-v1'?'OLD OTE':'PRO 50–61.8%',chartColors.gold,'#e7c27020',start);
   zone(levels.confluence_low,levels.confluence_high,'OB / FVG',chartColors.green,'#30d59a25',start);
   for(const [key,price] of Object.entries(levels)){
     if(!key.startsWith('fib_'))continue;
     const ratio=Number(key.slice(4));
     if(finite(ratio))line(price,'FIB '+(ratio*100).toFixed(1)+'%',ratio>=.5&&ratio<=.618?chartColors.gold:chartColors.muted,start);
   }
 }
 if(p.strategy==='snr'){
   const atr=active.atr;
   if(finite(atr)&&atr>0){
     if(finite(levels.support_low)&&finite(levels.support_high))zone(levels.support_low,levels.support_high,'SUPPORT',chartColors.green,'#30d59a22');
     else if(historical&&finite(levels.support))zone(levels.support-.45*atr,levels.support+.45*atr,'OLD SUPPORT',chartColors.green,'#30d59a22');
     if(finite(levels.resistance_low)&&finite(levels.resistance_high))zone(levels.resistance_low,levels.resistance_high,'RESISTANCE',chartColors.red,'#f2788620');
     else if(historical&&finite(levels.resistance))zone(levels.resistance-.45*atr,levels.resistance+.45*atr,'OLD RESISTANCE',chartColors.red,'#f2788620');
   }
   line(levels.support,'SUPPORT',chartColors.green);line(levels.resistance,'RESISTANCE',chartColors.red);
 }
 if(p.strategy!=='trendline'||historical){const panel=$('lw-ai-trend-panel');if(panel)panel.hidden=true;}
 const side=historical?historical.side:(p.halted||p.market_closed)?'WAIT':st.signal;
 const confirmed=['BUY','SELL'].includes(side);
 if(confirmed){const suffix=historical?' · tarix':'';
   line(levels.entry,'ENTRY'+suffix,chartColors.gold,scopeStart,null,false);
   line(levels.sl,'SL'+suffix,chartColors.red,scopeStart,null,true);
   line(levels.tp1,'TP1'+suffix,chartColors.green,scopeStart,null,true);
   line(levels.tp2,'TP2'+suffix,chartColors.green,scopeStart,null,true);
 }
 const marks=history.filter(h=>times.has(h.time)).map(h=>({time:h.time,position:h.side==='BUY'?'belowBar':'aboveBar',color:h.side==='BUY'?chartColors.green:chartColors.red,shape:h.side==='BUY'?'arrowUp':'arrowDown',text:h.side}));
 if(p.strategy==='ict'&&anchor(levels.sweep_time)!==null)marks.push({time:levels.sweep_time,position:'inBar',color:chartColors.gold,shape:'circle',text:'SWEEP'});
 if(p.strategy==='ict')for(const [key,label,color] of [['mss_time','MSS',chartColors.purple],['fvg_time','FVG',chartColors.blue],['retest_time','RETEST',chartColors.gold]])if(anchor(levels[key])!==null)marks.push({time:levels[key],position:'inBar',color,shape:'circle',text:label});
 if(p.strategy==='classic'&&anchor(levels.breakout_time)!==null)marks.push({time:levels.breakout_time,position:'inBar',color:chartColors.gold,shape:'circle',text:'BREAK'});
 if(p.strategy==='trendline'&&anchor(levels.breakout_time)!==null)marks.push({time:levels.breakout_time,position:'inBar',color:chartColors.gold,shape:'circle',text:'BREAK'});
 if(confirmed&&!historical&&times.has(st.candle_open)&&!history.some(x=>x.time===st.candle_open&&x.side===side))marks.push({time:st.candle_open,position:side==='BUY'?'belowBar':'aboveBar',color:side==='BUY'?chartColors.green:chartColors.red,shape:side==='BUY'?'arrowUp':'arrowDown',text:side});
 // Map real paper exit events to their enclosing displayed candle; never infer old exit times from journal wall time.
 for(const e of p.outcomes||[]){if(!finite(e.time)||!['TP HIT','SL HIT'].includes(e.kind))continue;let a=0,b=bars.length-1,ix=-1;while(a<=b){const m=(a+b)>>1;if(bars[m].time<=e.time){ix=m;a=m+1;}else b=m-1;}
   if(ix<0||e.time>=bars[ix].time+frameSeconds(p.timeframe))continue;
   marks.push({time:bars[ix].time,position:e.side==='BUY'?'aboveBar':'belowBar',color:e.kind==='TP HIT'?chartColors.green:chartColors.red,shape:'circle',text:e.kind+' · virtual'});}
 marks.sort((a,b)=>a.time-b.time);
 const dk=JSON.stringify([items,marks]);if(dk!==lastDrawKey){primitive.setItems(items);markerApi.setMarkers(marks);lastDrawKey=dk;}
 trendStructure=structure;
 const allButton=$('lw-all-trends');if(allButton){allButton.hidden=p.strategy!=='trendline'||!!historical;allButton.disabled=!structure.length;}
 if(p.strategy==='trendline'&&!historical&&trendAutoFit&&structure.length){if(fitTrendlines()){trendAutoFit=false;const g=generation;requestAnimationFrame(()=>{if(g===generation&&picked==='current'&&chart)fitTrendlines();});}}
 $('lw-price').textContent=fmt(last?.close);
 $('lw-signal').textContent=historical?historical.side+' · TARIX':confirmed?side+' · AI TASDIQ':'WAIT';
 $('lw-signal').className='lw-signal '+(confirmed?side:'WAIT');
 const age=finite(p.candle_close)?(Date.now()/1000-p.candle_close):Infinity;
 const timing=p.market_closed?'BOZOR YOPIQ · oxirgi sessiya':p.halted?'Ijro to‘xtatilgan':age>Math.max(600,frameSeconds(p.timeframe)*2)?'Eski / oxirgi yopilgan sham':'Yopilgan sham';
 $('lw-status').textContent=bars.length?timing+' · '+stamp(p.candle_close)+' (Toshkent) · '+bars.length+' sham'+(' / '+(p.history_limit||2000)+' · '+(p.history_source==='native'?'bevosita tarix':p.history_source==='fallback'?'zaxira tarix':'tarix yuklanmoqda')):'Bu timeframe uchun yopilgan shamlar hali olinmagan.';
 $('lw-legend').textContent=historical?'Tarixiy AI tasdiqlangan reja · '+stamp(historical.confirmed_at)+' · haqiqiy ijro emas.':confirmed?'AI tasdiqlangan texnik reja · ENTRY/SL/TP haqiqiy ijro narxi emas.': 'Joriy texnik darajalar · yangi AI signali kutilmoqda. Eski BUY/SELL belgilari tarixdan.';
 if(historical&&!within){const lv=historical.levels||{};$('lw-legend').textContent+=' Signal shami mavjud '+bars.length+' sham doirasidan tashqarida. ENTRY '+fmt(lv.entry)+' · SL '+fmt(lv.sl)+' · TP1 '+fmt(lv.tp1)+' · TP2 '+fmt(lv.tp2);}
 if(historical&&times.has(historical.time)&&picked!==requestFrame){const ix=bars.findIndex(x=>x.time===historical.time);chart.timeScale().setVisibleLogicalRange({from:Math.max(-2,ix-50),to:Math.min(bars.length+6,ix+36)});}
 if(p.strategy==='trendline'&&!historical){
   const result=aiTrend?.history_key===p.history_key&&aiTrend?.candle_close===p.candle_close?aiTrend:null;
   const tradeText=confirmed?'AI '+st.signal+' · '+(levels.trade_event||'TRENDLINE')+' · AutoTrade virtual':(['BUY','SELL'].includes(st.candidate)?'Texnik '+st.candidate+' · AI tasdig‘i kutilmoqda':'Savdo signali WAIT');
   const visualText=result?.status==='AI_OK'?'AI trendline · '+(result.model||'AI')+' · '+(structure.length?structure.map(t=>(t.scope||'')+' '+(t.up?'ASC':'DESC')+' '+t.touches+' touch'+(t.touches<3?' (nomzod)':'')).join(', '):'AI barcha nomzodlarni rad etdi'):result?.status==='NO_STRUCTURE'?'Yaroqli trendline nomzodi yo‘q':result?.status==='AI_UNAVAILABLE'?'AI provayder javobi yo‘q · qayta tekshiriladi':'AI trendline tahlili kutilmoqda';
   $('lw-legend').textContent=visualText+' · '+tradeText+'. Grafik liniyasi alohida tahlil.';
   const panel=$('lw-ai-trend-panel'),source=$('lw-ai-trend-source'),cards=$('lw-ai-trend-lines');
   if(panel&&source&&cards){panel.hidden=false;source.textContent=visualText+(result?.provider?' · Provider: '+result.provider:'');cards.replaceChildren();
     for(const group of ['GLOBAL_DESC','GLOBAL_ASC','LOCAL_DESC','LOCAL_ASC']){
       const t=structure.find(x=>x.group===group),el=document.createElement('div');el.className='tile';
       const title=document.createElement('strong');title.style.color=t?(t.up?chartColors.green:chartColors.red):'#95a4b5';
       title.textContent=group.replace('_',' ')+' · '+(t?(t.status==='BROKEN'?'BROKEN':t.touches<3?'2 TOUCH':'FOUND'):(result?.groups?.[group]==='NOT_FOUND'?'NOT FOUND':result?.status==='AI_UNAVAILABLE'?'AI UNAVAILABLE':'AI WAIT'));
       const details=document.createElement('p');details.className='muted';details.textContent=t?(t.span_bars||0)+' sham · '+t.touches+' touch · A: '+fmt(t.price)+' · B: '+fmt(t.anchor2_price)+' · Oxiri: '+fmt(t.price2)+' · Body cross: '+(t.body_crosses??'—')+(t.break_reason?' · '+t.break_reason+' invalidation':''):(result?.groups?.[group]==='NOT_FOUND'?'Haqiqiy mos swing juftligi topilmadi.':'AI tasdig‘i kutilmoqda.');
       if(t){details.textContent+=' · '+stamp(t.start)+' → '+stamp(t.end)+(t.historical_only?' · Eski tarixiy struktura':'');}
       el.append(title,details);
       if(t){const focus=document.createElement('button');focus.type='button';focus.textContent='Grafikda ko‘rish';focus.onclick=()=>{trendAutoFit=false;fitTrendlines(group);};el.append(focus);}
       cards.append(el);
     }
   }
 }
 if(p.market_closed&&!historical){const closed='XAU/USD sessiyasi yopiq. Yangi AI signal va virtual ijro bloklangan.';$('lw-legend').textContent=p.strategy==='trendline'?$('lw-legend').textContent+' · '+closed:closed;}
 if(p.strategy==='ict'&&!historical)$('lw-legend').textContent='ICT V5 · '+p.timeframe+' grafik konteksti (BSL/SSL, FVG, OB) · signal M5 da alohida tekshiriladi. '+(st.reason||'')+' · AutoTrade: RESEARCH LOCK'+(p.market_closed?' · Bozor yopiq':'');
 if(p.strategy==='technical')$('lw-legend').textContent+=' Technical V3 M5 EMA20: oltin · EMA50: ko‘k · EMA200: binafsha.';
 if(p.strategy==='chart'){$('lw-signal').textContent='CHART';$('lw-legend').textContent='Jonli narx oqimi · yopilgan tarixiy shamlar Twelve Data’dan. Savdo strategiyasi tanlanmagan.';}
 requestFrame=picked;
 applyLive(p);
}
function frameSeconds(tf){return ({M1:60,M5:300,M15:900,M30:1800,M45:2700,H1:3600,H2:7200,H4:14400,H8:28800,D1:86400,W1:604800,MN1:2678400})[tf]||300;}
async function render(symbol,strategy,timeframe,fetcher){
 const next=symbol+':'+strategy+':'+timeframe;
 if(scope!==next){leave();scope=next;$('lw-empty').hidden=false;$('lw-empty-text').textContent='Grafik ma’lumotlari yuklanmoqda…';$('lw-history').replaceChildren(new Option('Joriy tahlil','current'));$('lw-status').textContent='Yopilgan shamlar yuklanmoqda…';$('lw-price').textContent='—';$('lw-signal').textContent='WAIT';$('lw-signal').className='lw-signal WAIT';$('lw-legend').textContent='';if(strategy==='trendline'){const panel=$('lw-ai-trend-panel'),source=$('lw-ai-trend-source'),cards=$('lw-ai-trend-lines');if(panel)panel.hidden=false;if(source)source.textContent='Tanlangan timeframe AI tahlili kutilmoqda';cards?.replaceChildren();}}
 if(busy||Date.now()-lastRequest<5000)return;
 clearTimeout(retryTimer);retryTimer=null;busy=true;lastRequest=Date.now();const g=generation;let delay=5000;
 try{
   const L=await libraryLoad();if(g!==generation)return;
   const controller=new AbortController();activeRequest=controller;const timeout=setTimeout(()=>controller.abort(),12000);let res;try{res=await fetcher('/api/strategy-chart?symbol='+encodeURIComponent(symbol)+'&strategy='+encodeURIComponent(strategy)+'&timeframe='+encodeURIComponent(timeframe),{signal:controller.signal});}finally{clearTimeout(timeout);if(activeRequest===controller)activeRequest=null;}
   if(g!==generation)return;
   if(!res.ok)throw Error('Grafik ma’lumoti mavjud emas');
   const p=await res.json();if(g!==generation)return;
   if(p.symbol!==symbol||p.strategy!==strategy||p.timeframe!==timeframe){$('lw-status').textContent='Tanlangan timeframe uchun yangi ma’lumot kutilmoqda.';return;}
   lastPayload=p;draw(p,L);refreshAITrend(p,L,fetcher,g);startLive(p,fetcher,g);delay=barsOf(p).length?15000:5000;
 }catch(e){if(g===generation){$('lw-status').textContent='Ma’lumot olinmadi; avtomatik qayta tekshirilmoqda.';if(!hadBars){$('lw-empty').hidden=false;$('lw-empty-text').textContent='Server ma’lumoti kutilmoqda…';}}}
 finally{if(g===generation){busy=false;retryTimer=setTimeout(()=>render(symbol,strategy,timeframe,fetcher),delay+100);}}
}
function init(){
 $('lw-history').onchange=()=>{picked=$('lw-history').value;if(lastPayload&&window.LightweightCharts)draw(lastPayload,window.LightweightCharts);};
 $('lw-fit').onclick=()=>{trendAutoFit=false;if(chart){chart.priceScale('right').applyOptions({autoScale:true});chart.timeScale().fitContent();}};
 $('lw-all-trends').onclick=()=>{trendAutoFit=false;fitTrendlines();};
 $('lw-latest').onclick=()=>{if(!lastPayload)return;trendAutoFit=false;picked='current';draw(lastPayload,window.LightweightCharts);chart.priceScale('right').applyOptions({autoScale:true});const n=barsOf(lastPayload).length;if(n)chart.timeScale().setVisibleLogicalRange({from:Math.max(-2,n-180),to:n+6});};
}
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init);else init();
window.SignalXStrategyChart={render,leave};
})();
