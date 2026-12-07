/* Display-only received tick OHLC, shared by all analysis charts. No extra API calls. */
(function(){
"use strict";
const NS="http://www.w3.org/2000/svg",panels=new Map(),finite=Number.isFinite;
function node(tag,attrs={},text){const n=document.createElementNS(NS,tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));if(text!==undefined)n.textContent=text;return n;}
function ensure(id){const host=document.getElementById(id);if(!host)return null;let p=panels.get(id);if(p&&p.wrap.isConnected)return p;
 const wrap=document.createElement("div");wrap.style.cssText="margin:8px 0;padding:8px 12px;border:1px solid #33435a;border-radius:9px;background:#0c1723;color:#b5c5d5";
 const row=document.createElement("div");row.style.cssText="display:flex;align-items:center;gap:8px;flex-wrap:wrap";
 const button=document.createElement("button");button.type="button";button.textContent="1S LIVE";button.setAttribute("aria-expanded","true");button.style.cssText="background:#195b42;color:white;padding:5px 12px";
 const label=document.createElement("span");label.style.cssText="font-size:12px;flex:1";label.setAttribute("role","status");row.append(button,label);
 const svg=node("svg",{viewBox:"0 0 600 130",width:"100%",height:"130",role:"img","aria-label":"Qabul qilingan real ticklardan tuzilgan 1 soniyalik shamlar"});svg.style.display="block";
 wrap.append(row,svg);const target=host.closest(".lw-chart-wrap")||host;target.parentNode.insertBefore(wrap,target);
 button.onclick=()=>{svg.hidden=!svg.hidden;svg.style.display=svg.hidden?"none":"block";button.setAttribute("aria-expanded",String(!svg.hidden));};
 p={wrap,label,svg,button};panels.set(id,p);return p;}
 function clear(id){const p=panels.get(id);if(p){p.wrap.remove();panels.delete(id);}}
 function paint(id,v,symbol){const p=ensure(id);if(!p)return;const fresh=v&&["LIVE","STREAMING_MINUTE"].includes(v.status)&&finite(v.price);
 const rows=(v?.second_bars||[]).filter(b=>Array.isArray(b)&&b.length===5&&b.every(finite)&&b[3]<=Math.min(b[1],b[4])&&b[2]>=Math.max(b[1],b[4]));
 const clock=t=>new Date(t*1000).toLocaleTimeString("en-GB",{timeZone:"Asia/Tashkent",hour12:false});
 p.label.textContent=symbol+" · "+(fresh?v.price.toFixed(2)+" · "+v.source+" · 1 s yangilanish":v?.status||"Tick kutilmoqda")+" · qabul vaqti (Toshkent)";
 const svg=p.svg;svg.replaceChildren();if(!rows.length){svg.append(node("text",{x:300,y:65,"text-anchor":"middle",fill:"#94a3b8","font-size":13},"Haqiqiy ticklar kutilmoqda"));return;}
 const end=Math.max(rows.at(-1)[0],v?.server_time||0),start=end-179;
 const hi=Math.max(...rows.map(b=>b[2])),lo=Math.min(...rows.map(b=>b[3])),pad=Math.max((hi-lo)*.08,Math.abs(hi)*.000001),max=hi+pad,min=lo-pad;
 const x=t=>8+(t-start)/179*515,y=n=>8+(max-n)/(max-min)*99;
 for(const q of [0,.5,1]){const val=max-(max-min)*q,yy=y(val);svg.append(node("line",{x1:8,y1:yy,x2:530,y2:yy,stroke:"#33435a","stroke-width":.7}),node("text",{x:535,y:yy+4,fill:"#aab7c8","font-size":10},val.toFixed(2)));}
 for(const [t,o,h,l,c] of rows){if(t<start||t>end)continue;const xx=x(t),color=c>=o?"#35d19b":"#f17883";svg.append(node("line",{x1:xx,y1:y(h),x2:xx,y2:y(l),stroke:color,"stroke-width":1}),node("rect",{x:xx-1,y:Math.min(y(o),y(c)),width:2,height:Math.max(1,Math.abs(y(o)-y(c))),fill:color}));}
 for(const t of [start,start+60,start+120,end])svg.append(node("text",{x:x(t),y:124,fill:"#94a3b8","font-size":10,"text-anchor":t===start?"start":t===end?"end":"middle"},clock(t)));
 if(!fresh)svg.append(node("text",{x:270,y:18,"text-anchor":"middle",fill:"#e5bd69","font-size":11},"Oxirgi kuzatilgan ticklar · jonli emas"));
 }
 window.SignalXSeconds={paint,clear};
})();
