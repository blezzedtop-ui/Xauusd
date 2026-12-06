"""SignalX PRO pilot: independent legacy-inspired analysis and bounded AI validation.
No order submission, legacy database, background AI requests or paid fallback.
"""
import os, json, math, time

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
    return {"algo":algo_report(tf,fs),"updated":time.time(),"base_close":ends.get("M5")}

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
SUPPORTED={"groq","gemini","openrouter","groq_qwen","mistral","cerebras"}
def providers():
    approved={s.strip().lower() for s in os.getenv("SIGNALX_PRO_FREE_PROVIDERS","").split(",")}
    out=[]
    for pid,label,keyvar,modelvar,default,url in PROVIDERS:
        key=os.getenv(keyvar,"").strip();model=os.getenv(modelvar,default).strip()
        permitted=pid in approved and pid in SUPPORTED and bool(model)
        if pid=="openrouter":permitted=permitted and (model=="openrouter/free" or model.endswith(":free"))
        status="KEY_REQUIRED" if not key else "READY" if permitted else "BLOCKED_FREE_POLICY" if pid in SUPPORTED else "NOT_PORTED"
        out.append({"id":pid,"label":label,"model":model,"status":status,"configured":bool(key)})
    return out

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
    st=next((p for p in providers() if p["id"]==pid),None)
    if not st or st["status"]!="READY":return {"provider":pid,"status":"BLOCKED"}
    _,_,keyvar,modelvar,default,url=next(p for p in PROVIDERS if p[0]==pid)
    key=os.getenv(keyvar,"").strip();model=st["model"]
    try:
        if pid=="gemini":
            from urllib.parse import quote
            response=await client.post("https://generativelanguage.googleapis.com/v1beta/models/"+quote(model,safe="")+":generateContent",headers={"x-goog-api-key":key},json={"contents":[{"parts":[{"text":"\n".join(x["content"] for x in messages)}]}],"generationConfig":{"maxOutputTokens":1024,"responseMimeType":"application/json"}},timeout=15)
        else:
            response=await client.post(url+"/chat/completions",headers={"Authorization":"Bearer "+key},json={"model":model,"messages":messages,"max_tokens":1024},timeout=15)
        if response.status_code!=200:return {"provider":pid,"status":"LIMITED" if response.status_code==429 else "OFFLINE","http_status":response.status_code}
        body=response.json()
        answer="".join(x.get("text","") for x in body["candidates"][0]["content"]["parts"]) if pid=="gemini" else body["choices"][0]["message"]["content"]
        return {"provider":pid,"model":model,"status":"ONLINE",**parse_answer(answer)}
    except Exception:return {"provider":pid,"status":"OFFLINE","reason":"Network or response format error"}
