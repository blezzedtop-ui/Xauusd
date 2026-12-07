"""ICT Smart Engine V5: deterministic closed-candle research signals, no execution."""
import math
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

VERSION="ict-smart-v6"
FRAMES=("D1","H4","H1","M30","M15","M5")
SECONDS={"D1":86400,"H4":14400,"H1":3600,"M30":1800,"M15":900,"M5":300,"M1":60}
LOOKBACK=400
ANALYSIS_LOOKBACK=2000

def pivots(rows, field, strength=2):
    return [(i,b[field]) for i,b in enumerate(rows) if strength<=i<len(rows)-strength
            and all((b[field]>rows[j][field] if field==2 else b[field]<rows[j][field])
                    for j in range(i-strength,i+strength+1) if j!=i)]

def bias(rows):
    hi=pivots(rows,2);lo=pivots(rows,3)
    if len(hi)<2 or len(lo)<2:return 0
    if hi[-1][1]>hi[-2][1] and lo[-1][1]>lo[-2][1]:return 1
    if hi[-1][1]<hi[-2][1] and lo[-1][1]<lo[-2][1]:return -1
    return 0

def atr(rows):
    tr=[max(b[2]-b[3],abs(b[2]-a[4]),abs(b[3]-a[4])) for a,b in zip(rows,rows[1:])]
    return sum(tr[-14:])/14 if len(tr)>=14 else 0

def dealing_range(rows):
    h=pivots(rows,2);l=pivots(rows,3)
    if not h or not l:return None
    low,high=l[-1][1],h[-1][1]
    return (low,high,(low+high)/2) if high>low else None

def news_state(events, now, fetched_at):
    # The source provides current-week scheduled releases only. Missing or stale
    # coverage is UNKNOWN, never silently treated as a clear calendar.
    if not isinstance(events,list) or not events or fetched_at is None or not 0<=now-fetched_at<=1800:
        return {"status":"UNKNOWN","reason":"Economic calendar unavailable"}
    tz=ZoneInfo("America/New_York")
    local=datetime.fromtimestamp(now,tz)
    start=(local-timedelta(days=(local.weekday()+1)%7)).date()
    parsed=[];coverage=False
    for e in events:
        try:
            stamp=datetime.fromisoformat(e["date"].replace("Z","+00:00"))
            if stamp.tzinfo is None:raise ValueError()
            day=stamp.astimezone(tz).date()
            if start<=day<start+timedelta(days=7):coverage=True
            if str(e.get("country","")).upper()!="USD" or str(e.get("impact","")).upper()!="HIGH":continue
            parsed.append((stamp.timestamp(),str(e.get("title","USD High Impact"))[:100]))
        except (ValueError,TypeError,KeyError,AttributeError):
            return {"status":"UNKNOWN","reason":"Calendar timestamp invalid"}
    # Around weekly rollover an adjacent week's events may be absent.
    if not coverage or (local.weekday()==5 and local.hour==23 and local.minute>=30) or (local.weekday()==6 and local.hour==0 and local.minute<30):
        return {"status":"UNKNOWN","reason":"Calendar week coverage unavailable"}
    near=[(t,name) for t,name in parsed if abs(t-now)<=1800]
    if near:
        t,name=min(near,key=lambda x:abs(x[0]-now))
        return {"status":"BLOCKED","reason":name,"event_time":int(t)}
    return {"status":"CLEAR","reason":"No scheduled high-impact USD release within 30 minutes"}

def kill_zone(ts):
    t=datetime.fromtimestamp(ts,ZoneInfo("America/New_York"))
    return "ASIA" if t.hour>=20 else "LONDON" if 2<=t.hour<5 else "NEW_YORK" if 7<=t.hour<10 else "OUTSIDE"

def ote_range(origin,end):
    lo,hi=sorted((end+(origin-end)*.62,end+(origin-end)*.79))
    return {"ote_low":lo,"ote_high":hi,"ote_705":end+(origin-end)*.705}

def evaluate(tf,ends,symbol,news=None):
    result={"name":"ICT Trade","candidate":"WAIT","signal":"WAIT","reason":"ICT V6 · WAIT",
            "levels":{},"ai_confirmations":0,"engine":VERSION,"pro_signal":"WAIT",
            "research_only":True,"news":news or {"status":"UNKNOWN","reason":"No historical calendar"}}
    lv=result["levels"]
    def wait(why):
        result["reason"]="ICT V6 · "+why
        return result
    # The caller passes only candles known closed at the M5 decision timestamp.
    cutoff=ends.get("M5")
    if not cutoff:return wait("M5 history missing")
    lv.update(kill_zone=kill_zone(cutoff-1),quality_score=0)
    rows={k:tf.get(k,[])[-ANALYSIS_LOOKBACK:] for k in (*FRAMES,"M1")}
    if any(len(rows[k])<(80 if k=="M5" else 30) for k in FRAMES):
        return wait("D1/H4/H1/M30/M15/M5 history insufficient")
    if any(not ends.get(k) or ends[k]>cutoff or cutoff-ends[k]>max(SECONDS[k]*3,600) for k in FRAMES if k!="D1"):
        return wait("Higher timeframe stale or unclosed")
    # Gold daily candles can span weekends; do not use an old daily bias indefinitely.
    if not ends.get("D1") or ends["D1"]>cutoff or cutoff-ends["D1"]>4*86400:
        return wait("Daily bias unavailable")
    if any(any(not all(math.isfinite(x) for x in b[1:5]) or b[3]<=0 or not b[3]<=min(b[1],b[4])<=max(b[1],b[4])<=b[2] for b in rows[k]) for k in FRAMES):
        return wait("Invalid OHLC")
    bs={k:bias(rows[k]) for k in ("D1","H4","H1")}
    lv.update({k.lower()+"_bias": "BUY" if v==1 else "SELL" if v==-1 else "WAIT" for k,v in bs.items()})
    d=bs["H1"]
    if not d or bs["H4"]!=d or bs["D1"]==-d:return wait("HTF bias not aligned")
    r15,r30=dealing_range(rows["M15"]),dealing_range(rows["M30"])
    if not r15 or not r30:return wait("Premium/Discount range unavailable")
    lv.update(equilibrium=r15[2],equilibrium_m30=r30[2],range_low=r15[0],range_high=r15[1])
    a=rows["M5"];n=len(a);last=n-1
    # All setup bars must be consecutive; never bridge a session/feed gap.
    if any(a[i][0]-a[i-1][0]!=300 for i in range(max(1,n-24),n)):
        return wait("Recent M5 candle gap")
    unit=atr(a[:-1])
    if unit<=0:return wait("ATR unavailable")
    final=a[-1];close=final[4]
    f=3 if d==1 else 2;opposite=2 if d==1 else 3
    for i in range(last-3,max(12,last-16),-1):
        sweep=a[i];before=a[:i];liq=pivots(before,f);structure=pivots(before,opposite)
        if not liq or not structure:continue
        # Nearest prior confirmed liquidity plus a confirmed opposing swing.
        li,level=liq[-1];mi,mss=structure[-1]
        if i-li>80 or i-mi>80:continue
        extreme=sweep[f]
        if (level-extreme)*d<.08*unit or (sweep[4]-level)*d<.05*unit:continue
        if (extreme-r15[2])*d>0 or (extreme-r30[2])*d>0:continue
        # Break must occur after the sweep, with a wide directional body and
        # a close through the PRE-SWEEP confirmed structure.
        for j in range(i+1,min(i+6,last-1)):
            b=a[j];span=b[2]-b[3]
            if span<=0 or (b[4]-b[1])*d<.8*unit or abs(b[4]-b[1])/span<.60 or (b[4]-mss)*d<.08*unit:continue
            if any((x[f]-extreme)*d<0 for x in a[i+1:j+1]):continue
            # Three consecutive candles; the displacement is the middle one.
            first,third=a[j-1],a[j+1]
            low,high=(first[2],third[3]) if d==1 else (third[2],first[3])
            if high-low<.10*unit:continue
            lv.update(sweep_price=level,sweep_extreme=extreme,sweep_time=sweep[0],mss=mss,mss_time=b[0],
                      displacement_atr=round(abs(b[4]-b[1])/unit,2),fvg_low=low,fvg_high=high,fvg_time=third[0])
            ob=next((x for x in reversed(a[max(0,i-5):j]) if (x[4]-x[1])*d<0),None)
            if ob:lv.update(ob_low=ob[3],ob_high=ob[2],ob_time=ob[0],ob_confluence=bool(ob[3]<=high and ob[2]>=low))
            impulse=max(x[2] for x in a[i:j+2]) if d==1 else min(x[3] for x in a[i:j+2])
            ote=ote_range(extreme,impulse)
            lv.update(ote,impulse_end_time=third[0],impulse_start_time=sweep[0])
            lv["ote_overlap"]=ote["ote_low"]<=high and ote["ote_high"]>=low
            lv["quality_score"]=(15 if bs["D1"]==d else 10)+20+15+10+10+5*bool(lv.get("ob_confluence") or lv["ote_overlap"])+5*(lv["kill_zone"] in ("LONDON","NEW_YORK"))
            # Only first retest after FVG confirmation; invalidate filled-through
            # gaps, broken sweep extremes and re-entries before the latest bar.
            post=a[j+2:last]
            if any(x[3]<=high and x[2]>=low for x in post):continue
            if any((x[f]-extreme)*d<0 or (x[4]-(low if d==1 else high))*d<0 for x in a[j+2:]):continue
            if not (final[3]<=high and final[2]>=low):continue
            edge=high if d==1 else low
            if (close-edge)*d<.02*unit or (close-r15[2])*d>0 or (close-r30[2])*d>0:continue
            span=final[2]-final[3]
            m5=span>0 and (close-final[1])*d>=.10*unit and (close-final[f])*d>=.55*span
            # Optional M1 refinement inside the same closed M5 retest bar.
            minute=[x for x in rows["M1"] if final[0]<=x[0] and x[0]+60<=cutoff] if ends.get("M1",0)<=cutoff else []
            m1= len(minute)==5 and all(y[0]-x[0]==60 for x,y in zip(minute,minute[1:])) and any(x[3]<=high and x[2]>=low for x in minute[:-1]) and (minute[-1][4]-minute[-1][1])*d>0 and (minute[-1][4]-edge)*d>0
            if not (m5 or m1):continue
            lv["quality_score"]+=20
            if lv["quality_score"]<84:continue
            sl=extreme-d*.10*unit;risk=(close-sl)*d
            if risk<=0 or risk>4*unit:continue
            targets=sorted({p for k in ("M15","M30","H1") for _,p in pivots(rows[k],opposite) if (p-close)*d>0},key=lambda p:(p-close)*d)
            if not targets:continue
            tp1=targets[0]
            if (tp1-close)*d/risk<1.5:continue
            tp2=next((p for p in targets[1:] if (p-tp1)*d>=.1*unit),None)
            if tp2 is None:continue
            if min(sl,tp1,tp2)<=0:continue
            side="BUY" if d==1 else "SELL"
            lv.update(entry=close,sl=sl,tp1=tp1,tp2=tp2,rr_tp1=round((tp1-close)*d/risk,2),
                      rr_tp2=round((tp2-close)*d/risk,2),retest_time=final[0],entry_tf="M1" if m1 else "M5")
            result["pro_signal"]=side
            if result["news"]["status"]=="BLOCKED":return wait("News blackout · "+result["news"]["reason"])
            # Unknown calendar: technical candidate remains visible for research
            # but live AI approval is blocked by the caller.
            result.update(candidate=side,reason="ICT V6 · "+str(lv["quality_score"])+"/100 · Sweep → MSS → FVG first retest · "+lv["entry_tf"]+" · "+lv["kill_zone"]+" · News "+result["news"]["status"])
            return result
    return wait("Sweep / MSS / displacement / first FVG retest or liquidity target pending")


def _base_chart_context(rows,seconds=None):
    """Visual-only context for the selected chart timeframe. Never issues orders
    or masquerades as the multi-timeframe V5 entry signal."""
    a=rows[-LOOKBACK:]
    if len(a)<10:return {}
    lv={};high=pivots(a,2);low=pivots(a,3);rng=dealing_range(a)
    if high:lv.update(buy_liquidity=high[-1][1],buy_liquidity_time=a[high[-1][0]][0])
    if low:lv.update(sell_liquidity=low[-1][1],sell_liquidity_time=a[low[-1][0]][0])
    if rng:lv.update(equilibrium=rng[2],range_low=rng[0],range_high=rng[1])
    direction=bias(a);lv["structure"]="BUY" if direction==1 else "SELL" if direction==-1 else "WAIT"
    gaps=[]
    for j in range(1,len(a)-1):
        first,mid,third=a[j-1:j+2]
        if seconds and seconds<86400 and (mid[0]-first[0]!=seconds or third[0]-mid[0]!=seconds):continue
        for d in (1,-1):
            lo,hi=(first[2],third[3]) if d==1 else (third[2],first[3])
            if hi<=lo or (mid[4]-mid[1])*d<=0:continue
            # Fully mitigated gaps are not shown as active.
            if any((x[3]<=lo if d==1 else x[2]>=hi) for x in a[j+2:]):continue
            gaps.append((j,d,lo,hi))
    for d,label in ((1,"bull"),(-1,"bear")):
        chosen=next((g for g in reversed(gaps) if g[1]==d),None)
        if not chosen:continue
        j,_,lo,hi=chosen
        lv.update({label+"_fvg_low":lo,label+"_fvg_high":hi,label+"_fvg_time":a[j+1][0]})
        ob=next((x for x in reversed(a[max(0,j-6):j]) if (x[4]-x[1])*d<0),None)
        if ob and not any((x[4]<ob[3] if d==1 else x[4]>ob[2]) for x in a[j:]):
            lv.update({label+"_ob_low":ob[3],label+"_ob_high":ob[2],label+"_ob_time":ob[0]})
    return lv


def chart_context(rows,seconds=None,frame=None,daily=None,weekly=None,intraday=None):
    a=rows[-800:];lv=_base_chart_context(a,seconds)
    if len(a)<10:return lv
    unit=atr(a);last=a[-1][0]+(seconds or 0)
    lv.update(frame=frame,kill_zone=kill_zone(last-1))
    if daily:lv.update(pdh=daily[-1][2],pdl=daily[-1][3])
    if weekly:lv.update(pwh=weekly[-1][2],pwl=weekly[-1][3])
    ny=ZoneInfo("America/New_York");groups={}
    for b in (intraday or (a if seconds==900 else []))[-500:]:
        t=datetime.fromtimestamp(b[0],ny)
        if t.hour>=20:groups.setdefault(t.date(),[]).append(b)
    for rr in groups.values():
        rr=sorted(rr,key=lambda b:b[0]);first=datetime.fromtimestamp(rr[0][0],ny)
        if len(rr)==16 and first.hour==20 and first.minute==0 and all(y[0]-x[0]==900 for x,y in zip(rr,rr[1:])) and rr[-1][0]+900<=last:
            lv.update(asian_high=max(b[2] for b in rr),asian_low=min(b[3] for b in rr),asian_end=rr[-1][0]+900)
    if unit<=0:return lv
    liq=[]
    for field,label in ((2,"BSL"),(3,"SSL")):
        ps=pivots(a,field)[-12:]
        def add(i,p,k):
            hit=next((x[0] for x in a[i+3:] if (x[field]>p if field==2 else x[field]<p)),None)
            liq.append({"kind":k,"price":p,"time":a[i+2][0],"end":hit,"status":"SWEPT" if hit is not None else "ACTIVE"})
        for i,p in ps:add(i,p,label)
        for (i,p),(j,q) in zip(ps,ps[1:]):
            if j-i>=4 and abs(p-q)<=.15*unit:add(j,max(p,q) if field==2 else min(p,q),"EQH" if field==2 else "EQL")
    lv["liquidity"]=sorted(liq,key=lambda z:z["time"])[-20:]
    gaps=[]
    for j in range(15,len(a)-1):
        first,mid,third=a[j-1:j+2]
        if seconds and seconds<86400 and (mid[0]-first[0]!=seconds or third[0]-mid[0]!=seconds):continue
        u=atr(a[j-15:j+1])
        if not u:continue
        for side in (1,-1):
            lo,hi=(first[2],third[3]) if side==1 else (third[2],first[3])
            if hi-lo<.1*u or (mid[4]-mid[1])*side<.4*u:continue
            z={"kind":"FVG","side":"BUY" if side==1 else "SELL","low":lo,"high":hi,"mid":(lo+hi)/2,"time":third[0],"status":"FRESH"}
            broken=flip=invalid=None
            for k in range(j+2,len(a)):
                x=a[k]
                if broken is None:
                    if (x[4]-(lo if side==1 else hi))*side<0:broken=k;z.update(status="INVALID",end=x[0]);continue
                    if x[3]<=hi and x[2]>=lo and z["status"]!="FILLED":
                        z["status"]="PARTIAL"
                        if (x[3]<=lo if side==1 else x[2]>=hi):z.update(status="FILLED",end=x[0])
                else:
                    if (x[4]-(hi if side==1 else lo))*side>0:invalid=k;break
                    if flip is None and x[3]<=hi and x[2]>=lo and (x[4]-(lo if side==1 else hi))*side<0 and (x[4]-x[1])*side<0:flip=k
            gaps.append(z)
            if flip is not None:gaps.append({"kind":"IFVG","side":"SELL" if side==1 else "BUY","low":lo,"high":hi,"mid":(lo+hi)/2,"time":a[flip][0],"status":"INVALID" if invalid is not None else "ACTIVE","end":a[invalid][0] if invalid is not None else None})
    lv["gaps"]=[z for z in gaps if z["status"] in ("FRESH","PARTIAL","ACTIVE")][-12:]+[z for z in gaps if z["status"] in ("FILLED","INVALID")][-8:]
    from pro_strategy_engine import ob_zones
    blocks=[]
    for z in ob_zones(a,frame or "ICT",800):
        status=z["status"];side=z["side"];common={"low":z["low"],"high":z["high"]}
        if status=="BREAKER":
            blocks.append(dict(common,kind="OB",side=side,time=z["bos_time"],status="INVALID",end=z.get("invalid_time")))
            blocks.append(dict(common,kind="BREAKER",side="SELL" if side=="BUY" else "BUY",time=z["breaker_time"],status="ACTIVE"))
        else:blocks.append(dict(common,kind="MITIGATION" if status=="MITIGATED" else "OB",side=side,time=z.get("touch_time",z["bos_time"]) if status=="MITIGATED" else z["bos_time"],status=status,end=z.get("invalid_time")))
    lv["blocks"]=[z for z in blocks if z["status"]!="INVALID"][-10:]+[z for z in blocks if z["status"]=="INVALID"][-6:]
    structure=[];sweeps=[];trend=0
    for j in range(max(16,len(a)-100),len(a)):
        prev=a[max(0,j-90):j];x=a[j];u=atr(prev)
        if not u:continue
        for side,field in ((1,2),(-1,3)):
            ps=pivots(prev,field)
            if not ps:continue
            k,p=ps[-1];idx=j-len(prev)+k
            if (x[4]-p)*side>.08*u and (x[4]-x[1])*side>=.6*u and not any((b[4]-p)*side>0 for b in a[idx+3:j]):
                structure.append({"kind":"MSS/CHoCH" if trend and trend!=side else "BOS","price":p,"time":a[idx][0],"end":x[0]});trend=side
            if (x[field]-p)*side>.08*u and (x[4]-p)*side<0:sweeps.append({"price":p,"time":x[0],"side":"SELL" if side==1 else "BUY"})
    lv["structure_events"]=structure[-8:];lv["sweeps"]=sweeps[-8:]
    hs=pivots(a,2);ls=pivots(a,3)
    if hs and ls and dealing_range(a):
        origin,end=(ls[-1][1],hs[-1][1]) if hs[-1][0]>ls[-1][0] else (hs[-1][1],ls[-1][1])
        lv.update(ote_range(origin,end),ote_time=a[max(hs[-1][0],ls[-1][0])+2][0],ote_side="BUY" if end>origin else "SELL")
    sessions=[];cur=None
    if seconds and seconds<=3600:
        for x in a[-180:]:
            name=kill_zone(x[0])
            if cur and (name!=cur["name"] or x[0]-cur["end"]>seconds):sessions.append(cur);cur=None
            if name=="OUTSIDE":continue
            if cur is None:cur={"name":name,"time":x[0],"end":x[0],"low":x[3],"high":x[2]}
            else:cur.update(end=x[0],low=min(cur["low"],x[3]),high=max(cur["high"],x[2]))
        if cur:sessions.append(cur)
    lv["sessions"]=sessions[-6:]
    return lv
