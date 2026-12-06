"""Read-only technical candidate walk-forward comparison. No AI replay or orders."""
from bisect import bisect_right
from collections import defaultdict
from datetime import datetime, timezone
import math

MODES=("strict","continuation","reversal")
MAX_EVALUATIONS=900
MIN_TEST_TRADES=30

def direction_gate(mode, rows, fs, entry, context):
    near,far=(fs[k]["trend"] for k in context)
    local=fs[entry]["trend"]
    if mode=="strict":return None
    if local not in ("BUY","SELL"):return "WAIT"
    if mode=="continuation":
        # Allow a shorter-term continuation against a slower trend, but
        # require BOTH local momentum and the nearer higher timeframe.
        return local if local==near else "WAIT"
    # Countertrend is distinct from continuation: require a recent closed,
    # displaced structure break and continued acceptance beyond the level.
    if near not in ("BUY","SELL") or local==near:return "WAIT"
    atr=fs[entry]["atr"]
    if atr<=0 or len(rows)<30:return "WAIT"
    d=1 if local=="BUY" else -1
    for j in range(len(rows)-2,max(12,len(rows)-13),-1):
        b=rows[j];prior=rows[j-12:j]
        level=max(x[2] for x in prior) if d==1 else min(x[3] for x in prior)
        if (b[4]-level)*d>.1*atr and (b[4]-b[1])*d>=.6*atr:
            if (rows[-1][4]-level)*d>0 and not any((q[4]-level)*d<-.2*atr for q in rows[j+1:]):
                return local
    return "WAIT"

def score(trades):
    vals=[t["r"] for t in trades];equity=peak=dd=0.0
    for r in vals:
        equity+=r;peak=max(peak,equity);dd=max(dd,peak-equity)
    gains=sum(x for x in vals if x>0);losses=-sum(x for x in vals if x<0)
    return {"trades":len(vals),"wins":sum(x>0 for x in vals),
            "win_rate":round(100*sum(x>0 for x in vals)/len(vals),2) if vals else None,
            "net_r":round(sum(vals),3),"expectancy":round(sum(vals)/len(vals),4) if vals else None,
            "profit_factor":round(gains/losses,3) if losses else None,"max_dd_r":round(dd,3)}

def simulate(signals,base,symbol,start,end):
    """Match the existing paper executor's next-M5-close, ATR stop, 1.5R target.
    Independent per-strategy results, 3 entries/day, conservative same-bar SL.
    No cross-split positions or lookahead. Unresolved trades excluded and counted.
    """
    if not base:return {**score([]),"open":0,"gap_skips":0,"signals":len(signals)}
    closes=[b[0]+300 for b in base];trades=[];next_free=start;daily=defaultdict(int);open_count=0;gaps=0
    for ts,side,atr in signals:
        if ts<start or ts>=end or ts<next_free:continue
        i=bisect_right(closes,ts)
        if i>=len(base) or closes[i]>=end:continue
        if closes[i]-ts>900:gaps+=1;continue
        day=datetime.fromtimestamp(closes[i],timezone.utc).date().isoformat()
        if daily[day]>=3:continue
        daily[day]+=1
        price=base[i][4];d=1 if side=="BUY" else -1
        risk=max(atr*1.5,.5 if symbol=="XAU/USD" else price*.001)
        if risk<=0:continue
        sl=price-d*risk;tp=price+d*risk*1.5
        cost_est=.30 if symbol=="XAU/USD" else (2*price+risk)*.001
        resolved=False;prev=base[i][0]
        for k in range(i+1,len(base)):
            b=base[k]
            if b[0]+300>=end:break
            if b[0]-prev!=300:
                # Execution gaps do not have known intra-gap extremes.
                # Conservatively charge a stop or worse adverse opening gap.
                exit_price=min(b[1],sl) if d==1 else max(b[1],sl)
                gaps+=1
            else:
                stop=b[3]<=sl if d==1 else b[2]>=sl
                target=b[2]>=tp if d==1 else b[3]<=tp
                if not stop and not target:prev=b[0];continue
                exit_price=(min(b[1],sl) if d==1 else max(b[1],sl)) if stop else tp
            cost=.30 if symbol=="XAU/USD" else (price+exit_price)*.001
            trades.append({"r":((exit_price-price)*d-cost)/(risk+cost_est)})
            next_free=b[0]+300;resolved=True;break
        if not resolved:
            open_count+=1;break
    return {**score(trades),"open":open_count,"gap_skips":gaps,"signals":len(signals)}

def run_research(symbol,tf,configured,periods,context_fn,feature_fn,strategy_fn):
    base=tf.get("M5",[])
    if len(base)<300:return {"status":"insufficient","reason":"M5 history < 300","symbol":symbol}
    # All sources consist solely of already-closed bars. For daily/weekly
    # contexts add one extra hour conservatively for timezone/DST uncertainty.
    # Monthly is omitted, since fixed seconds cannot represent months.
    ordered={k:sorted({b[0]:b for b in rows}.values(),key=lambda b:b[0]) for k,rows in tf.items() if k in periods and k!="MN1" and rows}
    ends={k:[b[0]+periods[k]+(3600 if periods[k]>=86400 else 0) for b in rows] for k,rows in ordered.items()}
    start=base[0][0]+300;finish=base[-1][0]+300;split=int(start+(finish-start)*.6)
    groups=defaultdict(list)
    for key,frame in configured.items():groups[frame].append(key)
    output=[]
    for frame,keys in groups.items():
        context=tuple(context_fn(frame));needed=set((frame,*context))
        if not needed.issubset(ordered):
            output.extend({"strategy":k,"timeframe":frame,"status":"insufficient","reason":"Timeframe / higher-timeframe history missing"} for k in keys);continue
        rows=ordered[frame]
        minimum=200 if "technical" in keys else 24
        # Use the last 900 eligible signal evaluations. Train/test splits are
        # chronological and common across variants for each tested timeframe.
        indices=[i for i,t in enumerate(ends[frame]) if i>=minimum-1 and start<=t<finish][-MAX_EVALUATIONS:]
        if not indices:
            output.extend({"strategy":k,"timeframe":frame,"status":"insufficient","reason":"Warmup history missing"} for k in keys);continue
        eval_start=ends[frame][indices[0]]
        boundary=max(split,int(eval_start+(finish-eval_start)*.6))
        signals={k:{m:[] for m in MODES} for k in keys};count=0
        for i in indices:
            t=ends[frame][i];local={}
            for f in needed:
                n=bisect_right(ends[f],t)
                if n<24:break
                local[f]=ordered[f][max(0,n-400):n]
            if len(local)!=len(needed):continue
            fs={k:feature_fn(v) for k,v in local.items()};count+=1
            gates={m:direction_gate(m,local[frame],fs,frame,context) for m in MODES}
            cache={}
            for m,gate in gates.items():
                if gate=="WAIT":continue
                actual=gate if gate is not None else fs[context[0]]["trend"] if fs[context[0]]["trend"]==fs[context[1]]["trend"] else "WAIT"
                if actual=="WAIT":continue
                if actual not in cache:cache[actual]=strategy_fn(local,fs,frame,context,research_trend=actual)
                result=cache[actual]
                for k in keys:
                    v=result[k]
                    if v["candidate"] in ("BUY","SELL"):
                        signals[k][m].append((t,v["candidate"],fs[frame]["atr"]))
        for key in keys:
            if count<30:
                output.append({"strategy":key,"timeframe":frame,"status":"insufficient","reason":"Fewer than 30 eligible closed bars","evaluations":count});continue
            modes={}
            for m in MODES:
                seq=signals[key][m]
                modes[m]={"train":simulate([x for x in seq if x[0]<boundary],base,symbol,eval_start,boundary),
                          "test":simulate([x for x in seq if x[0]>=boundary],base,symbol,boundary,finish+1)}
            baseline=modes["strict"]["test"];qualified=[]
            for m in ("continuation","reversal"):
                q=modes[m]["test"];tr=modes[m]["train"]
                if q["trades"]>=MIN_TEST_TRADES and tr["trades"]>=MIN_TEST_TRADES and q["net_r"]>0 and tr["net_r"]>0 and (q["profit_factor"] or 0)>=1.2 and q["max_dd_r"]<=5 and baseline["expectancy"] is not None and q["expectancy"]>baseline["expectancy"]:
                    qualified.append(m)
            output.append({"strategy":key,"timeframe":frame,"status":"tested","evaluations":count,"from":eval_start,"split":boundary,"to":finish,
                           "modes":modes,"qualified":qualified,"decision":"research_only"})
    return {"status":"complete","symbol":symbol,"from":start,"to":finish,"base_bars":len(base),"rows":output,
            "method":"Technical candidates only; no historical AI votes. Next M5 close, ATR stop, 1.5R target, actual paper fee assumptions; 60/40 chronological split; no automatic promotion."}
