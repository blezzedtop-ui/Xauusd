"""Private display-only TradingView relay and independent OpenAI review."""
import asyncio,datetime as dt,hashlib,json,math,os,re,secrets,time
from zoneinfo import ZoneInfo
from fastapi.responses import JSONResponse
import httpx

ROOT="/api/alerts/tradingview"
HOST="https://signalx-ai-v2.onrender.com"
CMDS={"/gpt_status","/gpt","/master","/tv","/tv_setup","/tv_stop","/pine"}
SOURCES={"52.89.214.238","34.212.75.30","54.218.53.128","52.32.178.7"}
TZ=ZoneInfo("Asia/Tashkent")
MODEL=os.getenv("OPENAI_MODEL","gpt-6.1-terra")
PROVIDER_STATE={}
SYSTEM=("Only analyze the supplied XAUUSD snapshot. Answer in Uzbek. "
        "First line exactly BUY, SELL or WAIT, followed by up to five short sentences. "
        "Use only the supplied prices. Closed market or stale data requires WAIT. No orders.")
EXPLABS_PROBE_NONCE="telegram-gpt-free-v1-20261226"
LOCK=asyncio.Lock()
READY=asyncio.Event()
NOTIFY=asyncio.Event()
DDL=[
"CREATE TABLE IF NOT EXISTS sx_tv_feed (cid bigint PRIMARY KEY, route text UNIQUE NOT NULL)",
"""CREATE TABLE IF NOT EXISTS sx_tv_inbox (
id text PRIMARY KEY, cid bigint NOT NULL REFERENCES sx_tv_feed(cid) ON DELETE CASCADE,
stamp bigint NOT NULL, body text NOT NULL, sent boolean NOT NULL DEFAULT false,
tries int NOT NULL DEFAULT 0, retry bigint NOT NULL DEFAULT 0)""",
"CREATE TABLE IF NOT EXISTS sx_gpt_calls (cid bigint, uid bigint, created bigint, PRIMARY KEY(cid,uid))"]
def digest(v):return hashlib.sha256(v.encode()).hexdigest()
def stamp(t):return dt.datetime.fromtimestamp(t,TZ).strftime("%d.%m %H:%M:%S")
def key():return os.getenv("OPENAI_API_KEY","").strip()
def exp_key():return os.getenv("EXPLABS_API_KEY","").strip()
def configured():return bool(key() or exp_key())
def mark(provider,status):
    PROVIDER_STATE[provider]=(status,time.time())
    print("SX GPT",provider,status,flush=True)
def provider_status():
    lines=["🤖 GPT · ulanish holati"]
    for name,present,label in (("openai",key(),"OpenAI API"),("experiential",exp_key(),"Experiential GPT")):
        last=PROVIDER_STATE.get(name)
        if not present:status="kalit yo‘q"
        elif last:status=last[0]+" · "+stamp(last[1])
        else:status="kalit mavjud, javob hali tekshirilmagan"
        lines.extend(["",label,status])
    lines.extend(["","OpenAI mavjud bo‘lsa birinchi, Experiential bepul GPT zaxira.",
                  "Faqat qo‘lda /gpt yoki /master. 10 so‘rov/24 soat, 30 soniya oralig‘i."])
    return "\n".join(lines)
async def db():
    import psycopg,app
    return await psycopg.AsyncConnection.connect(app.db_url(),connect_timeout=4)
async def init():
    if READY.is_set():return
    async with LOCK:
        if not READY.is_set():
            async with await db() as c:
                for statement in DDL:await c.execute(statement)
            READY.set()
            print("SX links storage ready; OpenAI configured",bool(key()),"Experiential configured",bool(exp_key()),flush=True)

def decode(data,now):
    if not isinstance(data,dict) or set(data)!={"channel","ticker","tf","event","close","ts"}:raise ValueError()
    if not all(type(v)==str for v in data.values()):raise ValueError()
    ch=data["channel"];tf=data["tf"];price=data["close"];event=data["event"]
    if not re.fullmatch("[0-9a-f]{48}",ch) or data["ticker"]!="XAUUSD":raise ValueError()
    if not re.fullmatch(r"(?:[1-9][0-9]{0,3}|[1-9]?[DWM])",tf):raise ValueError()
    if event not in ("BUY","SELL","CROSS","ZONE","TEST"):raise ValueError()
    if not re.fullmatch(r"[0-9]{1,8}(?:[.][0-9]{1,8})?",price) or float(price)<=0:raise ValueError()
    t=int(dt.datetime.strptime(data["ts"],"%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp())
    if not -30<=now-t<=300:raise ValueError()
    text=f"📺 TradingView • XAUUSD • {event}\nInterval {tf} • {price}\n{stamp(t)} Toshkent • faqat ko‘rish uchun"
    return digest(ch),digest(ch+text+str(t)),t,text

async def accept(data):
    h,ident,t,body=decode(data,int(time.time()))
    async with await db() as c:
        row=await (await c.execute("SELECT cid FROM sx_tv_feed WHERE route=%s FOR UPDATE",(h,))).fetchone()
        if not row:return 403
        cid=row[0]
        exists=await (await c.execute("SELECT 1 FROM sx_tv_inbox WHERE id=%s",(ident,))).fetchone()
        if exists:return 200
        n=await (await c.execute("SELECT count(*) FROM sx_tv_inbox WHERE cid=%s AND stamp>%s",(cid,int(time.time())-60))).fetchone()
        if n[0]>=12:return 429
        await c.execute("INSERT INTO sx_tv_inbox(id,cid,stamp,body) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING",(ident,cid,t,body))
    NOTIFY.set()
    return 202

async def webhook(request):
    # Trust only the edge-provided original client IP, never arbitrary X-Forwarded-For.
    ip=request.headers.get("cf-connecting-ip") if os.getenv("RENDER")=="true" else None
    if (ip or request.client.host) not in SOURCES:return JSONResponse({"ok":False},403)
    if not READY.is_set():return JSONResponse({"ok":False},503)
    try:
        async with asyncio.timeout(2.4):
            raw=bytearray()
            async for chunk in request.stream():
                if len(raw)+len(chunk)>1024:return JSONResponse({"ok":False},413)
                raw.extend(chunk)
            status=await accept(json.loads(raw))
    except (ValueError,TypeError,OverflowError):status=400
    except Exception:status=503
    return JSONResponse({"ok":status<300},status)

async def send_one(bot,client):
    now=int(time.time())
    async with await db() as c:
        rec=await (await c.execute("SELECT id,cid,body,tries FROM sx_tv_inbox WHERE NOT sent AND tries<5 AND retry<=%s AND stamp>%s ORDER BY stamp LIMIT 1 FOR UPDATE SKIP LOCKED",(now,now-900))).fetchone()
        if not rec:return False
        ident,cid,body,tries=rec
        try:await bot.telegram(client,"sendMessage",{"chat_id":cid,"text":body})
        except Exception:
            await c.execute("UPDATE sx_tv_inbox SET tries=tries+1,retry=%s WHERE id=%s",(now+5*2**tries,ident))
        else:
            await c.execute("UPDATE sx_tv_inbox SET sent=true WHERE id=%s",(ident,))
            print("SX TV notification delivered",flush=True)
    return True

async def relay(bot):
    if not bot.enabled:return
    async with httpx.AsyncClient(timeout=8) as client:
        cleanup=0
        while True:
            try:
                await init()
                if bot.ready:
                    NOTIFY.clear()
                    now=int(time.time())
                    if cleanup<now:
                        async with await db() as c:
                            await c.execute("DELETE FROM sx_tv_inbox WHERE stamp<%s",(now-86400,))
                            await c.execute("DELETE FROM sx_gpt_calls WHERE created<%s",(now-172800,))
                        cleanup=now+3600
                    while await send_one(bot,client):await asyncio.sleep(1)
                    try:await asyncio.wait_for(NOTIFY.wait(),10)
                    except asyncio.TimeoutError:pass
                else:await asyncio.sleep(1)
            except Exception as e:
                print("SX TV relay",type(e).__name__,flush=True)
                await asyncio.sleep(15)

async def tv(cid,cmd):
    await init()
    async with await db() as c:
        if cmd=="/tv_stop":
            await c.execute("DELETE FROM sx_tv_feed WHERE cid=%s",(cid,))
            return "TradingView kanali va oxirgi xabarlari o‘chirildi. Eski alertni TradingView’da ham to‘xtating."
        if cmd=="/tv_setup":
            channel=secrets.token_hex(24)
            await c.execute("DELETE FROM sx_tv_feed WHERE cid=%s",(cid,))
            await c.execute("INSERT INTO sx_tv_feed(cid,route) VALUES(%s,%s)",(cid,digest(channel)))
            template='{"channel":"'+channel+'","ticker":"{{ticker}}","tf":"{{interval}}","event":"CROSS","close":"{{close}}","ts":"{{timenow}}"}'
            return ("📺 TradingView • shaxsiy kanal\nEski ulanish bekor qilindi. Bu xabarni boshqalarga bermang.\n"
                    "XAUUSD → Create alert → Webhook URL\n"+HOST+ROOT+"\n\nMessage maydoniga faqat quyidagi JSON ni qo‘ying\n"+template+
                    "\n\nCROSS o‘rniga BUY, SELL yoki ZONE yozish mumkin. /pine — indikator misoli. /tv — holat. /tv_stop — o‘chirish. Render uyg‘onayotganda alert kechikishi yoki yo‘qolishi mumkin.")
        row=await (await c.execute("SELECT i.stamp,i.body FROM sx_tv_feed f LEFT JOIN sx_tv_inbox i ON i.cid=f.cid AND i.stamp>%s WHERE f.cid=%s ORDER BY i.stamp DESC LIMIT 1",(int(time.time())-86400,cid))).fetchone()
        if not row:return "📺 TradingView ulanmagan. /tv_setup — shaxsiy kanal yaratish."
        return row[1] if row[1] else "📺 Kanal tayyor. Oxirgi 24 soatda alert kelmagan. /tv_setup qayta bosilsa eski kanal bekor bo‘ladi."

PINE="""//@version=6
indicator("SignalX EMA 20/50", overlay=true)
fast = ta.ema(close, 20)
slow = ta.ema(close, 50)
up = ta.crossover(fast, slow)
down = ta.crossunder(fast, slow)
plot(fast, color=color.aqua)
plot(slow, color=color.orange)
alertcondition(up and barstate.isconfirmed, "BUY", "BUY")
alertcondition(down and barstate.isconfirmed, "SELL", "SELL")"""

def review_data(s,pro):
    import sx_research as sx
    now=time.time()
    ready=bool(s.get("active") and s.get("opened") and 0<=now-s.get("at",0)<150)
    pr=bool(ready and pro.get("_enabled") and not pro.get("closed") and 0<=now-pro.get("at",0)<360)
    t=s.get("trends",{})
    macro=sx.consensus(t,("D1","H4","H1"))
    micro=sx.consensus(t,("M30","M15","M5"))
    def current(book):
        return {v["side"] for v in book.values() if v.get("status")=="OPEN" and 0<=now-v["at"]<600}
    pside=current(pro.get("book",{})) if pr else set()
    level="WAIT"
    if not ready:reason="Bozor yopiq yoki XAU ma’lumoti eskirgan"
    elif sx.gate(now):reason=sx.gate(now)
    elif not pr:reason="PRO faol yoki yangi emas"
    elif macro!=micro or macro not in ("BUY","SELL"):reason="Katta va kichik TF mos emas"
    elif pside!={macro}:reason="PRO bilan bir xil yo‘nalishdagi yangi tasdiq yo‘q"
    else:
        level=macro
        reason="Trendlar va PRO mos. Bu virtual kuzatuv."
    details=(f"XAU • global {macro} / lokal {micro}\n"+
             ("PRO • "+(", ".join(sorted(pside)) or "faol signal yo‘q") if pr else "PRO • o‘chiq, yopiq yoki eskirgan")+
             f"\nTexnik xulosa • {level} — {reason}")
    return details,ready,pr,level

def prompt(s,pro,q):
    import sx_research as sx
    details,ready,pr,_=review_data(s,pro)
    data=(stamp(s["at"])+" Toshkent\n"+details+"\n"+s["body"]+"\n"+sx.trend_text(s)+"\n"+sx.liquidity(s)+"\n"+sx.news())
    if pr:data+="\nPRO\n"+"\n".join(pro.get("snapshot",[]))[:850]
    return ("XAUUSD tahlilini o‘zbek tilida tekshir. Faqat berilgan raqamlardan foydalan. "
            "Ikki asosiy dalil, qarshi dalil va bekor bo‘lish shartini ayt. "
            "Birinchi qator faqat BUY, SELL yoki WAIT bo‘lsin. Yangi tasdiq bo‘lmasa, bozor yopiq yoki ma’lumot eski bo‘lsa WAIT. "
            "Order bermagin.\n"+data[:2950]+"\nSavol: "+q[:300])

async def reserve(cid,uid):
    await init()
    now=int(time.time())
    async with await db() as c:
        await c.execute("SELECT pg_advisory_xact_lock(644313847)")
        count,last=await (await c.execute("SELECT count(*),max(created) FROM sx_gpt_calls WHERE cid=%s AND created>%s",(cid,now-86400))).fetchone()
        if count>=10 or (last and now-last<30):return False
        inserted=await (await c.execute("INSERT INTO sx_gpt_calls VALUES(%s,%s,%s) ON CONFLICT DO NOTHING RETURNING uid",(cid,uid,now))).fetchone()
        return bool(inserted)

def parse_answer(out):
    if not isinstance(out,str) or not out.strip():return None,None
    out=out.strip()
    side=out.splitlines()[0].strip().strip("*").strip().upper()
    if side not in ("BUY","SELL","WAIT"):return None,None
    return out[:1500],side

async def direct_answer(client,question,timeout):
    try:
        async with asyncio.timeout(timeout):
            r=await client.post("https://api.openai.com/v1/responses",headers={"Authorization":"Bearer "+key()},
                json={"model":MODEL,"input":question,"store":False,"max_output_tokens":950,"instructions":SYSTEM},timeout=timeout,follow_redirects=False)
            if r.status_code!=200:
                mark("openai","HTTP "+str(r.status_code));return None,None
            data=r.json()
            if data.get("status")!="completed":
                mark("openai","javob tugallanmagan");return None,None
            out="\n".join(part["text"] for item in data.get("output",[]) if item.get("type")=="message"
                for part in item.get("content",[]) if part.get("type")=="output_text")
            out,side=parse_answer(out)
            if not out:
                mark("openai","javob formati tasdiqlanmadi");return None,None
            mark("openai","ONLINE")
            return "🤖 OpenAI API · "+MODEL+"\n\n"+out,side
    except Exception:
        mark("openai","javob olinmadi");return None,None

def allowed_exp_model(mid):
    # Use only discovered, text-capable, exact free GPT routes. Never buy credits
    # or fall back to a paid alias or a different model family.
    slug=mid.removesuffix(":free").split("/")[-1]
    return bool(re.fullmatch(r"(?:(?:[a-z0-9._-]+/)?gpt-6-luna|openai/gpt-[a-z0-9.-]+):free",mid)) and "decision" not in slug

async def experiential_answer(client,question,timeout=14,probe=False):
    import app
    try:
        async with asyncio.timeout(timeout):
            if not exp_key() or not app.AI_SETTINGS["free"]:
                mark("experiential","bepul rejim o‘chiq");return None,None
            if app.EXPLABS_RETRY_UNTIL>time.time():
                mark("experiential","vaqtinchalik cheklov");return None,None
            await app.refresh_catalog(client)
            models=[m for m in app.unique_free() if allowed_exp_model(m) and app.COOLDOWN.get(m,0)<=time.time()]
            if not models:
                mark("experiential","tasdiqlangan bepul GPT topilmadi");return None,None
            model=sorted(models,key=lambda m:(app.exp_model_key(m)!="gpt-6-luna",m))[0]
            quota=await app.refresh_free_quota(client,force=True)
            if not quota.get("available") or quota.get("remaining",0)<len(question.encode("utf-8"))+len(SYSTEM.encode("utf-8"))+8192:
                mark("experiential","bepul token qoldig‘i yetarli emas yoki tasdiqlanmadi");return None,None
            r=await client.post("https://api.experientiallabs.ai/v1/chat/completions",
                headers={"Authorization":"Bearer "+exp_key()},json={"model":model,"messages":[
                    {"role":"system","content":SYSTEM},{"role":"user","content":question}],"max_tokens":64 if probe else 650},
                timeout=timeout,follow_redirects=False)
            if r.status_code!=200:
                app.exp_diag_result(model,app.pro_pilot.diagnostic_reason(r.status_code),r.status_code)
                mark("experiential","HTTP "+str(r.status_code));return None,None
            out,side=parse_answer(r.json()["choices"][0]["message"]["content"])
            if not out:
                app.exp_diag_result(model,"INVALID_RESPONSE_FORMAT",200)
                mark("experiential","javob formati tasdiqlanmadi");return None,None
            app.exp_diag_result(model,None,200)
            mark("experiential","ONLINE "+model)
            return "🤖 Experiential GPT · "+model+"\n\n"+out,side
    except Exception:
        mark("experiential","javob olinmadi");return None,None

async def startup_gpt_probe(bot):
    # One explicitly requested, small free connectivity check; does not run at
    # every Render wake and does not make automatic billable OpenAI completions.
    import app
    if not bot.enabled or not exp_key():return
    for _ in range(90):
        if bot.ready and app.STORE_OK:break
        await asyncio.sleep(1)
    else:return
    try:
        if not await asyncio.to_thread(app.claim_explabs_probe,EXPLABS_PROBE_NONCE):return
        async with httpx.AsyncClient(timeout=18,follow_redirects=False) as client:
            await experiential_answer(client,"Connectivity test, no market data. Reply with WAIT only.",timeout=22,probe=True)
    except Exception:
        mark("experiential","ulanish sinovi bajarilmadi")

async def review(client,cid,uid,question):
    if not configured():return "GPT • API kaliti ulanmagan",None
    if not await reserve(cid,uid):return "GPT • takroriy so‘rov yoki limit (30 soniya, 10 so‘rov/24 soat)",None
    if key():
        answer,side=await direct_answer(client,question,7 if exp_key() else 12)
        if answer:return answer,side
    if exp_key():
        answer,side=await experiential_answer(client,question,10 if key() else 14)
        if answer:return answer,side
    return "GPT javob bermadi.\n"+provider_status(),None

async def handle(client,cid,cmd,args,uid,s,pro,state):
    if cmd=="/gpt_status":return provider_status()
    if cmd=="/pine":return "Pine Editor uchun EMA misoli. XAUUSD grafigida BUY va SELL uchun alohida alert qo‘ying. Message maydoniga /tv_setup JSON namunasi kerak.\n\n"+PINE
    if cmd.startswith("/tv"):
        out=await tv(cid,cmd)
        if cmd=="/tv":out+="\nhttps://www.tradingview.com/chart/?symbol=OANDA%3AXAUUSD\nWebhook uchun mos pullik tarif zarur."
        return out
    if not s:return "Tahlil yuklanmoqda. Bir daqiqadan so‘ng qayta tekshiring."
    content=prompt(s,pro," ".join(args))
    if cmd=="/gpt" and not configured():
        return "OpenAI API ulanmagan. Plus uchun tayyor so‘rovni quyidan nusxalab ChatGPT’ga yuboring.\n\n"+content[:3650]
    details,ready,pr,level=review_data(s,pro)
    if cmd=="/master" and not ready:
        answer="GPT • API kaliti ulanmagan" if not configured() else "GPT • yangi ma’lumot yo‘q, so‘rov yuborilmadi"
        side=None
    else:answer,side=await review(client,cid,uid,content)
    if cmd=="/gpt":
        if not ready and side and side!="WAIT":
            answer=answer.split("\n",1)[0]+"\n\nWAIT\nBozor yopiq yoki ma’lumot eskirgan. AI yo‘nalishi qo‘llanilmadi."
        return "XAUUSD · GPT\n"+stamp(s["at"])+" Toshkent"+(" · arxiv" if not ready else "")+"\n\n"+answer
    import sx_research as sx
    now=time.time()
    xside={p["side"] for p in state.get("book",{}).values() if p.get("status")=="OPEN" and 0<=now-p["at"]<600}
    final=level if ready and pr and side==level and xside=={level} and not sx.gate(now) else "WAIT"
    try:screen=await tv(cid,"/tv")
    except Exception:screen="📺 TradingView • holat aniqlanmadi"
    return (f"🔶 MASTER • XAUUSD • {stamp(s['at'])} Toshkent\nUmumiy xulosa • {final}\n"
            +details+"\nXAU tasdiqlangan rejasi • "+(", ".join(sorted(xside)) or "yo‘q")+"\n"+answer+
            "\n\nAlohida ekran • hisobga kiritilmaydi\n"+screen)
