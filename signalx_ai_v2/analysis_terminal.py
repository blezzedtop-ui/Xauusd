"""Read-only, closed-candle, independent XAU/USD zone research."""
import math
import pro_strategy_engine as core

VERSION="analysis-only-v1"
FRAMES=("M1","M5","M15","M30","H1","H4","D1")
NAMES={"snr":"SNR / Support & Resistance","ict":"ICT","smc":"SMC / Order Block","fibonacci":"Fibonacci","trendline":"Trendline","classic":"Classic","technical":"Technical","price_action":"Price Action","supply_demand":"Supply & Demand","smt":"SMT / XAU-XAG","multi":"Multi-Strategy"}
FAMILY={"snr":"levels","supply_demand":"levels","ict":"liquidity","smc":"liquidity","fibonacci":"retracement","trendline":"trend","classic":"patterns","technical":"indicators","price_action":"candles","smt":"cross_market"}

def clean(rows):
    return sorted({int(r[0]):list(r[:5]) for r in rows if len(r)>=5 and all(isinstance(v,(int,float)) and math.isfinite(v) for v in r[:5]) and 0<r[3]<=min(r[1],r[4])<=max(r[1],r[4])<=r[2]}.values(),key=lambda x:x[0])[-400:]

def bias(rows):
    d=clean(rows)
    if len(d)<50:return "UNAVAILABLE"
    cl=[b[4] for b in d]
    a,b=core.technical_ema(cl,20),core.technical_ema(cl,50)
    return "BUY" if cl[-1]>a>b else "SELL" if cl[-1]<a<b else "NEUTRAL"

def pivots(d,col):
    return [i for i in range(2,len(d)-2) if all((d[i][col]>d[j][col] if col==2 else d[i][col]<d[j][col]) for j in (i-2,i-1,i+1,i+2))]

def zones_for(key,rows,frame,paired=None):
    d=clean(rows)
    if len(d)<40:return [],{}, "INSUFFICIENT_HISTORY"
    bars=core.candles(d,400)
    ind=core.technical_indicators(bars)
    atr=ind["atr"]
    if not atr or atr<=0:return [],{},"FLAT_MARKET"
    now=d[-1][4];zones=[];meta={"atr":atr,"trend":bias(d)}
    def add(side,lo,hi,score,label,t=None):
        if side not in ("BUY","SELL") or not all(isinstance(v,(int,float)) and math.isfinite(v) for v in (lo,hi,score)):return
        lo,hi=sorted((lo,hi))
        if lo<=0 or hi<=lo or hi-lo>5*atr:return
        if (side=="BUY" and now<lo) or (side=="SELL" and now>hi):return
        dist=max(lo-now,now-hi,0)
        if dist>8*atr:return
        zones.append({"side":side,"low":round(lo,4),"high":round(hi,4),"quality":round(min(100,max(0,score)),1),"label":label,"time":int(t or d[-1][0]),"distance_atr":round(dist/atr,3),"strategy":key})
    if key=="snr":
        for z in core.snr_zones(d,frame):
            status=z["status"]
            if status not in ("FRESH","ACTIVE","RBS","SBR"):continue
            side=z["side"] if status in ("FRESH","ACTIVE") else ("SELL" if z["side"]=="BUY" else "BUY")
            add(side,z["low"],z["high"],z["score"],status+" / "+str(z["touches"])+" touches",z["confirmed_time"])
    elif key=="smc":
        for z in core.ob_zones(d,frame):
            if z["status"] not in ("FRESH","MITIGATED","BREAKER"):continue
            side=z["side"] if z["status"]!="BREAKER" else ("SELL" if z["side"]=="BUY" else "BUY")
            add(side,z["low"],z["high"],z["score"],"OB "+z["status"],z.get("breaker_time") or z["bos_time"])
    elif key=="fibonacci":
        ctx=core.fibonacci_chart_context(d,frame);lv=ctx.get("levels",{});meta["fibonacci"]=lv
        if lv and not any((x[4]<lv["swing_start"] if lv["direction"]=="BUY" else x[4]>lv["swing_start"]) for x in d if x[0]>lv["swing_end_time"]):
            add(lv["direction"],lv["golden_low"],lv["golden_high"],84 if ctx["status"]=="BOS_CONTEXT" else 66,"61.8-65% Golden Pocket",lv["swing_end_time"])
    elif key=="trendline":
        x=core.active_trendline(bars)
        if x.get("available"):
            side="BUY" if x["type"]=="SUPPORT" else "SELL"
            if x["breakout"]!="NO":side="SELL" if side=="BUY" else "BUY"
            meta["line"]={"start":x["p1"]["time"],"price":x["p1"]["price"],"end":d[-1][0],"price2":x["current_line"],"touches":x["touches"]}
            add(side,x["current_line"]-.22*atr,x["current_line"]+.22*atr,x["trend_power"],x["reason"],d[-1][0])
    elif key=="classic":
        patterns=core.classic_patterns(bars);meta["patterns"]=patterns
        for pat in patterns:
            if pat["status"]!="CONFIRMED":continue
            if pat["neck"]:level=pat["neck"][-1]["price"]
            else:
                ch=pat.get("channels",[])
                if len(ch)!=2:continue
                line=ch[0 if pat["side"]=="BUY" else 1];a,b=line
                if b["time"]==a["time"]:continue
                level=a["price"]+(b["price"]-a["price"])*(pat["break_time"]-a["time"])/(b["time"]-a["time"])
            add(pat["side"],level-.22*atr,level+.22*atr,76,pat["name"]+" breakout retest",pat["break_time"])
    elif key=="technical":
        cl=[x[4] for x in d];a=core.technical_ema(cl,20);b=core.technical_ema(cl,50)
        e12=core.technical_ema(cl,12);e26=core.technical_ema(cl,26)
        meta.update(ind,ema20=a,ema50=b,ema200=core.technical_ema(cl,200),macd=e12-e26)
        if b is not None and ind["adx"]>=18:
            if a>b and 45<=ind["rsi"]<=70 and e12>e26:add("BUY",a-.3*atr,a+.3*atr,75,"EMA20 pullback / EMA50 + RSI + MACD + ADX")
            if a<b and 30<=ind["rsi"]<=55 and e12<e26:add("SELL",a-.3*atr,a+.3*atr,75,"EMA20 pullback / EMA50 + RSI + MACD + ADX")
    elif key=="ict":
        # Independent liquidity sweep -> displacement through a confirmed swing -> unfilled FVG.
        for i in range(max(15,len(d)-100),len(d)-2):
            x=d[i];prev=d[i-12:i]
            for side,sgn in (("BUY",1),("SELL",-1)):
                edge=min(v[3] for v in prev) if sgn==1 else max(v[2] for v in prev)
                if not ((x[3]<edge<x[4]) if sgn==1 else (x[2]>edge>x[4])):continue
                ps=[j for j in pivots(d[:i+1],2 if sgn==1 else 3) if j+2<=i]
                if not ps:continue
                structure=d[ps[-1]][2 if sgn==1 else 3]
                for j in range(i+1,min(i+8,len(d))):
                    y=d[j]
                    if (y[4]-structure)*sgn<=0 or (y[4]-y[1])*sgn<.6*atr:continue
                    lo,hi=(d[j-2][2],y[3]) if sgn==1 else (y[2],d[j-2][3])
                    if hi<=lo:continue
                    if any((v[3]<=lo if sgn==1 else v[2]>=hi) for v in d[j+1:]):continue
                    add(side,lo,hi,86,"Liquidity sweep + MSS + displacement FVG",y[0]);break
    elif key=="price_action":
        for i in range(max(1,len(d)-40),len(d)):
            x=d[i];p=d[i-1];o,h,l,c=x[1:];span=h-l;body=abs(c-o)
            if span<=0:continue
            for side,sgn in (("BUY",1),("SELL",-1)):
                pin=(min(o,c)-l>=.6*span and c>o) if sgn==1 else (h-max(o,c)>=.6*span and c<o)
                engulf=(c>o and p[4]<p[1] and o<=p[4] and c>=p[1]) if sgn==1 else (c<o and p[4]>p[1] and o>=p[4] and c<=p[1])
                if not (pin or engulf) or span<.5*atr:continue
                lo,hi=(l,min(o,c)) if sgn==1 else (max(o,c),h)
                if hi-lo<.1*atr:lo,hi=(l,l+.2*atr) if sgn==1 else (h-.2*atr,h)
                if any((v[4]<lo if sgn==1 else v[4]>hi) for v in d[i+1:]):continue
                add(side,lo,hi,72 if engulf else 66,"Engulfing" if engulf else "Rejection pin bar",x[0])
    elif key=="supply_demand":
        for i in range(max(3,len(d)-120),len(d)-1):
            base=d[i-2:i+1];lo=min(x[3] for x in base);hi=max(x[2] for x in base)
            if hi-lo>1.4*atr:continue
            impulse=d[i+1]
            for side,sgn in (("BUY",1),("SELL",-1)):
                if (impulse[4]-impulse[1])*sgn<1.2*atr or (impulse[4]-(hi if sgn==1 else lo))*sgn<.35*atr:continue
                if any((v[4]<lo if sgn==1 else v[4]>hi) for v in d[i+2:]):continue
                touched=any(v[3]<=hi and v[2]>=lo for v in d[i+2:])
                add(side,lo,hi,72 if touched else 84,"Base + displacement / "+("retested" if touched else "fresh"),impulse[0])
    elif key=="smt":
        peer={x[0]:x for x in clean(paired or [])}
        aligned=[x for x in d if x[0] in peer]
        if len(aligned)<40 or aligned[-1][0]!=d[-1][0]:return [],meta,"XAG/USD aligned closed history unavailable"
        for i in range(max(15,len(aligned)-12),len(aligned)):
            x=aligned[i];past=aligned[i-14:i];y=peer[x[0]];other=[peer[v[0]] for v in past]
            for side,sgn in (("BUY",1),("SELL",-1)):
                edge=min(v[3] for v in past) if sgn==1 else max(v[2] for v in past)
                diverge=(x[3]<edge<x[4] and y[3]>=min(v[3] for v in other)) if sgn==1 else (x[2]>edge>x[4] and y[2]<=max(v[2] for v in other))
                if not diverge:continue
                lo,hi=(x[3],edge) if sgn==1 else (edge,x[2])
                if any((v[4]<lo if sgn==1 else v[4]>hi) for v in aligned[i+1:]):continue
                add(side,lo,hi,76,"XAU sweep / XAG non-confirmation",x[0])
        meta["comparison"]="XAG/USD"
    return zones,meta,"OK"

def rank(z):
    return z["quality"]-5*z["distance_atr"]

def confluence(all_zones,atr,now):
    pool=[z for v in all_zones.values() for z in sorted(v,key=rank,reverse=True)[:8]]
    result=[]
    for anchor in pool:
        low,high=anchor["low"],anchor["high"]
        selected=[anchor];families={FAMILY[anchor["strategy"]]}
        for z in sorted(pool,key=rank,reverse=True):
            fam=FAMILY[z["strategy"]]
            if fam in families or z["side"]!=anchor["side"]:continue
            a,b=max(low,z["low"]),min(high,z["high"])
            if a>=b:continue
            low,high=a,b;families.add(fam);selected.append(z)
        if len(families)<2:continue
        result.append({"strategy":"multi","side":anchor["side"],"low":low,"high":high,"quality":min(100,round(sum(z["quality"] for z in selected)/len(selected)+5*(len(families)-1),1)),"distance_atr":max(low-now,now-high,0)/atr,"time":max(z["time"] for z in selected),"label":" + ".join(NAMES[z["strategy"]] for z in selected),"sources":[z["strategy"] for z in selected]})
    return result

def analyze(key,rows,frame,paired=None,enabled=None):
    d=clean(rows)
    if key=="multi":
        all_zones={};availability={}
        for k in FAMILY:
            if enabled is not None and k not in enabled:continue
            z,_,status=zones_for(k,d,frame,paired);all_zones[k]=z;availability[k]=status
        atr=core.technical_indicators(core.candles(d,400))["atr"] if len(d)>=40 else 0
        zones=confluence(all_zones,atr,d[-1][4]) if atr>0 else []
        meta={"atr":atr,"availability":availability,"trend":bias(d)}
        status="OK"
    else:zones,meta,status=zones_for(key,d,frame,paired)
    strongest=max(zones,key=rank) if zones else None
    out={"strategy":key,"name":NAMES[key],"frame":frame,"status":status,"signal":"WAIT","zone":strongest,"plan":None,"meta":meta,"bars":d[-150:]}
    if not strongest:return out
    z=strongest;atr=meta["atr"];sgn=1 if z["side"]=="BUY" else -1
    last=d[-1];entry=(z["low"]+z["high"])/2
    sl=z["low"]-.3*atr if sgn==1 else z["high"]+.3*atr
    risk=abs(entry-sl)
    if risk<=0:return out
    # Targets are explicit R projections, not promises or fabricated market levels.
    out["plan"]={"entry":round(entry,4),"sl":round(sl,4),"tp1":round(entry+sgn*1.5*risk,4),"tp2":round(entry+sgn*2.5*risk,4),"target_type":"1.5R / 2.5R projection"}
    # No signal based on a candle before a zone was known.
    touched=last[0]>z["time"] and last[3]<=z["high"] and last[2]>=z["low"]
    rejection=(last[4]>z["high"] and last[4]>last[1]) if sgn==1 else (last[4]<z["low"] and last[4]<last[1])
    if touched and rejection:out["signal"]=z["side"]
    out["confirmation"]="CLOSED_REJECTION" if touched and rejection else "WAIT_FOR_ZONE_AND_CLOSED_REJECTION"
    return out

def replay(key,rows,frame):
    # Small causal diagnostic; not a claim of performance or a simulated live account.
    d=clean(rows)
    if key in ("smt","multi"):return {"status":"UNAVAILABLE: paired / multi replay not enabled"}
    if len(d)<180:return {"status":"INSUFFICIENT_HISTORY"}
    wins=losses=unresolved=0;next_i=0
    for i in range(max(100,len(d)-120),len(d)-12,3):
        if i<next_i:continue
        x=analyze(key,d[:i+1],frame)
        if x["signal"]=="WAIT" or not x["plan"]:continue
        p=x["plan"];side=x["signal"];buy=side=="BUY";e=p["entry"];sl=p["sl"];tp=p["tp1"]
        future=d[i+1:i+13];fill=None
        for j,b in enumerate(future):
            if b[3]<=e<=b[2]:
                fill=j;break
        if fill is None:continue
        next_i=i+fill+2
        outcome=None
        for j,b in enumerate(future[fill:],fill):
            # Stop first on ambiguous candles; never count a target on the fill bar.
            if (b[3]<=sl if buy else b[2]>=sl):outcome="LOSS";break
            if j>fill and (b[2]>=tp if buy else b[3]<=tp):outcome="WIN";break
        next_i=i+1+(j if outcome else len(future))
        if outcome=="WIN":wins+=1
        elif outcome=="LOSS":losses+=1
        else:unresolved+=1
    return {"status":"RESEARCH_ONLY","wins":wins,"losses":losses,"unresolved":unresolved,"resolved":wins+losses,"win_rate":round(100*wins/(wins+losses),1) if wins+losses else None,"note":"120-bar sample; 3-bar sampling; 12-bar horizon; TP1; no costs; not production validation"}

if __name__=="__main__":
    import random,json
    rng=random.Random(7);rows=[];p=3700.
    for i in range(240):
        o=p;p+=rng.uniform(-2,2);rows.append([1700000000+i*300,o,max(o,p)+.2,min(o,p)-.2,p])
    for k in NAMES:
        result=analyze(k,rows,"M5")
        json.dumps(result,allow_nan=False)
        if result["plan"]:
            q=result["plan"]
            assert (q["sl"]<q["entry"]<q["tp1"]<q["tp2"]) if result["zone"]["side"]=="BUY" else (q["sl"]>q["entry"]>q["tp1"]>q["tp2"])
        assert analyze(k,[],"M5")["signal"]=="WAIT"
    assert analyze("smt",rows,"M5")["status"]!="OK"
    assert not confluence({"snr":[{"strategy":"snr","side":"BUY","low":1,"high":2,"quality":80,"distance_atr":0,"time":1}]},1,2)
    print("Analysis terminal deterministic smoke passed")
