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
_source=Path(__file__).with_name("legacy").joinpath("main.py")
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
       "trendline":"Trendline Trade","fibonacci":"Fibonacci Trade","snr":"SNR Trade"}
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
TECHNICAL_VERSION="technical-breakout-retest-v3"
def engine_for(key):
    return TRENDLINE_VERSION if key=="trendline" else TECHNICAL_VERSION if key=="technical" else VERSION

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
    if key=="technical":
        raw,lv,d=technical_v3(tf)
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
    if key=="classic":
        ref=d[-2];pivot=CORE["calculate_pivot_levels"](ref["high"],ref["low"],ref["close"],d[-1]["close"])
        lv=get_levels(pivot);lv.update(support=pivot["s1"],resistance=pivot["r1"])
        raw=CORE["_classic_trade"](d,pivot);lv.update(get_levels(raw))
        for k in ("entry","stop_loss"):lv.pop(k,None)
        return result(raw,lv,d)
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
    if key=="fibonacci":
        raw=CORE["_fibonacci_analysis"](d);lv={}
        if raw.get("available"):
            low,high=raw["anchor_low"],raw["anchor_high"]
            first,last=(low,high) if low["index"]<high["index"] else (high,low)
            zone=raw["retracement_zone"]
            lv={"swing_start":first["price"],"swing_start_time":first["time"],"swing_end":last["price"],
                "swing_end_time":last["time"],"ote_low":zone["low"],"ote_high":zone["high"],"rsi":raw["rsi"]}
            lv.update({"fib_"+k:v for k,v in raw["levels"].items()})
        return result(raw,lv,d,structural=True)
    raw=CORE["_snr_zone_analysis"](d)
    sup,res=raw["support"],raw["resistance"]
    lv={"support":sup["mid"],"resistance":res["mid"],"support_low":sup["low"],"support_high":sup["high"],
        "resistance_low":res["low"],"resistance_high":res["high"],"support_touches":sup["retests"],
        "resistance_touches":res["retests"],"support_strength":sup["strength"],"resistance_strength":res["strength"],
        "confidence":raw["confidence"]}
    return result(raw,lv,d)

def strategy_set(tf,fs,entry_tf="M15",trend_frames=(),research_trend=None):
    # Research must replay the same source, never force old trend variants.
    return {k:evaluate(k,tf,"M5" if k in ("ict","technical") else entry_tf) for k in NAMES}
