"""December 2026 XAU watchlist. No order execution."""
import asyncio, datetime as dt, time, math
from zoneinfo import ZoneInfo

# label, side, zone, confirmation, invalidation, objectives, rationale
PLANS = [
 ("MN1","BUY",3426,3455,"D1","W1",3426,[3500,3555,3627,3702],"Yillik minimum va 2025-yil qarshiligi"),
 ("W1","SELL",3854,3875,"D1","W1",3902,[3790,3745,3690,3570],"Dekabr maksimumi va W1 Fibo 61.8%"),
 ("D1","SELL",3711,3728,"H4","D1",3748,[3690,3657,3615,3568],"D1 Fibo 50% va takroriy cho‘qqilar"),
 ("H4","SELL",3677,3691,"H1","H4",3703,[3657,3630,3607,3568],"D1 Fibo 38.2% va oldingi cho‘qqilar"),
 ("D1","BUY",3551,3571,"H4","D1",3551,[3597,3615,3657,3690],"Noyabr va dekabr minimumlari"),
 ("H1","BUY",3604,3615,"M30","H1",3600,[3630,3649,3663],"24-dekabr minimumi va H1 Fibo"),
 ("H1","SELL",3657,3665,"M15","H1",3665,[3649,3630,3615],"24-dekabr ikki cho‘qqisi"),
]
MAP = """XAUUSD • 24.12.2026 rejasi
TF   🟢 BUY  |  🔴 SELL
MN1 3426–3455 | 3938–3960
W1 3500–3555 | 3854–3875
D1 3551–3571 | 3711–3728
H4 3567–3585 | 3677–3691
H1 3604–3615 | 3657–3665
M30 3617–3629 | 3648–3652
M15 3627–3631 | 3648–3650
M5 3630–3635 | 3639–3641
M1 3633–3635 | 3638–3641
Kichik TF zonalari oxirgi sessiyaga tegishli. Qayta tekshiring.
Faol rejalar (tasdiq TF)\n""" + "\n".join(f"{side} {lo}–{hi} ({tf})" for _,side,lo,hi,tf,*_ in PLANS) + """
Zonaga tegish entry emas. ChoCH va retestni alohida tekshiring.
Monitoring 4-yanvar 2027, 00:00 Toshkentgacha."""
END = int(dt.datetime(2027,1,4,tzinfo=ZoneInfo("Asia/Tashkent")).timestamp())
NY=ZoneInfo("America/New_York")
def boundary(t,tf):
    d=dt.datetime.fromtimestamp(t,NY)
    if tf in ("D1","W1"):
        return d.hour==17 and d.minute==0 and (tf=="D1" or d.weekday()==4)
    return t % {"H4":14400,"H1":3600,"M30":1800,"M15":900}[tf]==0

def evaluate(state,bar):
    t,o,h,l,c=bar # close timestamp
    if t<=state.get("last",0) or t>=END:return []
    state["last"]=t
    messages=[]
    for label,side,lo,hi,tf,stop,limit,targets,reason in PLANS:
        key=side+str(lo)
        status=state.get(key,"waiting")
        if status=="off":continue
        buy=side=="BUY"
        touched=h>=lo and l<=hi
        what=None
        if boundary(t,stop) and (c<limit if buy else c>limit):
            state[key]="off"
            what=f"⛔ Reja bekor • {stop} yopildi"
        elif status=="waiting" and touched:
            state[key]="watch"
            what="👀 Zona sinovda • tasdiq kutilmoqda"
        if state.get(key)=="watch" and boundary(t,tf) and (c>hi if buy else c<lo):
            state[key]="done"
            if (c<targets[0] if buy else c>targets[0]):
                what=f"✅ {tf} yopilish sharti bajarildi • retestni tekshiring"
            else:
                what="⚠️ Birinchi maqsad o‘tib ketdi • reja tugadi"
        if what:
            stamp=dt.datetime.fromtimestamp(t,ZoneInfo("Asia/Tashkent")).strftime("%d.%m %H:%M")
            messages.append(f"{what}\nXAUUSD {'🟢' if buy else '🔴'} {side} • {label} {lo}–{hi}\n"
                f"{stamp} Toshkent • {c:.2f}\n{reason}\n"
                f"Tasdiq: {tf} {'>' if buy else '<'} {hi if buy else lo}\n"
                f"Bekor: {stop} {'<' if buy else '>'} {limit}\n"
                "Maqsadlar: "+" → ".join(map(str,targets))+"\nAvtomatik entry yo‘q.")
    return messages

def closed(values,now):
    bars={}
    for item in values:
        t=int(dt.datetime.fromisoformat(item["datetime"]).replace(tzinfo=dt.timezone.utc).timestamp())+300
        d=dt.datetime.fromtimestamp(t-1,NY)
        if t>now or t>=END or d.weekday()==5 or (d.weekday()==6 and d.hour<18) or (d.weekday()==4 and d.hour>=17) or d.hour==17:
            continue
        o,h,l,c=[float(item[k]) for k in ("open","high","low","close")]
        if all(math.isfinite(x) for x in [o,h,l,c]) and 0<l<=min(o,c)<=max(o,c)<=h:
            bars[t]=(t,o,h,l,c)
    return sorted(bars.values())

async def poll_one(bot,client,slot,shared):
    from app import twelve_history, MARKET, db_url
    import psycopg
    async with await psycopg.AsyncConnection.connect(db_url(),connect_timeout=8) as conn:
        await conn.execute("CREATE TABLE IF NOT EXISTS sx_xau_dec26 (id int primary key, recipient bigint, state jsonb not null)")
        row=await (await conn.execute("SELECT recipient,state FROM sx_xau_dec26 WHERE id=%s FOR UPDATE SKIP LOCKED",(slot,))).fetchone()
        if not row or not row[0] or row[0]<1:return
        cid,state=row
        now=int(time.time())
        if now>=END:
            await bot.telegram(client,"sendMessage",{"chat_id":cid,"text":"XAUUSD • 24-dekabr rejasi tugadi. Zonalarni yangilang."})
            await conn.execute("UPDATE sx_xau_dec26 SET recipient=-abs(recipient) WHERE id=%s",(slot,))
            return
        d=dt.datetime.fromtimestamp(now-300,NY)
        if d.weekday()==5 or (d.weekday()==6 and d.hour<18) or (d.weekday()==4 and d.hour>=17) or d.hour==17:return
        from app import BASE_CACHE
        cached=BASE_CACHE.get("XAU/USD")
        if "bars" in shared:bars=shared["bars"]
        elif cached and cached[1] and 0<=now-cached[1][-1][0]-300<300:
            bars=[(r[0]+300,*r[1:5]) for r in cached[1][-300:] if r[0]+300<=now]
        else:
            response=await twelve_history(client,dict(symbol="XAU/USD",interval="5min",outputsize=300,timezone="UTC",apikey=MARKET))
            bars=closed(response.json()["values"],int(time.time()))
        shared["bars"]=bars
        if not bars or now-bars[-1][0]>420:return
        messages=[]
        prev=state.get("last",0)
        if prev and bars[0][0]>prev+300 and now-prev>86400:
            messages.append("⚠️ Kuzatuvda uzilish. Eski tasdiqlarni qayta tekshiring.")
            for k in list(state):
                if state[k]=="watch":state[k]="waiting"
        for bar in bars:
            notes=evaluate(state,bar)
            if now-bar[0]<=420:messages.extend(notes)
        if messages:
            await bot.telegram(client,"sendMessage",{"chat_id":cid,"text":"\n\n".join(messages)})
        await conn.execute("UPDATE sx_xau_dec26 SET state=%s WHERE id=%s",(psycopg.types.json.Jsonb(state),slot))

async def each_chat(fn,bot,client):
    shared={}
    for slot in (1,2):
        try:await fn(bot,client,slot,shared)
        except Exception as exc:
            print("Telegram delivery",fn.__name__,slot,type(exc).__name__,flush=True)

async def worker(bot):
    import httpx
    async with httpx.AsyncClient(timeout=15) as client:
        while True:
            try:
                await each_chat(poll_one,bot,client)
                if time.time()>=END:return
            except asyncio.CancelledError:raise
            except Exception as exc:
                print("XAU monitor:",type(exc).__name__,flush=True)
            await asyncio.sleep(300-(time.time()-40)%300)

SECOND_HASH="3307feedc8e2887e307451a41b4de5f2d0689e46f48453ee88e226502074f642"
PAIR_HASH="41e35cb7814864b188bf4257df1dd100442f3dc86e1639b72b0d9bb24dc27206"
TABLE="CREATE TABLE IF NOT EXISTS sx_xau_dec26 (id int primary key, recipient bigint, state jsonb not null)"

async def verified(bot,client):
    me=await bot.telegram(client,"getMe",{})
    return me.get("username","").lower()=="iajavob_bot"

async def command(bot,update):
    import hashlib, hmac
    m=update.get("message") or {}
    parts=str(m.get("text") or "").split()
    if not parts:return False
    cmd,_,mention=parts[0].lower().partition("@")
    if mention and mention!="iajavob_bot":return False
    arg=parts[1] if len(parts)==2 else ""
    pairing=cmd in ("/start","/xau") and arg.startswith("xau_")
    if not pairing and cmd not in ("/xau","/xau_stop","/pro","/pro_on","/pro_stop"):return False
    chat=m.get("chat") or {}
    cid=chat.get("id")
    if (chat.get("type")!="private" or type(cid)!=int or cid<=0 or
        m.get("from",{}).get("id")!=cid or m.get("from",{}).get("is_bot") or
        m.get("business_connection_id") or m.get("forward_origin")):return True
    digest=hashlib.sha256(arg[4:].encode()).hexdigest()
    invite=2 if hmac.compare_digest(digest,SECOND_HASH) else 1 if hmac.compare_digest(digest,PAIR_HASH) else 0
    valid=pairing and bool(invite)
    import httpx, psycopg
    from psycopg.types.json import Jsonb
    from app import db_url
    async with httpx.AsyncClient(timeout=12) as client:
        if not await verified(bot,client):return True
        async def explain():
            await bot.telegram(client,"sendMessage",{"chat_id":cid,"text":(
                "XAUUSD uchun bu chat ulanmagan yoki ulanish kodi yaroqsiz. "
                "ChatGPT bergan shaxsiy havolani ochib START ni bosing. "
                "Havola ishlamasa, /start xau_ bilan boshlanadigan to‘liq buyruqni shu yerga yuboring. "
                "So‘ng /xau ni bosing.")})
            print("XAU_ALERT private activation instructions sent",flush=True)
            return True
        if pairing and not valid:return await explain()
        async with await psycopg.AsyncConnection.connect(db_url(),connect_timeout=8) as conn:
            await conn.execute(TABLE)
            await conn.execute("INSERT INTO sx_xau_dec26 VALUES(1,NULL,'{}'),(2,NULL,'{}') ON CONFLICT DO NOTHING")
            rows=await (await conn.execute("SELECT id,recipient,state FROM sx_xau_dec26 WHERE id IN (1,2) ORDER BY id FOR UPDATE")).fetchall()
            linked=next((i for i,c,_ in rows if c and abs(c)==cid),None)
            if valid and linked and linked!=invite:
                await bot.telegram(client,"sendMessage",{"chat_id":cid,"text":"Bu hisob allaqachon ulangan. Havolani boshqa Telegram hisobingizdan oching."})
                return True
            slot=linked or (invite if valid else None)
            if not slot:return await explain()
            owner,state=next((c,d) for i,c,d in rows if i==slot)
            first_link=owner is None
            if owner is None and not valid:return await explain()
            if owner is not None and abs(owner)!=cid:
                if valid:
                    await bot.telegram(client,"sendMessage",{"chat_id":cid,"text":"Bu havola boshqa chatga bog‘langan. Asl chatdan foydalaning."})
                    print("XAU_ALERT link already bound",flush=True)
                    return True
                return await explain()
            if cmd in ("/pro","/pro_on","/pro_stop"):
                await pro_command(conn,bot,client,cid,cmd,update["update_id"],owner,slot)
                return True
            if update["update_id"]==state.get("cmd"):return True
            if time.time()>=END:
                reply="XAUUSD rejasi tugagan."
            elif cmd=="/xau_stop":
                owner=-cid
                reply="XAUUSD xabarlari to‘xtatildi."
            elif owner and owner<0 and not pairing:
                reply="XAUUSD o‘chirilgan. Ulanish havolasini qayta oching."
            else:
                if owner!=cid:state={"last":int(time.time())}
                owner=cid
                reply=MAP+"\n/xau — zonalar\n/xau_stop — to‘xtatish"
            if first_link and valid:
                owner=cid
                reply="✅ Telegram hisobi ulandi. /pro — SignalX PRO, /pro_stop — PRO xabarlarini to‘xtatish.\n"+reply
                print("XAU_ALERT pairing accepted slot",slot,flush=True)
            state["cmd"]=update["update_id"]
            await conn.execute("UPDATE sx_xau_dec26 SET recipient=%s,state=%s WHERE id=%s",(owner,Jsonb(state),slot))
            await bot.telegram(client,"sendMessage",{"chat_id":cid,"text":reply})
    print("XAU_ALERT private command completed",flush=True)
    return True

async def run(bot):
    import httpx, psycopg
    from app import db_url
    if not bot.enabled:return
    while True:
        try:
            async with httpx.AsyncClient(timeout=12) as client:
                if not await verified(bot,client):
                    print("XAU_ALERT wrong bot, disabled",flush=True)
                    return
            async with await psycopg.AsyncConnection.connect(db_url(),connect_timeout=8) as conn:
                await conn.execute(TABLE)
            print("XAU_ALERT iajavob_bot verified, storage ready",flush=True)
            await asyncio.gather(worker(bot),pro_loop(bot))
            return
        except Exception as exc:
            print("XAU_ALERT initialization:",type(exc).__name__,flush=True)
            await asyncio.sleep(60)

# PRO is independent of the dated plan. Only the paired chat identity is shared.
PRO="🔷 SIGNALX PRO • XAU/USD"
SYMBOL="XAU/USD"
PRO_TABLE="""CREATE TABLE IF NOT EXISTS sx_pro_notify
(id int primary key, recipient bigint not null, enabled boolean not null, data jsonb not null)"""
def localstamp(t):
    return dt.datetime.fromtimestamp(t,ZoneInfo("Asia/Tashkent")).strftime("%d.%m %H:%M")

async def pro_row(conn,owner,slot):
    await conn.execute(PRO_TABLE)
    if owner:
        await conn.execute("INSERT INTO sx_pro_notify VALUES(%s,%s,%s,'{}') ON CONFLICT DO NOTHING",(slot,abs(owner),True))
    return await (await conn.execute("SELECT recipient,enabled,data FROM sx_pro_notify WHERE id=%s FOR UPDATE",(slot,))).fetchone()

async def pro_command(conn,bot,client,cid,cmd,uid,owner,slot):
    from psycopg.types.json import Jsonb
    row=await pro_row(conn,owner,slot)
    if not row or row[0]!=cid:return
    _,enabled,data=row
    if data.get("cmd")==uid:return
    if cmd!="/pro":
        enabled=cmd=="/pro_on"
        if enabled:data.pop("seen",None)
    data["cmd"]=uid
    lines=[PRO,"Bildirishnomalar "+("yoqilgan" if enabled else "o‘chiq")]
    if data.get("snapshot"):
        lines.append("Oxirgi hisob • "+localstamp(data["at"])+" Toshkent")
        if time.time()-data["at"]>420:
            lines.append("Arxiv • yangi signal sifatida ishlatmang.")
        lines.extend(data["snapshot"])
    else:lines.append("Hisoblash kutilmoqda.")
    lines.append("/pro_on • yoqish   /pro_stop • to‘xtatish")
    await conn.execute("UPDATE sx_pro_notify SET enabled=%s,data=%s WHERE id=%s",(enabled,Jsonb(data),slot))
    await bot.telegram(client,"sendMessage",{"chat_id":cid,"text":"\n".join(lines)[:4000]})
    print("SXPRO private command sent",flush=True)

def plan_text(plan):
    return " • ".join(f"{name} {plan[key]:.2f}" for key,name in
        (("entry","Entry"),("sl","SL"),("tp1","TP1"),("tp2","TP2")) if isinstance(plan.get(key),(float,int)))

def render_zone(result,close,fresh):
    z=result.get("zone")
    if not z:return None
    frame=result["frame"]
    signal=fresh and result["signal"] in ("BUY","SELL")
    title="✅ SIGNAL" if signal else "👁 ZONA"
    prices=f'{z["low"]:.2f}–{z["high"]:.2f}'
    line=f'{frame} • {title} {z["side"]} {prices}\n{z["label"]} • {localstamp(close)}'
    if signal:line+="\nSham zonadan qaytib yopildi\n"+plan_text(result["plan"])+" (1.5R / 2.5R)"
    return line, f'{z["side"]}:{prices}',signal

async def pro_scan(client):
    import app, analysis_terminal as terminal
    now=int(time.time())
    active=app.gold_session_open(now)
    if not app.analysis_enabled(SYMBOL):return ["Tahlil o‘chirilgan."],{}
    frames=("M5","M15","M30","H1","H4","D1","M1")
    if app.BOT_ONLY:
        try:
            rows=await app.twelve_candles(client,SYMBOL)
            app.BASE_CACHE[SYMBOL]=(now//300,rows)
        except Exception as e:print("SXPRO M5",type(e).__name__,flush=True)
        for frame in ("H4","D1","M1"):
            src=app.display_source(SYMBOL,frame)
            if len(src.get("bars",[]))>=400 and (not active or now-src["close"]<app.TIMEFRAMES[frame][1]):continue
            try:await app.native_bars(client,SYMBOL,frame,5000 if frame=="M1" else 400,priority=True)
            except Exception as e:print("SXPRO",frame,type(e).__name__,flush=True)
    snapshot=[];events={};missing=[]
    if not active:snapshot.append("Bozor yopiq • tarixiy zonalar, signal yo‘q.")
    for frame in frames:
        try:
            feed=app.display_source(SYMBOL,frame)
            close=feed.get("close",0)
            fresh=active and app.terminal_freshness(frame,feed)=="FRESH" and 0<=time.time()-close<app.TIMEFRAMES[frame][1]
            if len(feed.get("bars",[]))<40 or (active and not fresh):
                missing.append(frame);continue
            paired=await app.terminal_peer(frame,False)
            result=await asyncio.to_thread(terminal.analyze,"multi",feed["bars"],frame,paired)
            item=render_zone(result,close,fresh)
            if not item:continue
            line,key,signal=item
            snapshot.append(line)
            if fresh:
                events[frame]=(key,line)
                if signal and time.time()-close<300:events[frame+"!"]=(str(close),line)
        except Exception as exc:
            missing.append(frame)
            print("SXPRO calc",frame,type(exc).__name__,flush=True)
    if active:
        for name,group in app.STATES[SYMBOL].get("strategy_signal_history",{}).items():
            for frame,history in group.items():
                for s in history[-6:]:
                    close=s.get("candle_close") or 0
                    if not 0<=time.time()-close<300:continue
                    line=f'✅ SIGNAL • {name.upper()} {frame} {s["side"]} • {localstamp(close)}\n{s["signal_origin"]} {s["trade_scope"]}\n'+plan_text(s["levels"])
                    events["engine:"+name+frame+s["trade_scope"]]=(s["id"],line)
                    snapshot.append(line)
    if not events and active and not snapshot:snapshot.append("Hozircha tasdiqlangan signal yoki umumiy zona yo‘q.")
    if missing:snapshot.append("Ma’lumot yetarli emas: "+", ".join(missing))
    return snapshot,events

def pro_changes(data,events):
    seen=data.setdefault("seen",{})
    notes=[]
    for key,(identity,line) in events.items():
        if seen.get(key)!=identity and line not in notes:notes.append(line)
        seen[key]=identity
    return notes

async def pro_one(bot,client,slot,shared):
    import app, psycopg
    from psycopg.types.json import Jsonb
    async def db():return await psycopg.AsyncConnection.connect(app.db_url(),connect_timeout=8)
    async with await db() as conn:
        await conn.execute(TABLE)
        auth=await (await conn.execute("SELECT recipient FROM sx_xau_dec26 WHERE id=%s",(slot,))).fetchone()
        if not auth or not auth[0]:
            if slot==1:print("SXPRO awaiting linked chat",flush=True)
            return
        cid,enabled,data=await pro_row(conn,auth[0],slot)
        if cid!=abs(auth[0]):
            print("SXPRO recipient mismatch",flush=True)
            return
        if not enabled and not data:
            await conn.execute("UPDATE sx_pro_notify SET enabled=true WHERE id=%s",(slot,))
        elif not enabled:
            print("SXPRO paused by command",flush=True)
            return
        print("SXPRO verified subscription",flush=True)
        if not app.gold_session_open(time.time()) and data.get("closed") and not any("Ma’lumot yetarli emas" in s for s in data.get("snapshot",[])) and time.time()-data.get("at",0)<3600:return
    if "scan" not in shared:shared["scan"]=await pro_scan(client)
    snapshot,events=shared["scan"]
    print("SXPRO calculated",len(snapshot),len(events),flush=True)
    async with await db() as conn:
        row=await pro_row(conn,None,slot)
        if not row or row[0]!=cid or not row[1]:return
        data=row[2]
        notes=pro_changes(data,events)
        data.update(snapshot=snapshot,at=int(time.time()),closed=not app.gold_session_open(time.time()))
        if not data.get("started"):
            notes=["PRO xabarlari ulandi • /pro • /pro_stop"]+snapshot
            data["started"]=True
        if notes:
            msg=PRO+"\nToshkent • "+localstamp(data["at"])+"\n\n"+"\n\n".join(notes)
            await bot.telegram(client,"sendMessage",{"chat_id":cid,"text":msg[:4000]})
        await conn.execute("UPDATE sx_pro_notify SET data=%s WHERE id=%s",(Jsonb(data),slot))
        print("SXPRO scan complete",len(events),"events",len(notes),"sent",flush=True)

async def pro_loop(bot):
    import httpx
    async with httpx.AsyncClient(timeout=15) as client:
        while True:
            try:await each_chat(pro_one,bot,client)
            except Exception as e:print("SXPRO error",type(e).__name__,flush=True)
            await asyncio.sleep(300-(time.time()-14)%300)
