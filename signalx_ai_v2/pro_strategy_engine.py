"""Shared deterministic PRO strategy functions, with no legacy app startup or I/O.
The explicit allow-list is compiled from the deployed legacy source, so both
interfaces use the same formulas. Only pure named functions are executed.
"""
import ast
import datetime as dt
import math
from pathlib import Path
from statistics import mean
from typing import Any

_NAMES=set("""rsi atr calculate_pivot_levels build_key_level_signal
technical_analysis _ema _classic_trade _adaptive_regime _linear_slope
_normalize_swing_point _swing_points _structure_state _fibonacci_analysis
_trendline_point_value _trendline_analysis _snr_zone_analysis
_ict_swings _ict_fvg _ict_displacement _ict_mss _ict_liquidity_sweep
_ict_premium_discount _ict_order_block _ict_target_liquidity build_ict_m30_m5
_target_candidates_from_item _structural_target_ladder _normalize_auto_trade_levels""".split())
_source=Path(__file__).with_name("shared_indicator_source.py")
_tree=ast.parse(_source.read_text(encoding="utf-8"))
_nodes=[n for n in _tree.body if isinstance(n,ast.FunctionDef) and n.name in _NAMES]
if {n.name for n in _nodes} != _NAMES:
    raise RuntimeError("PRO shared function missing")
# Same defaults as PRO child, whose environment deliberately excludes these overrides.
class MarketDataError(ValueError):pass
CORE={"Any":Any,"mean":mean,"math":math,"datetime":dt.datetime,"timezone":dt.timezone,
      "MarketDataError":MarketDataError,"PIVOT_NO_TRADE_PCT":0.0010,"SL_BUFFER_PCT":0.0015}
exec(compile(ast.Module(body=_nodes,type_ignores=[]),str(_source),"exec"),CORE)
NAMES={"ict":"ICT Trade","technical":"Technical Trade","classic":"Classic Trade",
       "trendline":"Trendline Trade","fibonacci":"Fibonacci Trade","ob":"OB Trade","snr":"SNR Trade","views":"Technical Views"}
VERSION="pro-shared-v1"

def candles(rows,limit):
    return [{"time":int(b[0]),"open":float(b[1]),"high":float(b[2]),
             "low":float(b[3]),"close":float(b[4])} for b in rows[-limit:]]

def get_levels(r):
    return {k:v for k,v in r.items() if isinstance(v,(float,int)) and not isinstance(v,bool) and math.isfinite(v)}

def plan(result, data, side, structural=False):
    # PRO trendline/Fibonacci endpoints contain direction and zones, not a
    # complete trade plan. Use the existing PRO structural level helper only
    # for those two; never fabricate targets or repair an invalid explicit SL.
    if side not in ("BUY","SELL"):return {}
    if structural:
        e,sl,tps,_=CORE["_normalize_auto_trade_levels"](result,data,side)
    else:
        e,sl,tps=result.get("entry"),result.get("stop_loss"),result.get("take_profit") or []
    if not isinstance(tps,(tuple,list)) or len(tps)<2:return {}
    t1,t2=tps[:2]
    if not all(isinstance(x,(int,float)) and math.isfinite(x) and x>0 for x in (e,sl,t1,t2)):return {}
    if not (sl<e<t1<t2 if side=="BUY" else sl>e>t1>t2):return {}
    risk=abs(e-sl)
    return {"entry":e,"sl":sl,"tp1":t1,"tp2":t2,"rr_tp1":abs(t1-e)/risk,"rr_tp2":abs(t2-e)/risk}

TRENDLINE_VERSION="active-trendline-v2"
TECHNICAL_VERSION="smart-technical-ai-v4"
def engine_for(key):
    return TRENDLINE_VERSION if key=="trendline" else TECHNICAL_VERSION if key=="technical" else FIB_VERSION if key=="fibonacci" else OB_VERSION if key=="ob" else SNR_VERSION if key=="snr" else CLASSIC_VERSION if key=="classic" else "smart-technical-views-v3" if key=="views" else VERSION

TECH_FRAMES={"M5":300,"M15":900,"H1":3600,"H4":14400}

def technical_ema(values,period):
    if len(values)<period:return None
    v=sum(values[:period])/period
    for x in values[period:]:v+=(x-v)*2/(period+1)
    return v

def technical_indicators(data,period=14):
    if len(data)<2*period+1:return None
    trs=[];plus=[];minus=[];gains=[];losses=[]
    for a,b in zip(data,data[1:]):
        trs.append(max(b["high"]-b["low"],abs(b["high"]-a["close"]),abs(b["low"]-a["close"])))
        up=b["high"]-a["high"];down=a["low"]-b["low"]
        plus.append(up if up>down and up>0 else 0)
        minus.append(down if down>up and down>0 else 0)
        change=b["close"]-a["close"];gains.append(max(0,change));losses.append(max(0,-change))
    sums=[sum(x[:period]) for x in (trs,plus,minus,gains,losses)];dx=[]
    for i in range(period-1,len(trs)):
        if i>=period:
            for j,series in enumerate((trs,plus,minus,gains,losses)):
                sums[j]+=series[i]-sums[j]/period
        tr,p,m,g,l=sums
        dx.append(100*abs(p-m)/(p+m) if p+m>0 else 0)
    adx=sum(dx[:period])/period
    for x in dx[period:]:adx+=(x-adx)/period
    return {"atr":sums[0]/period,"adx":adx,"rsi":100*sums[3]/(sums[3]+sums[4]) if sums[3]+sums[4]>0 else 50}

def technical_v3(tf):
    # Only fully closed candles available at the M5 decision timestamp.
    # No future swing data, and each setup uses a first M5 retest only.
    raw={"signal":"WAIT","reason":"Technical V3: yopilgan M5/M15/H1/H4 ma’lumotlari yetarli emas","score":0,"checks":{}}
    lv={}
    base=tf.get("M5",[])
    if not base:return raw,lv,[]
    ts=base[-1][0]+300
    data={f:candles([b for b in tf.get(f,[]) if b[0]+sec<=ts],400) for f,sec in TECH_FRAMES.items()}
    m5=data["M5"];m15=data["M15"]
    if any(len(data[f])<(220 if f in ("H1","H4") else 60) for f in TECH_FRAMES):return raw,lv,m5
    if any(ts-(data[f][-1]["time"]+sec)>=sec for f,sec in TECH_FRAMES.items()):
        raw["reason"]="Technical V3: HTF / setup ma’lumotlari eskirgan";return raw,lv,m5
    checks={};raw["checks"]=checks
    biases=[]
    for f in ("H4","H1"):
        closes=[x["close"] for x in data[f]]
        e50=technical_ema(closes,50);e200=technical_ema(closes,200);prior=technical_ema(closes[:-5],50)
        d=1 if closes[-1]>e50>e200 and e50>prior else -1 if closes[-1]<e50<e200 and e50<prior else 0
        biases.append(d);lv.update({f.lower()+"_ema50":e50,f.lower()+"_ema200":e200})
    d=biases[0]
    checks["htf_trend"]=bool(d and biases[1]==d)
    raw["score"]=25 if checks["htf_trend"] else 0
    raw["bias"]="BUY" if d==1 else "SELL" if d==-1 else "WAIT"
    if not checks["htf_trend"]:
        raw["reason"]="Technical V3: H4/H1 trend mos emas";return raw,lv,m5
    x=m5[-1];close=x["close"]
    e20=technical_ema([b["close"] for b in m5],20)
    ind=technical_indicators(m5);mid=technical_indicators(m15)
    a=ind["atr"];ma=mid["atr"]
    lv.update(ema20=e20,adx=mid["adx"],rsi=ind["rsi"],atr=a,quality_score=raw["score"])
    checks["ema"]=(close-e20)*d>0
    checks["adx"]=mid["adx"]>=25
    checks["rsi"]=55<=ind["rsi"]<=70 if d==1 else 30<=ind["rsi"]<=45
    raw["score"]+=15*checks["ema"]+10*checks["adx"]+10*checks["rsi"]
    if a<=0 or ma<=0:
        raw["reason"]="Technical V3: ATR yetarli emas";return raw,lv,m5
    found=None
    # Latest qualifying M15 break of the previous 20 completed candles.
    for i in range(len(m15)-1,max(19,len(m15)-5),-1):
        b=m15[i];prior=m15[i-20:i]
        level=max(y["high"] for y in prior) if d==1 else min(y["low"] for y in prior)
        past=technical_indicators(m15[:i])
        if not past or past["atr"]<=0:continue
        ba=past["atr"]
        if (b["close"]-level)*d>=.1*ba and (b["close"]-b["open"])*d>=.5*ba and (prior[-1]["close"]-level)*d<=0:
            found=(i,b,level,ba);break
    checks["breakout"]=bool(found);raw["score"]+=20*checks["breakout"]
    if not found:
        raw["reason"]="Technical V3: M15 yopilgan breakout yo‘q";lv["quality_score"]=raw["score"];return raw,lv,m5
    i,b,level,ba=found
    bt=b["time"]+900
    tol=.2*ba
    lv.update(breakout_level=level,breakout_time=b["time"],support=level if d==1 else min(y["low"] for y in m15[-20:]),resistance=level if d==-1 else max(y["high"] for y in m15[-20:]))
    after=[y for y in m5 if y["time"]>=bt]
    touched=lambda y:y["low"]<=level+tol and y["high"]>=level-tol
    first=next((j for j,y in enumerate(after) if touched(y)),None)
    invalid=any((y["close"]-level)*d< -tol for y in after)
    # Require retest after the breakout bar has actually closed; no repeated retest entry.
    span=x["high"]-x["low"]
    rejection=span>0 and (x["close"]-x["open"])*d>=.25*a and ((x["close"]-x["low"])/span>=.65 if d==1 else (x["high"]-x["close"])/span>=.65)
    checks["retest"]=bool(after and len(after)<=12 and first==len(after)-1 and not invalid and rejection and (close-level)*d>0)
    raw["score"]+=15*checks["retest"]
    if not checks["retest"]:
        raw["reason"]="Technical V3: birinchi M5 retest/rejection kutilmoqda yoki breakout bekor";lv["quality_score"]=raw["score"];return raw,lv,m5
    lv["retest_time"]=x["time"]
    sl=min(x["low"],level)-.2*a if d==1 else max(x["high"],level)+.2*a
    risk=(close-sl)*d
    # Reject distant entries, excessively wide/tight stops and abnormal entry bars.
    checks["atr"]=.5*a<=risk<=2.5*a and span<=2.5*a and abs(close-level)<=1.5*a
    raw["score"]+=5*checks["atr"];lv["quality_score"]=raw["score"]
    if not all(checks.get(k) for k in ("htf_trend","ema","adx","rsi","breakout","retest","atr")) or raw["score"]<85:
        raw["reason"]="Technical V3: EMA/ADX/RSI/ATR filtri tasdiqlanmadi";return raw,lv,m5
    raw.update(signal="BUY" if d==1 else "SELL",entry=close,stop_loss=sl,take_profit=[close+d*risk,close+2*d*risk],
               reason="Technical V3: H4/H1 trend · M15 breakout · birinchi M5 retest · EMA/ADX/RSI/ATR tasdiq")
    return raw,lv,m5


def active_trendline(data):
    """Closed-bar active support/resistance, with causal breakout/retest.
    Deliberately return no line when current relevance cannot be established.
    The original PRO function and all other modules remain unchanged.
    """
    base={"available":False,"signal":"WAIT","trend":"NEUTRAL","touches":0,
          "trend_power":0,"breakout":"NO","retest":"NO","confirmation":"WAIT",
          "reason":"Faol trendline yo‘q: 3 tasdiqlangan tegish, yaqinlik va strukturaga moslik talab qilinadi"}
    n=len(data)
    if n<40:return {**base,"reason":"Trendline uchun kamida 40 yopilgan sham kerak"}
    close=data[-1]["close"]
    atr=CORE["atr"](data)
    if not math.isfinite(atr) or atr<=0 or close<=0:return base
    last=n-1
    tol=atr*.22
    max_distance=min(2*atr,close*.03)
    candidates=[]
    def pivots(field):
        return [(i,data[i][field]) for i in range(max(2,n-120),n-2)
                if all((data[i][field]<data[j][field] if field=="low" else data[i][field]>data[j][field])
                       for j in (i-2,i-1,i+1,i+2))]
    for field,d in (("low",1),("high",-1)):
        points=pivots(field)[-20:]
        for ai,(a,pa) in enumerate(points[:-2]):
            for b,pb in points[ai+1:-1]:
                if b-a<4 or (pb-pa)*d<.25*atr:continue
                slope=(pb-pa)/(b-a)
                line=lambda i:pa+slope*(i-a)
                now=line(last);distance=abs(close-now)
                if now<=0 or distance>max_distance:continue
                # No material body penetration before the second anchor.
                if any((min(data[i]["open"],data[i]["close"]) if d==1 else -max(data[i]["open"],data[i]["close"]))-d*line(i)<-tol for i in range(a+1,b+1)):continue
                # First close-based break is binding: no resurrecting a stale line.
                br=next((i for i in range(b+1,n) if (data[i]["close"]-line(i))*d < -tol),None)
                if br is not None:
                    if br<=b+2 or last-br>6:continue
                    x=data[br]
                    if (x["open"]-x["close"])*d<.4*atr:continue
                    if any((data[i]["close"]-line(i))*d>tol for i in range(br+1,n)):continue
                end=br if br is not None else n
                hits=[]
                for i,p in points:
                    # A pivot is only confirmed after its two right bars close.
                    if a<=i and i+2<end and abs(p-line(i))<=tol and (not hits or i-hits[-1]>=3):
                        hits.append(i)
                if len(hits)<3 or b not in hits or hits[-1]<=b or last-hits[-1]>24:continue
                # A line must not run through the bodies of the trend it represents.
                if any((min(data[i]["open"],data[i]["close"]) if d==1 else -max(data[i]["open"],data[i]["close"]))-d*line(i)<-tol for i in range(b+1,end)):continue
                if br is None and any(abs(data[i]["close"]-line(i))>max_distance*1.8 for i in range(hits[-1]+1,n)):continue
                x=data[-1];body=abs(x["close"]-x["open"]);span=x["high"]-x["low"]
                def reject(side):
                    if span<=0:return False
                    if side==1:return x["close"]>x["open"] and x["close"]-x["low"]>=.55*span and min(x["open"],x["close"])-x["low"]>=.35*body
                    return x["close"]<x["open"] and x["high"]-x["close"]>=.55*span and x["high"]-max(x["open"],x["close"])>=.35*body
                touched=x["low"]<=now+tol and x["high"]>=now-tol
                hold=br is None and touched and (close-now)*d>0 and reject(d)
                retest=br is not None and br<last and touched and (close-now)*d<0 and reject(-d)
                side=("BUY" if d==1 else "SELL") if hold else ("SELL" if d==1 else "BUY") if retest else "WAIT"
                score=round(35*(1-distance/max_distance)+30*(1-(last-hits[-1])/24)+20*min(len(hits),5)/5+15)
                point=lambda i:{"index":i,"time":data[i]["time"],"price":data[i][field]}
                out={"available":True,"signal":side,"trend":"BULLISH" if d==1 else "BEARISH",
                     "type":"SUPPORT" if d==1 else "RESISTANCE","p1":point(a),"p2":point(b),
                     "current_line":now,"slope":slope,"touches":len(hits),"trend_power":score,
                     "distance_atr":distance/atr,"distance_pct":distance/close*100,
                     "last_touch_index":hits[-1],"breakout_index":br,"retest_index":last if retest else None,
                     "breakout":"NO" if br is None else "BEARISH_BREAK" if d==1 else "BULLISH_BREAK",
                     "retest":"YES" if retest else "NO","confirmation":"HOLD" if hold else "CONFIRMED_RETEST" if retest else "WAIT",
                     "reason":f"Faol {'support' if d==1 else 'resistance'} · {len(hits)} touch · {distance/atr:.2f} ATR · "+("rejection" if hold else "breakout + retest" if retest else "tasdiq kutilmoqda")}
                candidates.append((score,-distance,hits[-1],out))
    return max(candidates,key=lambda x:x[:3])[3] if candidates else base


# SignalX AI only: confirmed M15 impulse, H4/H1 bias, first M5 OTE retest.
FIB_VERSION="fibonacci-hybrid-ote-v1"
FIB_FRAMES={"M5":300,"M15":900,"H1":3600,"H4":14400}
FIB_RATIOS=(0,.236,.382,.5,.618,.62,.65,.705,.786,.79,.886,1,-.272,-.618)

def fib_pivots(data, field):
    high=field=="high"
    return [i for i in range(2,len(data)-2) if all(
        (data[i][field]>data[j][field] if high else data[i][field]<data[j][field])
        for j in (i-2,i-1,i+1,i+2))]

def fib_bias(data):
    h,l=fib_pivots(data,"high"),fib_pivots(data,"low")
    if len(h)<2 or len(l)<2:return 0
    a=data[h[-1]]["high"]-data[h[-2]]["high"]
    b=data[l[-1]]["low"]-data[l[-2]]["low"]
    return 1 if a>0 and b>0 else -1 if a<0 and b<0 else 0

def fib_price(start,end,ratio):
    return end+(start-end)*ratio


def fibonacci_chart_context(rows,frame):
    """Display-only measured swing, independent of trade gates and AI.
    Prefer a confirmed BOS impulse; otherwise label a confirmed swing as context.
    No orders, no fabricated prices, no live candle anchors.
    """
    data=candles(rows,320)
    out={"frame":frame,"status":"NO_CONFIRMED_SWING","levels":{}}
    if len(data)<15:return out
    h,l=fib_pivots(data,"high"),fib_pivots(data,"low")
    if not h or not l:return out
    atr=technical_indicators(data)["atr"] if len(data)>=29 else sum(b["high"]-b["low"] for b in data[-14:])/14
    if atr<=0:return out
    candidates=[]
    for d,ends,starts,top,bottom in ((1,h,l,"high","low"),(-1,l,h,"low","high")):
        for q in ends:
            if q<len(data)-100:continue
            prior=[i for i in starts if i<q]
            if not prior:continue
            i=prior[-1]
            a,b=data[i][bottom],data[q][top]
            if (b-a)*d<atr:continue
            if any((x[bottom]-a)*d<=0 for x in data[q+1:]):continue
            # Recent opposite pivot must not be more extreme before the endpoint.
            if any((x[top]-b)*d>0 for x in data[i:q]):continue
            old=[k for k in ends if k<i and k+2<q]
            bos=None
            if old:
                k=old[-1];p=data[k][top]
                j=next((j for j in range(max(i+1,k+3),q+1)
                        if (data[j]["close"]-p)*d>.05*atr and (data[j]["open"]-p)*d<=0),None)
                if j is not None:bos=(j,p)
            extended=any((x[top]-b)*d>0 for x in data[q+1:])
            # An old broken endpoint is context, never a current confirmed BOS.
            status="BOS_CONTEXT" if bos and not extended else "SWING_CONTEXT"
            candidates.append((q,i,d,bos,status,extended))
    if not candidates:return out
    # Prefer nearby valid BOS, then the most recent measured swing.
    recent=max(x[0] for x in candidates)
    q,i,d,bos,status,extended=max(candidates,key=lambda x:(x[4]=="BOS_CONTEXT" and recent-x[0]<=12,x[0],x[1]))
    top,bottom=("high","low") if d==1 else ("low","high")
    a,b=data[i][bottom],data[q][top]
    gl,gh=sorted((fib_price(a,b,.618),fib_price(a,b,.65)))
    ol,oh=sorted((fib_price(a,b,.62),fib_price(a,b,.79)))
    lv={"direction":"BUY" if d==1 else "SELL","swing_start":a,"swing_end":b,
        "swing_start_time":data[i]["time"],"swing_end_time":data[q]["time"],
        "golden_low":gl,"golden_high":gh,"ote_low":ol,"ote_high":oh}
    lv.update({"fib_"+str(r):fib_price(a,b,r) for r in FIB_RATIOS})
    if bos and status=="BOS_CONTEXT":
        j,p=bos;lv.update(bos_time=data[j]["time"],bos_price=p)
        for k in range(j-1,i-1,-1):
            c=data[k]
            if (c["close"]-c["open"])*d>=0:continue
            if not any((x["close"]<c["low"] if d==1 else x["close"]>c["high"]) for x in data[k+1:]):
                lv.update(ob_low=c["low"],ob_high=c["high"],ob_time=c["time"])
            break
    for k in range(q,max(2,i)-1,-1):
        x,y=data[k-2],data[k]
        lo,hi=(x["high"],y["low"]) if d==1 else (y["high"],x["low"])
        if hi>lo and not any((z["low"]<=lo if d==1 else z["high"]>=hi) for z in data[k+1:]):
            lv.update(fvg_low=lo,fvg_high=hi,fvg_time=y["time"]);break
    return {"frame":frame,"status":status,"levels":lv}

def fibonacci_hybrid(tf):
    raw={"signal":"WAIT","reason":"Fibonacci AI: yopilgan M5/M15/H1/H4 shamlar yetarli emas","checks":{}}
    lv={}
    m5_source=tf.get("M5",[])
    if not m5_source:return raw,lv,[]
    ts=m5_source[-1][0]+300
    data={f:candles([b for b in tf.get(f,[]) if b[0]+sec<=ts],2000) for f,sec in FIB_FRAMES.items()}
    m5,m15=data["M5"],data["M15"]
    if any(len(data[f])<60 for f in FIB_FRAMES):return raw,lv,m5
    if any(ts-(data[f][-1]["time"]+sec)>=sec for f,sec in FIB_FRAMES.items()):
        raw["reason"]="Fibonacci AI: timeframe ma’lumotlari eskirgan";return raw,lv,m5
    bias1,bias4=fib_bias(data["H1"]),fib_bias(data["H4"])
    d=bias1
    lv.update(h1_bias="BUY" if bias1==1 else "SELL" if bias1==-1 else "WAIT",h4_bias="BUY" if bias4==1 else "SELL" if bias4==-1 else "WAIT",quality_score=0)
    if not d or bias4!=d:
        raw["reason"]="Fibonacci AI: H4/H1 strukturasi mos emas";return raw,lv,m5
    side="BUY" if d==1 else "SELL"
    top,bottom=("high","low") if d==1 else ("low","high")
    highs=fib_pivots(m15,top);lows=fib_pivots(m15,bottom)
    atr=technical_indicators(m15)["atr"]
    if atr<=0:return raw,lv,m5
    # Newest actual close through an already-confirmed swing; no future pivot in BOS.
    found=None
    for j in range(len(m15)-1,max(3,len(m15)-65),-1):
        prior=[k for k in highs if k+2<j]
        if not prior:continue
        k=prior[-1];level=m15[k][top];b=m15[j]
        if (b["close"]-level)*d<.1*atr or (m15[j-1]["close"]-level)*d>0 or (b["close"]-b["open"])*d<.5*atr:continue
        starts=[i for i in lows if i+2<j and i>k]
        if not starts:continue
        i=starts[-1]
        ends=[q for q in highs if q>=j]
        if not ends:
            raw["reason"]="Fibonacci AI: yangi BOS, impuls yakuni tasdiqlanishi kutilmoqda";return raw,lv,m5
        q=max(ends,key=lambda q:m15[q][top]*d)
        found=(i,j,q,level);break
    if not found:
        raw["reason"]="Fibonacci AI: tasdiqlangan M15 BOS impulsi yo‘q";return raw,lv,m5
    i,j,q,bos=found
    start,end=m15[i][bottom],m15[q][top]
    if (end-start)*d<1.5*atr or any((b[top]-end)*d>0 for b in m15[q+1:]) or any((b[bottom]-start)*d<=0 for b in m15[q+1:]):
        raw["reason"]="Fibonacci AI: impuls yangilanmoqda yoki bekor bo‘lgan";return raw,lv,m5
    z=lambda a,b:sorted((fib_price(start,end,a),fib_price(start,end,b)))
    gl,gh=z(.618,.65);ol,oh=z(.62,.79)
    lv.update(swing_start=start,swing_end=end,swing_start_time=m15[i]["time"],swing_end_time=m15[q]["time"],
              bos_price=bos,bos_time=m15[j]["time"],golden_low=gl,golden_high=gh,ote_low=ol,ote_high=oh,
              direction=side,quality_score=35)
    lv.update({"fib_"+str(r):fib_price(start,end,r) for r in FIB_RATIOS})
    # Last opposing candle before BOS; only uninvalidated zones overlapping OTE.
    overlap=lambda low,high:low<=oh and high>=ol
    valid_zone=lambda low,high,after:not any((b["close"]<low if d==1 else b["close"]>high) for b in m15[after+1:])
    ob=None;gap=None
    for k in range(j-1,i-1,-1):
        b=m15[k]
        if (b["close"]-b["open"])*d<0:
            if overlap(b["low"],b["high"]) and valid_zone(b["low"],b["high"],k):
                ob=(b["low"],b["high"],b["time"])
            break
    for k in range(q,j-1,-1):
        a,b=m15[k-2],m15[k]
        low,high=(a["high"],b["low"]) if d==1 else (b["high"],a["low"])
        # Fully filled gaps are not counted as fresh confluence.
        untouched=not any((c["low"]<=low if d==1 else c["high"]>=high) for c in m15[k+1:])
        if high>low and overlap(low,high) and untouched:
            gap=(low,high,b["time"]);break
    if ob:lv.update(ob_low=ob[0],ob_high=ob[1],ob_time=ob[2])
    if gap:lv.update(fvg_low=gap[0],fvg_high=gap[1],fvg_time=gap[2])
    # A pivot is known only after its two right bars close; never backdate entry.
    known=m15[q+2]["time"]+900
    after=[k for k,b in enumerate(m5) if b["time"]>=known]
    if any((m5[k][bottom]-start)*d<=0 or (m5[k][top]-end)*d>0 for k in after):
        raw["reason"]="Fibonacci AI: M5 impuls chegarasi buzilgan";return raw,lv,m5
    touches=[k for k in after if m5[k]["low"]<=oh and m5[k]["high"]>=ol]
    touch=touches[0] if touches else None
    sweep=None
    for k in range(max(6,i-8),j):
        b=m15[k];prior=m15[k-6:k]
        bound=min(x["low"] for x in prior) if d==1 else max(x["high"] for x in prior)
        if (b[bottom]-bound)*d<0 and (b["close"]-bound)*d>0:sweep=(bound,b["time"])
    if touch is not None:
        lv["retest_time"]=m5[touch]["time"]
        for k in range(max(6,touch-3),min(len(m5),touch+7)):
            b=m5[k];prior=m5[k-6:k]
            bound=min(x["low"] for x in prior) if d==1 else max(x["high"] for x in prior)
            if (b[bottom]-bound)*d<0 and (b["close"]-bound)*d>0:sweep=(bound,b["time"])
    if sweep:lv.update(sweep_price=sweep[0],sweep_time=sweep[1])
    trigger=None
    if touch is not None:
        for k in range(max(3,touch),min(len(m5),touch+7)):
            b=m5[k];prev=m5[k-3:k]
            boundary=max(x["high"] for x in prev) if d==1 else min(x["low"] for x in prev)
            span=b["high"]-b["low"]
            if span>0 and (b["close"]-boundary)*d>0 and (b["close"]-b["open"])*d>=.35*span:
                trigger=k;break
    checks={"htf_trend":True,"bos":True,"ote_touch":touch is not None,"ob":bool(ob),"fvg":bool(gap),"sweep":bool(sweep),"m5_confirmation":trigger==len(m5)-1}
    raw["checks"]=checks
    score=20+15+20*checks["ote_touch"]+15*checks["ob"]+10*checks["fvg"]+10*checks["sweep"]+10*checks["m5_confirmation"]
    lv["quality_score"]=score
    raw["reason"]="Fibonacci AI: "+("OTE retest kutilmoqda" if touch is None else "M5 birinchi tasdiq yoki OB/FVG/sweep yetarli emas") + f" · {score}/100"
    if not (touch is not None and trigger==len(m5)-1 and sweep and (ob or gap) and score>=84):return raw,lv,m5
    e=m5[-1]["close"];a5=technical_indicators(m5)["atr"]
    extreme=min(b["low"] for b in m5[touch:]) if d==1 else max(b["high"] for b in m5[touch:])
    sl=extreme-d*.2*a5;t1=end;t2=fib_price(start,end,-.272);t3=fib_price(start,end,-.618)
    risk=(e-sl)*d
    if risk<=0 or (t1-e)*d<=0 or (t2-e)*d<risk or (e-(oh if d==1 else ol))*d>.5*atr:
        raw["reason"]="Fibonacci AI: entry kechikkan yoki SL/TP nomutanosib";return raw,lv,m5
    raw.update(signal=side,entry=e,stop_loss=sl,take_profit=[t1,t2],reason=f"Fibonacci Hybrid OTE · BOS + retest + confluence · {score}/100 · AI tasdig‘i kutilmoqda")
    lv["tp3_projection"]=t3
    return raw,lv,m5


# Smart OB: deterministic closed-candle geometry. Chart context never creates an order.
OB_VERSION="smart-ob-ai-v1"

def ob_zones(rows,frame,limit=320):
    data=candles(rows,limit)
    n=len(data)
    if n<30:return []
    # ATR at each event, not a future whole-window volatility statistic.
    tr=[max(b["high"]-b["low"],abs(b["high"]-a["close"]),abs(b["low"]-a["close"])) for a,b in zip(data,data[1:])]
    piv={f:fib_pivots(data,f) for f in ("high","low")}
    zones=[]
    for j in range(16,n):
        b=data[j];a=sum(tr[j-14:j])/14
        if a<=0:continue
        d=1 if b["close"]>b["open"] else -1
        top,bottom=("high","low") if d==1 else ("low","high")
        prior=[k for k in piv[top] if k+2<j]
        if not prior:continue
        k=prior[-1];level=data[k][top]
        # First close through a known pivot; displacement must be material.
        if (b["close"]-level)*d<.05*a or any((x["close"]-level)*d>0 for x in data[k+3:j]):continue
        span=b["high"]-b["low"]
        if span<=0 or (b["close"]-b["open"])*d<.7*a or abs(b["close"]-b["open"])/span<.55:continue
        possible=[i for i in range(max(k+1,j-8),j) if (data[i]["close"]-data[i]["open"])*d<0]
        if not possible:continue
        i=possible[-1];ob=data[i];lo,hi=ob["low"],ob["high"]
        if hi-lo<=0 or hi-lo>3*a:continue
        if any((x[bottom]-ob[bottom])*d<0 for x in data[i+1:j+1]):continue
        sweep=None
        for m in range(max(6,i-5),j+1):
            x=data[m];prev=data[m-6:m]
            boundary=min(z["low"] for z in prev) if d==1 else max(z["high"] for z in prev)
            if (x[bottom]-boundary)*d<0 and (x["close"]-boundary)*d>0:sweep=(boundary,x["time"])
        gap=None
        for m in range(max(2,i+1),j+1):
            x,y=data[m-2],data[m]
            gl,gh=(x["high"],y["low"]) if d==1 else (y["high"],x["low"])
            if gh>gl and gl<=hi and gh>=lo:gap=(gl,gh,y["time"])
        swing=ob[bottom];impulse=max(x["high"] for x in data[i:j+1]) if d==1 else min(x["low"] for x in data[i:j+1])
        fl,fh=sorted((fib_price(swing,impulse,.62),fib_price(swing,impulse,.79)))
        ote=lo<=fh and hi>=fl
        # Track each zone prospectively after BOS. A wick touch is mitigation;
        # a close beyond its distal edge invalidates the original OB.
        touched=None;broken=None;breaker=None
        for m in range(j+1,n):
            x=data[m]
            if broken is None:
                if (x["close"]-ob[bottom])*d<0:broken=m;continue
                if touched is None and x["low"]<=hi and x["high"]>=lo:touched=m
            else:
                if (x["close"]-ob[top])*d>0:
                    breaker=None;break
                if m>broken and x["low"]<=hi and x["high"]>=lo and (x["close"]-ob[bottom])*d<0 and (x["close"]-x["open"])*d<0:
                    if breaker is None:breaker=m
        status="BREAKER" if breaker is not None else "INVALID" if broken is not None else "MITIGATED" if touched is not None else "FRESH"
        side="BUY" if d==1 else "SELL"
        z={"id":f"{frame}:{ob['time']}:{side}","frame":frame,"side":side,"low":lo,"high":hi,"mid":(lo+hi)/2,
           "time":ob["time"],"bos_time":b["time"],"bos_price":level,"status":status,
           "impulse":impulse,"atr":a,"ote_overlap":ote,"sweep":bool(sweep),"fvg_overlap":bool(gap),
           "score":35+15*bool(sweep)+10*bool(gap)+10*ote+10*(touched is None and broken is None)}
        if sweep:z.update(sweep_price=sweep[0],sweep_time=sweep[1])
        if gap:z.update(fvg_low=gap[0],fvg_high=gap[1],fvg_time=gap[2])
        if touched is not None:z["touch_time"]=data[touched]["time"]
        if broken is not None:z["invalid_time"]=data[broken]["time"]
        if breaker is not None:z["breaker_time"]=data[breaker]["time"]
        zones.append(z)
    # Same OB candle must never be counted twice. Keep the first causal BOS.
    unique={}
    for z in zones:unique.setdefault(z["id"],z)
    return list(unique.values())

def ob_chart_context(rows,frame):
    zones=ob_zones(rows,frame,800)
    # Most recent 12 active and 8 historical zones; separate classifications.
    active=[z for z in zones if z["status"] in ("FRESH","MITIGATED")]
    historical=[z for z in zones if z["status"] in ("INVALID","BREAKER")]
    return {"frame":frame,"zones":active[-12:]+historical[-8:],"total":len(zones),"status":"OK" if zones else "NO_CONFIRMED_OB"}

def ob_trade(tf):
    raw={"signal":"WAIT","reason":"Smart OB AI: M5/M15/H1/H4 yopilgan shamlar yetarli emas","checks":{}}
    lv={}
    base=tf.get("M5",[])
    if not base:return raw,lv,[]
    ts=base[-1][0]+300
    rows={f:[b for b in tf.get(f,[]) if b[0]+sec<=ts][-3000:] for f,sec in FIB_FRAMES.items()}
    m5=candles(rows["M5"],3000)
    if any(len(rows[f])<60 for f in FIB_FRAMES):return raw,lv,m5
    if any(ts-(rows[f][-1][0]+sec)>=sec for f,sec in FIB_FRAMES.items()):
        raw["reason"]="Smart OB AI: timeframe ma’lumotlari eskirgan";return raw,lv,m5
    b1,b4=(fib_bias(candles(rows[f],3000)) for f in ("H1","H4"))
    lv.update(h1_bias="BUY" if b1==1 else "SELL" if b1==-1 else "WAIT",h4_bias="BUY" if b4==1 else "SELL" if b4==-1 else "WAIT")
    if not b1 or b1!=b4:
        raw["reason"]="Smart OB AI: H1/H4 strukturasi mos emas";return raw,lv,m5
    d=b1;side="BUY" if d==1 else "SELL"
    candidates=[z for z in ob_zones(rows["M15"],"M15",3000) if z["side"]==side and z["status"] in ("FRESH","MITIGATED")]
    if not candidates:
        raw["reason"]="Smart OB AI: trendga mos tasdiqlangan M15 OB yo‘q";return raw,lv,m5
    # Evaluate only zones whose full first-retest history is observable in M5.
    options=[]
    for z in candidates:
        known=z["bos_time"]+900
        if known<m5[0]["time"]:continue
        after=[k for k,x in enumerate(m5) if x["time"]>=known]
        if any((m5[k]["close"]- (z["low"] if d==1 else z["high"]))*d<0 for k in after):continue
        touched=[k for k in after if m5[k]["low"]<=z["high"] and m5[k]["high"]>=z["low"]]
        touch=touched[0] if touched else None
        trigger=None
        if touch is not None:
            for k in range(max(3,touch),min(len(m5),touch+7)):
                x=m5[k];prev=m5[k-3:k];level=max(p["high"] for p in prev) if d==1 else min(p["low"] for p in prev)
                if (x["close"]-level)*d>0 and (x["close"]-x["open"])*d>=.35*(x["high"]-x["low"]):
                    trigger=k;break
        # First retest gets 10 points, but never a repeat signal.
        fresh=touch is None or len(m5)-1-touch<=6
        confirmed=trigger==len(m5)-1
        score=35+15*bool(z["sweep"])+15+10*bool(fresh)+10*bool(z["fvg_overlap"])+10*bool(z["ote_overlap"])+5*confirmed
        options.append((confirmed,score,z["bos_time"],z,touch))
    if not options:
        raw["reason"]="Smart OB AI: birinchi retest tarixi yetarli emas yoki zona buzilgan";return raw,lv,m5
    confirmed,score,_,z,touch=max(options,key=lambda a:a[:3])
    lv.update(ob_low=z["low"],ob_high=z["high"],ob_mid=z["mid"],ob_time=z["time"],bos_time=z["bos_time"],bos_price=z["bos_price"],direction=side,ob_status=z["status"],ob_id=z["id"],quality_score=score)
    for k in ("sweep_price","sweep_time","fvg_low","fvg_high","fvg_time"):
        if k in z:lv[k]=z[k]
    if touch is not None:lv["retest_time"]=m5[touch]["time"]
    raw["checks"]={"htf":True,"bos":True,"displacement":True,"sweep":z["sweep"],"fvg":z["fvg_overlap"],"ote":z["ote_overlap"],"first_retest":touch is not None and len(m5)-1-touch<=6,"m5_confirmation":confirmed}
    raw["reason"]=f"Smart OB AI · {score}/100 · "+("birinchi retest kutilmoqda" if touch is None else "M5 tasdiq yoki sifat filtri yetarli emas")
    if not (confirmed and touch is not None and z["sweep"] and score>=84):return raw,lv,m5
    e=m5[-1]["close"];atr=technical_indicators(m5)["atr"]
    distal=min(z["low"],min(x["low"] for x in m5[touch:])) if d==1 else max(z["high"],max(x["high"] for x in m5[touch:]))
    sl=distal-d*.2*atr;risk=(e-sl)*d
    if risk<=0 or risk>4*z["atr"] or (e-(z["high"] if d==1 else z["low"]))*d>z["atr"]:
        raw["reason"]="Smart OB AI: entry kechikkan yoki SL juda uzoq";return raw,lv,m5
    # Explicit R projections; TP1 uses actual impulse only if it yields >=1R.
    t1=z["impulse"] if (z["impulse"]-e)*d>=risk else e+d*risk
    t2=e+d*max(2*risk,abs(t1-e)+.5*risk)
    raw.update(signal=side,entry=e,stop_loss=sl,take_profit=[t1,t2],reason=f"Smart OB AI · {score}/100 · M5 first retest + structure · AI tasdig‘i kutilmoqda")
    return raw,lv,m5


# SNR uses closed, separated swing reactions; zones freeze when the second pivot
# is confirmed. A break alone does not imply a successful role reversal.
SNR_VERSION="smart-snr-ai-v1"

def snr_zones(rows,frame,limit=400):
    data=candles(rows,limit);n=len(data)
    if n<25:return []
    tr=[max(b["high"]-b["low"],abs(b["high"]-a["close"]),abs(b["low"]-a["close"])) for a,b in zip(data,data[1:])]
    zones=[]
    for field,side in (("low","BUY"),("high","SELL")):
        piv=fib_pivots(data,field);d=1 if side=="BUY" else -1
        for pos,j in enumerate(piv):
            if j<16:continue
            known=j+2
            atr=sum(tr[j-14:j])/14
            if atr<=0:continue
            near=[i for i in piv[max(0,pos-24):pos] if 5<=j-i<=180 and abs(data[i][field]-data[j][field])<=.5*atr]
            if not near:continue
            # Independent reactions, not a cluster of adjacent small wicks.
            i=near[-1];p,q=data[i][field],data[j][field]
            lo,hi=min(p,q)-.12*atr,max(p,q)+.12*atr
            def reaction(k,end):
                xs=data[k+1:end+1]
                return max(((x["high"]-data[k][field]) if d==1 else (data[k][field]-x["low"])) for x in xs) if xs else 0
            strength=min(reaction(i,min(j-1,i+6)),reaction(j,known))
            if strength<.5*atr:continue
            distal=lo if d==1 else hi
            if any((x["close"]-distal)*d<-.1*atr for x in data[i+1:known+1]):continue
            # Existing active overlapping same-side zones remain frozen.
            if any(z["side"]==side and z["known_index"]<=known and (z.get("break_index") is None or z["break_index"]>known) and z["low"]<=hi and z["high"]>=lo for z in zones):continue
            z={"id":f"{frame}:{side}:{data[j]['time']}","frame":frame,"side":side,"low":lo,"high":hi,"mid":(lo+hi)/2,
               "time":data[i]["time"],"confirmed_time":data[known]["time"],"known_index":known,"atr":atr,"reaction_atr":strength/atr,
               "touches":2,"status":"FRESH","break_index":None,"first_touch_time":None}
            broken=None;retest=None;last_touch=known;inside=False
            for k in range(known+1,n):
                x=data[k];hit=x["low"]<=hi and x["high"]>=lo
                if broken is None:
                    if (x["close"]-distal)*d<-.05*atr:
                        broken=k;z.update(status="BROKEN",break_index=k,break_time=x["time"],
                            strong_break=abs(x["close"]-x["open"])>=.65*atr and (x["close"]-x["open"])*d<0)
                        continue
                    if hit and not inside and k-last_touch>=3:
                        z["touches"]+=1;last_touch=k
                        if z["first_touch_time"] is None:z["first_touch_time"]=x["time"]
                        z["status"]="ACTIVE"
                    if (x[field]-distal)*d<0 and (x["close"]-distal)*d>0:z["sweep_time"]=x["time"]
                    inside=hit
                else:
                    if (x["close"]-(hi if d==1 else lo))*d>0:
                        z["status"]="INVALID";z["invalid_time"]=x["time"];break
                    if retest is None and hit and k>broken:
                        retest=k;z["retest_time"]=x["time"]
                    if retest is not None and k-retest<=3 and (x["close"]-distal)*d<0 and (x["close"]-x["open"])*d<0 and z["strong_break"]:
                        if z["status"]=="BROKEN":z.update(status="SBR" if d==1 else "RBS",flip_time=x["time"])
            z["score"]=min(100,40+15*min(2,z["touches"]-2)+round(20*min(1,strength/atr))+10*(z["status"]=="FRESH")+10*bool(z.get("strong_break")))
            zones.append(z)
    return sorted(zones,key=lambda z:z["confirmed_time"])

def snr_chart_context(rows,frame):
    zones=snr_zones(rows,frame,800)
    active=[z for z in zones if z["status"] not in ("BROKEN","INVALID")]
    old=[z for z in zones if z["status"] in ("BROKEN","INVALID")]
    return {"frame":frame,"zones":active[-16:]+old[-10:],"total":len(zones),"status":"OK" if zones else "NO_CONFIRMED_SNR"}

def snr_trade(tf):
    raw={"signal":"WAIT","reason":"Smart SNR AI: M5/M15/H1/H4 tarix yetarli emas","checks":{}}
    lv={};base=tf.get("M5",[])
    if not base:return raw,lv,[]
    ts=base[-1][0]+300
    rows={f:[b for b in tf.get(f,[]) if b[0]+sec<=ts][-3000:] for f,sec in FIB_FRAMES.items()}
    m5=candles(rows["M5"],3000)
    if any(len(rows[f])<60 for f in FIB_FRAMES):return raw,lv,m5
    if any(ts-(rows[f][-1][0]+sec)>=sec for f,sec in FIB_FRAMES.items()):
        raw["reason"]="Smart SNR AI: timeframe eskirgan";return raw,lv,m5
    b1,b4=(fib_bias(candles(rows[f],3000)) for f in ("H1","H4"))
    lv.update(h1_bias="BUY" if b1==1 else "SELL" if b1==-1 else "WAIT",h4_bias="BUY" if b4==1 else "SELL" if b4==-1 else "WAIT")
    if not b1 or b1!=b4:raw["reason"]="Smart SNR AI: H1/H4 trend mos emas";return raw,lv,m5
    d=b1;side="BUY" if d==1 else "SELL"
    zones=snr_zones(rows["M15"],"M15",3000)
    ob=ob_zones(rows["M15"],"M15",3000)
    fib=fibonacci_chart_context(rows["M15"],"M15")["levels"]
    options=[]
    for z in zones:
        status=z["status"];lo,hi=z["low"],z["high"]
        original=z["side"]
        # First M5 touch after known M15 confirmation/break. Never backdate.
        flip=status in ("BROKEN","RBS","SBR") and z.get("strong_break") and original!=side
        bounce=status in ("FRESH","ACTIVE") and original==side
        if not (flip or bounce):continue
        event="RBS" if flip and d==1 else "SBR" if flip else "SUPPORT_BOUNCE" if d==1 else "RESISTANCE_BOUNCE"
        known=(z["break_time"] if flip else z["confirmed_time"])+900
        if known<m5[0]["time"]:continue
        after=[k for k,x in enumerate(m5) if x["time"]>=known]
        distal=lo if d==1 else hi
        if any((m5[k]["close"]-distal)*d<-.05*z["atr"] for k in after):continue
        touched=[k for k in after if m5[k]["low"]<=hi and m5[k]["high"]>=lo]
        touch=touched[0] if touched else None
        trigger=None;sweep=None
        if touch is not None:
            for k in range(max(3,touch),min(len(m5),touch+7)):
                x=m5[k];prev=m5[k-3:k];bound=max(y["high"] for y in prev) if d==1 else min(y["low"] for y in prev)
                if (x["close"]-bound)*d>0 and (x["close"]-x["open"])*d>=.4*(x["high"]-x["low"]) and (x["close"]-(hi if d==1 else lo))*d>0:
                    trigger=k;break
            field="low" if d==1 else "high"
            for k in range(max(6,touch-3),min(len(m5),(trigger if trigger is not None else touch+6)+1)):
                x=m5[k];prev=m5[k-6:k];bound=min(y["low"] for y in prev) if d==1 else max(y["high"] for y in prev)
                if (x[field]-bound)*d<0 and (x["close"]-bound)*d>0:sweep=(bound,x["time"])
        confluence=any(o["side"]==side and o["status"] in ("FRESH","MITIGATED") and (o["low"]<=hi and o["high"]>=lo or o.get("fvg_low",math.inf)<=hi and o.get("fvg_high",-math.inf)>=lo) for o in ob)
        ote=fib.get("direction")==side and fib.get("ote_low",math.inf)<=hi and fib.get("ote_high",-math.inf)>=lo
        confirmed=trigger==len(m5)-1
        reaction=z["reaction_atr"]>=1
        # Bounce and breakout receive event points for their own first retest.
        event_ok=touch is not None and (flip or reaction)
        score=20+15+15*reaction+15*event_ok+10*bool(sweep)+10*confluence+5*ote+10*confirmed
        options.append((confirmed,score,z["confirmed_time"],z,event,touch,sweep,confluence,ote))
    if not options:
        raw["reason"]="Smart SNR AI: yaroqli birinchi retest / bounce setup yo‘q";return raw,lv,m5
    confirmed,score,_,z,event,touch,sweep,confluence,ote=max(options,key=lambda x:x[:3])
    lv.update(snr_low=z["low"],snr_high=z["high"],snr_mid=z["mid"],snr_time=z["time"],snr_confirmed_time=z["confirmed_time"],snr_status=z["status"],snr_id=z["id"],trade_event=event,direction=side,quality_score=score,touches=z["touches"])
    if z.get("break_time") is not None:lv["breakout_time"]=z["break_time"]
    if touch is not None:lv["retest_time"]=m5[touch]["time"]
    if sweep:lv.update(sweep_price=sweep[0],sweep_time=sweep[1])
    raw["checks"]={"htf":True,"snr":True,"first_retest":touch is not None and len(m5)-1-touch<=6,"m5_confirmation":confirmed,"sweep":bool(sweep),"ob_fvg":confluence,"ote":ote,"event":event}
    raw["reason"]=f"Smart SNR AI · {event} · {score}/100 · "+("retest kutilmoqda" if touch is None else "M5 tasdiq yoki sifat filtri yetarli emas")
    if not (confirmed and touch is not None and score>=84):return raw,lv,m5
    e=m5[-1]["close"];atr=technical_indicators(m5)["atr"]
    extreme=min(z["low"],min(x["low"] for x in m5[touch:])) if d==1 else max(z["high"],max(x["high"] for x in m5[touch:]))
    sl=extreme-d*.2*atr;risk=(e-sl)*d
    if risk<=0 or risk>4*z["atr"] or (e-(z["high"] if d==1 else z["low"]))*d>z["atr"]:
        raw["reason"]="Smart SNR AI: entry kechikkan yoki SL juda uzoq";return raw,lv,m5
    # Real opposing active zones only; no invented liquidity targets.
    targets=[]
    for target in zones+snr_zones(rows["H1"],"H1"):
        if target["status"] not in ("FRESH","ACTIVE","RBS","SBR"):continue
        effective="BUY" if target["status"]=="RBS" else "SELL" if target["status"]=="SBR" else target["side"]
        if effective==side:continue
        price=target["low"] if d==1 else target["high"]
        if (price-e)*d>0:targets.append(price)
    targets=sorted(set(targets),key=lambda x:(x-e)*d)
    if not targets or (targets[0]-e)*d<.75*risk:
        raw["reason"]="Smart SNR AI: qarama-qarshi zona juda yaqin yoki mavjud emas";return raw,lv,m5
    t1=targets[0];t2=next((p for p in targets[1:] if (p-e)*d>=risk and (p-t1)*d>=.25*risk),None)
    if t2 is None:
        raw["reason"]="Smart SNR AI: ikkinchi haqiqiy target yo‘q";return raw,lv,m5
    raw.update(signal=side,entry=e,stop_loss=sl,take_profit=[t1,t2],reason=f"Smart SNR AI · {event} · {score}/100 · AI tasdig‘i kutilmoqda")
    return raw,lv,m5


# Classic strategy and chart geometry remain separate from AI consensus.
CLASSIC_VERSION="smart-classic-ai-v1"

def classic_pivot(row):
    t,o,h,l,c=row
    if not (0<l<=min(o,c)<=max(o,c)<=h and h>l):return {}
    p=(h+l+c)/3
    return {"source_time":t,"P":p,"R1":2*p-l,"R2":p+h-l,"R3":h+2*(p-l),"S1":2*p-h,"S2":p-h+l,"S3":l-2*(h-p)}

def classic_patterns(data):
    if len(data)<30:return []
    atr=technical_indicators(data)["atr"]
    if not atr:return []
    n=len(data);out=[]
    for d,field,opp in ((1,"low","high"),(-1,"high","low")):
        ps=fib_pivots(data,field);qs=fib_pivots(data,opp)
        def point(i,f):return {"time":data[i]["time"],"price":data[i][f]}
        def add(name,ids,neck,known,stop):
            price=neck[-1]["price"]
            br=next((k for k in range(known+1,n) if (data[k]["close"]-price)*d>.1*atr and (data[k]["close"]-data[k]["open"])*d>=.4*atr),None)
            invalid=any((x[field]-stop)*d<-.15*atr for x in data[known+1:]) or (br is not None and any((x["close"]-price)*d<-.5*atr for x in data[br+1:]))
            if invalid or n-1-known>70:return
            out.append({"name":name,"side":"BUY" if d==1 else "SELL","points":ids,"neck":neck,"confirmed_time":data[known]["time"],"status":"CONFIRMED" if br is not None else "FORMING","break_time":data[br]["time"] if br is not None else None})
        for a,b in list(zip(ps,ps[1:]))[-5:]:
            mids=[k for k in qs if a<k<b]
            if not mids or not 5<=b-a<=65 or abs(data[a][field]-data[b][field])>.5*atr:continue
            m=max(mids,key=lambda k:d*data[k][opp]);v=data[m][opp]
            if (v-data[b][field])*d<1.3*atr:continue
            add("DOUBLE_BOTTOM" if d==1 else "DOUBLE_TOP",[point(a,field),point(m,opp),point(b,field)],[point(m,opp)],b+2,min(data[a][field],data[b][field]) if d==1 else max(data[a][field],data[b][field]))
        for a,b,c in list(zip(ps,ps[1:],ps[2:]))[-4:]:
            x=[k for k in qs if a<k<b];y=[k for k in qs if b<k<c]
            if not x or not y or not 8<=c-a<=90 or abs(data[a][field]-data[c][field])>.8*atr:continue
            m=max(x,key=lambda k:d*data[k][opp]);q=max(y,key=lambda k:d*data[k][opp])
            if min((data[a][field]-data[b][field])*d,(data[c][field]-data[b][field])*d)<.6*atr:continue
            if abs(data[m][opp]-data[q][opp])>.8*atr:continue
            add("INVERSE_HS" if d==1 else "HEAD_SHOULDERS",[point(a,field),point(m,opp),point(b,field),point(q,opp),point(c,field)],[point(m,opp),point(q,opp)],c+2,data[b][field])
    # Conservative parallel countertrend channel after a directional pole.
    for d in (1,-1):
        for end in range(n-3,max(15,n-20),-1):
            start=end-9;pole=start-5
            if pole<0 or (data[start]["close"]-data[pole]["close"])*d<2.5*atr:continue
            hs=[k for k in fib_pivots(data,"high") if start<=k<=end]
            ls=[k for k in fib_pivots(data,"low") if start<=k<=end]
            if len(hs)<2 or len(ls)<2:continue
            a,b=hs[0],hs[-1];c,e=ls[0],ls[-1]
            sh=(data[b]["high"]-data[a]["high"])/(b-a);sl=(data[e]["low"]-data[c]["low"])/(e-c)
            if sh*d>=0 or sl*d>=0 or abs(sh-sl)>.12*atr:continue
            upper=lambda k:data[a]["high"]+sh*(k-a)
            lower=lambda k:data[c]["low"]+sl*(k-c)
            if any(lower(k)>=upper(k) or data[k]["high"]>upper(k)+.25*atr or data[k]["low"]<lower(k)-.25*atr for k in range(start,end+1)):continue
            known=max(b,e)+2
            br=next((k for k in range(known+1,n) if (data[k]["close"]-(upper(k) if d==1 else lower(k)))*d>.15*atr and (data[k]["close"]-data[k]["open"])*d>=.4*atr),None)
            if any((data[k]["close"]-(lower(k) if d==1 else upper(k)))*d<-.2*atr for k in range(known+1,n)):continue
            out.append({"name":"BULL_FLAG" if d==1 else "BEAR_FLAG","side":"BUY" if d==1 else "SELL","points":[],"channels":[[{"time":data[a]["time"],"price":data[a]["high"]},{"time":data[b]["time"],"price":data[b]["high"]}],[{"time":data[c]["time"],"price":data[c]["low"]},{"time":data[e]["time"],"price":data[e]["low"]}]],"neck":[],"status":"CONFIRMED" if br is not None else "FORMING","confirmed_time":data[known]["time"],"break_time":data[br]["time"] if br is not None else None})
            break
    return sorted(out,key=lambda x:x["confirmed_time"])[-6:]

def classic_chart_context(rows,frame,pivot_rows=None):
    d=candles(rows,400);out={"frame":frame,"pivots":{},"zones":[],"patterns":[],"trendlines":[]}
    for f,rr in (pivot_rows or {}).items():
        if rr:
            p=classic_pivot(rr[-1])
            if p:out["pivots"][f]=p
    if len(d)<29:return out
    ind=technical_indicators(d);atr=ind["atr"];cl=[b["close"] for b in d]
    out.update(ind,ema20=technical_ema(cl,20),ema50=technical_ema(cl,50),ema200=technical_ema(cl,200))
    if atr<=0:return out
    out["zones"]=[z for z in snr_zones(rows,frame,400) if z["status"] not in ("BROKEN","INVALID")][-10:]
    out["patterns"]=classic_patterns(d)
    # Draw only validated actual swing anchors, no extrapolation through candles.
    for field,side in (("low","BUY"),("high","SELL")):
        dd=1 if side=="BUY" else -1;ps=fib_pivots(d,field)[-14:]
        for b in reversed(ps):
            found=False
            for a in reversed([i for i in ps if i<=b-5]):
                pa,pb=d[a][field],d[b][field]
                if (pb-pa)*dd<.15*atr:continue
                slope=(pb-pa)/(b-a);line=lambda k:pa+slope*(k-a)
                hits=[i for i in ps if a<=i<=b and abs(d[i][field]-line(i))<=.18*atr]
                if len(hits)<3 or any((d[k][field]-line(k))*dd<-.2*atr for k in range(a+1,len(d))):continue
                if abs(d[-1]["close"]-line(len(d)-1))>3*atr:continue
                out["trendlines"].append({"side":side,"start":d[a]["time"],"end":d[-1]["time"],"price":pa,"price2":line(len(d)-1),"touches":len(hits)})
                found=True;break
            if found:break
    recent=d[-12:];lo=min(x["low"] for x in recent);hi=max(x["high"] for x in recent)
    if hi-lo<=2.5*atr and ind["adx"]<25:out["consolidation"]={"low":lo,"high":hi,"time":recent[0]["time"]}
    return out

def classic_trade(tf):
    raw={"signal":"WAIT","reason":"Smart Classic AI: M5/M15/H1/H4/D1 yopilgan tarix kerak","checks":{}}
    lv={};base=tf.get("M5",[])
    if not base:return raw,lv,[]
    ts=base[-1][0]+300
    rows={f:[b for b in tf.get(f,[]) if b[0]+sec<=ts][-2000:] for f,sec in TECH_FRAMES.items()}
    m5=candles(rows["M5"],2000);m15=candles(rows["M15"],2000)
    if any(len(rows[f])<(220 if f in ("H1","H4") else 60) for f in TECH_FRAMES):return raw,lv,m5
    if any(ts-(rows[f][-1][0]+sec)>=sec for f,sec in TECH_FRAMES.items()):
        raw["reason"]="Smart Classic AI: timeframe eskirgan";return raw,lv,m5
    # Conservative one-hour margin covers session/DST boundaries during replay.
    daily=[b for b in tf.get("D1",[]) if b[0]+90000<=ts]
    if not daily or ts-daily[-1][0]>4*86400:
        raw["reason"]="Smart Classic AI: oxirgi yopilgan D1 pivot mavjud emas";return raw,lv,m5
    pv=classic_pivot(daily[-1])
    if not pv:return raw,lv,m5
    lv.update(pivot=pv["P"],pivot_source_time=pv["source_time"],**{k.lower():v for k,v in pv.items() if k!="source_time"})
    biases=[]
    for f in ("H4","H1"):
        cl=[b[4] for b in rows[f]]
        e50,e200=technical_ema(cl,50),technical_ema(cl,200);prior=technical_ema(cl[:-5],50)
        biases.append(1 if cl[-1]>e50>e200 and e50>prior else -1 if cl[-1]<e50<e200 and e50<prior else 0)
    d=biases[0]
    lv.update(h4_bias="BUY" if d==1 else "SELL" if d==-1 else "WAIT",h1_bias="BUY" if biases[1]==1 else "SELL" if biases[1]==-1 else "WAIT")
    if not d or d!=biases[1]:raw["reason"]="Smart Classic AI: H4/H1 EMA trend mos emas";return raw,lv,m5
    side="BUY" if d==1 else "SELL"
    cl=[b["close"] for b in m15];e20,e50=technical_ema(cl,20),technical_ema(cl,50)
    lo,hi=sorted((e20,e50));ind=technical_indicators(m15);atr=ind["atr"]
    lv.update(ema20=e20,ema50=e50,ema_low=lo,ema_high=hi,adx=ind["adx"],rsi=ind["rsi"],direction=side)
    if atr<=0 or (e20-e50)*d<=0:raw["reason"]="Smart Classic AI: M15 EMA mos emas";return raw,lv,m5
    rsi_ok=50<=ind["rsi"]<=70 if d==1 else 30<=ind["rsi"]<=50
    if ind["adx"]<25 or not rsi_ok:raw["reason"]="Smart Classic AI: RSI / ADX filtri";return raw,lv,m5
    # A setup is known only when the M15 candle closes. Scan the recent window
    # for first subsequent M5 touch and first confirmation, never retroactive.
    zones=snr_zones(rows["M15"],"M15")
    patterns=classic_patterns(m15)
    options=[]
    for j in range(max(50,len(m15)-12),len(m15)):
        b=m15[j];prev=m15[j-1]
        ec=cl[:j+1];a20,a50=technical_ema(ec,20),technical_ema(ec,50)
        zl,zh=sorted((a20,a50));known=b["time"]+900
        # Pullback: impulse away from aligned EMA band, then first retest.
        if (a20-a50)*d>0 and (b["close"]-(zh if d==1 else zl))*d>.2*atr and (prev["close"]-(zh if d==1 else zl))*d<=.2*atr and (b["close"]-b["open"])*d>.3*atr:
            options.append(("EMA_PULLBACK",known,zl,zh,None))
        # Only use a pivot that was already fully closed when the break occurred.
        if pv["source_time"]+90000> b["time"]:continue
        for k in ("P","R1","R2","S1","S2"):
            p=pv[k]
            if (prev["close"]-p)*d<=0 and (b["close"]-p)*d>.12*atr and (b["close"]-b["open"])*d>=.6*atr and abs(b["close"]-b["open"])>=.55*(b["high"]-b["low"]):
                options.append(("PIVOT_BREAKOUT",known,p-.12*atr,p+.12*atr,p))
    candidates=[]
    for event,known,zl,zh,p in options:
        if known<m5[0]["time"]:continue
        after=[k for k,x in enumerate(m5) if x["time"]>=known]
        distal=zl if d==1 else zh
        if any((m5[k]["close"]-distal)*d<-.15*atr for k in after):continue
        hits=[k for k in after if m5[k]["low"]<=zh and m5[k]["high"]>=zl]
        touch=hits[0] if hits else None;trigger=None
        if touch is not None:
            for k in range(max(3,touch),min(len(m5),touch+7)):
                x=m5[k];prev=m5[k-3:k];bound=max(y["high"] for y in prev) if d==1 else min(y["low"] for y in prev)
                if (x["close"]-bound)*d>0 and (x["close"]-x["open"])*d>=.4*(x["high"]-x["low"]) and (x["close"]-(zh if d==1 else zl))*d>0:
                    trigger=k;break
        confirmed=trigger==len(m5)-1
        overlap=event=="PIVOT_BREAKOUT" or any(z["status"] in ("FRESH","ACTIVE","RBS","SBR") and z["low"]<=zh and z["high"]>=zl and ("BUY" if z["status"]=="RBS" else "SELL" if z["status"]=="SBR" else z["side"])==side for z in zones) or any(zl<=v<=zh for k,v in pv.items() if k!="source_time")
        pattern=any(x["side"]==side and x["status"]=="CONFIRMED" and x.get("break_time") is not None and x["break_time"]>=known-12*900 for x in patterns)
        # Price action receives credit only on actual confirmed rejection;
        # chart patterns are optional context, not independent orders.
        score=20+15+15*overlap+15*(confirmed or pattern)+10*(touch is not None)+10+10+5*confirmed
        candidates.append((confirmed,score,known,event,zl,zh,p,touch,overlap,pattern))
    if not candidates:raw["reason"]="Smart Classic AI: EMA pullback / pivot breakout kutilmoqda";return raw,lv,m5
    confirmed,score,known,event,zl,zh,p,touch,overlap,pattern=max(candidates,key=lambda x:x[:3])
    lv.update(quality_score=score,trade_event=event,setup_low=zl,setup_high=zh,setup_time=known,breakout_time=known-900)
    if p is not None:lv["breakout_level"]=p
    if touch is not None:lv["retest_time"]=m5[touch]["time"]
    raw["checks"]={"htf":True,"ema":True,"rsi":True,"adx":True,"zone_confluence":overlap,"pattern":pattern,"first_retest":touch is not None and len(m5)-1-touch<=6,"m5_confirmation":confirmed}
    raw["reason"]=f"Smart Classic AI · {event} · {score}/100 · "+("retest kutilmoqda" if touch is None else "M5 tasdiq yoki sifat yetarli emas")
    if not (confirmed and touch is not None and score>=84):return raw,lv,m5
    e=m5[-1]["close"];a5=technical_indicators(m5)["atr"]
    extreme=min(zl,min(x["low"] for x in m5[touch:])) if d==1 else max(zh,max(x["high"] for x in m5[touch:]))
    sl=extreme-d*.2*a5;risk=(e-sl)*d
    if risk<=0 or risk>4*atr or (e-(zh if d==1 else zl))*d>atr:raw["reason"]="Smart Classic AI: entry kechikkan / SL juda uzoq";return raw,lv,m5
    targets=[v for k,v in pv.items() if k!="source_time" and (v-e)*d>0]
    for z in zones:
        effective="BUY" if z["status"]=="RBS" else "SELL" if z["status"]=="SBR" else z["side"]
        if z["status"] in ("FRESH","ACTIVE","RBS","SBR") and effective!=side:
            v=z["low"] if d==1 else z["high"]
            if (v-e)*d>0:targets.append(v)
    targets=sorted(set(targets),key=lambda v:(v-e)*d)
    if not targets or (targets[0]-e)*d<.75*risk:raw["reason"]="Smart Classic AI: keyingi Pivot/SNR juda yaqin yoki yo‘q";return raw,lv,m5
    t1=targets[0];t2=next((v for v in targets[1:] if (v-e)*d>=risk and (v-t1)*d>=.25*risk),None)
    if t2 is None:raw["reason"]="Smart Classic AI: ikkinchi haqiqiy target yo‘q";return raw,lv,m5
    raw.update(signal=side,entry=e,stop_loss=sl,take_profit=[t1,t2],reason=f"Smart Classic AI · {event} · {score}/100 · AI tasdig‘i kutilmoqda")
    return raw,lv,m5

def technical_momentum(data):
    ind=technical_indicators(data)
    if not ind:return {}
    cl=[x["close"] for x in data]
    # Incremental EMA is algebraically identical to the prefix implementation.
    fast=sum(cl[:12])/12;slow=sum(cl[:26])/26;mac=[]
    for i in range(12,len(cl)):
        fast+=(cl[i]-fast)*2/13
        if i>=26:slow+=(cl[i]-slow)*2/27
        if i>=25:mac.append(fast-slow)
    sig=technical_ema(mac,9)
    tr=plus=minus=0
    for i,(a,b) in enumerate(zip(data,data[1:])):
        u=b["high"]-a["high"];v=a["low"]-b["low"]
        x=max(b["high"]-b["low"],abs(b["high"]-a["close"]),abs(b["low"]-a["close"]))
        p=u if u>v and u>0 else 0;m=v if v>u and v>0 else 0
        if i<14:tr+=x;plus+=p;minus+=m
        else:tr+=x-tr/14;plus+=p-plus/14;minus+=m-minus/14
    return dict(ind,plus_di=100*plus/tr if tr else 0,minus_di=100*minus/tr if tr else 0,macd=mac[-1],macd_signal=sig,macd_hist=mac[-1]-sig if sig is not None else None)

def technical_channels(data):
    if len(data)<20:return {}
    c=[b["close"] for b in data[-20:]];mid=sum(c)/20;sd=math.sqrt(sum((v-mid)**2 for v in c)/20)
    return {"bb_mid":mid,"bb_upper":mid+2*sd,"bb_lower":mid-2*sd,"bb_width":4*sd/mid if mid>0 else 0,
            "dc_high":max(b["high"] for b in data[-20:]),"dc_low":min(b["low"] for b in data[-20:])}

def technical_chart_context(rows,frame):
    data=candles(rows,400);ctx={"frame":frame,"series":{},"zones":[],"squeezes":[],"events":[],"momentum":[]}
    if len(data)<20:return ctx
    cl=[x["close"] for x in data]
    ctx.update(technical_channels(data));ctx.update(technical_momentum(data))
    ctx.update({f"ema{n}":technical_ema(cl,n) for n in (20,50,200)})
    widths=[];run=None
    series={k:[] for k in ("bb_upper","bb_mid","bb_lower","dc_high","dc_low")}
    for i in range(19,len(data)):
        x=data[i];ch=technical_channels(data[:i+1])
        for k in series:series[k].append([x["time"],ch[k]])
        # Width percentile uses only preceding 100 completed widths.
        prev=sorted(widths[-100:]);squeeze=len(prev)>=40 and ch["bb_width"]<=prev[int((len(prev)-1)*.2)]
        if squeeze:
            if run is None:run={"time":x["time"],"end":x["time"],"low":x["low"],"high":x["high"],"status":"ACTIVE"}
            else:run.update(end=x["time"],low=min(run["low"],x["low"]),high=max(run["high"],x["high"]))
        elif run:
            run["status"]="ENDED";ctx["squeezes"].append(run);run=None
        widths.append(ch["bb_width"])
        if i>=29 and i>=len(data)-100:
            m=technical_momentum(data[max(0,i-399):i+1])
            ctx["momentum"].append({"time":x["time"],**m})
        if i<30 or i<len(data)-120:continue
        p=technical_channels(data[:i]);m=technical_indicators(data[:i]);at=m["atr"]
        if at<=0:continue
        side=1 if x["close"]>p["dc_high"]+.1*at else -1 if x["close"]<p["dc_low"]-.1*at else 0
        if not side or (x["close"]-x["open"])*side<.5*at:continue
        level=p["dc_high"] if side==1 else p["dc_low"];lo,hi=level-.2*at,level+.2*at
        z={"side":"BUY" if side==1 else "SELL","low":lo,"high":hi,"price":level,"time":x["time"],"status":"FRESH"}
        for y in data[i+1:]:
            if (y["close"]-level)*side<-.2*at:z.update(status="INVALID",end=y["time"]);break
            if z["status"]=="FRESH" and y["low"]<=hi and y["high"]>=lo:z.update(status="RETESTED",retest_time=y["time"])
        ctx["events"].append(z)
    if run:ctx["squeezes"].append(run)
    ctx["series"]=series;ctx["squeezes"]=ctx["squeezes"][-8:];ctx["events"]=ctx["events"][-10:]
    ctx["zones"]=snr_chart_context(rows,frame)["zones"]
    return ctx

def technical_v4(tf):
    raw={"signal":"WAIT","reason":"Technical V4: yopilgan M5/M15/H1/H4 tarix yetarli emas","score":0,"checks":{}}
    lv={};base=tf.get("M5",[])
    if not base:return raw,lv,[]
    ts=base[-1][0]+300
    data={f:candles([b for b in tf.get(f,[]) if b[0]+sec<=ts],2000) for f,sec in TECH_FRAMES.items()}
    m5,m15=data["M5"],data["M15"]
    if any(len(data[f])<(220 if f in ("H1","H4") else 60) for f in TECH_FRAMES):return raw,lv,m5
    if any(ts-(data[f][-1]["time"]+sec)>=sec for f,sec in TECH_FRAMES.items()):
        raw["reason"]="Technical V4: timeframe eskirgan";return raw,lv,m5
    if any(y["time"]-x["time"]!=300 for x,y in zip(m5[-16:-1],m5[-15:])):
        raw["reason"]="Technical V4: M5 history gap";return raw,lv,m5
    biases=[]
    for f in ("H4","H1"):
        c=[x["close"] for x in data[f]];a,b=technical_ema(c,50),technical_ema(c,200)
        biases.append(1 if c[-1]>a>b and a>technical_ema(c[:-5],50) else -1 if c[-1]<a<b and a<technical_ema(c[:-5],50) else 0)
        lv.update({f.lower()+"_ema50":a,f.lower()+"_ema200":b})
    d=biases[0];lv.update(h4_bias="BUY" if d==1 else "SELL" if d==-1 else "WAIT",h1_bias="BUY" if biases[1]==1 else "SELL" if biases[1]==-1 else "WAIT")
    if not d or d!=biases[1]:raw["reason"]="Technical V4: H4/H1 trend mos emas";return raw,lv,m5
    c=[x["close"] for x in m15];e20,e50=technical_ema(c,20),technical_ema(c,50)
    mid=technical_momentum(m15);ind=technical_momentum(m5);a,ma=ind["atr"],mid["atr"];x=m5[-1];close=x["close"]
    e5=technical_ema([y["close"] for y in m5],20)
    lv.update(direction="BUY" if d==1 else "SELL",ema20=e20,ema50=e50,ema_low=min(e20,e50),ema_high=max(e20,e50),adx=mid["adx"],rsi=ind["rsi"],atr=a,plus_di=mid["plus_di"],minus_di=mid["minus_di"],macd_hist=ind["macd_hist"],quality_score=20)
    if a<=0 or ma<=0:return raw,lv,m5
    ema_ok=(e20-e50)*d>0 and (close-e5)*d>0
    rsi_ok=52<=ind["rsi"]<=70 if d==1 else 30<=ind["rsi"]<=48
    macd_ok=ind["macd_hist"] is not None and ind["macd_hist"]*d>0
    adx_ok=mid["adx"]>=25 and (mid["plus_di"]-mid["minus_di"])*d>0
    options=[]
    for i in range(len(m15)-1,max(29,len(m15)-5),-1):
        y=m15[i];prior=m15[i-20:i];p=technical_indicators(m15[:i]);ba=p["atr"]
        if ba<=0:continue
        level=max(z["high"] for z in prior) if d==1 else min(z["low"] for z in prior)
        if (y["close"]-level)*d>=.1*ba and (y["close"]-y["open"])*d>=.5*ba and (prior[-1]["close"]-level)*d<=0:
            options.append(("DONCHIAN_BREAKOUT",y["time"]+900,level-.2*ba,level+.2*ba,level))
        # First pullback after a closed impulse leaves the EMA20/50 band.
        cs=c[:i+1];ea,eb=technical_ema(cs,20),technical_ema(cs,50)
        pa,pb=technical_ema(cs[:-1],20),technical_ema(cs[:-1],50)
        if None in (ea,eb,pa,pb):continue
        lo,hi=sorted((ea,eb));edge=hi if d==1 else lo;prev_edge=max(pa,pb) if d==1 else min(pa,pb)
        if (ea-eb)*d>0 and (y["close"]-edge)*d>.2*ba and (prior[-1]["close"]-prev_edge)*d<=.2*ba and (y["close"]-y["open"])*d>=.4*ba:
            options.append(("EMA_PULLBACK",y["time"]+900,lo,hi,edge))
    candidates=[]
    for event,known,lo,hi,level in options:
        after=[y for y in m5 if y["time"]>=known]
        if not after or after[0]["time"]!=known or len(after)>12:continue
        touch=next((i for i,y in enumerate(after) if y["low"]<=hi and y["high"]>=lo),None)
        invalid=any((y["close"]-(lo if d==1 else hi))*d<0 for y in after)
        span=x["high"]-x["low"]
        reject=span>0 and (close-x["open"])*d>=.25*a and (close-(x["low"] if d==1 else x["high"]))*d>=.65*span
        # First touching bar must close back in the direction of the breakout.
        confirmed=touch==len(after)-1 and not invalid and reject and (close-level)*d>0
        sl=(min(x["low"],level) if d==1 else max(x["high"],level))-.2*a*d;risk=(close-sl)*d
        vol=.5*a<=risk<=2.5*a and span<=2.5*a and abs(close-level)<=1.5*a
        score=20+15*ema_ok+20+10*rsi_ok+10*macd_ok+10*adx_ok+5*vol+10*confirmed
        candidates.append((confirmed,score,known,event,lo,hi,level,sl,risk,vol))
    if not candidates:raw["reason"]="Technical V4: breakout yoki EMA pullback kutilmoqda";return raw,lv,m5
    confirmed,score,known,event,lo,hi,level,sl,risk,vol=max(candidates,key=lambda z:z[:3])
    lv.update(trade_event=event,setup_low=lo,setup_high=hi,breakout_level=level,breakout_time=known-900,quality_score=score)
    raw.update(score=score,checks={"htf":True,"ema":ema_ok,"setup":True,"rsi":rsi_ok,"macd":macd_ok,"adx_di":adx_ok,"atr":vol,"first_retest":confirmed},reason=f"Technical V4 · {event} · {score}/100 · tasdiq kutilmoqda")
    if not (confirmed and ema_ok and rsi_ok and adx_ok and vol and score>=84):return raw,lv,m5
    lv["retest_time"]=x["time"]
    raw.update(signal="BUY" if d==1 else "SELL",entry=close,stop_loss=sl,take_profit=[close+d*risk,close+2*d*risk],reason=f"Technical V4 · {event} · {score}/100 · AI tasdig‘i kutilmoqda")
    return raw,lv,m5

def evaluate(key,tf,frame):
    def result(raw=None,lv=None,data=None,reason=None,structural=False):
        raw=raw or {};lv=dict(lv or {})
        side=raw.get("signal","WAIT")
        if side not in ("BUY","SELL"):side="WAIT"
        why=reason or raw.get("reason") or "PRO confirmation pending"
        p=plan(raw,data,side,structural) if data else {}
        if side!="WAIT" and not p:
            why+=" | AI paper safety: invalid or incomplete ENTRY/SL/TP";side="WAIT"
        lv.update(p)
        return {"name":NAMES[key],"candidate":side,"signal":"WAIT","reason":why,"levels":lv,
                "ai_confirmations":0,"engine":engine_for(key),"pro_signal":raw.get("signal","WAIT"),
                "pro_result":raw}
    if key=="views":
        from technical_views import evaluate_views
        raw,lv,d=evaluate_views(tf)
        return result(raw,lv,d)
    if key=="classic":
        raw,lv,d=classic_trade(tf)
        return result(raw,lv,d)
    if key=="snr":
        raw,lv,d=snr_trade(tf)
        return result(raw,lv,d)
    if key=="ob":
        raw,lv,d=ob_trade(tf)
        return result(raw,lv,d)
    if key=="fibonacci":
        raw,lv,d=fibonacci_hybrid(tf)
        return result(raw,lv,d)
    if key=="technical":
        raw,lv,d=technical_v4(tf)
        return result(raw,lv,d)
    if key=="ict":
        # The original PRO module is explicitly M30 -> M5, not arbitrary TF.
        d=candles(tf.get("M5",[]),260);h=candles(tf.get("M30",[]),260)
        if len(d)<80 or len(h)<60:return result(reason="PRO ICT: M30 >=60 and M5 >=80 closed candles required")
        raw=CORE["build_ict_m30_m5"](h,d)
        ob=raw["m30"]["order_block"];gap=raw["m5"]["fvg"]
        lv={"score":raw["score"],"confidence":raw["confidence"],"sweep_price":raw["liquidity"]["level"],
            "sweep_time":h[-1]["time"] if raw["liquidity"]["type"]!="NONE" else None,
            "mss":raw["m5"]["mss_level"],"ob_low":ob.get("low"),"ob_high":ob.get("high"),
            "fvg_low":gap.get("low"),"fvg_high":gap.get("high"),"equilibrium":raw["premium_discount"]["equilibrium"]}
        return result(raw,lv,d)
    d=candles(tf.get(frame,[]),320 if key in ("trendline","fibonacci") else 220)
    minimum={"technical":40,"classic":60,"trendline":40,"fibonacci":40,"snr":35}[key]
    if len(d)<minimum:return result(reason=f"PRO {NAMES[key]}: {minimum} closed candles required")
    if key=="trendline":
        raw=active_trendline(d);lv={}
        if raw.get("available"):
            p1,p2=raw["p1"],raw["p2"]
            lv={"anchor1_time":p1["time"],"anchor1_price":p1["price"],"anchor2_time":p2["time"],
                "anchor2_price":p2["price"],"trendline_now":raw["current_line"],"touches":raw["touches"],
                "quality_score":raw["trend_power"],"distance_atr":raw["distance_atr"],"distance_pct":raw["distance_pct"],"last_touch_time":d[raw["last_touch_index"]]["time"]}
            for name in ("breakout","retest"):
                idx=raw.get(name+"_index")
                if idx is not None:lv[name+"_time"]=d[idx]["time"]
        return result(raw,lv,d,structural=True)
    return result(reason="Unsupported strategy")

def strategy_set(tf,fs,entry_tf="M15",trend_frames=(),research_trend=None):
    # Research must replay the same source, never force old trend variants.
    return {k:evaluate(k,tf,"M5" if k in ("ict","technical","fibonacci","ob","snr","classic","views") else entry_tf) for k in NAMES}
