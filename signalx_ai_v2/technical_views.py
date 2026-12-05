"""Independent Technical Views v2.2 web port. No AI or order execution."""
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

def targets(direction,price,levels,pivot):
    vals=[x for x in levels if abs(x-pivot)>1e-9 and (x>price if direction==1 else x<price)]
    return (vals+[None,None])[:2]

def next_level(anchor,d,up,points,fallback):
    good=[p for p in points if (p>=anchor+d if up else p<=anchor-d)]
    if good:return min(good) if up else max(good)
    if fallback>=anchor+d if up else fallback<=anchor-d:return fallback
    return anchor+(1 if up else -1)*d*1.5

def trend(rows):
    if len(rows)<50:return 0
    return 1 if rows[-1][4]>=sum(b[4] for b in rows[-50:])/50 else -1

def build_views(tf,ends):
    """Replay confirmed M30 reports and optional M5 entry confirmation; display only."""
    rows=tf.get("M30",[]);base=tf.get("M5",[])
    if len(rows)<50 or not base:return None
    ind=indicators(rows);entry_ind=indicators(base)
    highs=deque(maxlen=120);lows=deque(maxlen=120)
    reports=[];state=None;last_report_idx=-1;last_entry_idx=-1
    stage=0;setup_side=0;setup_bar=-1;reject_bar=-1;trigger=None;extreme=None;trade=None;events=[]
    # Pine report refresh on new analysis close unless crossing or an entry is pending.
    # Two deterministic replays: normal report and optional M5 confirmation.
    def replay(enabled):
        highs.clear();lows.clear();report=None;stage=0;setup_side=0;setup_bar=-1;reject_bar=-1;trigger=None;extreme=None;trade=None;events=[];snapshots=[]
        mi=-1
        def analysis(i):
            nonlocal report,stage,setup_side,setup_bar,mi
            v=ind[i];b=rows[i];ac=b[4];atr=v["atr"]
            if i>=6:
                j=i-3
                if all(rows[j][2]>rows[k][2] for k in range(j-3,j+4) if k!=j):highs.append(rows[j][2])
                if all(rows[j][3]<rows[k][3] for k in range(j-3,j+4) if k!=j):lows.append(rows[j][3])
            if v["ma50"] is None or atr is None or atr<=0 or v["rsi"] is None:return
            score=sum(1 if cond else -1 for cond in (ac>=v["ma50"],v["ma20"]>=v["ma50"],v["macd"]>=0,v["rsi"]>=50))
            preferred=(1 if ac>=v["ma50"] else -1) if score==0 else (1 if score>0 else -1)
            buf=atr*.05
            crossed=report is not None and (ac<report["pivot"]-buf if report["active"]==1 else ac>report["pivot"]+buf)
            exhausted=report is not None and (ac>=report["r3"] or ac<=report["s3"])
            if report is None or exhausted or (not crossed and stage==0):
                stage=0;d=max(atr*.65,1e-8);hi=max(q[2] for q in rows[max(0,i-119):i+1]);lo=min(q[3] for q in rows[max(0,i-119):i+1])
                r1=next_level(ac,d,True,highs,hi);r2=next_level(r1,d,True,highs,hi);r3=next_level(r2,d,True,highs,hi)
                s1=next_level(ac,d,False,lows,lo);s2=next_level(s1,d,False,lows,lo);s3=next_level(s2,d,False,lows,lo)
                pivot=s1 if preferred==1 else r1
                report={"r1":r1,"r2":r2,"r3":r3,"s1":s1,"s2":s2,"s3":s3,"pivot":pivot,"reference":ac,"preferred":preferred,"active":1 if ac>pivot+buf else -1 if ac<pivot-buf else preferred,"report_time":b[0],"confirmed_at":b[0]+1800}
            else:
                active=1 if ac>report["pivot"]+buf else -1 if ac<report["pivot"]-buf else report["active"]
                if active!=report["active"]:
                    report["active"]=active
                    if enabled and trade is None:stage=1;setup_side=active;setup_bar=mi
            report.update(indicators=v,close=ac,analysis_close=b[0]+1800)
            snapshots.append(dict(report))
        # Process analysis closes in order relative to each closed M5 candle.
        j=0
        for k,b in enumerate(base):
            mi=k;end=b[0]+300
            while j<len(rows) and rows[j][0]+1800<=end:analysis(j);j+=1
            if not enabled or report is None or entry_ind[k]["atr"] is None:continue
            p=report["pivot"];tol=report["indicators"]["atr"]*.15;side=report["active"];o,h,l,c=b[1:]
            if stage and (k-setup_bar>24 or side!=setup_side or (c<p-tol if setup_side==1 else c>p+tol)):stage=0
            span=max(h-l,1e-8)
            bull=p-2*tol<=l<=p+tol and c>p and c>o and (min(o,c)-l)/span>=.2
            bear=p-tol<=h<=p+2*tol and c<p and c<o and (h-max(o,c))/span>=.2
            entered=False
            if stage<=1 and trade is None:
                d=setup_side if stage==1 else side
                if (d==1 and bull) or (d==-1 and bear):
                    if stage==0:setup_bar=k
                    stage=2;setup_side=d;reject_bar=k;trigger=h if d==1 else l;extreme=l if d==1 else h
            if stage==2 and trade is None and k>reject_bar and (c>trigger if setup_side==1 else c<trigger):
                d=setup_side;t1,t2=targets(d,c,[report["r1"],report["r2"],report["r3"]] if d==1 else [report["s1"],report["s2"],report["s3"]],p)
                if t1 is not None:
                    atr=entry_ind[k]["atr"]
                    stop=min(extreme,p)-atr*.2 if d==1 else max(extreme,p)+atr*.2
                    trade={"side":d,"time":b[0],"entry":c,"sl":stop,"tp1":t1,"tp2":t2,"hit_first":False}
                    events.append({"kind":"BUY" if d==1 else "SELL",**trade});entered=True
                stage=0
            if trade is not None and not entered:
                d=trade["side"]
                if l<=trade["sl"] if d==1 else h>=trade["sl"]:
                    events.append({"kind":"SL HIT","time":b[0],"side":d});trade=None
                else:
                    if not trade["hit_first"] and (h>=trade["tp1"] if d==1 else l<=trade["tp1"]):
                        events.append({"kind":"TP1 HIT","time":b[0],"side":d});trade["hit_first"]=True
                        if trade["tp2"] is None:trade=None
                    if trade and trade["tp2"] is not None and (h>=trade["tp2"] if d==1 else l<=trade["tp2"]):
                        events.append({"kind":"TP2 HIT","time":b[0],"side":d});trade=None
        while j<len(rows):analysis(j);j+=1
        if report is None:return None
        r=report;pref=r["preferred"];p=r["pivot"];res=[r[k] for k in ("r1","r2","r3")];sup=[r[k] for k in ("s1","s2","s3")]
        r["preferred_targets"]=targets(pref,r["reference"],res if pref==1 else sup,p)
        r["alternative_targets"]=targets(-pref,p,sup if pref==1 else res,p)
        r["active_targets"]=r["preferred_targets"] if r["active"]==pref else r["alternative_targets"]
        r["short_trend"]=trend(tf.get("H4",[]));r["medium_trend"]=trend(tf.get("D1",[]))
        r["stage"]=stage;r["trade"]=trade;r["events"]=events[-60:]
        return r
    report=replay(False);optional=replay(True)
    if report is None:return None
    # Forward-fill analysis indicators only after the corresponding M30 bar closes.
    ends30=[b[0]+1800 for b in rows]
    def aligned(bars,period):
        result=[]
        for b in bars:
            k=bisect_right(ends30,b[0]+period)-1
            if k>=0:result.append({**ind[k],"time":b[0]})
        return result
    return {"report":report,"optional":optional,"charts":{"M30":{"bars":rows[-400:],"indicators":ind[-400:]},"M5":{"bars":base[-400:],"indicators":aligned(base[-400:],300)}},"close":ends.get("M30"),"entry_close":ends.get("M5")}
