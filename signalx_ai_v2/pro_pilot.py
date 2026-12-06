"""SignalX PRO pilot: independent legacy-inspired analysis and bounded AI validation.
No order submission, legacy database, background AI requests or paid fallback.
"""
import os, json, math, time

# From legacy book_openai_engine: confirmed swing pattern rules.
def book_patterns(rows,atr):
    if len(rows)<40:return {"signal":"WAIT","patterns":[],"reason":"40 yopilgan sham kerak"}
    rows=rows[-120:];p=rows[-1][4];atr=max(atr,p*.0002)
    highs=[];lows=[];patterns=[]
    for i in range(2,len(rows)-2):
        if rows[i][2]>=max(x[2] for x in rows[i-2:i+3]):highs.append((i,rows[i][2]))
        if rows[i][3]<=min(x[3] for x in rows[i-2:i+3]):lows.append((i,rows[i][3]))
    pct=lambda a,b:abs(a-b)/max(abs(b),1e-9)
    def add(name,side,level,reason):
        patterns.append({"name":name,"signal":side,"level":level,"reason":reason})
    if len(highs)>=2:
        a,b=highs[-2:]
        if pct(a[1],b[1])<=.02:
            neck=min(x[3] for x in rows[a[0]:b[0]+1]);add("Double Top","SELL" if p<neck else "WAIT",neck,"Two similar highs; neckline")
    if len(lows)>=2:
        a,b=lows[-2:]
        if pct(a[1],b[1])<=.02:
            neck=max(x[2] for x in rows[a[0]:b[0]+1]);add("Double Bottom","BUY" if p>neck else "WAIT",neck,"Two similar lows; neckline")
    if len(highs)>=3:
        a,b,c=highs[-3:]
        if b[1]>max(a[1],c[1]) and pct(a[1],c[1])<=.03:
            neck=min(x[3] for x in rows[a[0]:c[0]+1]);add("Head & Shoulders","SELL" if p<neck else "WAIT",neck,"Center high exceeds shoulders")
    if len(lows)>=3:
        a,b,c=lows[-3:]
        if b[1]<min(a[1],c[1]) and pct(a[1],c[1])<=.03:
            neck=max(x[2] for x in rows[a[0]:c[0]+1]);add("Inverse Head & Shoulders","BUY" if p>neck else "WAIT",neck,"Center low below shoulders")
    if len(highs)>=3 and len(lows)>=3:
        h=[x[1] for x in highs[-3:]];l=[x[1] for x in lows[-3:]]
        rise=l[-1]-l[0];fall=h[0]-h[-1]
        if pct(max(h),min(h))<=.02 and rise>atr*.5:add("Ascending Triangle","BUY" if p>max(h) else "WAIT",max(h),"Rising lows and flat resistance")
        if pct(max(l),min(l))<=.02 and fall>atr*.5:add("Descending Triangle","SELL" if p<min(l) else "WAIT",min(l),"Falling highs and flat support")
        if fall>atr*.5 and rise>atr*.5:add("Symmetrical Triangle","BUY" if p>max(h) else "SELL" if p<min(l) else "WAIT",max(h) if p>=max(h) else min(l),"Converging boundaries")
        if fall>atr and -rise>atr and fall<-rise:add("Falling Wedge","BUY" if p>h[-1] else "WAIT",h[-1],"Falling convergent boundaries")
        if -fall>atr and rise>atr and -fall>rise:add("Rising Wedge","SELL" if p<l[-1] else "WAIT",l[-1],"Rising convergent boundaries")
    # Correct legacy flag boundary: exclude current breakout candle.
    pole,flag=rows[-25:-13],rows[-13:-1]
    impulse=pole[-1][4]-pole[0][1];pull=flag[-1][4]-flag[0][1]
    if impulse>4*atr and -impulse*.6<pull<0:
        level=max(x[2] for x in flag);add("Bullish Flag","BUY" if p>level else "WAIT",level,"Impulse + smaller retracement")
    if impulse<-4*atr and 0<pull<-impulse*.6:
        level=min(x[3] for x in flag);add("Bearish Flag","SELL" if p<level else "WAIT",level,"Impulse + smaller retracement")
    sides={x["signal"] for x in patterns if x["signal"]!="WAIT"}
    side=next(iter(sides)) if len(sides)==1 else "WAIT"
    levels={}
    if side!="WAIT":
        d=1 if side=="BUY" else -1;levels={"entry":p,"sl":p-d*1.2*atr,"tp1":p+d*2*atr,"tp2":p+d*3*atr}
    return {"signal":side,"patterns":patterns,"levels":levels,"reason":"Pattern candidates; AI validation separate" if patterns else "No confirmed pattern"}

def algo_report(tf,fs):
    """Adapt legacy H4/H1/M15/M5 ICT confirmation to the current closed-bar feed."""
    result={}
    for frame in ("H4","H1","M15","M5"):
        f=fs.get(frame);rows=tf.get(frame,[])
        if not f or len(rows)<40:
            result[frame]={"signal":"WAIT","score":0,"reason":"Ma’lumot yetarli emas"};continue
        trend=f["trend"];bos=f.get("bos","WAIT")
        ob=(f.get("ob_proxy") or {}).get("side","WAIT");gap=(f.get("fvg") or {}).get("side","WAIT")
        prior=rows[-21:-1];c=rows[-1]
        sweep="BUY" if c[3]<min(x[3] for x in prior) and c[4]>min(x[3] for x in prior) else "SELL" if c[2]>max(x[2] for x in prior) and c[4]<max(x[2] for x in prior) else "WAIT"
        direction=trend if trend==bos else sweep if sweep in ("BUY","SELL") and sweep==ob==gap else "WAIT"
        checks={"trend":trend,"structure":bos,"liquidity":sweep,"order_block":ob,"fvg":gap}
        score=round(100*sum(x==direction for x in checks.values())/len(checks)) if direction!="WAIT" else 0
        result[frame]={"signal":direction,"score":score,"checks":checks,"price":c[4],"atr":f["atr"]}
    d=result["H4"]["signal"];match=d in ("BUY","SELL") and result["H1"]["signal"]==d
    m15=match and result["M15"]["signal"]==d;m5=match and result["M5"]["signal"]==d
    ch=result["M15"].get("checks",{})
    score=(35 if match else 0)+(15 if m15 else 0)+(5 if m5 else 0)+(15 if match and ch.get("liquidity")==d else 0)+(10 if match and ch.get("order_block")==d else 0)+(10 if match and ch.get("fvg")==d else 0)
    # The legacy SNR component is not ported here; do not invent its five points.
    levels={}
    if match and m15 and m5:
        p=result["M5"]["price"];a=max(result["M5"]["atr"],p*.0002);sign=1 if d=="BUY" else -1;r=1.2*a
        levels={"entry":p,"sl":p-sign*r,"tp1":p+sign*2*r,"tp2":p+sign*3*r};score+=5
    side=d if score>=85 and match and m15 and m5 else "WAIT"
    return {"signal":side,"score":score,"timeframes":result,"levels":levels if side!="WAIT" else {},"reason":"H4/H1 bias + M15/M5 confirmation · adapted ICT proxies"}

def report(tf,ends,feature_fn):
    fs={k:feature_fn(v) for k,v in tf.items() if len(v)>=24}
    books={}
    for frame in ("M5","M15","M30","H1","H4"):
        if frame in fs:
            books[frame]={**book_patterns(tf[frame],fs[frame]["atr"]),"close":ends.get(frame)}
    return {"book":books,"algo":algo_report(tf,fs),"updated":time.time(),"base_close":ends.get("M5")}

# Credentials never returned or persisted. External providers are opt-in
# because a key alone cannot prove that its account is on a free tier.
PROVIDERS=[
 ("groq","Groq GPT-OSS","GROQ_API_KEY","GROQ_MODEL","openai/gpt-oss-120b","https://api.groq.com/openai/v1"),
 ("gemini","Google Gemini","GEMINI_API_KEY","GEMINI_MODEL","gemini-3.8-flash",""),
 ("openrouter","OpenRouter Free","OPENROUTER_API_KEY","OPENROUTER_MODEL","openrouter/free","https://openrouter.ai/api/v1"),
 ("groq_qwen","Groq Qwen","GROQ_API_KEY","GROQ_QWEN_MODEL","qwen/qwen3.6-27b","https://api.groq.com/openai/v1"),
 ("mistral","Mistral","MISTRAL_API_KEY","MISTRAL_MODEL","mistral-small-latest","https://api.mistral.ai/v1"),
 ("cerebras","Cerebras","CEREBRAS_API_KEY","CEREBRAS_MODEL","qwen-3.8-27b","https://api.cerebras.ai/v1"),
 ("cloudflare","Cloudflare Workers AI","CLOUDFLARE_API_TOKEN","CLOUDFLARE_MODEL","@cf/meta/llama-3.1-8b-instruct",""),
 ("huggingface","Hugging Face","HF_TOKEN","HF_MODEL","openai/gpt-oss-120b:fastest","https://router.huggingface.co/v1"),
 ("deepseek","DeepSeek","DEEPSEEK_API_KEY","DEEPSEEK_MODEL","deepseek-flash",""),
 ("openai","OpenAI","OPENAI_API_KEY","OPENAI_MODEL","","")]
PROVIDERS += [
 ("zai","Z.AI GLM Flash","ZAI_API_KEY","ZAI_FREE_MODEL","glm-4.7-flash","https://api.z.ai/api/paas/v4"),
 ("seek100","100milionseek","SEEK100_API_KEY","SEEK100_FREE_MODEL","deepseek-v4.1-flash-free","https://100milionseek.top/v1"),
 ("oneaiapikey","One AI API Key","ONEAIAPIKEY_API_KEY","ONEAIAPIKEY_FREE_MODEL","","https://api.oneaiapikey.com/v1"),
 ("sensenova","SenseNova Free Beta","SENSENOVA_API_KEY","SENSENOVA_FREE_MODEL","sensenova-6.8-flash-lite","https://token.sensenova.cn/v1"),
]
SUPPORTED={"groq","gemini","openrouter","groq_qwen","mistral","cerebras","zai","seek100","oneaiapikey","sensenova"}
ENABLED={}
RESULTS={}
NEXT_CALL={}
def providers():
    approved={s.strip().lower() for s in os.getenv("SIGNALX_PRO_FREE_PROVIDERS","").split(",")}
    out=[]
    for pid,label,keyvar,modelvar,default,url in PROVIDERS:
        key=os.getenv(keyvar,"").strip();model=os.getenv(modelvar,default).strip()
        permitted=pid in approved and pid in SUPPORTED and bool(model)
        if pid=="openrouter":permitted=permitted and (model=="openrouter/free" or model.endswith(":free"))
        if pid=="zai":permitted=permitted and model in ("glm-4.7-flash","glm-4.5-flash")
        if pid=="seek100":permitted=permitted and model=="deepseek-v4.1-flash-free"
        if pid=="oneaiapikey":permitted=permitted and model.endswith(":free")
        if pid=="sensenova":permitted=permitted and model=="sensenova-6.8-flash-lite" and os.getenv("SENSENOVA_FREE_BETA_CONFIRMED","").lower()=="true"
        allowed=bool(key and permitted)
        enabled=allowed and ENABLED.get(pid,True)
        status="KEY_REQUIRED" if not key else "READY" if enabled else "OFF" if allowed else "BLOCKED_FREE_POLICY" if pid in SUPPORTED else "NOT_PORTED"
        out.append({"id":pid,"label":label,"model":model,"status":status,"configured":bool(key),"enabled":enabled,"eligible":allowed,"last_test":RESULTS.get(pid)})
    return out

def control(pid,enabled):
    row=next((p for p in providers() if p["id"]==pid),None)
    if not row or not row["eligible"]:return False
    ENABLED[pid]=bool(enabled)
    return True

def set_all(enabled):
    for p in providers():
        if p["eligible"]:ENABLED[p["id"]]=bool(enabled)

async def external_raw(client,pid,messages,max_tokens=1500):
    st=next((p for p in providers() if p["id"]==pid),None)
    if not st or st["status"]!="READY":return None
    _,_,keyvar,_,_,url=next(p for p in PROVIDERS if p[0]==pid)
    key=os.getenv(keyvar,"").strip();model=st["model"]
    lane="groq" if pid=="groq_qwen" else pid
    if NEXT_CALL.get(lane,0)>time.monotonic():return None
    NEXT_CALL[lane]=time.monotonic()+15
    try:
        if pid=="oneaiapikey":
            catalog=await client.get(url+"/models",headers={"Authorization":"Bearer "+key},timeout=10)
            catalog.raise_for_status()
            ids={m.get("id") for m in catalog.json().get("data",[]) if isinstance(m,dict)}
            if model not in ids or model.removesuffix(":free") in ids:
                RESULTS[pid]={"status":"BLOCKED_FREE_POLICY","reason":"Free-only model not verified; priced twin blocked"}
                return None
        if pid=="gemini":
            from urllib.parse import quote
            response=await client.post("https://generativelanguage.googleapis.com/v1beta/models/"+quote(model,safe="")+":generateContent",headers={"x-goog-api-key":key},json={"contents":[{"parts":[{"text":"\n".join(x["content"] for x in messages)}]}],"generationConfig":{"maxOutputTokens":max_tokens}},timeout=15)
        else:
            response=await client.post(url+"/chat/completions",headers={"Authorization":"Bearer "+key},json={"model":model,"messages":messages,"max_tokens":max_tokens},timeout=15)
        if response.status_code!=200:
            RESULTS[pid]={"status":"LIMITED" if response.status_code==429 else "OFFLINE","http_status":response.status_code}
            NEXT_CALL[lane]=time.monotonic()+300
            return None
        body=response.json()
        answer="".join(x.get("text","") for x in body["candidates"][0]["content"]["parts"]) if pid=="gemini" else body["choices"][0]["message"]["content"]
        if not isinstance(answer,str) or not answer.strip():raise ValueError("empty response")
        RESULTS[pid]={"status":"ONLINE","model":model}
        return {"provider":pid,"model":model,"text":answer}
    except Exception:
        RESULTS[pid]={"status":"OFFLINE","reason":"Network or response format error"}
        NEXT_CALL[lane]=time.monotonic()+120
        return None

async def first_external(client,messages,max_tokens=1500,max_attempts=2):
    attempts=0
    for p in providers():
        lane="groq" if p["id"]=="groq_qwen" else p["id"]
        if p["status"]!="READY" or NEXT_CALL.get(lane,0)>time.monotonic():continue
        attempts+=1
        raw=await external_raw(client,p["id"],messages,max_tokens)
        if raw:return raw
        if attempts>=max_attempts:break
    return None

def parse_answer(answer):
    if not isinstance(answer,str):raise ValueError("empty")
    for i,c in enumerate(answer):
        if c!="{":continue
        try:obj,_=json.JSONDecoder().raw_decode(answer[i:])
        except ValueError:continue
        if isinstance(obj,dict) and obj.get("side") in ("BUY","SELL","WAIT"):
            return {"side":obj["side"],"reason":str(obj.get("reason",""))[:350]}
    raise ValueError("invalid JSON")

async def external_call(client,pid,messages):
    raw=await external_raw(client,pid,messages,1024)
    if not raw:return {"provider":pid,**RESULTS.get(pid,{"status":"BLOCKED"})}
    try:return {"provider":pid,"model":raw["model"],"status":"ONLINE",**parse_answer(raw["text"])}
    except ValueError:return {"provider":pid,"status":"OFFLINE","reason":"Invalid JSON response"}
