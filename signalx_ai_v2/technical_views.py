"""Technical Views V3: closed-bar scenarios and paper-only candidates."""
import math
from collections import deque
from bisect import bisect_right

def indicators(rows):
    closes=[];out=[];atr=None;gain=None;loss=None;fast=None;slow=None;sig=None;rsis=[];trs=[];ups=[];downs=[]
    for i,b in enumerate(rows):
        p=b[4];closes.append(p)
        fast=p if fast is None else fast+(p-fast)*2/13
        slow=p if slow is None else slow+(p-slow)*2/27
        mac=fast-slow;sig=mac if sig is None else sig+(mac-sig)*2/10
        tr=max(b[2]-b[3],abs(b[2]-rows[i-1][4]),abs(b[3]-rows[i-1][4])) if i else b[2]-b[3]
        trs.append(tr)
        if len(trs)==14:atr=sum(trs)/14
        elif atr is not None:atr=(13*atr+tr)/14
        if i:
            d=p-rows[i-1][4];u=max(d,0);v=max(-d,0);ups.append(u);downs.append(v)
            if len(ups)==14:gain=sum(ups)/14;loss=sum(downs)/14
            elif gain is not None:gain=(13*gain+u)/14;loss=(13*loss+v)/14
        rsi=None if gain is None else (100*gain/(gain+loss) if gain+loss else 50)
        if rsi is not None:rsis.append(rsi)
        ma20=sum(closes[-20:])/20 if i>=19 else None
        ma50=sum(closes[-50:])/50 if i>=49 else None
        sd=(sum((x-ma20)**2 for x in closes[-20:])/20)**.5 if ma20 is not None else None
        out.append({"time":b[0],"ma20":ma20,"ma50":ma50,"atr":atr,"rsi":rsi,"rsi_sma":sum(rsis[-9:])/9 if len(rsis)>=9 else None,"macd":mac,"macd_signal":sig,
                    "bb_upper":ma20+2*sd if sd is not None else None,"bb_lower":ma20-2*sd if sd is not None else None})
    return out

VERSION="smart-technical-views-v3"
FRAMES={"M5":300,"M15":900,"M30":1800,"H1":3600,"H4":14400,"D1":90000}

def closed_rows(tf,ts):
    return {f:[b for b in tf.get(f,[]) if b[0]+sec<=ts][-2000:] for f,sec in FRAMES.items()}

def indicators_v3(rows):
    out=indicators(rows);ema=None;pos=neg=0;dx=[];adx=None
    for i,(b,x) in enumerate(zip(rows,out)):
        if i==199:ema=sum(y[4] for y in rows[:200])/200
        elif ema is not None:ema+=(b[4]-ema)*2/201
        x.update(ema200=ema,macd_hist=x["macd"]-x["macd_signal"],adx=None)
        if i:
            a=rows[i-1];u=b[2]-a[2];v=a[3]-b[3];p=u if u>v and u>0 else 0;n=v if v>u and v>0 else 0
            if i<=14:pos+=p;neg+=n
            else:pos+=p-pos/14;neg+=n-neg/14
            if i>=14:
                dx.append(100*abs(pos-neg)/(pos+neg) if pos+neg else 0)
                if len(dx)==14:adx=sum(dx)/14
                elif adx is not None:adx+=(dx[-1]-adx)/14
                x["adx"]=adx
    return out

def trend(rows):
    if len(rows)<50:return 0
    c=rows[-1][4];avg=sum(b[4] for b in rows[-50:])/50
    return 1 if c>avg else -1 if c<avg else 0

def clusters(points,at):
    groups=[]
    for p,t in sorted(points):
        if groups and abs(p-groups[-1]["price"])<=.3*at:
            g=groups[-1];g["points"].append(p);g["price"]=sum(g["points"])/len(g["points"])
        else:groups.append({"price":p,"points":[p]})
    return groups

def make_report(rows):
    if len(rows)<50:return None
    ind=indicators_v3(rows);highs=[];lows=[];report=None
    for i,b in enumerate(rows):
        if i>=6:
            k=i-3
            for field,pool in ((2,highs),(3,lows)):
                p=rows[k][field]
                if all((p>rows[z][field] if field==2 else p<rows[z][field]) for z in range(k-3,k+4) if z!=k):pool.append((p,b[0]))
        x=ind[i];at=x["atr"];c=b[4]
        if x["ma50"] is None or at is None or at<=0:continue
        highs=[q for q in highs if q[1]>=b[0]-1800*120];lows=[q for q in lows if q[1]>=b[0]-1800*120]
        if report is None or c>=report["r3"] or c<=report["s3"] or (i-report["index"]>=48 and b[0]-report["scenario_time"]>=6*1800):
            score=sum(1 if cond else -1 for cond in (c>x["ma50"],x["ma20"]>x["ma50"],x["macd"]>0,x["rsi"]>50))
            pref=1 if score>0 else -1 if score<0 else (1 if c>x["ma50"] else -1)
            def levels(pool,side):
                groups=sorted([g for g in clusters(pool,at) if (g["price"]-c)*side>=.25*at],key=lambda g:(g["price"]-c)*side)
                vals=[];kinds=[];counts=[]
                for g in groups:
                    if vals and (g["price"]-vals[-1])*side<.35*at:continue
                    vals.append(g["price"]);kinds.append("SWING");counts.append(len(g["points"]))
                    if len(vals)==3:break
                while len(vals)<3:
                    vals.append((vals[-1] if vals else c)+side*.9*at);kinds.append("ATR_PROJECTION");counts.append(0)
                return vals,kinds,counts
            rr,rk,rc=levels(highs,1);ss,sk,sc=levels(lows,-1)
            p=ss[0] if pref==1 else rr[0]
            kinds={**{f"r{n+1}":rk[n] for n in range(3)},**{f"s{n+1}":sk[n] for n in range(3)}}
            kinds["pivot"]=sk[0] if pref==1 else rk[0]
            report={"index":i,"reference":c,"pivot":p,"pivot_low":p-.15*at,"pivot_high":p+.15*at,"pivot_touches":sc[0] if pref==1 else rc[0],"level_kinds":kinds,
                    **{f"r{n+1}":rr[n] for n in range(3)},**{f"s{n+1}":ss[n] for n in range(3)},"preferred":pref,"active":pref,"report_time":b[0],"confirmed_at":b[0]+1800,"scenario_time":b[0]+1800,"scenario":"PREFERRED"}
        else:
            current=1 if c>report["pivot_high"] else -1 if c<report["pivot_low"] else 0
            if current and current!=report["active"]:
                if (c-b[1])*current>=.5*at:report.update(active=current,scenario_time=b[0]+1800,scenario="PREFERRED" if current==report["preferred"] else "ALTERNATIVE")
                else:report["active"]=0
        report.update(close=c,indicators=x,analysis_close=b[0]+1800)
    if report is None:return None
    r=report
    def targets(side,price,real=False):
        vals=[r[k] for k in ("r1","r2","r3","s1","s2","s3") if (r[k]-price)*side>0 and abs(r[k]-r["pivot"])>1e-9 and (not real or r["level_kinds"][k]=="SWING")]
        return sorted(set(vals),key=lambda p:(p-price)*side)
    r.update(preferred_targets=targets(r["preferred"],r["pivot"]),alternative_targets=targets(-r["preferred"],r["pivot"]),active_targets=targets(r["active"],r["close"]) if r["active"] else [],real_targets=targets(r["active"],r["close"],True) if r["active"] else [])
    return r

def first_retest(base,r):
    d=r["active"];p=r["pivot"];lo=r["pivot_low"];hi=r["pivot_high"];known=r["scenario_time"]
    if not d or not base or known<base[0][0]:return None
    bars=[b for b in base if b[0]>=known]
    if not bars or bars[0][0]!=known or any(y[0]-x[0]!=300 for x,y in zip(bars,bars[1:])):return None
    k=next((i for i,b in enumerate(bars) if b[3]<=hi and b[2]>=lo),None)
    if k is None or any((b[4]-(lo if d==1 else hi))*d<0 for b in bars):return None
    touch=bars[k];span=touch[2]-touch[3]
    if span<=0 or (touch[4]-p)*d<=0 or (touch[4]-touch[1])*d<=0:return None
    wick=min(touch[1],touch[4])-touch[3] if d==1 else touch[2]-max(touch[1],touch[4])
    if wick<.2*span:return None
    trigger=touch[2] if d==1 else touch[3]
    i=next((i for i in range(k+1,min(len(bars),k+7)) if (bars[i][4]-trigger)*d>0 and (bars[i][4]-bars[i][1])*d>0),None)
    if i!=len(bars)-1:return None
    return {"time":touch[0],"extreme":min(x[3] for x in bars[k:]) if d==1 else max(x[2] for x in bars[k:])}

def evaluate_views(tf):
    raw={"signal":"WAIT","reason":"Technical Views V3: M5/M15/M30/H1/H4/D1 tarix kerak","checks":{}}
    lv={};base=tf.get("M5",[])
    if not base:return raw,lv,[]
    from pro_strategy_engine import candles
    ts=base[-1][0]+300;data=closed_rows(tf,ts);m5=data["M5"];out=candles(m5,2000)
    if any(len(data[f])<(220 if f in ("H1","H4") else 50 if f=="D1" else 60) for f in FRAMES):return raw,lv,out
    if any(ts-(data[f][-1][0]+sec)>=sec for f,sec in FRAMES.items() if f!="D1") or ts-data["D1"][-1][0]>4*86400:
        raw["reason"]="Technical Views V3: timeframe eskirgan";return raw,lv,out
    r=make_report(data["M30"])
    if not r:return raw,lv,out
    d=r["active"]
    lv.update({k:r[k] for k in ("pivot","pivot_low","pivot_high","r1","r2","r3","s1","s2","s3","scenario","scenario_time","report_time","level_kinds","pivot_touches")})
    lv.update(preferred="BUY" if r["preferred"]==1 else "SELL",active="BUY" if d==1 else "SELL" if d==-1 else "WAIT",quality_score=0)
    if not d:raw["reason"]="Technical Views V3: pivot no-trade zone";return raw,lv,out
    htf=all(trend(data[f])==d and (data[f][-1][4]-indicators_v3(data[f])[-1]["ema200"])*d>0 for f in ("H1","H4"))
    day=trend(data["D1"]);mid=trend(data["M15"]);x=indicators_v3(m5)[-1];at=x["atr"];m=r["indicators"]
    rsi=52<=x["rsi"]<=70 if d==1 else 30<=x["rsi"]<=48
    macd=x["macd_hist"]*d>0
    momentum=m["adx"] is not None and m["adx"]>=20 and at is not None and at>0
    retest=first_retest(m5,r);real=r["level_kinds"]["pivot"]=="SWING";close=m5[-1][4]
    targets=sorted(set(r[k] for k in ("r1","r2","r3","s1","s2","s3") if r["level_kinds"][k]=="SWING" and (r[k]-close)*d>0 and r[k]!=r["pivot"]),key=lambda p:(p-close)*d)
    score=20*htf+20*real+15*(mid==d)+10*rsi+10*macd+15*bool(retest)+5*momentum+5*(len(targets)>=2)
    lv.update(quality_score=score,rsi=x["rsi"],macd_hist=x["macd_hist"],adx=m["adx"],direction="BUY" if d==1 else "SELL")
    raw["checks"]={"htf":htf,"daily":day==d,"pivot_real":real,"m15":mid==d,"rsi":rsi,"macd":macd,"retest":bool(retest),"atr_adx":momentum,"real_targets":len(targets)>=2}
    raw["reason"]=f"Technical Views V3 · {r['scenario']} · {score}/100 · retest/filtr tasdig‘i kutilmoqda"
    if not (htf and day==d and real and retest and momentum and rsi and len(targets)>=2 and score>=84):return raw,lv,out
    sl=(min(retest["extreme"],r["pivot_low"]) if d==1 else max(retest["extreme"],r["pivot_high"]))-.2*at*d
    risk=(close-sl)*d
    if not (.5*at<=risk<=4*at and (targets[0]-close)*d>=.75*risk and (targets[1]-close)*d>=risk):raw["reason"]="Technical Views V3: SL yoki target masofasi mos emas";return raw,lv,out
    lv.update(retest_time=retest["time"],tp3=targets[2] if len(targets)>2 else None)
    raw.update(signal="BUY" if d==1 else "SELL",entry=close,stop_loss=sl,take_profit=targets[:2],reason=f"Technical Views V3 · {r['scenario']} · {score}/100 · AI tasdig‘i kutilmoqda")
    return raw,lv,out

def chart_context(rows,frame):
    rows=rows[-400:]
    from pro_strategy_engine import snr_chart_context
    return {"bars":rows,"indicators":indicators_v3(rows),"zones":snr_chart_context(rows,frame)["zones"] if rows else []}

def build_views(tf,ends):
    base=tf.get("M5",[])
    if not base:return None
    ts=base[-1][0]+300;data=closed_rows(tf,ts);r=make_report(data["M30"])
    if not r:return None
    r.update(short_trend=trend(data["H4"]),medium_trend=trend(data["D1"]),h1_trend=trend(data["H1"]),trade=None,stage=0,events=[])
    return {"version":VERSION,"report":r,"optional":dict(r),"charts":{f:chart_context(data[f],f) for f in ("M30","M5")},"close":r["analysis_close"],"entry_close":ts}
