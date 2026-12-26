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

async def poll(bot,client):
    from app import twelve_history, MARKET, db_url
    import psycopg
    async with await psycopg.AsyncConnection.connect(db_url(),connect_timeout=8) as conn:
        await conn.execute("CREATE TABLE IF NOT EXISTS sx_xau_dec26 (id int primary key, recipient bigint, state jsonb not null)")
        row=await (await conn.execute("SELECT recipient,state FROM sx_xau_dec26 WHERE id=1 FOR UPDATE SKIP LOCKED")).fetchone()
        if not row or not row[0] or row[0]<1:return
        cid,state=row
        now=int(time.time())
        if now>=END:
            await bot.telegram(client,"sendMessage",{"chat_id":cid,"text":"XAUUSD • 24-dekabr rejasi tugadi. Zonalarni yangilang."})
            await conn.execute("UPDATE sx_xau_dec26 SET recipient=NULL WHERE id=1")
            return
        d=dt.datetime.fromtimestamp(now-300,NY)
        if d.weekday()==5 or (d.weekday()==6 and d.hour<18) or (d.weekday()==4 and d.hour>=17) or d.hour==17:return
        response=await twelve_history(client,dict(symbol="XAU/USD",interval="5min",outputsize=300,timezone="UTC",apikey=MARKET))
        bars=closed(response.json()["values"],int(time.time()))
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
        await conn.execute("UPDATE sx_xau_dec26 SET state=%s WHERE id=1",(psycopg.types.json.Jsonb(state),))

async def worker(bot):
    import httpx
    async with httpx.AsyncClient(timeout=15) as client:
        while True:
            try:
                await poll(bot,client)
                if time.time()>=END:return
            except asyncio.CancelledError:raise
            except Exception as exc:
                print("XAU monitor:",type(exc).__name__,flush=True)
            await asyncio.sleep(300-(time.time()-40)%300)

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
    if not pairing and cmd not in ("/xau","/xau_stop"):return False
    chat=m.get("chat") or {}
    cid=chat.get("id")
    if (chat.get("type")!="private" or type(cid)!=int or cid<=0 or
        m.get("from",{}).get("id")!=cid or m.get("from",{}).get("is_bot") or
        m.get("business_connection_id") or m.get("forward_origin")):return True
    valid=pairing and hmac.compare_digest(hashlib.sha256(arg[4:].encode()).hexdigest(),PAIR_HASH)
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
            await conn.execute("INSERT INTO sx_xau_dec26 VALUES(1,NULL,'{}') ON CONFLICT DO NOTHING")
            owner,state=await (await conn.execute("SELECT recipient,state FROM sx_xau_dec26 WHERE id=1 FOR UPDATE")).fetchone()
            if owner is None and not valid:return await explain()
            if owner is not None and abs(owner)!=cid:
                if valid:
                    await bot.telegram(client,"sendMessage",{"chat_id":cid,"text":"Bu havola boshqa chatga bog‘langan. Asl chatdan foydalaning."})
                    print("XAU_ALERT link already bound",flush=True)
                    return True
                return await explain()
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
            state["cmd"]=update["update_id"]
            await conn.execute("UPDATE sx_xau_dec26 SET recipient=%s,state=%s WHERE id=1",(owner,Jsonb(state)))
            await bot.telegram(client,"sendMessage",{"chat_id":cid,"text":reply})
    print("XAU_ALERT private command completed",flush=True)
    return True

async def run(bot):
    import httpx, psycopg
    from app import db_url
    if not bot.enabled:return
    while time.time()<END:
        try:
            async with httpx.AsyncClient(timeout=12) as client:
                if not await verified(bot,client):
                    print("XAU_ALERT wrong bot, disabled",flush=True)
                    return
            async with await psycopg.AsyncConnection.connect(db_url(),connect_timeout=8) as conn:
                await conn.execute(TABLE)
            print("XAU_ALERT iajavob_bot verified, storage ready",flush=True)
            await worker(bot)
            return
        except Exception as exc:
            print("XAU_ALERT initialization:",type(exc).__name__,flush=True)
            await asyncio.sleep(60)
