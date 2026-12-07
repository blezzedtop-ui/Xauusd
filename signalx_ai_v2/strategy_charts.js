/* SignalX AI charts. KLineChart v9.8.12 (Apache-2.0).
   The authenticated server supplies candles and analysis coordinates. No trading rules are changed. */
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
const ictOptions={liquidity:true,levels:true,asia:true,structure:true,fvg:true,ob:true,range:true,sessions:false,historical:false};
const technicalOptions={ema:true,bb:true,dc:true,snr:true,squeeze:true,events:true,historical:false,rsi:true,macd:true,adx:true};
const aiTradeOptions={local:true,global:true,fusion:true,trend:true};
const trendOptions={GLOBAL_ASC:true,GLOBAL_DESC:true,LOCAL_ASC:true,LOCAL_DESC:true,globalZones:true,localZones:true,confluence:true,higher:false,historical:true,ai:true};
const obOptions={higher:false,historical:false},snrOptions={higher:false,historical:false},classicOptions={D1:true,W1:false,MN1:false,zones:true,patterns:true,trendlines:true,ema:true};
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
 window.SignalXSeconds?.paint('lw-chart',picked==='current'?v:null,p.symbol);
 const current=picked==='current'&&!p.market_closed;
 const fresh=['LIVE','STREAMING_MINUTE'].includes(v?.status)&&finite(v.receivedAt)&&Date.now()-v.receivedAt<10000;
 const a=current&&fresh?v.forming:null;
 const valid=Array.isArray(a)&&a.length===5&&a.every(finite)&&last&&a[0]>last.time&&a[3]<=Math.min(a[1],a[4])&&a[2]>=Math.max(a[1],a[4]);
 if(liveBarTime!==null&&(!valid||liveBarTime!==a[0])){candle.setData(bars);liveBarTime=null;}
 if(valid){candle.update({time:a[0],open:a[1],high:a[2],low:a[3],close:a[4]});liveBarTime=a[0];}
 $('lw-price').textContent=fmt(current&&fresh&&finite(v.price)?v.price:last?.close);
 if(p.market_closed){liveLabel('MARKET CLOSED',chartColors.muted);return;}
 if(!current){liveLabel('TARIXIY REJA',chartColors.muted);return;}
 if(fresh){const left=finite(v.ends_at)?Math.max(0,v.ends_at-v.server_time-Math.floor((Date.now()-v.receivedAt)/1000)):null;
   const countdown=left===null?'':' · '+String(Math.floor(left/3600)).padStart(2,'0')+':'+String(Math.floor(left/60)%60).padStart(2,'0')+':'+String(left%60).padStart(2,'0');
   liveLabel((v.status==='STREAMING_MINUTE'?'LIVE · 1 s ekran · manba 1 min timestamp':'LIVE · 1 s')+' · '+(v.source||'bozor oqimi')+' · '+(valid?'joriy sham (tick qismi)':'jonli narx')+countdown+(v.preview?' · '+v.preview.nearest+' Δ '+Number(v.preview.distance).toFixed(2)+' (tasdiqlanmagan)':'')+(v.missing_bars>0?' · '+v.missing_bars+' yopilgan sham yetishmaydi':''),v.status==='STREAMING_MINUTE'?chartColors.gold:chartColors.green);return;}
 const label=v?.status==='UNAVAILABLE'?'WS RUXSAT YO‘Q':v?.status==='DELAYED'?'DELAYED':v?.status==='RECONNECTING'?'QAYTA ULANISH':v?.status==='MARKET_CLOSED'?'MARKET CLOSED':'TICK KUTILMOQDA';
 liveLabel(label+' · yopilgan sham narxi',chartColors.gold);
}
function stopLive(){window.SignalXSeconds?.clear('lw-chart');clearTimeout(liveTimer);liveTimer=null;liveRequest?.abort();liveRequest=null;liveSnapshot=null;liveBarTime=null;const el=$('lw-live');if(el)el.hidden=true;}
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
 if(p.strategy!=='trendline'||!trendOptions.ai||p.analysis_enabled===false||!p.bars?.length||!p.candle_close)return;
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
 if(window.klinecharts)return Promise.resolve(window.klinecharts);
 if(!library)library=new Promise((resolve,reject)=>{
   const tag=document.createElement('script');tag.src='/assets/klinecharts.js';tag.async=true;
   tag.onload=()=>window.klinecharts?resolve(window.klinecharts):reject(Error('KLineChart mavjud emas'));
   tag.onerror=()=>reject(Error('Grafik kutubxonasi yuklanmadi'));document.head.append(tag);
 }).catch(e=>{library=null;throw e;});
 return library;
}
// Locked native overlays. The existing analysis pipeline remains the source of every level.
let overlayRegistered=false;
function registerAnalysisOverlays(L){
 if(overlayRegistered)return;
 const text=(x,y,t,color)=>({type:'text',attrs:{x,y,text:t,align:'left',baseline:'middle'},styles:{color,size:11,backgroundColor:'#0b1622dd',paddingLeft:3,paddingRight:3},ignoreEvent:true});
 const line=(coordinates,color,size=1,style='solid')=>({type:'line',attrs:{coordinates},styles:{color,size,style,dashedValue:[5,4]},ignoreEvent:true});
 L.registerOverlay({name:'signalx_level',totalStep:3,lock:true,needDefaultPointFigure:false,needDefaultXAxisFigure:false,needDefaultYAxisFigure:false,
 createPointFigures:({coordinates:c,bounding:b,overlay:o})=>{
  const it=o.extendData;if(!it||c.length<2)return [];
  const a=c[0],z=c[1],x1=it.start==null?0:a.x,x2=it.end==null?b.width:z.x,y1=a.y,y2=it.kind==='slope'||it.kind==='zone'?z.y:a.y;
  if(![x1,x2,y1,y2].every(finite))return [];
  const left=Math.min(x1,x2),right=Math.max(x1,x2);if(right<0||left>b.width)return [];
  const result=[];
  if(it.kind==='slope'&&it.band){const a=c[2],z=c[3];if(a&&z)result.push({type:'polygon',attrs:{coordinates:[c[0],c[1],z,a]},styles:{style:'fill',color:it.fill},ignoreEvent:true});}
  if(it.kind==='zone'){
   const x=Math.max(0,left),top=Math.min(y1,y2),w=Math.max(1,Math.min(b.width,right)-x);
   result.push({type:'rect',attrs:{x,y:top,width:w,height:Math.max(1,Math.abs(y2-y1))},styles:{style:'stroke_fill',color:it.fill||'#e7c27018',borderColor:it.color,borderSize:1},ignoreEvent:true});
   if(it.label&&top>=0&&top<b.height)result.push(text(Math.max(3,x+4),Math.min(b.height-7,top+9),it.label,it.color));
  }else{
   result.push(line([{x:x1,y:y1},{x:x2,y:y2}],it.color,it.width||1.2,it.dash?'dashed':'solid'));
   if(it.label&&y2>=0&&y2<b.height){const t=it.label+(it.value?' '+fmt(it.price):'');result.push(text(Math.max(3,Math.min(b.width-t.length*6-8,x2-t.length*6-8)),Math.max(8,y2-8),t,it.color));}
  }
  return result;
 }});
 L.registerOverlay({name:'signalx_trend_band',totalStep:5,lock:true,needDefaultPointFigure:false,needDefaultXAxisFigure:false,needDefaultYAxisFigure:false,createPointFigures:({coordinates:c,overlay:o})=>c.length===4?[{type:'polygon',attrs:{coordinates:[c[0],c[1],c[3],c[2]]},styles:{style:'fill',color:o.extendData.fill},ignoreEvent:true}]:[]});
 L.registerOverlay({name:'signalx_marker',totalStep:2,lock:true,needDefaultPointFigure:false,needDefaultXAxisFigure:false,needDefaultYAxisFigure:false,
 createPointFigures:({coordinates:c,overlay:o})=>{
  if(!c.length||!o.extendData)return [];const a=c[0],m=o.extendData,below=m.position==='belowBar',dy=below?1:-1;
  const mark=m.shape==='circle'?{type:'circle',attrs:{x:a.x,y:a.y+dy*7,r:3},styles:{color:m.color},ignoreEvent:true}:{type:'polygon',attrs:{coordinates:[{x:a.x,y:a.y+dy*3},{x:a.x-5,y:a.y+dy*12},{x:a.x+5,y:a.y+dy*12}]},styles:{color:m.color,style:'fill'},ignoreEvent:true};
  return [mark,text(a.x+5,a.y+dy*17,m.text,m.color)];
 }});
 L.registerOverlay({name:'signalx_ema',totalStep:2,lock:true,needDefaultPointFigure:false,needDefaultXAxisFigure:false,needDefaultYAxisFigure:false,
 createPointFigures:({coordinates:c,overlay:o})=>c.length>1?[line(c,o.extendData?.color||'#e7c270')]:[]});
 overlayRegistered=true;
}
function makeKlineAdapter(L,node){
 registerAnalysisOverlays(L);
 const native=L.init(node,{styles:'dark',timezone:'Asia/Tashkent'});
 if(!native)throw Error('KLineChart init failed');
 native.setTimezone('Asia/Tashkent');native.setPriceVolumePrecision(2,0);
 native.setStyles({grid:{horizontal:{color:'#25364666'},vertical:{color:'#25364666'}},candle:{bar:{upColor:chartColors.green,downColor:chartColors.red,noChangeColor:chartColors.muted,upBorderColor:chartColors.green,downBorderColor:chartColors.red,upWickColor:chartColors.green,downWickColor:chartColors.red}},xAxis:{tickText:{color:'#b9c9da',size:11}},yAxis:{tickText:{color:'#b9c9da',size:11}}});
 native.setOffsetRightDistance(56);
 let data=[],closed=[],items=[],marks=[],ema=new Map(),observer=null;
 const timeToIndex=new Map();
 const normalize=b=>({timestamp:b.time*1000,open:b.open,high:b.high,low:b.low,close:b.close});
 const point=(t,v)=>({timestamp:t*1000,value:v});
 const add=(name,group,points,extendData,zLevel=0)=>native.createOverlay({name,groupId:group,lock:true,zLevel,points,extendData,onRightClick:()=>true},'candle_pane');
 function rebuildLevels(){
  native.removeOverlay({groupId:'signalx-levels'});
  if(!closed.length)return;const first=closed[0].time,last=closed.at(-1).time;
  for(const it of items){
   const start=it.start??first,end=it.end??last;
   if(!finite(it.price)||!timeToIndex.has(start)||!timeToIndex.has(end))continue;
   const endPrice=it.kind==='line'?it.price:it.price2;if(!finite(endPrice))continue;
   const pts=[point(start,it.price),point(end,endPrice)];if(it.band&&finite(it.band))pts.push(point(start,it.price+it.band),point(end,endPrice+it.band));add(it.band?'signalx_trend_band':'signalx_level','signalx-levels',pts,it,it.kind==='zone'||it.band?-1:1);
  }
 }
 function rebuildMarkers(){
  native.removeOverlay({groupId:'signalx-markers'});
  for(const m of marks){const bar=closed[timeToIndex.get(m.time)];if(!bar)continue;
   add('signalx_marker','signalx-markers',[point(m.time,m.position==='belowBar'?bar.low:m.position==='aboveBar'?bar.high:bar.close)],m,3);
  }
 }
 function rebuildEMA(n){
  const id='signalx-ema-'+n;native.removeOverlay({groupId:id});const e=ema.get(n);if(!e?.visible)return;
  const pts=e.pts.filter(x=>timeToIndex.has(x.time)).map(x=>point(x.time,x.value));
  if(pts.length>1)add('signalx_ema',id,pts,{color:e.color});
 }
 function setData(bars){
  closed=bars.slice();data=bars.slice();timeToIndex.clear();closed.forEach((b,i)=>timeToIndex.set(b.time,i));
  native.applyNewData(data.map(normalize),false);rebuildLevels();rebuildMarkers();for(const n of ema.keys())rebuildEMA(n);
 }
 function update(b){
  // A missing interval is not represented by an invented OHLC candle.
  if(![b.time,b.open,b.high,b.low,b.close].every(finite))return;
  if(data.at(-1)?.time===b.time)data[data.length-1]=b;else if(!data.length||b.time>data.at(-1).time)data.push(b);else return;
  native.updateData(normalize(b));
 }
 function range(){const r=native.getVisibleRange(),n=data.length;if(!n)return null;const a=data[Math.max(0,Math.min(n-1,Math.floor(r.from)))],b=data[Math.max(0,Math.min(n-1,Math.ceil(r.to)-1))];return a&&b?{from:a.time,to:b.time}:null;}
 function setRange({from,to}){
  if(!data.length||!finite(from)||!finite(to)||to<=from)return;
  const w=node.clientWidth||600;native.setBarSpace(Math.max(1,Math.min(50,(w-75)/Math.max(1,to-from))));
  if(to>=data.length-1)native.scrollToRealTime(0);else native.scrollToDataIndex(Math.max(0,Math.floor(to)-1),0);
 }
 const scale={getVisibleRange:range,setVisibleRange:r=>{const a=data.findIndex(b=>b.time>=r.from),b=data.findIndex(x=>x.time>=r.to);if(a>=0)setRange({from:a,to:b<0?data.length:b+1});},setVisibleLogicalRange:setRange,fitContent:()=>setRange({from:0,to:data.length+7}),applyOptions:()=>{}};
 if(typeof ResizeObserver==='function'){observer=new ResizeObserver(()=>{if(node.clientWidth&&node.clientHeight)native.resize();});observer.observe(node);}
 return {chart:{remove:()=>{observer?.disconnect();L.dispose(node);},timeScale:()=>scale,priceScale:()=>({applyOptions:()=>{}})},candle:{setData,update},
 primitive:{setBars:()=>{},setItems:v=>{items=v;rebuildLevels();}},markerApi:{setMarkers:v=>{marks=v;rebuildMarkers();}},
 emaSeries:[[20,'#e5b959'],[50,'#7ca8ff'],[200,'#c6a0f8'],['bb_upper','#72a5ff'],['bb_mid','#64748b'],['bb_lower','#72a5ff'],['dc_high','#4ade80'],['dc_low','#f87171']].map(([n,color])=>{const e={color,visible:false,pts:[]};ema.set(n,e);return [n,{applyOptions:o=>{e.visible=!!o.visible;},setData:pts=>{e.pts=pts;rebuildEMA(n);}}];})};
}
function clean(){
 if(chart){chart.remove();chart=null;}
 trendStructure=[];trendAutoFit=true;const button=$('lw-all-trends');if(button){button.hidden=true;button.disabled=true;}
 candle=null;primitive=null;markerApi=null;emaSeries=[];lastPayload=null;lastBarsKey='';lastDrawKey='';requestFrame='';picked='current';hadBars=false;
}
function leave(){const panel=$('technical-indicator-panels');if(panel){panel.hidden=true;panel.replaceChildren();}generation++;stopLive();scope='';busy=false;lastRequest=0;aiRequest?.abort();aiRequest=null;aiTrend=null;aiRequestedAt=0;clearTimeout(retryTimer);retryTimer=null;activeRequest?.abort();activeRequest=null;clean();}
function create(L){
 const node=$('lw-chart');node.replaceChildren();
 ({chart,candle,primitive,markerApi,emaSeries}=makeKlineAdapter(L,node));
}
function barsOf(p){
 let prev=-Infinity;const result=[];
 for(const b of p.bars||[]){if(!Array.isArray(b)||b.length!==5||!b.every(finite)||b[0]<=prev||b[3]>Math.min(b[1],b[4])||b[2]<Math.max(b[1],b[4]))continue;prev=b[0];result.push({time:b[0],open:b[1],high:b[2],low:b[3],close:b[4]});}
 return result;
}
function renderTechnicalPanels(p,historical){
 const panel=$('technical-indicator-panels');if(!panel)return;
 panel.hidden=p.strategy!=='technical'||historical||p.analysis_enabled===false;panel.replaceChildren();if(panel.hidden)return;
 const c=p.technical_context||{},rows=c.momentum||[];
 const ns='http://www.w3.org/2000/svg';
 const svg=(tag,attrs)=>{const n=document.createElementNS(ns,tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));return n;};
 for(const [key,title,series,range] of [['rsi','RSI 14',[['rsi','#c6a0f8']], [0,100]],['macd','MACD 12/26/9',[['macd','#72a5ff'],['macd_signal','#e5b959'],['macd_hist','#4ade80']],null],['adx','ADX / DI 14',[['adx','#e5b959'],['plus_di','#4ade80'],['minus_di','#f87171']],[0,100]]]){
   if(!technicalOptions[key])continue;
   const box=document.createElement('div');box.style.cssText='border-top:1px solid #334155;padding:5px 0';
   const label=document.createElement('div');label.textContent=title+' · '+series.map(([k])=>k.toUpperCase()+' '+fmt(c[k])).join(' · ');label.style.fontSize='11px';box.append(label);
   const vals=rows.flatMap(x=>series.map(([k])=>x[k])).filter(finite);if(vals.length<2){box.append('Tarix yetarli emas');panel.append(box);continue;}
   let [lo,hi]=range||[Math.min(0,...vals),Math.max(0,...vals)];if(hi<=lo)hi=lo+1;
   const g=svg('svg',{viewBox:'0 0 600 66',width:'100%',height:66,role:'img','aria-label':title}),yy=v=>60-(v-lo)/(hi-lo)*54;
   for(const v of key==='rsi'?[30,70]:key==='adx'?[25]:[0])g.append(svg('line',{x1:0,x2:600,y1:yy(v),y2:yy(v),stroke:'#64748b','stroke-dasharray':'4 4'}));
   for(const [k,color] of series){const points=rows.map((x,i)=>finite(x[k])?[i*600/Math.max(1,rows.length-1),yy(x[k])]:null).filter(Boolean);if(k==='macd_hist'){for(const [x,y] of points)g.append(svg('rect',{x:x-1.5,y:Math.min(y,yy(0)),width:3,height:Math.abs(yy(0)-y),fill:y<yy(0)?'#4ade80':'#f87171'}));}else g.append(svg('polyline',{points:points.map(x=>x.join(',')).join(' '),fill:'none',stroke:color,'stroke-width':1.5}));}
   box.append(g);panel.append(box);
 }
}
function draw(p,L){
 if(!chart)create(L);
 const bars=barsOf(p);$('lw-empty').hidden=bars.length>0;$('lw-empty-text').textContent='Sham ma’lumotlari tayyorlanmoqda. Avtomatik yangilanadi.';const last=bars.at(-1),first=bars[0],times=new Set(bars.map(x=>x.time)),st=p.setup||{},history=(p.history||[]).filter(x=>x&&['BUY','SELL'].includes(x.side)&&(x.timeframe===p.timeframe||(['ict','fibonacci','ob','snr','classic','technical','trendline','ai_trade'].includes(p.strategy)&&x.timeframe==='M5')));
 const barKey=p.timeframe+':'+(p.history_key||p.updated||'')+':'+(last?.time||'')+':'+bars.length;
 if(barKey!==lastBarsKey){
   const initial=!hadBars;
   const priorRange=!initial?chart.timeScale().getVisibleRange():null;
   candle.setData(bars);primitive.setBars(bars);liveBarTime=null;
   if(priorRange&&finite(priorRange.from)&&finite(priorRange.to)&&priorRange.from<priorRange.to&&first&&last){const from=Math.max(first.time,priorRange.from),to=Math.min(last.time,priorRange.to);if(from<to)chart.timeScale().setVisibleRange({from,to});}
   for(const [n,series] of emaSeries){
     const raw=typeof n==='string'?(p.strategy==='technical'&&technicalOptions[n.startsWith('bb')?'bb':'dc']?p.technical_context?.series?.[n]:[]):((p.strategy==='technical'&&technicalOptions.ema||p.strategy==='classic'&&classicOptions.ema)?p.ema?.[String(n)]:[]);
     const pts=(raw||[]).filter(x=>Array.isArray(x)&&times.has(x[0])&&finite(x[1])).map(x=>({time:x[0],value:x[1]}));
     series.applyOptions({visible:pts.length>0});series.setData(pts);
   }
   lastBarsKey=barKey;
   if(initial&&bars.length){chart.timeScale().setVisibleLogicalRange({from:Math.max(-2,bars.length-180),to:bars.length+6});hadBars=true;}
 }
 const select=$('lw-history');select.parentElement.hidden=p.strategy==='chart';const old=picked;select.replaceChildren(new Option('Joriy tahlil','current'));
 for(const h of history.slice().reverse())select.add(new Option(h.side+' · '+stamp(h.candle_close||h.time)+((p.strategy==='trendline'&&h.engine!=='smart-trendline-global-local-v5')||(p.strategy==='ict'&&h.engine!=='ict-smart-v6')||(p.strategy==='technical'&&h.engine!=='smart-technical-ai-v4')||(p.strategy==='fibonacci'&&h.engine!=='fibonacci-hybrid-ote-v1')||(p.strategy==='snr'&&h.engine!=='smart-snr-ai-v1')||(p.strategy==='classic'&&h.engine!=='smart-classic-ai-v1')?' · OLD':''),h.id));
 picked=old==='current'||history.some(h=>h.id===old)?old:'current';select.value=picked;
 const historical=picked!=='current'?history.find(h=>h.id===picked):null;
 // Cross-timeframe Fibonacci overlays preserve prices and map timestamps only to real displayed candles.
 const anchor=t=>{
   if(times.has(t))return t;
   if(!['ict','fibonacci','ob','snr','classic','technical','trendline','ai_trade'].includes(p.strategy)||!finite(t))return null;
   let lo=0,hi=bars.length-1,ix=-1;
   while(lo<=hi){const m=(lo+hi)>>1;if(bars[m].time<=t){ix=m;lo=m+1;}else hi=m-1;}
   if(ix<0)return null;
   const a=bars[ix].time;
   let end=a+frameSeconds(p.timeframe);
   if(p.timeframe==='MN1'){const d=new Date(a*1000);d.setUTCMonth(d.getUTCMonth()+1);end=d.getTime()/1000;}
   if(ix+1<bars.length)end=Math.min(end,bars[ix+1].time);
   return t<end?a:null;
 };
 const active=historical||st,within=!historical||anchor(historical.time)!==null,levels=within?(active.levels||{}):{},items=[];
 const line=(price,label,color,start=null,end=null,dash=true)=>{if(finite(price))items.push({kind:'line',price,label,color,start,end,dash,value:true});};
 const zone=(low,high,label,color,fill,start=null,end=null)=>{if(finite(low)&&finite(high))items.push({kind:'zone',price:low,price2:high,label,color,fill,start,end});};
 const latest=last?.time||null;
 const scopeStart=anchor(historical?.time||st.candle_open)||latest;
 if(p.strategy==='ict'){
   const c=p.ict_context||{},past=t=>finite(t)&&first&&t<first.time?first.time:anchor(t);
   if(!historical){
     if(ictOptions.liquidity)for(const q of c.liquidity||[]){if(q.status==='SWEPT'&&!ictOptions.historical||q.end&&first&&q.end<first.time)continue;line(q.price,q.kind+' · '+p.timeframe+(q.status==='SWEPT'?' · OLD':''),q.status==='SWEPT'?chartColors.muted:['BSL','EQH'].includes(q.kind)?chartColors.red:chartColors.green,past(q.time),q.end?past(q.end):null);}
     if(ictOptions.levels)for(const [k,label,col] of [['pdh','PDH',chartColors.red],['pdl','PDL',chartColors.green],['pwh','PWH',chartColors.red],['pwl','PWL',chartColors.green]])line(c[k],label,col);
     if(ictOptions.asia){line(c.asian_high,'ASIAN HIGH',chartColors.gold,past(c.asian_end));line(c.asian_low,'ASIAN LOW',chartColors.gold,past(c.asian_end));}
     if(ictOptions.structure){for(const x of c.structure_events||[])line(x.price,x.kind,chartColors.purple,past(x.time),past(x.end));for(const x of c.sweeps||[])line(x.price,'SWEEP '+x.side,chartColors.gold,past(x.time),past(x.time));}
     for(const z of [...(ictOptions.fvg?c.gaps||[]:[]),...(ictOptions.ob?c.blocks||[]:[])]){
       const old=['INVALID','FILLED'].includes(z.status);if(old&&!ictOptions.historical||z.end&&first&&z.end<first.time)continue;
       const color=old?chartColors.muted:z.kind==='IFVG'||z.kind==='BREAKER'?chartColors.purple:z.side==='BUY'?chartColors.green:chartColors.red;
       zone(z.low,z.high,z.kind+' '+z.side+' · '+z.status,color,old?'#94a3b818':z.side==='BUY'?'#30d59a20':'#ed6a7020',past(z.time),z.end?past(z.end):null);
       if(z.kind==='FVG'||z.kind==='IFVG')line(z.mid,'CE 50%',color,past(z.time),z.end?past(z.end):null);
     }
     if(ictOptions.range){zone(c.equilibrium,c.range_high,'PREMIUM',chartColors.red,'#ed6a7010');zone(c.range_low,c.equilibrium,'DISCOUNT',chartColors.green,'#30d59a10');line(c.equilibrium,'EQ 50%',chartColors.gold);zone(c.ote_low,c.ote_high,'OTE '+(c.ote_side||'')+' · 62–79%',chartColors.gold,'#e7c27020',past(c.ote_time));line(c.ote_705,'OTE 70.5%',chartColors.gold,past(c.ote_time));}
     if(ictOptions.sessions)for(const x of c.sessions||[])zone(x.low,x.high,x.name+' KILL ZONE',chartColors.purple,'#a78bfa18',past(x.time),past(x.end));
   }
   const t=anchor(levels.sweep_time),color=levels.h1_bias==='SELL'?chartColors.red:chartColors.green;
   if(ictOptions.ob||historical)zone(levels.ob_low,levels.ob_high,'M5 SETUP OB',color,'#a78bfa22',anchor(levels.ob_time)||t);
   if(ictOptions.fvg||historical)zone(levels.fvg_low,levels.fvg_high,'M5 SETUP FVG',chartColors.blue,'#72a5ff20',anchor(levels.fvg_time)||t);
   if(ictOptions.range||historical){zone(levels.ote_low,levels.ote_high,'M5 SETUP OTE',chartColors.gold,'#e7c27020',anchor(levels.impulse_end_time)||t);line(levels.equilibrium,'M15 EQ 50%',chartColors.gold);line(levels.equilibrium_m30,'M30 EQ 50%',chartColors.muted);}
   if(ictOptions.structure||historical){line(levels.sweep_price,'LIQUIDITY SWEEP',chartColors.gold,t);line(levels.mss,'MSS',chartColors.purple,anchor(levels.mss_time)||t);line(levels.sweep_extreme,'SWEEP EXTREME',chartColors.red,t);}
 }
 if(p.strategy==='classic'){
   if(!historical){
     const c=p.classic_context||{};
     for(const [f,pv] of Object.entries(c.pivots||{})){
       if(!classicOptions[f])continue;
       for(const k of ['P','R1','R2','R3','S1','S2','S3']){
         const color=k==='P'?chartColors.gold:k.startsWith('R')?chartColors.red:chartColors.green;
         line(pv[k],f+' '+k+' · '+new Date(pv.source_time*1000).toISOString().slice(0,10),color);
       }
     }
     if(classicOptions.ema&&finite(c.ema20)&&finite(c.ema50)){
       const color=c.ema20>=c.ema50?chartColors.green:chartColors.red;
       zone(Math.min(c.ema20,c.ema50),Math.max(c.ema20,c.ema50),'EMA 20/50 · current band',color,c.ema20>=c.ema50?'#30d59a18':'#ed6a7018',bars.at(-2)?.time||latest);
     }
     if(classicOptions.zones){
       for(const z of c.zones||[]){
         const effective=z.status==='RBS'?'BUY':z.status==='SBR'?'SELL':z.side;
         zone(z.low,z.high,z.frame+' '+(z.status==='RBS'||z.status==='SBR'?z.status:effective==='BUY'?'SUPPORT':'RESISTANCE'),effective==='BUY'?chartColors.green:chartColors.red,effective==='BUY'?'#30d59a20':'#ed6a7020',anchor(z.flip_time||z.confirmed_time));
       }
       const x=c.consolidation||{};zone(x.low,x.high,'CONSOLIDATION',chartColors.muted,'#94a3b818',anchor(x.time));
     }
     const segment=(a,b,color,label,dash=false)=>{if(anchor(a?.time)!==null&&anchor(b?.time)!==null&&anchor(a.time)!==anchor(b.time)&&finite(a.price)&&finite(b.price))items.push({kind:'slope',start:anchor(a.time),end:anchor(b.time),price:a.price,price2:b.price,color,label,width:2,dash});};
     if(classicOptions.trendlines)for(const t of c.trendlines||[])segment({time:t.start,price:t.price},{time:t.end,price:t.price2},t.side==='BUY'?chartColors.green:chartColors.red,'TRENDLINE '+t.touches+'T');
     if(classicOptions.patterns)for(const pat of c.patterns||[]){
       const color=pat.side==='BUY'?chartColors.green:chartColors.red;
       for(let i=1;i<(pat.points||[]).length;i++)segment(pat.points[i-1],pat.points[i],color,i===pat.points.length-1?pat.name+' · '+pat.status:'',pat.status!=='CONFIRMED');
       for(const ch of pat.channels||[])segment(ch[0],ch[1],color,pat.name+' · '+pat.status,true);
       if(pat.neck?.length)line(pat.neck.at(-1).price,'NECKLINE · '+pat.name,chartColors.purple,anchor(pat.neck[0].time));
     }
   }
   if(finite(levels.setup_low)&&finite(levels.setup_high))zone(levels.setup_low,levels.setup_high,'M15 '+(levels.trade_event||'SETUP'),levels.direction==='SELL'?chartColors.red:chartColors.green,'#e7c27020',anchor(levels.setup_time));
   if(historical&&active.engine!=='smart-classic-ai-v1'){line(levels.pivot,'OLD PIVOT',chartColors.gold);line(levels.support,'OLD SUPPORT',chartColors.green);line(levels.resistance,'OLD RESISTANCE',chartColors.red);}
 }
 if(p.strategy==='ai_trade'&&!historical){const c=p.ai_context||{},past=t=>finite(t)&&first&&t<first.time?first.time:anchor(t);const paint=(z,frame,global)=>{const color=z.side==='BUY'?chartColors.green:chartColors.red;zone(z.low,z.high,(global?'GLOBAL ':'LOCAL ')+frame+' '+z.kind,color,z.side==='BUY'?'#30d59a16':'#ed6a7016',past(z.time));};if(aiTradeOptions.local)for(const z of c.zones||[])paint(z,p.timeframe,false);if(aiTradeOptions.global)for(const h of c.higher||[])for(const z of (h.zones||[]).slice(0,5))paint(z,h.frame,true);if(aiTradeOptions.fusion){for(const z of c.confluence||[])zone(z.low,z.high,'CONFLUENCE '+z.sources.join('+'),chartColors.gold,'#e7c27025',past(z.time));zone(levels.confluence_low,levels.confluence_high,'M5 AI SETUP',chartColors.gold,'#e7c27035',anchor(levels.setup_time));}if(aiTradeOptions.trend)for(const t of c.trendlines||[]){const a=anchor(t.start),b=anchor(t.end);if(a!==null&&b!==null&&a!==b&&finite(t.price)&&finite(t.price2))items.push({kind:'slope',start:a,end:b,price:t.price,price2:t.price2,label:t.group,color:t.up?chartColors.green:chartColors.red,width:t.scope==='GLOBAL'?3:1,dash:t.scope!=='GLOBAL'});}}
 if(p.strategy==='technical'){
   const c=p.technical_context||{},past=t=>finite(t)&&first&&t<first.time?first.time:anchor(t);
   if(!historical){
     if(technicalOptions.ema&&finite(c.ema20)&&finite(c.ema50))zone(Math.min(c.ema20,c.ema50),Math.max(c.ema20,c.ema50),'EMA PULLBACK',c.ema20>=c.ema50?chartColors.green:chartColors.red,'#e7c27015',bars.at(-2)?.time||latest);
     if(technicalOptions.snr)for(const z of c.zones||[]){const old=['BROKEN','INVALID'].includes(z.status);if(old&&!technicalOptions.historical)continue;const up=z.status==='RBS'||(z.status!=='SBR'&&z.side==='BUY');zone(z.low,z.high,z.status+' SNR',old?chartColors.muted:up?chartColors.green:chartColors.red,old?'#94a3b818':up?'#30d59a20':'#ed6a7020',past(z.flip_time||z.confirmed_time),old?past(z.invalid_time||z.break_time):null);}
     if(technicalOptions.squeeze)for(const z of c.squeezes||[])if(z.status==='ACTIVE'||technicalOptions.historical)zone(z.low,z.high,'BOLLINGER SQUEEZE',chartColors.purple,'#a78bfa18',past(z.time),past(z.end));
     if(technicalOptions.events)for(const z of c.events||[]){if(z.status==='INVALID'&&!technicalOptions.historical)continue;zone(z.low,z.high,'DONCHIAN '+z.status,z.status==='INVALID'?chartColors.muted:z.side==='BUY'?chartColors.green:chartColors.red,'#e7c27020',past(z.time),z.end?past(z.end):null);}
   }
   if(technicalOptions.events||historical){zone(levels.setup_low,levels.setup_high,'M15 '+(levels.trade_event||'SETUP'),levels.direction==='SELL'?chartColors.red:chartColors.green,'#e7c27035',anchor(levels.breakout_time));line(levels.breakout_level,'BREAKOUT / RETEST',chartColors.gold,anchor(levels.breakout_time));}
   if(historical){line(levels.support,'OLD SUPPORT',chartColors.green);line(levels.resistance,'OLD RESISTANCE',chartColors.red);}
 }
 let activeTrendDrawn=false,activeTrendUp=null,structure=[];
 if(p.strategy==='trendline'&&historical&&historical.engine!=='smart-trendline-global-local-v5'){
   const a=anchor(levels.anchor1_time),b=anchor(levels.anchor2_time),current=historical?anchor(historical.time):anchor(st.candle_open)||latest;
   const color=levels.anchor2_price>levels.anchor1_price?chartColors.green:chartColors.red;
   if(a!==null&&b!==null&&finite(levels.anchor1_price)&&finite(levels.anchor2_price)){
     activeTrendDrawn=true;activeTrendUp=levels.anchor2_price>levels.anchor1_price;
     items.push({kind:'slope',start:a,end:b,price:levels.anchor1_price,price2:levels.anchor2_price,color,width:2});
     if(current!==null&&finite(levels.trendline_now))items.push({kind:'slope',start:b,end:current,price:levels.anchor2_price,price2:levels.trendline_now,color,width:2,label:'TRENDLINE'});
   }
 }
 // The exact geometrically validated line behind the worker's AI signal.
 if(p.strategy==='trendline'&&active.engine==='smart-trendline-global-local-v5'&&levels.body_crosses===0&&
    (historical||(!p.market_closed&&!p.halted&&['BUY','SELL'].includes(st.signal)))){
   const a=anchor(levels.anchor1_time),end=anchor(levels.line_end_time);
   if(a!==null&&end!==null&&finite(levels.anchor1_price)&&finite(levels.line_end_price)){
     items.push({kind:'slope',start:a,end,price:levels.anchor1_price,price2:levels.line_end_price,color:'#e7c270',width:3,dash:levels.line_status==='BROKEN',label:'AI '+(historical?historical.side:st.signal)+' · '+(levels.trade_event||'TRENDLINE')});
   }
 }
 // Structural overlays are not signals and remain available in WAIT.
 if(p.strategy==='trendline'&&!historical){
   const c=p.trend_context_v5||{},chosen=trendOptions.ai&&aiTrend?.history_key===p.history_key&&aiTrend?.status==='AI_OK'?(aiTrend.lines||[]):null;
   const local=c.lines||[];
   structure=local.map(t=>({...t,ai_selected:!!chosen?.some(q=>q.group===t.group&&q.start===t.start&&q.anchor2===t.anchor2)}));
   if(trendOptions.historical)structure.push(...(c.old||[]));
   const palette={GLOBAL_ASC:'#30d59a',GLOBAL_DESC:'#f27886',LOCAL_ASC:'#72a5ff',LOCAL_DESC:'#e7c270'};
   const paint=(t,higher=false)=>{
     if(!trendOptions[t.group]||!trendOptions.historical&&(t.status==='BROKEN'||t.historical_only))return;
     const a=anchor(t.start),b=anchor(t.end);
     if(a===null||b===null||a===b||!finite(t.price)||!finite(t.price2))return;
     const old=t.status==='BROKEN'||t.historical_only,color=old?chartColors.muted:(palette[t.group]||chartColors.muted),global=t.group.startsWith('GLOBAL'),label=(t.ai_selected?'AI ':'')+t.group.replace('_',' ')+' · '+(t.frame||p.timeframe)+' · '+t.touches+'T'+(old?' · OLD':t.touches<3?' · CANDIDATE':'');
     const w=t.zone_width;
     if(!old&&t.touches>=3&&finite(w)&&w>0&&(global?trendOptions.globalZones:trendOptions.localZones))items.push({kind:'slope',start:a,end:b,price:t.price-w,price2:t.price2-w,band:2*w,fill:global?(t.up?'#30d59a18':'#f2788618'):(t.up?'#72a5ff20':'#e7c27020'),color});
     items.push({kind:'slope',start:a,end:b,price:t.price,price2:t.price2,trendGroup:higher?null:t.group,color,width:t.ai_selected?3:old?1:global?2.5:2,dash:old||t.touches<3,label});
   };
   structure.forEach(t=>paint(t));
   if(trendOptions.higher)for(const h of c.higher||[])for(const t of h.lines||[])if(t.scope==='GLOBAL')paint(t,true);
   if(trendOptions.confluence)for(const z of c.confluence||[])if(!z.groups||z.groups.every(g=>trendOptions[g]))zone(z.low,z.high,'GLOBAL + LOCAL '+z.side,chartColors.gold,'#e7c27030',anchor(z.time));
   if(trendOptions.historical)for(const e of c.events||[]){const t=anchor(e.time);if(t!==null&&trendOptions[e.group])line(e.price,e.kind+' · '+e.group.replace('_',' '),e.kind==='BREAKOUT'?chartColors.purple:chartColors.gold,t,t);}
 }
 if(p.strategy==='ob'){
   if(!historical){
     const c=p.ob_context||{},all=[...(c.zones||[]),...(obOptions.higher?(c.higher||[]).flatMap(x=>x.zones||[]):[])];
     for(const z of all){
       if(!obOptions.historical&&['INVALID','BREAKER'].includes(z.status))continue;
       const start=anchor(z.time),known=anchor(z.bos_time);
       if(finite(z.time)&&last&&z.time>last.time+frameSeconds(p.timeframe))continue;
       if(z.status==='INVALID'&&z.invalid_time<first?.time)continue;
       const color=z.status==='INVALID'?chartColors.muted:z.status==='BREAKER'?chartColors.purple:z.side==='BUY'?chartColors.green:chartColors.red;
       const label=z.frame+' '+(z.side==='BUY'?'BULL':'BEAR')+' OB · '+z.status+' · '+z.score+'/80 zone';
       const stop=z.status==='INVALID'?anchor(z.invalid_time):null;
       zone(z.low,z.high,label,color,z.status==='INVALID'?'#94a3b818':z.status==='BREAKER'?'#a78bfa20':z.side==='BUY'?'#30d59a25':'#ed6a7025',start,stop);
       line(z.mid,z.frame+' OB 50%',color,start,stop);
       if(z.status==='FRESH'&&z.frame===p.timeframe){line(z.bos_price,'BOS',chartColors.purple,known);zone(z.fvg_low,z.fvg_high,'OB FVG',chartColors.blue,'#72a5ff20',anchor(z.fvg_time));}
     }
   }
   const color=levels.direction==='SELL'?chartColors.red:chartColors.green;
   zone(levels.ob_low,levels.ob_high,'M15 SETUP OB',color,levels.direction==='SELL'?'#ed6a7040':'#30d59a40',anchor(levels.ob_time));
   line(levels.ob_mid,'OB 50% · SETUP',color,anchor(levels.ob_time));
   line(levels.bos_price,'M15 BOS',chartColors.purple,anchor(levels.bos_time));
   line(levels.sweep_price,'SWEEP',chartColors.gold,anchor(levels.sweep_time));
   zone(levels.fvg_low,levels.fvg_high,'SETUP FVG',chartColors.blue,'#72a5ff20',anchor(levels.fvg_time));
 }
 if(p.strategy==='fibonacci'){
   const context=!historical&&!finite(levels.ote_low)?p.fib_context:null;
   const lv=context?.levels||levels;
   const start=anchor(lv.swing_start_time),end=anchor(lv.swing_end_time);
   const hybrid=!!context||active.engine==='fibonacci-hybrid-ote-v1';
   const frame=context?.frame||'M15';
   const tag=context?' · CONTEXT':'';
   const color=lv.direction==='SELL'?chartColors.red:chartColors.green;
   if(hybrid&&start!==null&&end!==null&&start!==end&&finite(lv.swing_start)&&finite(lv.swing_end))
     items.push({kind:'slope',start,end,price:lv.swing_start,price2:lv.swing_end,color:chartColors.gold,width:2,dash:true,label:frame+' '+(context?.status==='SWING_CONTEXT'?'SWING':'BOS IMPULSE')+tag});
   zone(lv.ote_low,lv.ote_high,hybrid?'OTE 62–79%'+tag:'OLD FIB ZONE',chartColors.gold,'#e7c27020',end||start);
   zone(lv.golden_low,lv.golden_high,'GOLDEN POCKET 61.8–65%'+tag,color,lv.direction==='SELL'?'#ed6a702a':'#30d59a2a',end||start);
   zone(lv.ob_low,lv.ob_high,frame+' ORDER BLOCK'+tag,color,lv.direction==='SELL'?'#ed6a7025':'#30d59a25',anchor(lv.ob_time)||start);
   zone(lv.fvg_low,lv.fvg_high,frame+' FVG'+tag,chartColors.blue,'#72a5ff20',anchor(lv.fvg_time)||start);
   zone(lv.confluence_low,lv.confluence_high,'OLD OB / FVG',chartColors.green,'#30d59a25',start);
   line(lv.bos_price,frame+' BOS'+tag,chartColors.purple,anchor(lv.bos_time));
   line(lv.sweep_price,'LIQUIDITY SWEEP',chartColors.gold,anchor(lv.sweep_time));
   for(const [key,price] of Object.entries(lv)){
     if(!key.startsWith('fib_'))continue;
     const ratio=Number(key.slice(4));
     if(finite(ratio))line(price,'FIB '+((hybrid&&ratio<0?1-ratio:ratio)*100).toFixed(1)+'%',ratio>=.618&&ratio<=.79?chartColors.gold:chartColors.muted,end||start);
   }
 }
 if(p.strategy==='snr'){
   if(!historical){
     const c=p.snr_context||{},zones=[...(c.zones||[]),...(snrOptions.higher?(c.higher||[]).flatMap(x=>x.zones||[]):[])];
     for(const z of zones){
       if(!snrOptions.historical&&['BROKEN','INVALID'].includes(z.status))continue;
       if(finite(z.time)&&last&&z.time>last.time+frameSeconds(p.timeframe))continue;
       if(z.invalid_time&&z.invalid_time<first?.time)continue;
       const flip=z.status==='RBS'||z.status==='SBR',effective=z.status==='RBS'?'BUY':z.status==='SBR'?'SELL':z.side;
       const old=['BROKEN','INVALID'].includes(z.status),color=old?chartColors.muted:effective==='BUY'?chartColors.green:chartColors.red;
       const label=z.frame+' '+(flip?z.status:effective==='BUY'?'SUPPORT':'RESISTANCE')+' · '+z.status+' · '+z.touches+'T';
       zone(z.low,z.high,label,color,old?'#94a3b818':effective==='BUY'?'#30d59a25':'#ed6a7025',anchor(flip?z.flip_time:z.confirmed_time),old?anchor(z.invalid_time||z.break_time):null);
       line(z.mid,z.frame+' '+(flip?z.status:'SNR'),color,anchor(flip?z.flip_time:z.confirmed_time));
       if(flip&&snrOptions.historical)zone(z.low,z.high,'OLD '+(z.side==='BUY'?'SUPPORT':'RESISTANCE'),chartColors.muted,'#94a3b818',anchor(z.confirmed_time),anchor(z.break_time));
     }
   }
   const color=levels.direction==='SELL'?chartColors.red:chartColors.green;
   zone(levels.snr_low,levels.snr_high,'M15 '+(levels.trade_event||'SETUP'),color,levels.direction==='SELL'?'#ed6a7040':'#30d59a40',anchor(levels.snr_confirmed_time));
   line(levels.snr_mid,'M15 SETUP SNR',color,anchor(levels.snr_confirmed_time));
   line(levels.sweep_price,'SWEEP',chartColors.gold,anchor(levels.sweep_time));
   if(historical){zone(levels.support_low,levels.support_high,'OLD SUPPORT',chartColors.green,'#30d59a22');zone(levels.resistance_low,levels.resistance_high,'OLD RESISTANCE',chartColors.red,'#ed6a7022');}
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
 const marks=history.filter(h=>anchor(h.time)!==null).map(h=>({time:anchor(h.time),position:h.side==='BUY'?'belowBar':'aboveBar',color:h.side==='BUY'?chartColors.green:chartColors.red,shape:h.side==='BUY'?'arrowUp':'arrowDown',text:h.side}));
 if(p.strategy==='ict'&&anchor(levels.sweep_time)!==null)marks.push({time:anchor(levels.sweep_time),position:'inBar',color:chartColors.gold,shape:'circle',text:'SWEEP'});
 if(p.strategy==='ict')for(const [key,label,color] of [['mss_time','MSS',chartColors.purple],['fvg_time','FVG',chartColors.blue],['retest_time','RETEST',chartColors.gold]])if(anchor(levels[key])!==null)marks.push({time:anchor(levels[key]),position:'inBar',color,shape:'circle',text:label});
 if(p.strategy==='snr')for(const [key,label,color] of [['breakout_time','BREAK',chartColors.purple],['retest_time','RETEST',chartColors.gold],['sweep_time','SWEEP',chartColors.gold]])if(anchor(levels[key])!==null)marks.push({time:anchor(levels[key]),position:'inBar',color,shape:'circle',text:label});
 if(p.strategy==='fibonacci')for(const [key,label,color] of [['bos_time','BOS',chartColors.purple],['sweep_time','SWEEP',chartColors.gold],['retest_time','OTE RETEST',chartColors.green]])if(anchor(levels[key])!==null)marks.push({time:anchor(levels[key]),position:'inBar',color,shape:'circle',text:label});
 if(p.strategy==='classic')for(const [key,label] of [['breakout_time','SETUP'],['retest_time','RETEST']])if(anchor(levels[key])!==null)marks.push({time:anchor(levels[key]),position:'inBar',color:chartColors.gold,shape:'circle',text:label});
 if(p.strategy==='trendline'&&anchor(levels.breakout_time)!==null)marks.push({time:anchor(levels.breakout_time),position:'inBar',color:chartColors.gold,shape:'circle',text:'BREAK'});
 if(confirmed&&!historical&&anchor(st.candle_open)!==null&&!history.some(x=>x.time===st.candle_open&&x.side===side))marks.push({time:anchor(st.candle_open),position:side==='BUY'?'belowBar':'aboveBar',color:side==='BUY'?chartColors.green:chartColors.red,shape:side==='BUY'?'arrowUp':'arrowDown',text:side});
 // Map real paper exit events to their enclosing displayed candle; never infer old exit times from journal wall time.
 for(const e of p.outcomes||[]){if(!finite(e.time)||!['TP HIT','SL HIT'].includes(e.kind))continue;let a=0,b=bars.length-1,ix=-1;while(a<=b){const m=(a+b)>>1;if(bars[m].time<=e.time){ix=m;a=m+1;}else b=m-1;}
   if(ix<0||e.time>=bars[ix].time+frameSeconds(p.timeframe))continue;
   marks.push({time:bars[ix].time,position:e.side==='BUY'?'aboveBar':'belowBar',color:e.kind==='TP HIT'?chartColors.green:chartColors.red,shape:'circle',text:e.kind+' · virtual'});}
 marks.sort((a,b)=>a.time-b.time);
 const dk=JSON.stringify([items,marks]);if(dk!==lastDrawKey){primitive.setItems(items);markerApi.setMarkers(marks);lastDrawKey=dk;}
 trendStructure=structure.filter(t=>trendOptions[t.group]);
 const allButton=$('lw-all-trends');if(allButton){allButton.hidden=p.strategy!=='trendline'||!!historical;allButton.disabled=!trendStructure.length;allButton.textContent=trendStructure.length+' Trendline';}
 if(p.strategy==='trendline'&&!historical&&trendAutoFit&&structure.length){if(fitTrendlines()){trendAutoFit=false;const g=generation;requestAnimationFrame(()=>{if(g===generation&&picked==='current'&&chart)fitTrendlines();});}}
 $('lw-price').textContent=fmt(last?.close);
 $('lw-signal').textContent=historical?historical.side+' · TARIX':confirmed?side+' · AI TASDIQ':'WAIT';
 $('lw-signal').className='lw-signal '+(confirmed?side:'WAIT');
 const age=finite(p.candle_close)?(Date.now()/1000-p.candle_close):Infinity;
 const timing=p.market_closed?'BOZOR YOPIQ · oxirgi sessiya':p.halted?'Ijro to‘xtatilgan':age>Math.max(600,frameSeconds(p.timeframe)*2)?'Eski / oxirgi yopilgan sham':'Yopilgan sham';
 $('lw-status').textContent=bars.length?timing+' · '+stamp(p.candle_close)+' (Toshkent) · '+bars.length+' sham'+(' / '+(p.history_limit||2000)+' · '+(p.history_source==='native'?'bevosita tarix':p.history_source==='fallback'?'zaxira tarix':'tarix yuklanmoqda')):'Bu timeframe uchun yopilgan shamlar hali olinmagan.';
 $('lw-legend').textContent=historical?'Tarixiy AI tasdiqlangan reja · '+stamp(historical.confirmed_at)+' · haqiqiy ijro emas.':confirmed?'AI tasdiqlangan texnik reja · ENTRY/SL/TP haqiqiy ijro narxi emas.': 'Joriy texnik darajalar · yangi AI signali kutilmoqda. Eski BUY/SELL belgilari tarixdan.';
 if(historical&&!within){const lv=historical.levels||{};$('lw-legend').textContent+=' Signal shami mavjud '+bars.length+' sham doirasidan tashqarida. ENTRY '+fmt(lv.entry)+' · SL '+fmt(lv.sl)+' · TP1 '+fmt(lv.tp1)+' · TP2 '+fmt(lv.tp2);}
 if(historical&&anchor(historical.time)!==null&&picked!==requestFrame){const ix=bars.findIndex(x=>x.time===anchor(historical.time));chart.timeScale().setVisibleLogicalRange({from:Math.max(-2,ix-50),to:Math.min(bars.length+6,ix+36)});}
 if(p.strategy==='trendline'&&!historical){
   const result=aiTrend?.history_key===p.history_key&&aiTrend?.candle_close===p.candle_close?aiTrend:null;
   const tradeText=confirmed?'AI '+st.signal+' · '+(levels.trade_event||'TRENDLINE')+' · AutoTrade virtual':(['BUY','SELL'].includes(st.candidate)?'Texnik '+st.candidate+' · AI tasdig‘i kutilmoqda':'Savdo signali WAIT');
   const currentCount=structure.filter(t=>t.status!=='BROKEN'&&!t.historical_only&&trendOptions[t.group]).length,oldCount=structure.filter(t=>(t.status==='BROKEN'||t.historical_only)&&trendOptions[t.group]).length;
   const aiText=!trendOptions.ai?'AI OFF · geometriya ON':result?.status==='AI_OK'?'AI '+(result.model||'ON')+' · '+structure.filter(t=>t.ai_selected).length+' tanlangan':result?.status==='AI_UNAVAILABLE'?'AI UNAVAILABLE · matematik fallback':result?.status==='NO_STRUCTURE'?'AI: mos nomzod yo‘q':'AI WAIT · matematik fallback';
   const visualText='V5.1 Multi Global & Local · '+currentCount+' joriy · '+oldCount+' tarixiy · '+aiText;
   $('lw-legend').textContent=visualText+' · '+tradeText+' · M5 quality '+fmt(levels.quality_score)+' · PAPER ONLY';
   const panel=$('lw-ai-trend-panel'),source=$('lw-ai-trend-source'),cards=$('lw-ai-trend-lines');
   if(panel&&source&&cards){panel.hidden=false;source.textContent=visualText+(result?.provider?' · Provider: '+result.provider:'');cards.replaceChildren();
     for(const group of ['GLOBAL_DESC','GLOBAL_ASC','LOCAL_DESC','LOCAL_ASC']){
       const groupLines=structure.filter(x=>x.group===group),live=groupLines.filter(x=>x.status!=='BROKEN'&&!x.historical_only),confirmedLines=live.filter(x=>x.touches>=3),oldLines=groupLines.length-live.length,t=live.find(x=>x.ai_selected)||confirmedLines[0]||live[0]||groupLines[0],el=document.createElement('div');el.className='tile';
       const title=document.createElement('strong');title.style.color=t?(t.up?chartColors.green:chartColors.red):'#95a4b5';
       title.textContent=group.replace('_',' ')+' · '+(!trendOptions[group]?'OFF':confirmedLines.length?confirmedLines.length+' FOUND':live.length?'CANDIDATE':oldLines?'OLD ONLY':'NOT FOUND');
       const details=document.createElement('p');details.className='muted';details.textContent=t?(t.span_bars||0)+' sham · '+t.touches+' touch · A: '+fmt(t.price)+' · B: '+fmt(t.anchor2_price)+' · Oxiri: '+fmt(t.price2)+' · Body cross: '+(t.body_crosses??'—')+(t.break_reason?' · '+t.break_reason+' invalidation':''):'Yaroqli swing juftligi topilmadi; AI chiziq uydirmaydi.';
       details.textContent+=' · '+confirmedLines.length+' tasdiqlangan · '+(live.length-confirmedLines.length)+' nomzod · '+oldLines+' eski';
       if(t){details.textContent+=' · '+stamp(t.start)+' → '+stamp(t.end)+(t.historical_only?' · Eski tarixiy struktura':'');}
       el.append(title,details);
       if(t){const focus=document.createElement('button');focus.type='button';focus.textContent='Grafikda ko‘rish';focus.onclick=()=>{trendAutoFit=false;fitTrendlines(group);};el.append(focus);}
       cards.append(el);
     }
   }
 }
 if(p.market_closed&&!historical){const closed='XAU/USD sessiyasi yopiq. Yangi AI signal va virtual ijro bloklangan.';$('lw-legend').textContent=p.strategy==='trendline'?$('lw-legend').textContent+' · '+closed:closed;}
 if(p.strategy==='ict'&&!historical)$('lw-legend').textContent='ICT V6 · '+p.timeframe+' · '+(p.ict_context?.gaps?.length||0)+' FVG/IFVG · '+(p.ict_context?.blocks?.length||0)+' OB · '+(p.ict_context?.kill_zone||'—')+' · M5 AI/PAPER ONLY · '+(st.reason||'')+(p.market_closed?' · Bozor yopiq':'');
 if(p.strategy==='snr'&&!historical)$('lw-legend').textContent='Smart SNR AI · '+p.timeframe+' · '+(p.snr_context?.total||0)+' tasdiqlangan SNR · M5 AI/PAPER ONLY · '+(st.reason||'');
 if(p.strategy==='ob'&&!historical)$('lw-legend').textContent='Smart OB AI · '+p.timeframe+' · '+(p.ob_context?.total||0)+' tasdiqlangan OB · grafik konteksti savdo signali emas · M5 AI / PAPER ONLY · '+(st.reason||'');
 if(p.strategy==='fibonacci'&&!historical){
   const hasTrade=finite(levels.ote_low),ctx=p.fib_context||{};
   $('lw-legend').textContent=(hasTrade?'M15 savdo Fibonacci zonasi':finite(ctx.levels?.ote_low)?ctx.frame+' '+(ctx.status==='BOS_CONTEXT'?'BOS':'SWING')+' · CONTEXT ONLY (savdo signali emas)':'Tasdiqlangan swing topilmadi · zona kutilmoqda')+' · M5 AI/AutoTrade alohida · '+(st.reason||p.note||'');
 }
 if(p.strategy==='classic'&&!historical){const c=p.classic_context||{};const missing=['D1','W1','MN1'].filter(f=>classicOptions[f]&&!c.pivots?.[f]);$('lw-legend').textContent='Smart Classic AI · '+p.timeframe+' · EMA20 oltin / EMA50 ko‘k / EMA200 binafsha · RSI '+fmt(c.rsi)+' · ADX '+fmt(c.adx)+' · '+(c.patterns?.length||0)+' pattern · '+(missing.length?'Pivot tarix kutilmoqda: '+missing.join('/')+' · ':'')+'M5 AI/PAPER ONLY · '+(st.reason||'');}
 if(p.strategy==='ai_trade'&&!historical)$('lw-legend').textContent='Smart AI Trade V1 · '+(levels.regime||'WAIT')+' · '+(levels.quality_score??0)+'/100 · '+(st.reason||'')+' · manba AI ovozlari · PAPER ONLY';
 if(p.strategy==='technical'&&!historical)$('lw-legend').textContent='Technical V4 · '+p.timeframe+' · RSI '+fmt(p.technical_context?.rsi)+' · ADX '+fmt(p.technical_context?.adx)+' · M5 quality '+fmt(levels.quality_score)+' · '+(st.reason||'')+' · PAPER ONLY';
 renderTechnicalPanels(p,historical);
 if(p.strategy==='chart'){$('lw-signal').textContent='CHART';$('lw-legend').textContent='Jonli narx oqimi · yopilgan tarixiy shamlar Twelve Data’dan. Savdo strategiyasi tanlanmagan.';}
 requestFrame=picked;
 applyLive(p);
}
function frameSeconds(tf){return ({M1:60,M5:300,M15:900,M30:1800,M45:2700,H1:3600,H2:7200,H4:14400,H8:28800,D1:86400,W1:604800,MN1:2678400})[tf]||300;}
async function render(symbol,strategy,timeframe,fetcher){
 const next=symbol+':'+strategy+':'+timeframe;
 if(scope!==next){leave();scope=next;$('lw-empty').hidden=false;$('lw-empty-text').textContent='Grafik ma’lumotlari yuklanmoqda…';$('lw-history').replaceChildren(new Option('Joriy tahlil','current'));$('lw-status').textContent='Yopilgan shamlar yuklanmoqda…';$('lw-price').textContent='—';$('lw-signal').textContent='WAIT';$('lw-signal').className='lw-signal WAIT';$('lw-legend').textContent='';if(strategy==='trendline'){const panel=$('lw-ai-trend-panel'),source=$('lw-ai-trend-source'),cards=$('lw-ai-trend-lines');if(panel)panel.hidden=false;if(source)source.textContent='Tanlangan timeframe geometriyasi yuklanmoqda';cards?.replaceChildren();}}
 if(busy||Date.now()-lastRequest<5000)return;
 clearTimeout(retryTimer);retryTimer=null;busy=true;lastRequest=Date.now();const g=generation;let delay=5000;
 try{
   const L=await libraryLoad();if(g!==generation)return;
   const controller=new AbortController();activeRequest=controller;const timeout=setTimeout(()=>controller.abort(),strategy==='trendline'?35000:12000);let res;try{res=await fetcher('/api/strategy-chart?symbol='+encodeURIComponent(symbol)+'&strategy='+encodeURIComponent(strategy)+'&timeframe='+encodeURIComponent(timeframe),{signal:controller.signal});}finally{clearTimeout(timeout);if(activeRequest===controller)activeRequest=null;}
   if(g!==generation)return;
   if(!res.ok)throw Error('Grafik ma’lumoti mavjud emas');
   const p=await res.json();if(g!==generation)return;
   if(p.symbol!==symbol||p.strategy!==strategy||p.timeframe!==timeframe){$('lw-status').textContent='Tanlangan timeframe uchun yangi ma’lumot kutilmoqda.';return;}
   lastPayload=p;draw(p,L);refreshAITrend(p,L,fetcher,g);startLive(p,fetcher,g);delay=barsOf(p).length?15000:5000;
 }catch(e){if(g===generation){$('lw-status').textContent='Ma’lumot olinmadi; avtomatik qayta tekshirilmoqda.';if(!hadBars){$('lw-empty').hidden=false;$('lw-empty-text').textContent='Server ma’lumoti kutilmoqda…';}}}
 finally{if(g===generation){busy=false;retryTimer=setTimeout(()=>render(symbol,strategy,timeframe,fetcher),delay+100);}}
}
function init(){
 $('lw-history').onchange=()=>{picked=$('lw-history').value;if(lastPayload&&window.klinecharts)draw(lastPayload,window.klinecharts);};
 $('lw-fit').onclick=()=>{trendAutoFit=false;if(chart){chart.priceScale('right').applyOptions({autoScale:true});chart.timeScale().fitContent();}};
 $('lw-all-trends').onclick=()=>{trendAutoFit=false;fitTrendlines();};
 $('lw-latest').onclick=()=>{if(!lastPayload)return;trendAutoFit=false;picked='current';draw(lastPayload,window.klinecharts);chart.priceScale('right').applyOptions({autoScale:true});const n=barsOf(lastPayload).length;if(n)chart.timeScale().setVisibleLogicalRange({from:Math.max(-2,n-180),to:n+6});};
}
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init);else init();
window.SignalXStrategyChart={aiTradeOption:key=>!!aiTradeOptions[key],toggleAITrade:key=>{if(Object.hasOwn(aiTradeOptions,key)){aiTradeOptions[key]=!aiTradeOptions[key];if(lastPayload&&library){const g=generation;libraryLoad().then(L=>{if(g===generation&&lastPayload?.strategy==='ai_trade')draw(lastPayload,L);}).catch(()=>{});}}},trendOption:key=>!!trendOptions[key],toggleTrend:key=>{if(Object.hasOwn(trendOptions,key)){trendOptions[key]=!trendOptions[key];if(key==='ai'&&!trendOptions.ai){aiRequest?.abort();aiTrend=null;}if(lastPayload&&library){const g=generation;libraryLoad().then(L=>{if(g===generation&&lastPayload?.strategy==='trendline')draw(lastPayload,L);}).catch(()=>{});}}},technicalOption:key=>!!technicalOptions[key],toggleTechnical:key=>{if(Object.hasOwn(technicalOptions,key)){technicalOptions[key]=!technicalOptions[key];if(lastPayload&&library){const g=generation;lastBarsKey='';libraryLoad().then(L=>{if(g===generation&&lastPayload?.strategy==='technical')draw(lastPayload,L);}).catch(()=>{});}}},ictOption:key=>!!ictOptions[key],toggleICT:key=>{if(Object.hasOwn(ictOptions,key)){ictOptions[key]=!ictOptions[key];if(lastPayload&&library){const g=generation;libraryLoad().then(L=>{if(g===generation&&lastPayload?.strategy==='ict')draw(lastPayload,L);}).catch(()=>{});}}},classicOption:key=>!!classicOptions[key],toggleClassic:key=>{if(Object.hasOwn(classicOptions,key)){classicOptions[key]=!classicOptions[key];if(lastPayload&&library){const g=generation;lastBarsKey='';libraryLoad().then(L=>{if(g===generation&&lastPayload?.strategy==='classic')draw(lastPayload,L);}).catch(()=>{});}}},snrOption:key=>!!snrOptions[key],toggleSNR:key=>{if(Object.hasOwn(snrOptions,key)){snrOptions[key]=!snrOptions[key];if(lastPayload&&library){const g=generation;libraryLoad().then(L=>{if(g===generation&&lastPayload?.strategy==='snr')draw(lastPayload,L);}).catch(()=>{});}}},obOption:key=>!!obOptions[key],toggleOB:key=>{if(Object.hasOwn(obOptions,key)){obOptions[key]=!obOptions[key];if(lastPayload&&library){const g=generation;libraryLoad().then(L=>{if(g===generation&&lastPayload?.strategy==='ob')draw(lastPayload,L);}).catch(()=>{});}}},render,leave};
})();
