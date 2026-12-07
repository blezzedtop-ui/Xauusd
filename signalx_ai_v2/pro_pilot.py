"""Shared SignalX AI free-provider routing, quota and model safety."""
import os, json, math, time, asyncio, datetime as dt
import httpx
from email.utils import parsedate_to_datetime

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
 ("oneaiapikey","One AI · MiniMax","ONEAIAPIKEY_API_KEY","ONEAIAPIKEY_FREE_MODEL","","https://api.oneaiapikey.com/v1"),
 ("oneai_deepseek","One AI · NVIDIA DeepSeek","ONEAIAPIKEY_API_KEY","ONEAIAPIKEY_DEEPSEEK_MODEL","","https://api.oneaiapikey.com/v1"),
 ("oneai_qwen","One AI · Qwen","ONEAIAPIKEY_API_KEY","ONEAIAPIKEY_QWEN_MODEL","","https://api.oneaiapikey.com/v1"),
 ("oneai_glm","One AI · GLM","ONEAIAPIKEY_API_KEY","ONEAIAPIKEY_GLM_MODEL","","https://api.oneaiapikey.com/v1"),
 ("sensenova","SenseNova Free Beta","SENSENOVA_API_KEY","SENSENOVA_FREE_MODEL","sensenova-6.8-flash-lite","https://token.sensenova.cn/v1"),
]
ONEAI_IDS={"oneaiapikey","oneai_deepseek","oneai_qwen","oneai_glm"}
ONEAI_MODELS={"oneaiapikey":"minimaxai-minimax-m3-1-flash:free","oneai_deepseek":"nvidia-deepseek-v4-1-flash:free","oneai_qwen":"qwen-qwen3.8-27b:free","oneai_glm":"z-ai-glm-5.3:free"}
GLM_FREE_CANDIDATES=("z-ai-glm-5.3:free","glm-4.7-flash:free","glm-4.7-flash-1:free","glm-4.6v-flash:free","glm-4.6v-flash-1:free","z-ai-glm-5.3-flash:free")
GLM_RESOLVED=None
SUPPORTED=ONEAI_IDS|{"groq","gemini","openrouter","groq_qwen","mistral","cerebras","zai","seek100","oneaiapikey","sensenova"}
ENABLED={}
RESULTS={}
PROBE_HISTORY={}
NEXT_CALL={}
IN_FLIGHT=set()
ONEAI_CURSOR=0
ROUTE_HEALTH={}
ROUTE_RETRY={}
RECOVERY_INTERVAL=600
# Published plan limits are not account-specific remaining balances.
FREE_PLAN_LIMITS={
 "oneaiapikey":{"tokens_day":3000000,"request_credits_day":100},
 "seek100":{"tokens_day":100000000},
 "groq":{"tokens_day":200000,"requests_day":1000,"tokens_minute":8000,"requests_minute":30},
 "groq_qwen":{"tokens_day":200000,"requests_day":1000,"tokens_minute":8000,"requests_minute":30},
 "openrouter":{"requests_day_base":50},
 "sensenova":{"requests_5h":1500},
 "gemini":{},"zai":{}
}
USAGE_RECORDER=None
USAGE_CACHE={}
USAGE_READY=False
USAGE_TRACKING_SINCE=None

def usage_group(pid):
    return "oneaiapikey" if pid in ONEAI_IDS else pid

def response_tokens(body):
    if not isinstance(body,dict):return None
    for block,key in (("usage","total_tokens"),("usageMetadata","totalTokenCount")):
        value=body.get(block,{})
        n=value.get(key) if isinstance(value,dict) else None
        if type(n) is int and n>=0:return n
    return None

def usage_day():
    return dt.datetime.now(dt.timezone.utc).date().isoformat()

def quota_rows():
    groups={}
    for p in providers():
        if not p["configured"]:continue
        gid=usage_group(p["id"])
        row=groups.setdefault(gid,{"id":gid,"label":"One AI API Key · shared" if gid=="oneaiapikey" else p["label"],"models":[],"enabled":False,"limits":FREE_PLAN_LIMITS.get(gid,{}),"local":None})
        row["models"].append(p["model"])
        row["enabled"]|=p["enabled"]
    day=usage_day()
    for gid,row in groups.items():
        if USAGE_READY:
            row["local"]=USAGE_CACHE.get((day,gid),{"requests":0,"success":0,"tokens":0,"missing_tokens":0})
    return {"day":day,"tracking_since":USAGE_TRACKING_SINCE,"available":USAGE_READY,"rows":list(groups.values())}

async def record_usage(pid,day,status,tokens):
    global USAGE_READY
    if USAGE_RECORDER is None:return
    try:
        row=await asyncio.to_thread(USAGE_RECORDER,day,usage_group(pid),status,tokens)
        if row:
            key=(day,usage_group(pid))
            if row["requests"]>=USAGE_CACHE.get(key,{}).get("requests",0):USAGE_CACHE[key]=row
    except Exception:
        # Telemetry must never turn a valid model response into a failed trade vote.
        USAGE_READY=False


def provider_lane(pid):
    return "oneaiapikey" if pid in ONEAI_IDS else "groq" if pid=="groq_qwen" else pid
def local_quota_block(pid,now=None):
    # This is a conservative SignalX-only ceiling, not the upstream account balance.
    # Never convert time-window/request credits to tokens. Unknown limits remain unknown.
    gid=usage_group(pid)
    limits=FREE_PLAN_LIMITS.get(gid,{})
    used=USAGE_CACHE.get((usage_day(),gid),{})
    cap=limits.get("requests_day") or limits.get("requests_day_base") or limits.get("request_credits_day")
    if cap and used.get("requests",0)>=cap:return "LOCAL_REQUEST_CAP"
    if limits.get("tokens_day") and used.get("tokens",0)>=limits["tokens_day"]:return "LOCAL_TOKEN_CAP"
    return None

def route_block(pid,now=None):
    now=time.monotonic() if now is None else now
    lane=provider_lane(pid)
    if lane in IN_FLIGHT:return "BUSY"
    if NEXT_CALL.get(lane,0)>now or ROUTE_RETRY.get(pid,0)>now:return "COOLDOWN"
    return local_quota_block(pid,now)

def diagnostic_reason(status=0,exc=None):
    if status==401:return "INVALID_API_KEY"
    if status==403:return "ACCESS_DENIED"
    if status==404:return "MODEL_OR_ENDPOINT_NOT_FOUND"
    if status==429:return "RATE_LIMIT"
    if status==402:return "PAYMENT_OR_QUOTA_REQUIRED"
    if status in (400,422):return "REQUEST_REJECTED"
    if status>=500:return "UPSTREAM_SERVER_ERROR"
    if isinstance(exc,(asyncio.TimeoutError,httpx.TimeoutException)):return "TIMEOUT"
    if isinstance(exc,httpx.RequestError):return "NETWORK_ERROR"
    if isinstance(exc,json.JSONDecodeError):return "INVALID_JSON"
    if isinstance(exc,ValueError) and str(exc)=="empty response":return "EMPTY_RESPONSE"
    if isinstance(exc,(KeyError,IndexError,TypeError,ValueError,AttributeError)):return "INVALID_RESPONSE_FORMAT"
    if status and status!=200:return "HTTP_ERROR"
    return "UNEXPECTED_ERROR"

def retry_after_seconds(response):
    value=response.headers.get("Retry-After")
    if not value:return 0
    try:delay=float(value)
    except (ValueError,TypeError):
        try:delay=parsedate_to_datetime(value).timestamp()-time.time()
        except (ValueError,TypeError,OverflowError):return 0
    return max(0,math.ceil(delay)) if math.isfinite(delay) else 0

def route_outcome(pid,ok,status=0,format_error=False,retry_after=0):
    now=time.monotonic()
    h=ROUTE_HEALTH.setdefault(pid,{"failures":0,"last_attempt":0,"last_success":0})
    h["last_attempt"]=now
    if ok:
        h.update(failures=0,last_success=now)
        ROUTE_RETRY.pop(pid,None)
        return
    h["failures"]=min(8,h["failures"]+1)
    base=300 if status in (429,402) else 900 if status in (401,403,404) else 120 if format_error else 60
    delay=max(retry_after,min(3600,base*2**(h["failures"]-1)))
    ROUTE_RETRY[pid]=now+delay
    # Only shared rate or authentication failures block sibling models.
    if status in (401,403,429):
        lane=provider_lane(pid)
        NEXT_CALL[lane]=max(NEXT_CALL.get(lane,0),now+delay)

def route_priority(pid,now=None):
    now=time.monotonic() if now is None else now
    h=ROUTE_HEALTH.get(pid,{})
    last=h.get("last_attempt",0)
    # Try a recovered lane after cooldown, occasionally; don't starve unknown models.
    probe=bool(last and now-last>=RECOVERY_INTERVAL)
    return (0 if probe else 1 if h.get("last_success") and not h.get("failures") else 2 if not last else 3,last,pid)

def available_routes(rows):
    return sorted((p for p in rows if p["enabled"] and not route_block(p["id"])),key=lambda p:route_priority(p["id"]))

def probe_groups(rows):
    groups={}
    for p in rows:
        if p["eligible"]:
            groups.setdefault(provider_lane(p["id"]),[]).append(p)
    return list(groups.values())

def last_test_for(pid,model):
    current=RESULTS.get(pid)
    if current and current.get("model",model)==model:
        return current
    old=PROBE_HISTORY.get(pid)
    return old if old and old.get("model")==model else None

def providers():
    approved={s.strip().lower() for s in os.getenv("SIGNALX_PRO_FREE_PROVIDERS","").split(",")}
    out=[]
    for pid,label,keyvar,modelvar,default,url in PROVIDERS:
        key=os.getenv(keyvar,"").strip();model=os.getenv(modelvar,default).strip()
        permitted=pid in approved and pid in SUPPORTED and bool(model)
        if pid=="openrouter":permitted=permitted and (model=="openrouter/free" or model.endswith(":free"))
        if pid=="zai":permitted=permitted and model in ("glm-4.7-flash","glm-4.5-flash")
        if pid=="seek100":permitted=permitted and model=="deepseek-v4.1-flash-free"
        if pid=="oneai_glm":
            permitted=permitted and model in GLM_FREE_CANDIDATES
            prior=PROBE_HISTORY.get(pid,{})
            resolved=GLM_RESOLVED or (prior.get("model") if prior.get("status")=="ONLINE" else None)
            if permitted and resolved in GLM_FREE_CANDIDATES:model=resolved
        elif pid in ONEAI_IDS:permitted=permitted and model==ONEAI_MODELS[pid]
        if pid=="sensenova":permitted=permitted and model=="sensenova-6.8-flash-lite" and os.getenv("SENSENOVA_FREE_BETA_CONFIRMED","").lower()=="true"
        allowed=bool(key and permitted)
        enabled=allowed and ENABLED.get(pid,True)
        status="KEY_REQUIRED" if not key else "READY" if enabled else "OFF" if allowed else "BLOCKED_FREE_POLICY" if pid in SUPPORTED else "NOT_PORTED"
        last=last_test_for(pid,model)
        block=route_block(pid) if enabled else None
        display=block or (last.get("status","READY") if enabled and last else status)
        reason=(last or {}).get("reason") or ""
        code=(last or {}).get("http_status")
        if not enabled:reason="Qo‘lda OFF" if allowed else "API kalit yoki bepul tarif tasdig‘i kerak"
        elif block=="COOLDOWN":reason=reason or ("HTTP "+str(code) if code and code!=200 else "So‘rovlar oralig‘i / vaqtinchalik cheklov")
        elif block=="BUSY":reason="So‘rov bajarilmoqda"
        elif block in ("LOCAL_REQUEST_CAP","LOCAL_TOKEN_CAP"):reason="Mahalliy kunlik limit"
        elif code and code!=200:reason=reason or ("API HTTP "+str(code))
        elif display=="ONLINE":reason="Oxirgi muvaffaqiyatli javob"
        elif display=="READY":reason="Hali sinalmagan"
        out.append({"id":pid,"label":label,"model":model,"status":status,"configured":bool(key),"enabled":enabled,"eligible":allowed,"last_test":last,"display_status":display,"reason":reason,"fallback_state":block if enabled else status,"retry_seconds":max(0,math.ceil(max(NEXT_CALL.get(provider_lane(pid),0),ROUTE_RETRY.get(pid,0))-time.monotonic()))})
    return out

def control(pid,enabled):
    row=next((p for p in providers() if p["id"]==pid),None)
    if not row or not row["eligible"]:return False
    ENABLED[pid]=bool(enabled)
    return True

def set_all(enabled):
    for p in providers():
        if p["eligible"]:ENABLED[p["id"]]=bool(enabled)

def oneai_catalog_block(pid,model,rows):
    # A :free alias with a priced twin can still bill the balance per provider docs.
    allowed=GLM_FREE_CANDIDATES if pid=="oneai_glm" else (ONEAI_MODELS.get(pid),)
    if model not in allowed or not model.endswith(":free"):
        return "Exact free model ID required"
    if not isinstance(rows,list):return "Free catalog invalid"
    matches=[m for m in rows if isinstance(m,dict) and m.get("id")==model]
    if not matches:return "Exact free model ID missing from API catalog"
    for m in matches:
        price=m.get("pricing")
        if price is not None:
            if not isinstance(price,dict):return "Free price metadata invalid"
            for field in ("prompt","completion","input","output","input_price","output_price","input_nano_usd_per_million_tokens","output_nano_usd_per_million_tokens"):
                if field in price:
                    try:
                        if float(price[field])!=0:return "Nonzero or unknown free model price"
                    except (ValueError,TypeError):return "Nonzero or unknown free model price"
    ids={m.get("id") for m in rows if isinstance(m,dict)}
    if model.removesuffix(":free") in ids:
        return "Priced twin blocked"
    return None

def select_free_glm(rows,preferred):
    candidates=list(dict.fromkeys([preferred,*GLM_FREE_CANDIDATES]))
    return next((m for m in candidates if not oneai_catalog_block("oneai_glm",m,rows)),None)

async def external_raw(client,pid,messages,max_tokens=1500,timeout=15):
    global GLM_RESOLVED
    st=next((p for p in providers() if p["id"]==pid),None)
    if not st or st["status"]!="READY":return None
    _,_,keyvar,_,_,url=next(p for p in PROVIDERS if p[0]==pid)
    key=os.getenv(keyvar,"").strip();model=st["model"]
    lane=provider_lane(pid)
    if route_block(pid):return None
    IN_FLIGHT.add(lane)
    NEXT_CALL[lane]=time.monotonic()+15
    attempted=False;status=0;tokens=None;day=usage_day();started=time.monotonic()
    try:
        if pid in ONEAI_IDS:
            catalog=await client.get(url+"/models",headers={"Authorization":"Bearer "+key},timeout=10)
            if catalog.status_code!=200:
                status=catalog.status_code
                RESULTS[pid]={"status":"LIMITED" if status==429 else "OFFLINE","http_status":status,"reason":diagnostic_reason(status)}
                route_outcome(pid,False,status,retry_after=retry_after_seconds(catalog))
                return None
            rows=catalog.json().get("data",[])
            if pid=="oneai_glm":
                selected=select_free_glm(rows,model)
                if not selected:
                    RESULTS[pid]={"status":"BLOCKED_FREE_POLICY","model":model,"reason":"No allowlisted GLM free ID without priced twin in API catalog"}
                    route_outcome(pid,False,format_error=True)
                    return None
                model=selected
                GLM_RESOLVED=model
            block=oneai_catalog_block(pid,model,rows)
            if block:
                RESULTS[pid]={"status":"BLOCKED_FREE_POLICY","reason":block}
                route_outcome(pid,False,format_error=True)
                return None
        attempted=True
        if pid=="gemini":
            from urllib.parse import quote
            response=await client.post("https://generativelanguage.googleapis.com/v1beta/models/"+quote(model,safe="")+":generateContent",headers={"x-goog-api-key":key},json={"contents":[{"parts":[{"text":"\n".join(x["content"] for x in messages)}]}],"generationConfig":{"maxOutputTokens":max_tokens}},timeout=timeout)
        else:
            response=await client.post(url+"/chat/completions",headers={"Authorization":"Bearer "+key},json={"model":model,"messages":messages,"max_tokens":max_tokens},timeout=timeout)
        status=response.status_code
        if response.status_code!=200:
            RESULTS[pid]={"status":"LIMITED" if status==429 else "OFFLINE","http_status":status,"reason":diagnostic_reason(status)}
            route_outcome(pid,False,status,retry_after=retry_after_seconds(response))
            return None
        body=response.json()
        tokens=response_tokens(body)
        answer="".join(x.get("text","") for x in body["candidates"][0]["content"]["parts"]) if pid=="gemini" else body["choices"][0]["message"]["content"]
        if isinstance(answer,list):answer="".join(x.get("text","") for x in answer if isinstance(x,dict) and isinstance(x.get("text"),str))
        if not isinstance(answer,str) or not answer.strip():raise ValueError("empty response")
        RESULTS[pid]={"status":"ONLINE","model":model,"http_status":200}
        route_outcome(pid,True)
        return {"provider":pid,"model":model,"text":answer}
    except asyncio.CancelledError:
        RESULTS[pid]={"status":"OFFLINE","reason":"REQUEST_DEADLINE"}
        route_outcome(pid,False)
        raise
    except Exception as exc:
        reason=diagnostic_reason(status,exc)
        RESULTS[pid]={"status":"OFFLINE","reason":reason,**({"http_status":status} if status else {})}
        route_outcome(pid,False,status,format_error=reason in ("INVALID_JSON","INVALID_RESPONSE_FORMAT","EMPTY_RESPONSE"))
        return None
    finally:
        IN_FLIGHT.discard(lane)
        if pid in RESULTS:
            RESULTS[pid].setdefault("model",model)
            RESULTS[pid]["checked_at"]=dt.datetime.now(dt.timezone.utc).isoformat()
            RESULTS[pid]["latency_ms"]=round((time.monotonic()-started)*1000)
            RESULTS[pid]["failures"]=ROUTE_HEALTH.get(pid,{}).get("failures",0)
        if attempted:await record_usage(pid,day,status,tokens)

async def first_external(client,messages,max_tokens=1500,max_attempts=4,deadline=None):
    deadline=deadline if deadline is not None else time.monotonic()+28
    tried=set()
    for p in available_routes(providers()):
        pid=p["id"];lane=provider_lane(pid)
        if lane in tried or route_block(pid):continue
        remaining=deadline-time.monotonic()
        if remaining<2 or len(tried)>=max_attempts:break
        tried.add(lane)
        try:
            raw=await asyncio.wait_for(external_raw(client,pid,messages,max_tokens),timeout=min(10,remaining))
        except asyncio.TimeoutError:continue
        if raw:return raw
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
