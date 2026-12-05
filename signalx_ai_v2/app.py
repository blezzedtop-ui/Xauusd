"""SignalX AI v2 - isolated, paper-only research terminal."""
import asyncio, datetime as dt, json, math, os, secrets, time
from contextlib import asynccontextmanager
from pathlib import Path
import httpx
import psycopg
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, JSONResponse

ROOT = Path(__file__).parent
EXPLABS = os.getenv("EXPLABS_API_KEY", "").strip()
MARKET = os.getenv("TWELVE_DATA_API_KEY", "").strip()
PAID_KEY = os.getenv("EXPLABS_PAID_API_KEY", "").strip()
PAID_DATE = os.getenv("AI_PAID_APPROVAL_UTC", "").strip()
try:
    PAID_LIMIT = float(os.getenv("AI_PAID_DAILY_USD", "0"))
except ValueError:
    PAID_LIMIT = 0.0
PAID_LOCK = asyncio.Lock()
FREE_EXHAUSTED = {"free_limit_reached", "promo_credits_now"}

def paid_approved():
    return bool(PAID_KEY and PAID_KEY != EXPLABS and PAID_DATE == dt.datetime.now(dt.timezone.utc).date().isoformat()
                and math.isfinite(PAID_LIMIT) and PAID_LIMIT > 0)

async def paid_fallback(client, free_model, messages):
    # Only the owner can authorize via server env; the public UI cannot spend.
    if not paid_approved():
        return None, "Pullik rejim uchun egasining ruxsati kerak"
    async with PAID_LOCK:
        if not paid_approved():
            return None, "Pullik ruxsat muddati tugagan"
        headers = {"Authorization": "Bearer " + PAID_KEY}
        try:
            cap = await client.get("https://api.experientiallabs.ai/api/v1/key", headers=headers, timeout=10)
            cap.raise_for_status()
            info = cap.json()["data"]
            limit, remaining = info.get("limit"), info.get("limit_remaining")
            if (info.get("limit_reset") != "daily" or not isinstance(limit,(float,int))
                or isinstance(limit,bool) or not math.isfinite(limit) or not 0 < limit <= PAID_LIMIT
                or not isinstance(remaining,(int,float)) or not math.isfinite(remaining) or remaining <= 0):
                return None, "Provayderdagi kunlik xarajat limiti tekshiruvdan o‘tmadi"
            if not paid_approved():
                return None, "Pullik ruxsat muddati tugagan"
            paid_model = free_model.removesuffix(":free")
            response = await client.post("https://api.experientiallabs.ai/v1/chat/completions",headers=headers,
                        json={"model":paid_model,"messages":messages,"max_tokens":650},timeout=35)
            if response.status_code != 200:
                return None, "Pullik API xatosi: " + str(response.status_code)
            return response, None
        except Exception:
            return None, "Pullik so‘rov tekshiruvdan o‘tmadi yoki javob bermadi"
DB = os.getenv("DATABASE_URL", "").strip()
TOKEN = os.getenv("APP_TOKEN", "").strip()
AUTO = os.getenv("PAPER_AUTO", "false").lower() == "true"
READY = bool(EXPLABS and MARKET and DB)
MODEL_GROUPS = {
    "GPT-6 Luna": ["gpt-6-luna"],
    "Claude Haiku 5.5": ["claude-haiku-5.5"],
    "DeepSeek V4 Flash": ["deepseek-v4-flash"],
    "DeepSeek V4.1 Flash 1017": ["deepseek-v4.1-flash-1017", "deepseek-v4.1-flash"],
    "Qwen3.8 27B": ["qwen3.8-27b", "qwen3.8-27b-instruct"],
}
SYMBOLS = ("XAU/USD", "BTC/USD")
IDS = {"XAU/USD": 1, "BTC/USD": 2}
LOCK = asyncio.Lock()
def new_state():
    return {"balance": 10000.0, "last_bar": 0, "last_scan": 0, "position": None,
         "pending": None, "votes": [], "features": {}, "signal": "WAIT", "note": "API setup required",
         "journal": [], "chart": [], "day": "", "day_start": 10000.0, "day_trades": 0,
         "halted": False, "updated": None, "last_poll": 0}
STATES = {symbol: new_state() for symbol in SYMBOLS}
STORE_OK = False

def utcnow():
    return dt.datetime.now(dt.timezone.utc)

def db_url():
    return DB.replace("postgresql+psycopg://", "postgresql://", 1)

def init_store():
    global STORE_OK
    if not DB:
        return
    with psycopg.connect(db_url(), connect_timeout=8) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS signalx_v2_state (id integer PRIMARY KEY, payload jsonb NOT NULL)")
        for symbol, ident in IDS.items():
            row = conn.execute("SELECT payload FROM signalx_v2_state WHERE id=%s", (ident,)).fetchone()
            if row:
                STATES[symbol].update(row[0])
        STORE_OK = True

def persist(symbol):
    with psycopg.connect(db_url(), connect_timeout=8) as conn:
        conn.execute("INSERT INTO signalx_v2_state (id,payload) VALUES (%s,%s::jsonb) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                     (IDS[symbol], json.dumps(STATES[symbol], allow_nan=False)))

def guard(auth):
    if len(TOKEN) < 24 or not secrets.compare_digest(auth or "", "Bearer " + TOKEN):
        raise HTTPException(401, "Configure APP_TOKEN and authenticate")

def entry(STATE, kind, **fields):
    STATE["journal"] = ([{"time": utcnow().isoformat(), "kind": kind, **fields}] + STATE["journal"])[:150]

async def candles(client, symbol):
    r = await client.get("https://api.twelvedata.com/time_series", params={
        "symbol": symbol, "interval": "5min", "outputsize": 2400, "timezone": "UTC", "apikey": MARKET})
    d = r.json()
    if r.status_code != 200 or not isinstance(d.get("values"), list):
        raise ValueError("Market feed unavailable")
    now = time.time()
    rows = {}
    for x in d["values"]:
        stamp = dt.datetime.fromisoformat(x["datetime"].replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=dt.timezone.utc)
        t = int(stamp.timestamp())
        o, h, l, c = [float(x[k]) for k in ("open", "high", "low", "close")]
        if all(math.isfinite(v) and v > 0 for v in (o,h,l,c)) and l <= min(o,c) <= max(o,c) <= h and t % 300 == 0 and t+300 <= now:
            rows[t] = [t,o,h,l,c]
    out = [rows[t] for t in sorted(rows)]
    if len(out) < 100 or now - (out[-1][0]+300) > 600:
        raise ValueError("No fresh closed market candle")
    return out

def aggregate(rows, sec):
    groups = {}
    for b in rows:
        groups.setdefault(b[0]//sec*sec, []).append(b)
    out = []
    for t, g in sorted(groups.items()):
        if len(g) != sec//300 or g[0][0] != t or g[-1][0] != t+sec-300:
            continue
        out.append([t,g[0][1],max(x[2] for x in g),min(x[3] for x in g),g[-1][4]])
    return out

def ema(values, n):
    v=values[0]
    for x in values[1:]:
        v += (x-v)*2/(n+1)
    return v

def features(rows):
    if len(rows)<24:
        raise ValueError("Not enough complete candles")
    closes=[x[4] for x in rows]
    e8,e21=ema(closes[-80:],8),ema(closes[-80:],21)
    prev=rows[-11:-1]
    hi,lo=max(x[2] for x in prev),min(x[3] for x in prev)
    bos="BUY" if closes[-1]>hi else "SELL" if closes[-1]<lo else "WAIT"
    previous="BUY" if ema(closes[:-1],8)>ema(closes[:-1],21) else "SELL"
    trend="BUY" if e8>e21 else "SELL" if e8<e21 else "WAIT"
    atr=sum(max(rows[i][2]-rows[i][3],abs(rows[i][2]-rows[i-1][4]),abs(rows[i][3]-rows[i-1][4])) for i in range(len(rows)-14,len(rows)))/14
    a,b,c=rows[-3:]
    fvg={"side":"BUY","zone":[a[2],c[3]]} if c[3]>a[2] else {"side":"SELL","zone":[c[2],a[3]]} if c[2]<a[3] else None
    ob=None
    if bos!="WAIT":
        for x in reversed(prev):
            if (bos=="BUY" and x[4]<x[1]) or (bos=="SELL" and x[4]>x[1]):
                ob={"side":bos,"zone":[x[3],x[2]]}; break
    return {"trend":trend,"close":closes[-1],"atr":round(atr,4),"bos":bos,
            "choch_proxy":bos!="WAIT" and bos!=previous,"fvg":fvg,"ob_proxy":ob,
            "support":lo,"resistance":hi,"recent_ohlc":rows[-8:]}

STRATEGIES = {
    "ict": "ICT Trade", "technical": "Technical Trade",
    "classic": "Classic Trade", "trendline": "Trendline Trade",
    "fibonacci": "Fibonacci Trade", "snr": "SNR Trade"
}

def strategy_set(tf, fs):
    """Closed-candle research rules, not empirically ranked strategies."""
    bars = tf["M15"]
    c = bars[-1]
    close, atr = c[4], fs["M15"]["atr"]
    prev = bars[-21:-1]
    hi, lo = max(b[2] for b in prev), min(b[3] for b in prev)
    trend = fs["H1"]["trend"] if fs["H1"]["trend"] == fs["H4"]["trend"] else "WAIT"
    out = {}
    def put(key, side, reason, **levels):
        out[key] = {"name":STRATEGIES[key],"candidate":side,"signal":"WAIT",
                    "reason":reason,"levels":levels,"ai_confirmations":0}
    # ICT-inspired liquidity sweep followed by displacement and imbalance.
    sweep_hi = max(b[2] for b in bars[-23:-3])
    sweep_lo = min(b[3] for b in bars[-23:-3])
    a,b = bars[-3],bars[-2]
    buy = b[3]<sweep_lo and b[4]>sweep_lo and close>b[2] and c[3]>a[2] and close-c[1]>.5*atr
    sell = b[2]>sweep_hi and b[4]<sweep_hi and close<b[3] and c[2]<a[3] and c[1]-close>.5*atr
    put("ict","BUY" if buy and trend=="BUY" else "SELL" if sell and trend=="SELL" else "WAIT",
        "Liquidity sweep + displacement + FVG + H1/H4",liquidity_high=sweep_hi,liquidity_low=sweep_lo)
    # Technical: EMA pullback and RSI momentum.
    closes=[b[4] for b in bars]; ds=[closes[i]-closes[i-1] for i in range(len(closes)-14,len(closes))]
    gains=sum(max(d,0) for d in ds); losses=sum(max(-d,0) for d in ds)
    rsi=100*gains/(gains+losses) if gains+losses else 50
    fast,slow=ema(closes[-80:],8),ema(closes[-80:],21)
    buy=fast>slow and c[3]<=fast and close>fast and 50<rsi<72
    sell=fast<slow and c[2]>=fast and close<fast and 28<rsi<50
    put("technical","BUY" if buy and trend=="BUY" else "SELL" if sell and trend=="SELL" else "WAIT",
        "EMA 8/21 pullback + RSI 14 + higher-timeframe trend",ema8=fast,ema21=slow,rsi=round(rsi,2))
    # Classic: breakout followed by retest of prior range.
    h0=max(b[2] for b in bars[-23:-3]); l0=min(b[3] for b in bars[-23:-3])
    buy=bars[-2][4]>h0 and c[3]<=h0+.15*atr and close>h0 and close>c[1]
    sell=bars[-2][4]<l0 and c[2]>=l0-.15*atr and close<l0 and close<c[1]
    put("classic","BUY" if buy and trend=="BUY" else "SELL" if sell and trend=="SELL" else "WAIT",
        "Range breakout + retest + candle confirmation",resistance=h0,support=l0)
    # Trendline: two confirmed swing pivots, no future bars.
    def pivots(which):
        return [(i,bars[i][which]) for i in range(max(2,len(bars)-70),len(bars)-3)
            if (all(bars[i][which]<bars[j][which] for j in (i-2,i-1,i+1,i+2)) if which==3
                else all(bars[i][which]>bars[j][which] for j in (i-2,i-1,i+1,i+2)))]
    lows,highs=pivots(3),pivots(2)
    def projected(ps):
        if len(ps)<2:return None
        (i,a),(j,b)=ps[-2:];return b+(b-a)/(j-i)*(len(bars)-1-j)
    support,resistance=projected(lows),projected(highs)
    buy=support is not None and lows[-1][1]>lows[-2][1] and abs(c[3]-support)<=.3*atr and close>support and close>c[1]
    sell=resistance is not None and highs[-1][1]<highs[-2][1] and abs(c[2]-resistance)<=.3*atr and close<resistance and close<c[1]
    put("trendline","BUY" if buy and trend=="BUY" else "SELL" if sell and trend=="SELL" else "WAIT",
        "Confirmed swing trendline + rejection",support=support,resistance=resistance)
    # Fibonacci: chronological impulse then 50–61.8% retracement.
    sample=bars[-41:-1]; imin=min(range(len(sample)),key=lambda i:sample[i][3]); imax=max(range(len(sample)),key=lambda i:sample[i][2])
    top,bot=sample[imax][2],sample[imin][3]; span=top-bot
    z1,z2=(top-.618*span,top-.5*span) if trend=="BUY" else (bot+.5*span,bot+.618*span)
    buy=trend=="BUY" and imin<imax and span>2*atr and z1<=c[3]<=z2 and close>c[1] and close>=z1
    sell=trend=="SELL" and imax<imin and span>2*atr and z1<=c[2]<=z2 and close<c[1] and close<=z2
    put("fibonacci","BUY" if buy else "SELL" if sell else "WAIT","50–61.8% impulse retracement + rejection",zone_low=z1,zone_high=z2,swing_high=top,swing_low=bot)
    # SNR: horizontal support/resistance rejection with repeated touches.
    lows_n=sum(abs(b[3]-lo)<.3*atr for b in prev); highs_n=sum(abs(b[2]-hi)<.3*atr for b in prev)
    buy=lows_n>=2 and abs(c[3]-lo)<.35*atr and close>lo and close>c[1] and close-c[3]>.5*atr
    sell=highs_n>=2 and abs(c[2]-hi)<.35*atr and close<hi and close<c[1] and c[2]-close>.5*atr
    put("snr","BUY" if buy and trend=="BUY" else "SELL" if sell and trend=="SELL" else "WAIT",
        "Repeated support/resistance tests + rejection",support=lo,resistance=hi,support_touches=lows_n,resistance_touches=highs_n)
    return out

async def ai_votes(client, fs, candidate, symbol, strategies):
    headers={"Authorization":"Bearer "+EXPLABS}
    base="https://api.experientiallabs.ai/v1"
    resp=await client.get(base+"/models",headers=headers)
    resp.raise_for_status()
    allowed={x["id"] for x in resp.json().get("data",[]) if isinstance(x,dict) and isinstance(x.get("id"),str)}
    # The documented OpenRouter-compatible catalog may advertise additional
    # account-entitled free aliases; never try a bare paid-capable slug.
    try:
        alt=await client.get("https://api.experientiallabs.ai/api/v1/models",headers=headers,timeout=10)
        if alt.status_code==200:
            allowed.update(x["id"] for x in alt.json().get("data",[]) if isinstance(x,dict) and isinstance(x.get("id"),str))
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        pass
    vendors={"GPT-6 Luna":"openai","Claude Haiku 5.5":"anthropic","DeepSeek V4 Flash":"deepseek","DeepSeek V4.1 Flash 1017":"deepseek","Qwen3.8 27B":"qwen"}
    payload=json.dumps({"symbol":symbol,"closed_candle_features":fs,"rule_candidate":candidate,"strategies":strategies})
    system=("You are an independent reviewer of a paper-trading signal. Use only supplied closed-candle data. "
            "No current news or prices are supplied; do not invent them. Return one JSON object only: "
            '{"side":"BUY|SELL|WAIT","reason":"short Uzbek explanation","strategies":{"ict":"BUY|SELL|WAIT","technical":"BUY|SELL|WAIT","classic":"BUY|SELL|WAIT","trendline":"BUY|SELL|WAIT","fibonacci":"BUY|SELL|WAIT","snr":"BUY|SELL|WAIT"}}. '
            "Choose WAIT when unclear. This is a vote, not a probability or order.")
    async def ask(label, variants):
        model=next((route for m in variants for route in (m+":free",vendors[label]+"/"+m+":free") if route in allowed),None)
        if not model:
            return {"label":label,"model":None,"side":"UNAVAILABLE","reason":"Ushbu tarif uchun bepul API yo‘nalishi topilmadi"}
        try:
            messages=[{"role":"system","content":system},{"role":"user","content":payload}]
            billing="FREE"
            r=await client.post(base+"/chat/completions",headers=headers,json={"model":model,"messages":messages,"max_tokens":650},timeout=35)
            if r.status_code!=200:
                try:
                    error=r.json().get("error",{})
                    code=error.get("code","") if isinstance(error,dict) else ""
                except ValueError:
                    code=""
                if code in FREE_EXHAUSTED:
                    fallback, why=await paid_fallback(client,model,messages)
                    if fallback is None:
                        return {"label":label,"model":model,"side":"UNAVAILABLE","reason":why,"billing":"APPROVAL_REQUIRED","error_code":code}
                    r=fallback
                    billing="PAID_AUTHORIZED"
                else:
                    return {"label":label,"model":model,"side":"UNAVAILABLE","reason":"API xatosi: "+str(r.status_code),"billing":"FREE"}
            answer=r.json()["choices"][0]["message"]["content"].strip()
            if answer.startswith("\x60\x60\x60"):
                answer=answer.split("\n",1)[1].rsplit("\x60\x60\x60",1)[0].strip()
            obj=json.loads(answer)
            side=obj.get("side")
            if side not in ("BUY","SELL","WAIT"):
                raise ValueError("invalid vote")
            return {"label":label,"model":model,"side":side,"reason":str(obj.get("reason",""))[:240],"billing":billing,"strategies":{k:v for k,v in (obj.get("strategies") if isinstance(obj.get("strategies"),dict) else {}).items() if k in STRATEGIES and v in ("BUY","SELL","WAIT")}}
        except Exception:
            return {"label":label,"model":model,"side":"UNAVAILABLE","reason":"AI javobi yaroqsiz yoki vaqtincha mavjud emas"}
    return await asyncio.gather(*(ask(k,v) for k,v in MODEL_GROUPS.items()))

def advance(bar, symbol):
    STATE = STATES[symbol]
    t,o,h,l,c=bar
    day=dt.datetime.fromtimestamp(t+300,dt.timezone.utc).date().isoformat()
    if STATE["day"]!=day:
        STATE.update(day=day,day_start=STATE["balance"],day_trades=0)
    p=STATE["position"]
    if p and t+300>p["entry_time"]:
        buy=p["side"]=="BUY"
        hit_sl=l<=p["sl"] if buy else h>=p["sl"]
        hit_tp=h>=p["tp"] if buy else l<=p["tp"]
        if hit_sl or hit_tp:
            # Stop wins an ambiguous bar; adverse opening gaps are included.
            price=(min(o,p["sl"]) if buy else max(o,p["sl"])) if hit_sl else p["tp"]
            cost = 0.30 if symbol == "XAU/USD" else (p["entry"]+price)*0.001
            pnl=((price-p["entry"])*(1 if buy else -1)-cost)*p["units"]
            STATE["balance"]=round(STATE["balance"]+pnl,2)
            entry(STATE,"SL" if hit_sl else "TP",side=p["side"],price=price,pnl=round(pnl,2),strategies=p.get("strategies",[]))
            STATE["position"]=None
    pending=STATE["pending"]
    if pending and t+300>pending["after"]:
        STATE["pending"]=None
        if time.time()-(t+300)>600 or t+300-pending["after"]>900:
            entry(STATE,"CANCEL",reason="Entry expired")
        elif not STATE["position"] and STATE["balance"]>0 and STATE["day_trades"]<3 and STATE["balance"]>STATE["day_start"]*.98 and not STATE["halted"] and AUTO:
            d=max(pending["atr"]*1.5,0.50 if symbol == "XAU/USD" else c*0.001)
            cost=0.30 if symbol == "XAU/USD" else (2*c+d)*0.001
            qty=min(STATE["balance"]*.005/(d+cost),STATE["balance"]/c)
            buy=pending["side"]=="BUY"
            STATE["position"]={"side":pending["side"],"entry":c,"sl":round(c-d if buy else c+d,3),"tp":round(c+d*1.5 if buy else c-d*1.5,3),"units":round(qty,6),"entry_time":t+300,"strategies":pending.get("strategies",[])}
            STATE["day_trades"]+=1
            entry(STATE,"OPEN",**STATE["position"])
    STATE["last_bar"]=t

async def tick(symbol):
    global STORE_OK
    STATE = STATES[symbol]
    async with LOCK:
        if not READY or not STORE_OK or STATE["halted"]:
            return
        bucket=int(time.time())//300
        if STATE["last_poll"]==bucket:
            return
        STATE["last_poll"]=bucket
        try:
            async with httpx.AsyncClient(timeout=25) as client:
                rows=await candles(client,symbol)
                last=STATE["last_bar"]
                new=[b for b in rows if b[0]>last] if last else [rows[-1]]
                for b in new:
                    if last and b[0]-last!=300 and (STATE["position"] or STATE["pending"]):
                        STATE["halted"]=True
                        STATE["note"]="Market candle gap: paper execution halted for review"
                        entry(STATE,"HALT",reason=STATE["note"])
                        break
                    advance(b,symbol)
                    last=b[0]
                STATE["chart"]=[[b[0],b[4]] for b in rows[-100:]]
                if STATE["halted"]:
                    await asyncio.to_thread(persist,symbol)
                    return
                tf={"M5":rows,"M15":aggregate(rows,900),"H1":aggregate(rows,3600),"H4":aggregate(rows,14400)}
                fs={k:features(v) for k,v in tf.items()}
                STATE["features"]=fs
                scan=tf["M15"][-1][0]
                if scan!=STATE["last_scan"] and time.time()-(scan+900)<900:
                    STATE["last_scan"]=scan
                    candidate=fs["M15"]["trend"]
                    if candidate=="WAIT" or any(fs[k]["trend"]!=candidate for k in ("H1","H4","M5")) or not (fs["M15"]["bos"]==candidate or fs["M15"]["fvg"] and fs["M15"]["fvg"]["side"]==candidate):
                        candidate="WAIT"
                    # Record the scan before making billable/limited external requests.
                    await asyncio.to_thread(persist,symbol)
                    strategies=strategy_set(tf,fs)
                    votes=await ai_votes(client,fs,candidate,symbol,strategies)
                    STATE["votes"]=votes
                    approved=[]
                    for key, setup in strategies.items():
                        side=setup["candidate"]
                        replies=[v.get("strategies",{}).get(key) for v in votes]
                        count=sum(x==side for x in replies)
                        setup["ai_confirmations"]=count
                        if side!="WAIT" and count>=4 and not any(x in ("BUY","SELL") and x!=side for x in replies):
                            setup["signal"]=side
                            approved.append(key)
                        setup["ai_votes"]=[{"label":v["label"],"side":v.get("strategies",{}).get(key,"UNAVAILABLE")} for v in votes]
                    STATE["strategies"]=strategies
                    directions={strategies[k]["signal"] for k in approved}
                    signal=next(iter(directions)) if len(directions)==1 else "WAIT"
                    STATE["signal"]=signal
                    STATE["note"]="AI tasdig‘i: "+(", ".join(STRATEGIES[k] for k in approved) if approved else "yetarli emas") + (" | Qarama-qarshi signal bloklandi" if len(directions)>1 else "")
                    entry(STATE,"SIGNAL",side=signal,reason=STATE["note"],strategies=approved)
                    if AUTO and signal!="WAIT" and not STATE["position"] and not STATE["pending"] and STATE["day_trades"]<3 and STATE["balance"]>STATE["day_start"]*.98:
                        STATE["pending"]={"side":signal,"atr":fs["M15"]["atr"],"after":int(time.time()),"strategies":approved}
                STATE["updated"]=utcnow().isoformat()
            await asyncio.to_thread(persist,symbol)
        except Exception as exc:
            STATE["signal"]="WAIT"
            STATE["note"]="Analysis paused: "+type(exc).__name__+" (check market/API/DB settings)"
            STATE["pending"]=None
            try:
                await asyncio.to_thread(persist,symbol)
            except Exception:
                STORE_OK=False

async def worker():
    while True:
        if AUTO:
            for symbol in SYMBOLS:
                await tick(symbol)
        await asyncio.sleep(30)

@asynccontextmanager
async def lifespan(app):
    try:
        await asyncio.to_thread(init_store)
    except Exception:
        for state in STATES.values():
            state["note"]="Database unavailable"
    task=asyncio.create_task(worker())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)

app=FastAPI(title="SignalX AI 2.0",lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
@app.get("/")
def home():
    return FileResponse(ROOT/"index.html")

@app.get("/api/health")
def health():
    return {"ok":True,"mode":"PAPER_ONLY","configured":READY,"database_ready":STORE_OK,"auto_enabled":bool(AUTO and READY and STORE_OK and not all(s["halted"] for s in STATES.values())), "symbols": list(SYMBOLS), "symbol_auto": {k:bool(AUTO and READY and STORE_OK and not v["halted"]) for k,v in STATES.items()}}

@app.get("/api/state")
async def state(symbol:str="XAU/USD"):
    # Public, read-only paper dashboard. No credentials or private broker data.
    if symbol not in STATES:
        raise HTTPException(400,"Unsupported symbol")
    async with LOCK:
        s = STATES[symbol]
        view = {k: s[k] for k in ("balance","position","pending","votes","features","signal","note","journal","chart","updated","halted")}
        view["strategies"]=s.get("strategies",{})
        return JSONResponse({**view,"symbol":symbol}, headers={"Cache-Control":"no-store"})

@app.post("/api/scan")
async def scan(symbol:str="XAU/USD", authorization:str|None=Header(default=None)):
    guard(authorization)
    if not READY or not STORE_OK:
        raise HTTPException(503,"Configure market, AI, and database credentials")
    if symbol not in STATES:
        raise HTTPException(400,"Unsupported symbol")
    await tick(symbol)
    return {"ok":True}
