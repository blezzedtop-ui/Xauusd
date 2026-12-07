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

def simulate_ict(signals,base,symbol,start,end):
    """Structural stop and first opposite liquidity target, next M5 close.
    No historical AI or calendar replay; never used for automatic promotion."""
    closes=[b[0]+300 for b in base];trades=[];next_free=start;daily=defaultdict(int);open_count=0;gaps=0;skipped=0
    for ts,side,lv in signals:
        if ts<start or ts>=end or ts<next_free:continue
        i=bisect_right(closes,ts)
        if i>=len(base) or closes[i]>=end:continue
        if closes[i]-ts!=300:gaps+=1;continue
        day=datetime.fromtimestamp(closes[i],timezone.utc).date().isoformat()
        if daily[day]>=3:continue
        price=base[i][4];d=1 if side=="BUY" else -1;sl=lv["sl"];tp=lv["tp1"]
        risk=(price-sl)*d
        if risk<=0 or (tp-price)*d<1.5*risk:
            skipped+=1;continue
        # The signal is expired if the next entry bar already hit either level.
        if (base[i][3]<=sl or base[i][2]>=tp) if d==1 else (base[i][2]>=sl or base[i][3]<=tp):
            skipped+=1;continue
        daily[day]+=1
        cost_est=.30 if symbol=="XAU/USD" else (2*price+risk)*.001
        resolved=False;prev=base[i][0]
        for k in range(i+1,len(base)):
            b=base[k]
            if b[0]+300>=end:break
            if b[0]-prev!=300:
                exit_price=min(b[1],sl) if d==1 else max(b[1],sl);gaps+=1
            else:
                stop=b[3]<=sl if d==1 else b[2]>=sl
                target=b[2]>=tp if d==1 else b[3]<=tp
                if not stop and not target:prev=b[0];continue
                exit_price=(min(b[1],sl) if d==1 else max(b[1],sl)) if stop else tp
            cost=.30 if symbol=="XAU/USD" else (price+exit_price)*.001
            trades.append({"r":((exit_price-price)*d-cost)/(risk+cost_est)})
            next_free=b[0]+300;resolved=True;break
        if not resolved:open_count+=1;break
    return {**score(trades),"open":open_count,"gap_skips":gaps,"entry_skips":skipped,"signals":len(signals)}

def replay_ict(symbol,ordered,ends,base,start,finish):
    from ict_smart_engine import evaluate, FRAMES, VERSION
    result={"strategy":"ict","timeframe":"M5","engine":VERSION,"status":"insufficient","decision":"research_only",
            "historical_news":False,"historical_ai":False}
    if any(k not in ordered for k in FRAMES):
        return {**result,"reason":"ICT V6: multi-timeframe tarix yetarli emas"}
    needed=tuple(FRAMES)+(("M1",) if "M1" in ordered else ())
    indices=[i for i,t in enumerate(ends["M5"]) if i>=79 and start<=t<finish][-MAX_EVALUATIONS:]
    signals=[];eligible=[]
    for i in indices:
        ts=ends["M5"][i];local={};closed={}
        for f in needed:
            n=bisect_right(ends[f],ts)
            minimum=80 if f=="M5" else 30 if f!="M1" else 1
            if n<minimum:
                if f=="M1":continue
                break
            local[f]=ordered[f][max(0,n-2000):n];closed[f]=ends[f][n-1]
        if not all(f in local for f in FRAMES):continue
        v=evaluate(local,closed,symbol)
        eligible.append(ts)
        if v["candidate"] in ("BUY","SELL"):signals.append((ts,v["candidate"],v["levels"]))
    if len(eligible)<30:
        return {**result,"reason":"ICT V6: causal warmup/history <30 eligible M5 bars","evaluations":len(eligible)}
    boundary=int(eligible[0]+(finish-eligible[0])*.6)
    modes={"ict_v6":{"train":simulate_technical([x for x in signals if x[0]<boundary],base,symbol,eligible[0],boundary),
                    "test":simulate_technical([x for x in signals if x[0]>=boundary],base,symbol,boundary,finish+1)}}
    return {**result,"status":"tested","evaluations":len(eligible),"from":eligible[0],"split":boundary,"to":finish,
            "modes":modes,"qualified":[],"reason":"Technical-only sample; historical AI and news missing; no auto approval"}

def simulate_technical(signals,base,symbol,start,end):
    """Next closed M5 entry; structural SL; half at TP1, half at TP2.
    Conservative stop-first intrabar ordering, fixed SL after TP1. No historical AI.
    """
    closes=[b[0]+300 for b in base];trades=[];next_free=start;daily=defaultdict(int);opened=0;gaps=0;skipped=0
    for ts,side,lv in signals:
        if ts<start or ts>=end or ts<next_free:continue
        i=bisect_right(closes,ts)
        if i>=len(base) or closes[i]>=end:continue
        if closes[i]-ts!=300:gaps+=1;continue
        d=1 if side=="BUY" else -1;price=base[i][4];sl=lv["sl"];t1=lv["tp1"];t2=lv["tp2"];risk=(price-sl)*d
        if risk<=0 or (t1-price)*d<=0 or (t2-t1)*d<=0 or (t2-price)*d<1.5*risk:
            skipped+=1;continue
        # Don't enter when the next candle already invalidated or reached the first target.
        if (base[i][3]<=sl or base[i][2]>=t1) if d==1 else (base[i][2]>=sl or base[i][3]<=t1):
            skipped+=1;continue
        day=datetime.fromtimestamp(closes[i],timezone.utc).date().isoformat()
        if daily[day]>=3:continue
        daily[day]+=1
        prev=base[i][0];remaining=1.;pnl=0.;resolved=False
        def net(exit_price):
            cost=.30 if symbol=="XAU/USD" else (price+exit_price)*.001
            return (exit_price-price)*d-cost
        cost_est=.30 if symbol=="XAU/USD" else (2*price+risk)*.001
        for b in base[i+1:]:
            if b[0]+300>=end:break
            gap=b[0]-prev!=300
            stop=b[3]<=sl if d==1 else b[2]>=sl
            hit1=b[2]>=t1 if d==1 else b[3]<=t1
            hit2=b[2]>=t2 if d==1 else b[3]<=t2
            if gap or stop:
                if gap:gaps+=1
                pnl+=remaining*net(min(b[1],sl) if d==1 else max(b[1],sl))
                resolved=True
            else:
                if remaining==1 and hit1:pnl+=.5*net(t1);remaining=.5
                if hit2:pnl+=remaining*net(t2);resolved=True
            if resolved:
                trades.append({"r":pnl/(risk+cost_est)});next_free=b[0]+300;break
            prev=b[0]
        if not resolved:opened+=1;break
    return {**score(trades),"open":opened,"gap_skips":gaps,"entry_skips":skipped,"signals":len(signals)}

def replay_technical(symbol,ordered,ends,base,start,finish,key="technical"):
    from pro_strategy_engine import evaluate, TECH_FRAMES, TECHNICAL_VERSION, OB_VERSION, SNR_VERSION, CLASSIC_VERSION, engine_for
    result={"strategy":key,"timeframe":"M5","engine":OB_VERSION if key=="ob" else SNR_VERSION if key=="snr" else CLASSIC_VERSION if key=="classic" else engine_for(key),"status":"insufficient","decision":"research_only","historical_ai":False}
    if not set(TECH_FRAMES).issubset(ordered):return {**result,"reason":"Technical V4: M5/M15/H1/H4 history missing"}
    indices=[i for i,t in enumerate(ends["M5"]) if i>=59 and start<=t<finish][-(120 if key in ("ob","snr") else MAX_EVALUATIONS):]
    signals=[];eligible=[]
    for i in indices:
        ts=ends["M5"][i];local={}
        for f,sec in TECH_FRAMES.items():
            n=bisect_right(ends[f],ts);minimum=220 if key in ("technical","classic","views") and f in ("H1","H4") else 60
            if n<minimum or ts-ends[f][n-1]>=sec:break
            limit=3000 if key in ("ob","snr") else 2000
            local[f]=ordered[f][max(0,n-limit):n]
        if len(local)!=len(TECH_FRAMES):continue
        if key=="views":
            if "M30" not in ordered:continue
            n=bisect_right(ends["M30"],ts)
            if n<60 or ts-ends["M30"][n-1]>=1800:continue
            local["M30"]=ordered["M30"][max(0,n-2000):n]
        if key in ("classic","views"):
            if "D1" not in ordered:continue
            n=bisect_right(ends["D1"],ts)
            if not n:continue
            local["D1"]=ordered["D1"][:n]
        v=evaluate(key,local,"M5");eligible.append(ts)
        if v["candidate"] in ("BUY","SELL"):signals.append((ts,v["candidate"],v["levels"]))
    if len(eligible)<30:return {**result,"reason":"Technical V4: causal warmup/history <30 eligible M5 bars","evaluations":len(eligible)}
    boundary=int(eligible[0]+(finish-eligible[0])*.6)
    modes={("smart_ob_v1" if key=="ob" else "smart_snr_v1" if key=="snr" else "smart_classic_v1" if key=="classic" else "smart_views_v3" if key=="views" else "fibonacci_hybrid" if key=="fibonacci" else "technical_v4"):{"train":simulate_technical([x for x in signals if x[0]<boundary],base,symbol,eligible[0],boundary),"test":simulate_technical([x for x in signals if x[0]>=boundary],base,symbol,boundary,finish+1)}}
    return {**result,"status":"tested","evaluations":len(eligible),"from":eligible[0],"split":boundary,"to":finish,"modes":modes,"qualified":[],"reason":"Structural SL; 50% TP1 / 50% TP2; no historical AI; no auto promotion"}

def run_research(symbol,tf,configured,periods,context_fn,feature_fn,strategy_fn,trendline_fn=None):
    """Replay PRO candidate engine only; paper ATR execution model is unchanged."""
    from pro_strategy_engine import evaluate, VERSION
    base=tf.get("M5",[])
    if len(base)<300:return {"status":"insufficient","reason":"M5 history < 300","symbol":symbol}
    ordered={k:sorted({b[0]:b for b in rows}.values(),key=lambda b:b[0]) for k,rows in tf.items() if k in periods and k!="MN1" and rows}
    ends={k:[b[0]+periods[k]+(3600 if periods[k]>=86400 else 0) for b in rows] for k,rows in ordered.items()}
    start=base[0][0]+300;finish=base[-1][0]+300;split=int(start+(finish-start)*.6)
    output=[]
    for key,frame in configured.items():
        if key=="master_trade":
            output.append({"strategy":key,"timeframe":"M5","engine":"master-trade-v1","status":"insufficient","decision":"research_only","historical_ai":False,"reason":"Master Trade: tarixiy yakuniy AI manba ovozlari mavjud emas; faqat istiqboldagi paper natijalari"});continue
        if key=="ai_trade":
            output.append({"strategy":key,"timeframe":"M5","engine":"smart-ai-trade-v1","status":"insufficient","decision":"research_only","historical_ai":False,"reason":"AI Trade V1 uchun mustaqil causal multi-strategy replay va tarixiy AI ovozlari hali tasdiqlanmagan"});continue
        if key=="ict":
            output.append(replay_ict(symbol,ordered,ends,base,start,finish));continue
        if key in ("technical","ob","snr","classic","views","fibonacci"):
            output.append(replay_technical(symbol,ordered,ends,base,start,finish,key));continue
        # New strict AI trendline is not the retired PRO V2 strategy. Do not
        # present V2 replay statistics as evidence for the new live engine.
        if key=="trendline":
            result={"strategy":key,"timeframe":"M5","engine":"smart-trendline-global-local-v5","status":"insufficient","decision":"research_only","historical_ai":False}
            if not trendline_fn or not {"M5","M15","M30","H1","H4","D1"}.issubset(ordered):
                output.append({**result,"reason":"V5 history missing"});continue
            # Bounded causal evaluation; don't label legacy replay as V5.
            eligible=[];signals=[]
            for i in range(max(59,len(base)-60),len(base)-1):
                ts=base[i][0]+300;local={}
                for f in ("M5","M15","M30","H1","H4","D1"):
                    n=bisect_right(ends[f],ts)
                    if n<(220 if f in ("H1","H4") else 50):break
                    limit={"M5":5000,"M15":3000,"M30":3000,"H1":1500,"H4":1500,"D1":1000}[f]
                    local[f]=ordered[f][max(0,n-limit):n]
                if len(local)!=6:continue
                v=trendline_fn(local,symbol);eligible.append(ts)
                if v["candidate"] in ("BUY","SELL"):signals.append((ts,v["candidate"],v["levels"]))
            if len(eligible)<30:output.append({**result,"reason":"V5 causal warmup/history insufficient","evaluations":len(eligible)});continue
            boundary=eligible[int(len(eligible)*.6)]
            output.append({**result,"status":"tested","evaluations":len(eligible),"from":eligible[0],"split":boundary,"to":finish,"qualified":[],"modes":{"smart_trendline_v5":{"train":simulate_technical([x for x in signals if x[0]<boundary],base,symbol,eligible[0],boundary),"test":simulate_technical([x for x in signals if x[0]>=boundary],base,symbol,boundary,finish+1)}},"reason":"Bounded structural replay; no historical AI/news; not a validated win rate"});continue
        needed={"M5","M30"} if key=="ict" else {frame}
        minimum={"ict":80,"technical":40,"classic":60,"trendline":40,"fibonacci":40,"snr":35}[key]
        if not needed.issubset(ordered) or frame not in ordered:
            output.append({"strategy":key,"timeframe":frame,"status":"insufficient","reason":"Required PRO timeframe history missing"});continue
        indices=[i for i,t in enumerate(ends[frame]) if i>=minimum-1 and start<=t<finish][-MAX_EVALUATIONS:]
        if not indices:
            output.append({"strategy":key,"timeframe":frame,"status":"insufficient","reason":"Warmup history missing"});continue
        eval_start=ends[frame][indices[0]];boundary=max(split,int(eval_start+(finish-eval_start)*.6))
        signals=[];count=0
        for i in indices:
            t=ends[frame][i];local={}
            for f in needed:
                n=bisect_right(ends[f],t)
                if n<(60 if key=="ict" and f=="M30" else minimum):break
                local[f]=ordered[f][max(0,n-400):n]
            if len(local)!=len(needed):continue
            v=evaluate(key,local,frame);count+=1
            if v["candidate"] in ("BUY","SELL"):
                signals.append((t,v["candidate"],feature_fn(local[frame])["atr"]))
        if count<30:
            output.append({"strategy":key,"timeframe":frame,"status":"insufficient","reason":"Fewer than 30 eligible closed bars","evaluations":count});continue
        modes={"pro":{"train":simulate([x for x in signals if x[0]<boundary],base,symbol,eval_start,boundary),
                      "test":simulate([x for x in signals if x[0]>=boundary],base,symbol,boundary,finish+1)}}
        output.append({"strategy":key,"timeframe":frame,"status":"tested","evaluations":count,"from":eval_start,"split":boundary,"to":finish,
                       "modes":modes,"qualified":[],"decision":"research_only"})
    return {"status":"complete","symbol":symbol,"from":start,"to":finish,"base_bars":len(base),"rows":output,"engine":VERSION,
            "method":"Technical candidates only; no historical AI/news. ICT V6 structural stop and half TP1/half TP2; Technical V4, Smart OB, Smart SNR and Smart Classic structural stop and half TP1/half TP2; other PRO strategies use ATR paper execution. Chronological split; no automatic promotion."}
