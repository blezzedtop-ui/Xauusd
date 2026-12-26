"""Independent closed-bar XAU research and notifications. No orders."""
import asyncio
import sx_research as sx
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import math
import time

FRAMES={"MN1":2678400,"W1":604800,"D1":86400,"H4":14400,"H1":3600,"M30":1800,"M15":900,"M5":300,"M1":60}
INTERVAL={"D1":"1d","H4":"4h","H1":"1h","M30":"30m","M15":"15m","M5":"5m","M1":"1m"}
KEYS=("snr","ict","fibonacci","trendline","classic","smt")
HEADER="🟡 XAU • Dinamik tahlil"
HELP="/xau • tahlil   /xau_on • yoqish   /xau_stop • to‘xtatish"
CACHE={}
RESULT={}
LATEST={}
WAKE=asyncio.Event()
LIMIT=asyncio.Semaphore(3)

def stamp(t):
    return datetime.fromtimestamp(t,ZoneInfo("Asia/Tashkent")).strftime("%d.%m %H:%M")

def valid(r):
    return all(math.isfinite(v) for v in r) and 0<r[3]<=min(r[1],r[4])<=max(r[1],r[4])<=r[2]

def parse(data,symbol,frame,now,limit=400):
    if data.get("symbol")!=symbol or data.get("interval")!=INTERVAL[frame]:return []
    rows={}
    for b in data.get("bars",[]):
        if b.get("isOpen") is not False:continue
        t=int(datetime.fromisoformat(b["openTime"].replace("Z","+00:00")).timestamp())
        r=[t]+[float(b[k]) for k in ("open","high","low","close")]
        if t+FRAMES[frame]<=now and valid(r):rows[t]=r
    return sorted(rows.values())[-limit:]

async def bq(client,sym,frame,now,limit=400):
    async with LIMIT:
        r=await client.get("https://biquote.io/api/"+sym+"/ohlc",params={"interval":INTERVAL[frame],"limit":limit},timeout=10)
        r.raise_for_status()
        return parse(r.json(),sym,frame,now,limit)

async def td(client,sym,frame):
    import app
    if frame=="M5" and sym=="XAU/USD":
        cached=app.BASE_CACHE.get(sym)
        if cached and cached[1] and 0<=time.time()-cached[1][-1][0]-300<300:
            return cached[1][-400:],cached[1][-1][0]+300
    rows,end=await app.native_bars(client,sym,frame,400,priority=True)
    return rows,end

def bucket(f,t):
    d=datetime.fromtimestamp(t,timezone.utc)
    if f=="MN1":return (d.year,d.month)
    if f=="W1":return tuple(d.isocalendar()[:2])
    return t//FRAMES[f]

def silver_periods(daily,f,now):
    # Only complete calendar periods with daily coverage at both ends.
    groups={}
    for row in daily:
        day=datetime.fromtimestamp(row[0],timezone.utc)
        if day.weekday()>=5:continue
        start=row[0]-day.weekday()*86400 if f=="W1" else int(day.replace(day=1).timestamp())
        groups.setdefault(start,[]).append(row)
    out=[]
    for start,g in sorted(groups.items()):
        if f=="W1":end=start+604800
        else:
            d=datetime.fromtimestamp(start,timezone.utc)
            end=int(d.replace(year=d.year+int(d.month==12),month=d.month%12+1).timestamp())
        if end>now or len(g)<(4 if f=="W1" else 17):continue
        if g[0][0]-start>3*86400 or end-g[-1][0]>4*86400:continue
        if any(y[0]-x[0]>4*86400 for x,y in zip(g,g[1:])):continue
        out.append([start,g[0][1],max(r[2] for r in g),min(r[3] for r in g),g[-1][4]])
    return out

async def load_frame(client,f,now,opened):
    key=bucket(f,now)
    prev=CACHE.get(f)
    if prev and prev["key"]==key and (not opened or prev["live"]):return prev
    a=[];b=[];source="Biquote";end=0;td_close=None
    if f in INTERVAL:
        pair=await asyncio.gather(*(bq(client,s,f,now) for s in ("XAUUSD","XAGUSD")),return_exceptions=True)
        a,b=[p if isinstance(p,list) else [] for p in pair]
        if a:end=a[-1][0]+FRAMES[f]
    if f not in INTERVAL or f=="M5" or len(a)<40 or (opened and now-end>=FRAMES[f]):
        try:
            alt,at=await td(client,"XAU/USD",f)
            if f=="M5" and at==end and alt:td_close=alt[-1][4]
            if len(alt)>=40 and (len(a)<40 or at>end):
                a,end,source=alt,at,"Twelve Data"
        except Exception as e:print("DYN Twelve",f,type(e).__name__,flush=True)
    if len(a)<40 or end>now or not valid(a[-1]):return None
    live=opened and 0<=now-end<FRAMES[f]
    item=dict(key=key,rows=a,peer=b,source=source,end=end,live=live,td=td_close)
    CACHE[f]=item
    return item

def zones(f,item):
    import analysis_terminal as terminal
    d=item["rows"];peer=item["peer"]
    sig=(item["end"],item["source"],tuple(d[-1]),peer[-1][0] if peer else None)
    if RESULT.get(f,(None,))[0]==sig:return RESULT[f][1]
    pool={};atr=0;smt=False;touches=0
    for k in KEYS:
        try:
            zz,meta,status=terminal.zones_for(k,d,f,peer)
            if k=="trendline":touches=meta.get("line",{}).get("touches",0)
            atr=meta.get("atr") or atr
            if k=="smt":smt=status=="OK"
            pool[k]=zz
        except Exception as e:
            print("DYN strategy",f,k,type(e).__name__,flush=True)
    merged=terminal.confluence(pool,atr,d[-1][4]) if atr else []
    found={}
    for side in ("BUY","SELL"):
        options=[z for z in merged if z["side"]==side]
        if not options:options=[z for group in pool.values() for z in group if z["side"]==side]
        if not options:continue
        z=max(options,key=terminal.rank)
        lo,hi=round(z["low"],2),round(z["high"],2)
        if lo>=hi:continue
        src=z.get("sources",[z["strategy"]])
        found[side]=dict(lo=lo,hi=hi,side=side,frame=f,src=src,atr=atr,touches=touches,
            strong=len(src)>=2 and z["quality"]>=70 and z["distance_atr"]<=4)
    RESULT[f]=(sig,(found,smt))
    return found,smt

def label(z):
    return f'{z["frame"]} {z["side"]} {z["lo"]:.2f}–{z["hi"]:.2f}'

def reason(z):
    return " + ".join(k.upper() for k in z["src"])

def fmt(z):
    if not z:return "—"
    return ("★" if z["strong"] else "")+f'{z["lo"]:.2f}–{z["hi"]:.2f}'

def choch(rows,buy):
    if len(rows)<9 or any(b[0]-a[0]!=300 for a,b in zip(rows[-9:-1],rows[-8:])):return False
    d=rows[-40:-1];idx=2 if buy else 3;sgn=1 if buy else -1
    piv=[r[idx] for i,r in enumerate(d) if 2<=i<len(d)-2 and
         all(sgn*(r[idx]-d[i+j][idx])>0 for j in (-2,-1,1,2))]
    return len(piv)>=2 and sgn*(piv[-1]-piv[-2])<0 and sgn*(rows[-2][4]-piv[-1])<=0<sgn*(rows[-1][4]-piv[-1])

def advance(z,m5,m15):
    # Stages require different closed candles, never use a future pivot.
    bar=m5[-1];t=bar[0]+300
    if t<=z["last"]:return None
    if t-z["last"]>300 or t-z.get("since",t)>3600:
        z.update(stage=0,since=t)
    z["last"]=t
    buy=z["side"]=="BUY";sgn=1 if buy else -1
    edge=z["hi"] if buy else z["lo"]
    def touch(r):return r[3]<=z["hi"] and r[2]>=z["lo"]
    def reject(r):return touch(r) and sgn*(r[4]-edge)>0 and sgn*(r[4]-r[1])>0
    if z["stage"]==0 and touch(bar):
        z.update(stage=1,since=t)
        return "👁 Zona sinovda • M5 CHoCH kutilmoqda"
    if z["stage"]==1 and choch(m5,buy):
        z.update(stage=2,broken=t)
        return "M5 CHoCH • M15 rejection kutilmoqda"
    elif z["stage"]==2 and m15 and m15[-1][0]+900==t and t>z["broken"] and reject(m15[-1]):
        z.update(stage=3,rejected=t)
        return "M15 rejection • M5 retest kutilmoqda"
    elif z["stage"]==3 and t>z["rejected"] and reject(bar):
        z["stage"]=4
        price=bar[4];sl=(z["lo"] if buy else z["hi"])-sgn*.3*z["atr"]
        risk=abs(price-sl)
        return (f'✅ {z["side"]} • M5 CHoCH → M15 rejection → M5 retest\n'
                f'Yopilish {price:.2f} • SL {sl:.2f} • TP1 {price+sgn*1.5*risk:.2f} • TP2 {price+sgn*2.5*risk:.2f} (1.5R / 2.5R)')
    return None

async def scan(client):
    import app
    now=int(time.time());opened=app.gold_session_open(now)
    order=("M1","M5","M15","M30","H1","H4","D1","W1","MN1")
    items=await asyncio.gather(*(load_frame(client,f,now,opened) for f in order),return_exceptions=True)
    feeds={f:v for f,v in zip(order,items) if isinstance(v,dict)}
    targets=[f for f in ("W1","MN1") if f in feeds and not feeds[f].get("silver_checked")]
    if targets:
        try:
            daily=await bq(client,"XAGUSD","D1",now,1000)
            for f in targets:
                feeds[f]["peer"]=silver_periods(daily,f,now)
                feeds[f]["silver_checked"]=True
                print("DYN silver periods",f,len(feeds[f]["peer"]),flush=True)
        except Exception as e:
            print("DYN silver history",type(e).__name__,flush=True)
    levels={};smt=[];lines=[];sources=set()
    for f in FRAMES:
        item=feeds.get(f)
        if not item or (opened and not item["live"]):
            lines.append(f+" • yangi sham yo‘q")
            continue
        found,paired=await asyncio.to_thread(zones,f,item)
        levels[f]=found
        if paired:smt.append(f)
        sources.add(item["source"])
        lines.append(f'{f}  {fmt(found.get("BUY"))} | {fmt(found.get("SELL"))}')
    m=feeds.get("M5");one=feeds.get("M1")
    active=bool(opened and m and m["live"] and time.time()-m["end"]<300)
    if m and m["td"] is not None:
        sources.add("Twelve Data")
        if abs(m["td"]-m["rows"][-1][4])>.0015*m["td"]:
            active=False
            lines.append("M5 manbalari farqi 0.15% dan katta.")
    head=["Bozor yopiq • tarixiy zonalar" if not opened else ("Yopilgan shamlar" if active else "M5 tasdiqlanmagan • signallar kutishda")]
    for f,v in (("M1",one),("M5",m)):
        if v:head.append(f'{f} {v["rows"][-1][4]:.2f} • {stamp(v["end"])} • {v["source"]}')
    head+=["🟢 BUY | 🔴 SELL   ★ kuchli zona"]
    lines+=["SMT solishtirildi: "+(", ".join(smt) or "mos XAG/USD yo‘q"),"Manba: "+(" + ".join(sorted(sources)) or "mavjud emas")]
    for found in levels.values():
        for z in found.values():
            if z["strong"]:lines.append("★ "+label(z)+" • "+reason(z))
    print("DYN scan",len(levels),"frames; SMT",smt,"sources",sorted(sources),"active",active,flush=True)
    result=dict(opened=opened,at=now,body="\n".join(head+lines),feeds=feeds,levels=levels,active=active)

    result["trends"]=sx.trends(result)
    result["body"]+="\n"+sx.trend_text(result).splitlines()[0]+"\n/menu • barcha buyruqlar"
    sx.BOARD["scan"]=result
    return result

def transition(state,scan):
    now=scan["at"];events=[];state["plans"]=[]
    state.update(at=now,body=scan["body"])
    if not scan["active"]:
        for z in state.get("watch",{}).values():
            if z["stage"]!=4:z["stage"]=0
        return events
    feeds=scan["feeds"];m5=feeds["M5"]["rows"];m15=feeds.get("M15",{}).get("rows",[])
    watch=state.setdefault("watch",{})
    for f,found in scan["levels"].items():
        price=feeds[f]["rows"][-1][4]
        for side in ("BUY","SELL"):
            key=f+side;z=watch.get(key);new=found.get(side)
            if z:
                broken=price<z["lo"] if side=="BUY" else price>z["hi"]
                match=new and new["strong"] and min(z["hi"],new["hi"])>max(z["lo"],new["lo"])
                if match and not broken and z["stage"]==0:
                    z.update(new)
                if broken or not match:
                    if f!="M1" or z["stage"]:
                        events.append("⛔ "+label(z)+(" • sham chegaradan tashqarida yopildi" if broken else " • dalillar o‘zgardi"))
                    del watch[key];z=None
            if not z and new and new["strong"]:
                z=watch[key]=dict(new,last=now,stage=0,since=now)
                events.append("★ Yangi zona • "+label(z)+"\n"+reason(z)+f" • {sx.grade(z,scan.get('trends',{}))}/100")
                continue
            if z and z["stage"]!=4:
                price_now=m5[-1][4]
                dist=max(z["lo"]-price_now,price_now-z["hi"],0)
                for threshold in (5,10):
                    if z["stage"]==0 and 0<dist<=threshold and z.get("near",11)>threshold:
                        z["near"]=threshold
                        events.append(f'🔔 {label(z)} • masofa ${dist:.2f}')
                        break
                note=advance(z,m5,m15)
                if not note:continue
                score=sx.grade(z,scan.get("trends",{}))
                if z["stage"]==4:
                    t=m5[-1][0]+300
                    why=sx.gate(now) or sx.gate(t)
                    if time.time()-t>=300 or t<scan["at"]-300:why="Sham eskirgan"
                    if why:
                        events.append("⏸ "+label(z)+" • "+why)
                        continue
                    direction=1 if side=="BUY" else -1
                    sl=(z["lo"] if direction==1 else z["hi"])-direction*.3*z["atr"]
                    p=sx.make("XAU",f,side,t,price_now,sl,[price_now+j*(price_now-sl) for j in (1,2,3,4)],reason(z),math.ceil(time.time()/300)*300)
                    if p:
                        state["plans"].append(p)
                        events.append(f'✅ {score}/100 • CHoCH → M15 → retest\n'+sx.intro(p))
                else:events.append(label(z)+f" • {score}/100\n"+note)
    return events

def view(data,enabled):
    summary=LATEST if LATEST.get("at",0)>=data.get("at",0) else data
    at=summary.get("at")
    lines=[HEADER,"Xabarlar "+("yoqilgan" if enabled else "o‘chiq")]
    if at:
        lines.append(stamp(at)+" Toshkent"+(" • arxiv" if time.time()-at>180 else ""))
        lines.append(summary["body"])
    else:lines.append("Yangi hisoblash boshlandi. Birozdan keyin /xau ni oching.")
    lines.append(HELP)
    return "\n".join(lines)[:3990]

async def deliver(bot,client,slot,scan):
    from app import db_url
    import psycopg
    from psycopg.types.json import Jsonb
    async with await psycopg.AsyncConnection.connect(db_url(),connect_timeout=8) as conn:
        row=await (await conn.execute("SELECT recipient,state FROM sx_xau_dec26 WHERE id=%s FOR UPDATE",(slot,))).fetchone()
        if not row or not row[0] or row[0]<1:
            if not getattr(deliver,"checked",False):print("DYN paused or unpaired slot",slot,flush=True)
            return
        cid,state=row
        data=state.setdefault("dynamic",{})
        if data.get("at",0)>=scan["at"]:return
        initial=not data.get("initialized")
        book=state.setdefault("book",{})
        outcomes=sx.settle(book,sx.rows(scan,"M5"))
        notes=transition(data,scan)
        plans=sx.record(book,data.pop("plans",[]),sx.cost_of(state.get("config",{})))
        notes=outcomes+notes
        if initial and scan["levels"] and not outcomes and not plans:
            data["initialized"]=True
            msg=view(data,True)
        elif notes:
            msg=HEADER+" • "+stamp(scan["at"])+" Toshkent\n\n"+"\n\n".join(sorted(notes,key=lambda x:"✅" not in x))
        else:msg=""
        if msg:
            await bot.telegram(client,"sendMessage",{"chat_id":cid,"text":msg[:4000]})
            print("DYN delivered slot",slot,flush=True)
        await conn.execute("UPDATE sx_xau_dec26 SET state=%s WHERE id=%s",(Jsonb(state),slot))

    for plan in plans:
        try:await sx.photo(bot,client,cid,scan,plan["frame"],plan)
        except Exception as e:print("SX chart",type(e).__name__,flush=True)

async def worker(bot):
    import httpx,app
    async with httpx.AsyncClient(timeout=15,follow_redirects=True) as client:
        while True:
            WAKE.clear()
            try:
                now=int(time.time())
                opened=app.gold_session_open(now)
                if opened or not LATEST or now-LATEST["at"]>=1800 or LATEST.get("opened"):
                    await sx.calendar(client)
                    result=await scan(client)
                    if not getattr(worker,"probed",False) and not opened and result["levels"]:
                        worker.probed=True
                        try:
                            await sx.correlations(client,result)
                            check=await asyncio.to_thread(sx.test_strategy,result,"snr","M15",0)
                            print("SX replay",check[:75],flush=True)
                        except Exception as exc:print("SX probe",type(exc).__name__,flush=True)
                    LATEST.update(body=result["body"],at=result["at"],active=result["active"],opened=opened)
                    for slot in (1,2):
                        try:await deliver(bot,client,slot,result)
                        except Exception as exc:print("DYN delivery",slot,type(exc).__name__,flush=True)
                    deliver.checked=True
            except Exception as e:print("DYN scan error",type(e).__name__,flush=True)
            try:await asyncio.wait_for(WAKE.wait(),timeout=60-(time.time()-7)%60)
            except asyncio.TimeoutError:pass
