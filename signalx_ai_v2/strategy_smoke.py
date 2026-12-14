"""Offline deterministic smoke test of strategy logic; no credentials or market requests."""
import ast
import datetime as dt
import json
import math
import random
from pathlib import Path
from zoneinfo import ZoneInfo

tree=ast.parse(Path("app.py").read_text())
names={"ema","features","confirmed_pivots","select_active_trendline","momentum_indicators","strategy_set","configured_timeframes","chart_ema_series","save_strategy_chart_feed","remember_strategy_signal","gold_session_open","valid_market_bar"}
nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in names]
import pro_strategy_engine
ns={"pro_strategy_engine":pro_strategy_engine,"math":math,"dt":dt,"ZoneInfo":ZoneInfo,"utcnow":lambda:dt.datetime.now(dt.timezone.utc),"STRATEGIES":{k:k for k in ("ict","technical","classic","trendline","fibonacci","snr","ob","views")},
    "TIMEFRAMES":{"M5":None,"M15":None,"H1":None,"H4":None,"M1":None},
    "STRATEGY_DEFAULTS":{"ict":"M5","technical":"M15","classic":"M15","trendline":"M5","fibonacci":"M15","snr":"H1","ob":"M5","views":"M5"}}
exec(compile(ast.Module(body=nodes,type_ignores=[]),"strategy_smoke","exec"),ns)
def candles(n,seed,drift,scale):
    rng=random.Random(seed)
    rows=[];c=2000.0
    for i in range(n):
        o=c;c=max(10,o+drift+rng.uniform(-scale,scale))
        rows.append([1700000000+i*300,o,max(o,c)+rng.random()*scale,min(o,c)-rng.random()*scale,c])
    return rows
assert ns["configured_timeframes"]({})["ict"]=="M5"
assert ns["configured_timeframes"]({"strategy_timeframes":{"ict":"M1"}})["ict"]=="M5"
for length in (24,50,199,200,250,400):
    for seed in range(12):
        for drift in (-.3,0,.3):
            tf={k:candles(length,seed+i,drift,1.0) for i,k in enumerate(("M5","M15","M30","H1","H4"))}
            fs={k:ns["features"](rows) for k,rows in tf.items()}
            for entry in ("M5","M15","H1"):
                output=ns["strategy_set"](tf,fs,entry,("H1","H4"))
                assert set(output)==set(ns["STRATEGIES"])
                json.dumps(output,allow_nan=False)
                for item in output.values():
                    assert item["candidate"] in ("BUY","SELL","WAIT")
                    assert item["signal"]=="WAIT"
                    lv=item["levels"]
                    if item["candidate"]=="BUY":assert lv["sl"]<lv["entry"]<lv["tp1"]<lv["tp2"]
                    if item["candidate"]=="SELL":assert lv["sl"]>lv["entry"]>lv["tp1"]>lv["tp2"]
                    if item["candidate"]=="WAIT":assert "entry" not in lv
                if length<40:assert output["technical"]["candidate"]=="WAIT"
                for k,item in output.items():
                    assert item["engine"]==pro_strategy_engine.engine_for(k)
                    assert item["pro_signal"]==item["pro_result"].get("signal","WAIT")
for price in (0.1,100,4000):
    flat=[[1700000000+i*300,price,price,price,price] for i in range(250)]
    tf={"M5":flat,"H1":flat,"H4":flat};fs={k:ns["features"](v) for k,v in tf.items()}
    result=ns["strategy_set"](tf,fs,"M5",("H1","H4"))
    assert all(x["candidate"]=="WAIT" for x in result.values())
print("Shared PRO strategy and safety smoke checks passed (synthetic data only; no profitability claims).")

# The chart is a display-only consumer and must exactly reuse the source series.
rows=candles(500,17,.1,1)
feed={}
ns["merge_trendline_history"]=lambda previous,current,limit:current[-limit:]
ns["save_strategy_chart_feed"](feed,{"M15":rows},{"M15":rows[-1][0]+900},{"technical":"M15"})
cached=feed["strategy_chart_feed"]["M15"]
assert cached["bars"]==rows[-400:]
for n in (20,50,200):
    assert cached["ema"][str(n)][-1][1]==pro_strategy_engine.technical_ema([b[4] for b in rows[-400:]],n)
    assert len(cached["ema"][str(n)])<=400
test={"timeframe":"M15","candle_open":rows[-1][0],"candle_close":rows[-1][0]+900,"signal":"BUY","levels":{"entry":100,"sl":99,"tp1":101.5,"tp2":102},"atr":1}
ns["remember_strategy_signal"](feed,"technical",test)
ns["remember_strategy_signal"](feed,"technical",test)
ns["remember_strategy_signal"](feed,"ict",{**test,"signal":"WAIT"})
assert len(feed["strategy_signal_history"]["technical"]["M15"])==1
assert "ict" not in feed["strategy_signal_history"]
json.dumps(feed,allow_nan=False)
print("Chart OHLC, EMA parity and deduplicated signal history smoke checks passed.")

# Gold session filtering: standard NY hours, including summer DST.
def ts(value):return int(dt.datetime.fromisoformat(value).timestamp())
check=ns["gold_session_open"]
assert check(ts("2026-12-04T21:55:00+00:00"))
assert not check(ts("2026-12-04T22:00:00+00:00"))
assert not check(ts("2026-12-05T23:10:00+00:00"))
assert not check(ts("2026-12-06T22:55:00+00:00"))
assert check(ts("2026-12-06T23:00:00+00:00"))
assert not check(ts("2026-07-10T21:00:00+00:00"))
assert check(ts("2026-07-12T22:00:00+00:00"))
assert not check(ts("2026-12-07T22:30:00+00:00"))
assert check(ts("2026-12-07T23:00:00+00:00"))
weekend=ts("2026-12-05T23:10:00+00:00")
assert not ns["valid_market_bar"]("XAU/USD",weekend,weekend+300)
assert ns["valid_market_bar"]("BTC/USD",weekend,weekend+300)
print("Gold session and weekend filtering checks passed.")

# Independent Technical Views report tests, no network and no order execution.
from technical_views import build_views, indicators
rows=candles(180,17,.1,1)
rows=[[1700000000+i*1800,*b[1:]] for i,b in enumerate(rows)]
base=[[1700000000+i*300,*b[1:]] for i,b in enumerate(candles(1080,18,.1,1))]
report=build_views({"M30":rows,"M5":base,"H4":rows,"D1":rows},{"M30":rows[-1][0]+1800,"M5":base[-1][0]+300})
assert report is not None
for mode in ("report","optional"):
    q=report[mode]
    assert q["r3"]>q["r2"]>q["r1"]>q["reference"]>q["s1"]>q["s2"]>q["s3"]
    assert q["pivot"] in (q["r1"],q["s1"])
    assert q["active"] in (-1,0,1)
    assert q["level_kinds"]["pivot"] in ("SWING","ATR_PROJECTION")
    assert 0<=q["indicators"]["rsi"]<=100
assert len(report["charts"]["M5"]["bars"])==400
assert all(x["time"] in {b[0] for b in report["charts"]["M5"]["bars"]} for x in report["charts"]["M5"]["indicators"])
assert build_views({"M30":rows[:20],"M5":base},{"M30":0,"M5":0}) is None
json.dumps(report,allow_nan=False)
from technical_views import first_retest,VERSION as VIEWS_VERSION
assert pro_strategy_engine.engine_for("views")==VIEWS_VERSION
assert ns["configured_timeframes"]({"strategy_timeframes":{"views":"H4"}})["views"]=="M5"
rr={"active":1,"pivot":100,"pivot_low":99.8,"pivot_high":100.2,"scenario_time":300}
bb=[[300,100.1,100.6,99.9,100.4],[600,100.4,100.9,100.3,100.8]]
assert first_retest(bb,rr)
assert first_retest(bb+[[900,100.8,101.2,100.6,101]],rr) is None
assert first_retest(bb[:1],rr) is None
assert pro_strategy_engine.evaluate("views",{"M5":base},"M5")["candidate"]=="WAIT"
print("Technical Views V3: causal pivot report, labelled projection, independent chart and first retest deduplication passed.")

# Research-only trade simulator: next-bar entry, stop first on dual hit,
# cost deduction and no future data at signal generation.
from research_backtest import simulate,run_research,direction_gate
test_base=[[i*300,100.0,100.0,100.0,100.0] for i in range(1,20)]
test_base[3]=[1200,100.0,104.0,96.0,100.0]
m=simulate([(600,"BUY",1.0)],test_base,"XAU/USD",0,6000)
assert m["trades"]==1 and m["net_r"]<0 and m["wins"]==0
m=simulate([],test_base,"BTC/USD",0,6000)
assert m["trades"]==0 and m["win_rate"] is None
assert direction_gate("continuation",[],{"M5":{"trend":"BUY"},"H1":{"trend":"BUY"},"H4":{"trend":"SELL"}},"M5",("H1","H4"))=="BUY"
assert direction_gate("reversal",[],{"M5":{"trend":"BUY"},"H1":{"trend":"BUY"},"H4":{"trend":"SELL"}},"M5",("H1","H4"))=="WAIT"
# Short histories remain explicitly insufficient.
assert run_research("BTC/USD",{"M5":test_base},{},{"M5":300},lambda f:("H1","H4"),ns["features"],ns["strategy_set"])["status"]=="insufficient"
print("Research backtest safety and simulation tests passed.")

# Direct parity on exactly the same PRO windows and data; no old V3 heuristics.
rows=candles(400,21,.12,1.2)
tf={k:rows for k in ("M5","M30","M15")}
core=pro_strategy_engine.CORE
d=pro_strategy_engine.candles(rows,220)
ref=d[-2]
pv=core["calculate_pivot_levels"](ref["high"],ref["low"],ref["close"],d[-1]["close"])
assert pro_strategy_engine.evaluate("classic",tf,"M15")["engine"]==pro_strategy_engine.CLASSIC_VERSION
assert pro_strategy_engine.evaluate("classic",tf,"M15")["candidate"]=="WAIT"
cp=pro_strategy_engine.classic_pivot([1000,100,120,80,110])
assert cp["S3"]<cp["S2"]<cp["S1"]<cp["P"]<cp["R1"]<cp["R2"]<cp["R3"]
assert abs(cp["P"]-310/3)<1e-9
assert pro_strategy_engine.classic_pivot([1000,100,100,100,100])=={}
cc=pro_strategy_engine.classic_chart_context(rows,"M15",{"D1":[[1000,100,120,80,110]]})
assert cc["pivots"]["D1"]==cp and cc["ema200"] is not None and "signal" not in cc
assert ns["configured_timeframes"]({"strategy_timeframes":{"classic":"H4"}})["classic"]=="M5"
print("Smart Classic context: traditional pivots, EMA warmup, WAIT isolation and fixed M5 passed.")
assert pro_strategy_engine.evaluate("snr",tf,"M15")["engine"]==pro_strategy_engine.SNR_VERSION
assert pro_strategy_engine.evaluate("snr",{"M15":rows},"M5")["candidate"]=="WAIT"
p=core["build_key_level_signal"](d,pv,news_blocked=False)
p["technical"]=core["technical_analysis"](d,pv,p)
assert pro_strategy_engine.evaluate("technical",tf,"M15")["engine"]==pro_strategy_engine.TECHNICAL_VERSION
# Fibonacci is intentionally independent of the unchanged legacy PRO formula.
assert pro_strategy_engine.evaluate("fibonacci",tf,"M15")["engine"]==pro_strategy_engine.FIB_VERSION
assert pro_strategy_engine.evaluate("fibonacci",tf,"M15")["candidate"]=="WAIT"
assert pro_strategy_engine.fib_price(100,120,.618)==120-20*.618
assert pro_strategy_engine.fib_price(120,100,.79)==100+20*.79
assert pro_strategy_engine.fib_price(100,120,-.272)>120
assert pro_strategy_engine.fib_price(120,100,-.618)<100
assert ns["configured_timeframes"]({"strategy_timeframes":{"fibonacci":"H4"}})["fibonacci"]=="M5"
# Independent chart fallback: genuine confirmed swing while trade HTF is unavailable.
prices=[100,101,102,103,104,103,102,101,100,99,100,101,102,104,106,108,110,109,108,107,106,105,106,107,108,107,106,105,104,105,106,107,108,109,108,107,106,105,106,107]
visual_rows=[[i*300,p,p+.2,p-.2,p] for i,p in enumerate(prices)]
for sign in (1,-1):
    test_rows=visual_rows if sign==1 else [[t,300-o,300-l,300-h,300-c] for t,o,h,l,c in visual_rows]
    visual=pro_strategy_engine.fibonacci_chart_context(test_rows,"M5")
    assert visual["status"] in ("BOS_CONTEXT","SWING_CONTEXT")
    lv=visual["levels"]
    assert lv["golden_low"]<lv["golden_high"] and lv["ote_low"]<lv["ote_high"]
    assert "entry" not in lv and "signal" not in visual and "candidate" not in visual
    assert lv["swing_start_time"]<lv["swing_end_time"]
assert pro_strategy_engine.fibonacci_chart_context([[i*300,100,100,100,100] for i in range(60)],"H1")["levels"]=={}
assert pro_strategy_engine.evaluate("fibonacci",{"M5":visual_rows},"M5")["candidate"]=="WAIT"
# Explicit OB geometry and lifecycle fixture: break a confirmed prior high.
ob_prices=[100,101,102,103,104,103,102,101,100,99,100,101,102,103,102,101,102,103,104,103,102,101,102,103,105,107,108,107,108,109,110,111]
ob_rows=[[i*900,p-.1,p+.25,p-.25,p+.1] for i,p in enumerate(ob_prices)]
ob_rows[21]=[21*900,102.0,102.2,100.7,101.0]
ob_rows[24]=[24*900,103,105.5,102.9,105.2]
ob_rows[25]=[25*900,105.2,107.4,105.0,107.1]
for sign in (1,-1):
    rr=ob_rows if sign==1 else [[t,300-o,300-l,300-h,300-c] for t,o,h,l,c in ob_rows]
    zz=pro_strategy_engine.ob_chart_context(rr,"M15")
    assert zz["zones"],zz
    assert all(z["low"]<z["mid"]<z["high"] and z["time"]<z["bos_time"] for z in zz["zones"])
    assert "signal" not in zz
    assert pro_strategy_engine.evaluate("ob",{"M15":rr},"M5")["candidate"]=="WAIT"
assert pro_strategy_engine.ob_chart_context([[i*900,100,100,100,100] for i in range(60)],"M15")["zones"]==[]
assert ns["configured_timeframes"]({"strategy_timeframes":{"ob":"H4"}})["ob"]=="M5"
# SNR repeated separated swing geometry, mirrored lifecycle and no signal leakage.
snr_prices=[100,101,102,103,104,103,102,101,100,99,100,101,102,103,104,103,102,101,100,99,100,101,102,103,104,103,102,101,100,99,100,101,102,103,104,103,102,101,100,99,100,101,102,103]
snr_rows=[[i*900,p-.1,p+.2,p-.2,p+.1] for i,p in enumerate(snr_prices)]
for sign in (1,-1):
    sr=snr_rows if sign==1 else [[t,300-o,300-l,300-h,300-c] for t,o,h,l,c in snr_rows]
    sc=pro_strategy_engine.snr_chart_context(sr,"M15")
    assert sc["zones"],sc
    assert all(z["low"]<z["mid"]<z["high"] and z["touches"]>=2 and z["time"]<z["confirmed_time"] for z in sc["zones"])
    assert "signal" not in sc
assert pro_strategy_engine.snr_chart_context([[i*900,100,100,100,100] for i in range(60)],"M15")["zones"]==[]
assert ns["configured_timeframes"]({"strategy_timeframes":{"snr":"H4"}})["snr"]=="M5"
print("Smart SNR chart context: separated pivots, mirrored zones, flat rejection and M5 isolation passed.")
print("Smart OB chart context: closed BOS, mirrored zone geometry, flat rejection and missing-HTF safety passed.")
print("Fibonacci display-only context: confirmed swing, mirrored prices, flat rejection and trade gate isolation passed.")
ict=pro_strategy_engine.evaluate("ict",tf,"M5")["pro_result"]
expected=core["build_ict_m30_m5"](pro_strategy_engine.candles(rows,260),pro_strategy_engine.candles(rows,260))
ict.pop("evaluated_at",None);expected.pop("evaluated_at",None)
assert ict==expected
print("Legacy adapters remain unchanged; new Fibonacci version and ratio safety checked.")
# Regression of distant BTC H4 line, old support/resistance and false breaks.
def active_fixture(d=1,far=False,old=False,body_cross=False,break_at=None,retest=False):
    n=70 if old else 40
    rows=[]
    for i in range(n):
        p=100+i*.12
        o,h,l,c=p+.65,p+1.1,p+.45,p+.70
        if i in (5,15,25):l=p
        if body_cross and i==12:o,c,l=p-.6,p-.5,p-.8
        if far and i>=28:
            gap=10 if far is True else float(far)
            o+=gap;h+=gap;l+=gap;c+=gap
        if break_at is not None and i>=break_at:
            o,h,l,c=p-.65,p-.3,p-.95,p-.7
            if i==break_at:o,h,l,c=p+.65,p+.8,p-.9,p-.6
            if retest and i==n-1:o,h,l,c=p-.2,p+.1,p-.75,p-.55
        if d==-1:o,h,l,c=200-o,200-l,200-h,200-c
        rows.append([1700000000+i*14400,o,h,l,c])
    return pro_strategy_engine.candles(rows,320)
active=pro_strategy_engine.active_trendline
for direction in (1,-1):
    near=active(active_fixture(direction))
    assert near["available"] and near["touches"]>=3 and near["distance_atr"]<=2 and near["distance_pct"]<=3,near
    assert not active(active_fixture(direction,far=True))["available"]
    assert not active(active_fixture(direction,old=True))["available"]
    assert not active(active_fixture(direction,body_cross=True))["available"]
    fresh=active(active_fixture(direction,break_at=35,retest=True))
    assert fresh["available"] and fresh["signal"]==("SELL" if direction==1 else "BUY"),fresh
    assert active(active_fixture(direction,break_at=39))["signal"]=="WAIT"
    assert not active(active_fixture(direction,break_at=31))["available"]
# BTC-scale fixture: apply displacement while generating each candle, before
# passing it to the engine. Assert the actual input displacement as well.
def btc_fixture(gap=0):
    return [{"time":b["time"],"open":b["open"]*520,"high":b["high"]*520,
             "low":b["low"]*520,"close":b["close"]*520} for b in active_fixture(-1,far=gap)]
btc_near=btc_fixture()
btc_far=btc_fixture(9000/520)
assert abs((btc_near[-1]["close"]-btc_far[-1]["close"])-9000)<1e-6
assert active(btc_near)["available"]
assert not active(btc_far)["available"],active(btc_far)
print("Active trendline V2: near support/resistance, stale, far BTC, body crossing, closed breakout and retest passed.")

import pro_pilot
assert pro_pilot.parse_answer('{"side":"WAIT","reason":"test"}')["side"]=="WAIT"
assert pro_pilot.diagnostic_reason(401)=="INVALID_API_KEY"
assert pro_pilot.diagnostic_reason(429)=="RATE_LIMIT"
assert pro_pilot.diagnostic_reason(503)=="UPSTREAM_SERVER_ERROR"
assert pro_pilot.diagnostic_reason(200,ValueError("empty response"))=="EMPTY_RESPONSE"
assert pro_pilot.retry_after_seconds(pro_pilot.httpx.Response(429,headers={"Retry-After":"120"}))==120
assert all("key" not in row for row in pro_pilot.providers())
# Four free models share one credential and one in-flight request lane.
from unittest.mock import patch
oneai_env={"ONEAIAPIKEY_API_KEY":"fixture-only-not-real",
           "SIGNALX_PRO_FREE_PROVIDERS":",".join(sorted(pro_pilot.ONEAI_IDS))}
for pid,label,keyvar,modelvar,default,url in pro_pilot.PROVIDERS:
    if pid in pro_pilot.ONEAI_IDS:
        oneai_env[modelvar]=pro_pilot.ONEAI_MODELS[pid]
with patch.dict(pro_pilot.os.environ,oneai_env,clear=True):
    rows=[p for p in pro_pilot.providers() if p["id"] in pro_pilot.ONEAI_IDS]
    assert len(rows)==4 and all(p["status"]=="READY" and p["model"].endswith(":free") for p in rows)
    assert len({p["model"] for p in rows})==4
    assert {pro_pilot.provider_lane(p["id"]) for p in rows}=={"oneaiapikey"}
    with patch.dict(pro_pilot.os.environ,{"ONEAIAPIKEY_GLM_MODEL":"z-ai-glm-5.3-flash"}):
        assert next(p for p in pro_pilot.providers() if p["id"]=="oneai_glm")["status"]=="BLOCKED_FREE_POLICY"
print("Four One AI free models, shared request lane and paid model blocking passed.")
# The main AI Modellar page must receive external providers independently of the Experiential catalog.
app_text=Path(__file__).with_name("app.py").read_text(encoding="utf-8")
model_endpoint=next(n for n in ast.parse(app_text).body if isinstance(n,ast.AsyncFunctionDef) and n.name=="model_catalog")
assert any(isinstance(n,ast.Constant) and n.value=="external_providers" for n in ast.walk(model_endpoint))
model_html=Path(__file__).with_name("index.html").read_text(encoding="utf-8")
assert model_html.count('id="external-model-rows"')==1
assert "catalog.external_providers" in model_html and "paintExternalModels();" in model_html
assert "Hali sinalmagan" in model_html
print("Main AI model catalog external provider visibility checks passed.")
# Four One AI models consume one shared plan. Token usage is parsed, never estimated.
with patch.dict(pro_pilot.os.environ,oneai_env,clear=True):
    quotas=pro_pilot.quota_rows()["rows"]
    assert len(quotas)==1 and len(quotas[0]["models"])==4
    assert quotas[0]["limits"]["tokens_day"]==3000000 and quotas[0]["limits"]["request_credits_day"]==100
    assert quotas[0]["local"] is None
assert pro_pilot.response_tokens({"usage":{"total_tokens":123}})==123
assert pro_pilot.response_tokens({"usageMetadata":{"totalTokenCount":456}})==456
assert pro_pilot.response_tokens({"usage":{"total_tokens":True}}) is None
assert pro_pilot.response_tokens({}) is None
assert pro_pilot.FREE_PLAN_LIMITS["sensenova"]=={"requests_5h":1500}
assert "external_quota" in app_text and "signalx_external_usage_day" in app_text
assert model_html.count('id="all-quota-rows"')==1 and model_html.count('id="dash-provider-quota"')==1
assert "Provayderdan olinmagan" in model_html
print("Multi-provider quota panel grouping, unit separation and actual usage parser passed.")
# Smart fallback V2: actual call routing with fake provider results only.
import asyncio
from unittest.mock import AsyncMock
with patch.dict(pro_pilot.ROUTE_HEALTH,{},clear=True), patch.dict(pro_pilot.ROUTE_RETRY,{},clear=True), patch.dict(pro_pilot.NEXT_CALL,{},clear=True), patch.dict(pro_pilot.USAGE_CACHE,{},clear=True):
    routes=[{"id":p,"enabled":True} for p in ("groq","groq_qwen","gemini","zai")]
    pro_pilot.route_outcome("gemini",True)
    assert pro_pilot.available_routes(routes)[0]["id"]=="gemini"
    pro_pilot.route_outcome("groq",False,429)
    assert pro_pilot.route_block("groq")=="COOLDOWN"
    assert pro_pilot.route_block("groq_qwen")=="COOLDOWN"
    pro_pilot.route_outcome("zai",False,404)
    assert pro_pilot.route_block("zai")=="COOLDOWN"
    pro_pilot.ROUTE_RETRY["zai"]=0
    pro_pilot.ROUTE_HEALTH["zai"]["last_attempt"]=pro_pilot.time.monotonic()-601
    assert pro_pilot.available_routes(routes)[0]["id"]=="zai"
    pro_pilot.route_outcome("zai",True)
    assert pro_pilot.ROUTE_HEALTH["zai"]["failures"]==0
    pro_pilot.USAGE_CACHE[(pro_pilot.usage_day(),"oneaiapikey")]={"requests":100,"tokens":10}
    assert all(pro_pilot.route_block(pid)=="LOCAL_REQUEST_CAP" for pid in pro_pilot.ONEAI_IDS)
    pro_pilot.USAGE_CACHE[(pro_pilot.usage_day(),"groq_qwen")]={"requests":1,"tokens":200000}
    assert pro_pilot.local_quota_block("groq_qwen")=="LOCAL_TOKEN_CAP"
    order=[]
    async def fake_raw(client,pid,messages,max_tokens=1500):
        order.append(pid)
        return {"provider":pid,"text":"ok"} if pid=="zai" else None
    with patch.object(pro_pilot,"providers",return_value=[{"id":"gemini","enabled":True},{"id":"zai","enabled":True}]), patch.object(pro_pilot,"external_raw",side_effect=fake_raw):
        # Both are healthy, but Gemini was successful earlier.
        got=asyncio.run(pro_pilot.first_external(None,[],max_attempts=4))
        assert order==["gemini","zai"] and got["provider"]=="zai",order
assert "EXPLABS_RETRY_UNTIL" in app_text
assert "external_window=(50 if paid_approved() else 24)" in app_text and "max_attempts=4,deadline=deadline" in app_text
assert "max(3,math.ceil(answered*rate))" in app_text
print("Smart AI Fallback V2 health, recovery, shared quota, sequential failover and strict consensus checks passed.")


# Explicit probe prefers core models and can fall back to eligible free text models.
probe_nodes=[n for n in ast.parse(app_text).body if isinstance(n,ast.FunctionDef) and n.name in ("exp_model_key","explabs_probe_model")]
probe_ns={"unique_free":lambda:[]}
exec(compile(ast.Module(body=probe_nodes,type_ignores=[]),"<probe>","exec"),probe_ns)
# unique_free supplies only eligible free text catalog entries in production.
probe_ns["unique_free"]=lambda:["unrelated:free","vendor/gpt-6-luna:free"]
assert probe_ns["explabs_probe_model"]()=="vendor/gpt-6-luna:free"
probe_ns["unique_free"]=lambda:["unrelated:free"]
assert probe_ns["explabs_probe_model"]()=="unrelated:free"
probe_ns["unique_free"]=lambda:["vendor/gpt-6-luna-decisions:free","gemini-decision-1:free"]
assert probe_ns["explabs_probe_model"]() is None
probe_ns["unique_free"]=lambda:[]
assert probe_ns["explabs_probe_model"]() is None
print("Experiential one-shot probe selection check passed.")




assert 'id="legacy-toggle"' not in model_html and 'id="pro-section"' not in model_html
assert '/api/internal/legacy-ai' not in app_text and 'legacy_host.supervise' not in app_text
assert '/api/analysis-control' in app_text and 'if not analysis_enabled(symbol):return []' in app_text
assert model_html.count('data-analysis-symbol="XAU/USD"')==1 and model_html.count('data-analysis-symbol="BTC/USD"')==0
print('PRO website removed; independent analysis controls present.')

# All eligible models are tested once, including siblings sharing a provider lane.
groups=pro_pilot.probe_groups([{"id":x,"eligible":True} for x in ("groq","groq_qwen","oneaiapikey","oneai_qwen","gemini")]+[{"id":"zai","eligible":False}])
assert [[x["id"] for x in g] for g in groups]==[["groq","groq_qwen"],["oneaiapikey","oneai_qwen"],["gemini"]]
with patch.dict(pro_pilot.PROBE_HISTORY,{"groq":{"model":"old","status":"ONLINE"}},clear=True),patch.dict(pro_pilot.RESULTS,{},clear=True):
    assert pro_pilot.last_test_for("groq","new") is None
    assert pro_pilot.last_test_for("groq","old")["status"]=="ONLINE"
assert "BATCH_MODEL_PROBE" in app_text and "claim_explabs_probe" in app_text
assert "m.last_test" in model_html and "/api/ai-models/control" in model_html
print("Batch free model diagnostics: eligible-only lane grouping, model identity and display checks passed.")

# Independent chart groups: synthetic alternating major/minor structures.
chart_ns={"math":math,"json":json,"LIVE_TRENDLINE_VERSION":"strict-ai-trendline-v4"}
chart_nodes=[n for n in tree.body if (isinstance(n,ast.FunctionDef) and n.name in ("chart_line_candidates","parse_chart_ai","trendline_trade_setup")) or (isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="CHART_LINE_GROUPS" for t in n.targets))]
exec(compile(ast.Module(body=chart_nodes,type_ignores=[]),"chart_groups","exec"),chart_ns)
groups=chart_ns["CHART_LINE_GROUPS"]

def assert_chart_geometry(rows,candidates):
    indexes={b[0]:k for k,b in enumerate(rows)}
    for c in candidates:
        i,j,e=(indexes[c[key]] for key in ("start","anchor2","end"))
        assert i<j<=e and c["body_crosses"]==0
        field=3 if c["up"] else 2
        assert c["price"]==rows[i][field] and c["anchor2_price"]==rows[j][field]
        slope=(c["anchor2_price"]-c["price"])/(j-i)
        def at(k):return c["price"]+slope*(k-i)
        assert abs(c["price2"]-at(e))<1e-7
        for k in range(i,e+1):
            bar=rows[k]
            body=at(k)-min(bar[1],bar[4]) if c["up"] else max(bar[1],bar[4])-at(k)
            wick=at(k)-bar[3] if c["up"] else bar[2]-at(k)
            assert body<=max(abs(c["price"])*1e-10,1e-9)+1e-8,(c["group"],k,body)
            assert wick<=c["wick_tolerance"]+max(abs(c["price"])*1e-10,1e-9)+1e-8
        assert c["touches"]==len(set(c["touch_times"]))
        assert all(i<=indexes[t]<=e for t in c["touch_times"])
        if c["status"]=="BROKEN":
            assert indexes[c["break_time"]]==e+1
            assert c["break_reason"] in ("BODY","WICK")
        else:
            assert e==len(rows)-1 and c["break_time"] is None
for symbol in ("XAU/USD","BTC/USD"):
    for seconds in (300,900,1800,3600,14400,86400):
        rows=[]
        for i in range(200):
            center=1000+(i*.7 if i<90 else 63-(i-90)*.8 if i<145 else 19+(i-145)*.4)
            c=center+8*math.sin(i*math.pi/7)
            rows.append([1700000000+i*seconds,c,c+1,c-1,c])
        candidates=chart_ns["chart_line_candidates"](rows,symbol)
        assert_chart_geometry(rows,candidates)
        assert set(c["group"] for c in candidates)==set(groups), (symbol,seconds)
        by_time={b[0]:b for b in rows}
        selected={g:next(c["id"] for c in candidates if c["group"]==g) for g in groups}
        chosen=chart_ns["parse_chart_ai"](json.dumps({"selected":selected}),candidates)
        assert len(chosen)==4
        for c in chosen:
            assert c["start"]<c["anchor2"]<=c["end"]
            field=3 if c["up"] else 2
            assert c["price"]==by_time[c["start"]][field]
            assert c["anchor2_price"]==by_time[c["anchor2"]][field]
            assert (c["anchor2_price"]>c["price"])==c["up"]
            assert c["touches"]>=2
            assert c["status"] in ("ACTIVE","BROKEN")
        try:
            chart_ns["parse_chart_ai"](json.dumps({"selected":{g:None for g in groups}}),candidates)
        except ValueError:pass
        else:raise AssertionError("AI may not silently skip available groups")
flat=[[1700000000+i*300,100,101,99,100] for i in range(200)]
assert not chart_ns["chart_line_candidates"](flat,"BTC/USD")
assert chart_ns["parse_chart_ai"](json.dumps({"selected":{g:None for g in groups}}),[])==[]
print("Four independent AI trendline groups, real anchors, six timeframes, and selection validation passed (synthetic).")

# Regression: sharp lower low and upper wick must never be crossed by a
# still-visible trendline. Also test every candidate, not just the AI winner.
for symbol in ("XAU/USD","BTC/USD"):
    stressed=[]
    for i in range(200):
        c=1000+i*.4+6*math.sin(i*math.pi/7)
        stressed.append([1700000000+i*1800,c-.2,c+1,c-1,c+.2])
    t=stressed[145][0]
    stressed[145]=[t,1030,1033,1002,1005]
    stressed[163][2]+=35
    stressed[175][3]-=30
    candidates=chart_ns["chart_line_candidates"](stressed,symbol)
    assert candidates and any(c["up"] for c in candidates)
    assert_chart_geometry(stressed,candidates)
print("Strict trendline geometry: zero candle-body crossings, wick envelope, anchor accuracy and pre-breach endpoints passed.")

# Test trade events with controlled verified line geometry. This separates
# causal entry logic tests from the independent geometry regression above.
real_candidates=chart_ns["chart_line_candidates"]
def fixture(up=True,broken=False):
    rows=[]
    for i in range(60):
        t=1700000000+i*300
        line=100+i*.1 if up else 120-i*.1
        if up:rows.append([t,line+.8,line+1.4,line+.1,line+1.1])
        else:rows.append([t,line-.8,line-.1,line-1.4,line-1.1])
    def level(i):return 100+i*.1 if up else 120-i*.1
    field=3 if up else 2
    for i in (10,20,35):rows[i][field]=level(i)
    p=level(59)
    if broken:
        for i in range(55,60):
            x=level(i);t=rows[i][0]
            if up:rows[i]=[t,x-.3,x-.15,x-1.4,x-1.0]
            else:rows[i]=[t,x+.3,x+1.4,x+.15,x+1.0]
        x=level(55);t=rows[55][0]
        rows[55]=[t,x+.4,x+.7,x-1.2,x-.9] if up else [t,x-.4,x+1.2,x-.7,x+.9]
        t=rows[59][0]
        rows[59]=[t,p-.4,p+.04,p-1.1,p-.95] if up else [t,p+.4,p+1.1,p-.04,p+.95]
    else:
        t=rows[59][0]
        rows[59]=[t,p+.35,p+1.1,p+.02,p+.95] if up else [t,p-.35,p-.02,p-1.1,p-.95]
    e=54 if broken else 59
    line={"start":rows[10][0],"anchor2":rows[20][0],"end":rows[e][0],"price":level(10),"anchor2_price":level(20),"price2":level(e),"pivot_strength":2,
          "up":up,"touches":3,"touch_times":[rows[i][0] for i in (10,20,35)],"status":"BROKEN" if broken else "ACTIVE",
          "break_time":rows[55][0] if broken else None,"body_crosses":0,"group":"LOCAL_ASC" if up else "LOCAL_DESC","score":100}
    return rows,line
try:
    for up in (True,False):
        for broken in (True,False):
            rows,line=fixture(up,broken)
            chart_ns["chart_line_candidates"]=lambda rows,symbol:[line]
            trade=chart_ns["trendline_trade_setup"](rows,"XAU/USD",1.0)
            side="BUY" if up!=broken else "SELL"
            assert trade["candidate"]==side,(up,broken,trade)
            assert trade["signal"]=="WAIT" # only live AI consensus can approve
            lv=trade["levels"]
            assert lv["trade_event"]==("BREAK_RETEST" if broken else "BOUNCE")
            assert lv["body_crosses"]==0 and lv["rr_tp1"]==1.5
            assert (lv["sl"]<lv["entry"]<lv["tp1"]<lv["tp2"]) if side=="BUY" else (lv["sl"]>lv["entry"]>lv["tp1"]>lv["tp2"])
            line["touch_times"]=line["touch_times"][:2]
            assert chart_ns["trendline_trade_setup"](rows,"XAU/USD",1.0)["candidate"]=="WAIT"
    chart_ns["chart_line_candidates"]=lambda rows,symbol:[]
    assert chart_ns["trendline_trade_setup"](fixture()[0],"BTC/USD",1.0)["candidate"]=="WAIT"
finally:
    chart_ns["chart_line_candidates"]=real_candidates
assert 'result=trendline_v5(tf,symbol)' in app_text
assert 'count>=required and not conflict' in app_text
print("Strict geometry legacy event regression passed.")
assert ns["configured_timeframes"]({"strategy_timeframes":{"trendline":"H4"}})["trendline"]=="M5"
v5names={"trendline_v5","trend_unit","trend_visual_context","chart_display_candidates"}
v5nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in v5names]
v5ns={**chart_ns,"TREND_V5_VISUAL_CACHE":{},"LIVE_TRENDLINE_VERSION":"smart-trendline-global-local-v5","pro_strategy_engine":pro_strategy_engine,"momentum_indicators":ns["momentum_indicators"],"confirmed_pivots":ns["confirmed_pivots"]}
exec(compile(ast.Module(body=v5nodes,type_ignores=[]),"<trendline-v5>","exec"),v5ns)
assert v5ns["trendline_v5"]({"M5":fixture()[0]},"XAU/USD")["candidate"]=="WAIT"
assert v5ns["trend_visual_context"]([],"XAU/USD","M15")["lines"]==[]
ctx=v5ns["trend_visual_context"](fixture()[0],"XAU/USD","M5")
assert all(z["body_crosses"]==0 and z["zone_width"]>0 for z in ctx["lines"])
assert "candidate" not in ctx
print("Trendline V5: fixed M5, missing HTF safety, independent geometry and ATR zones passed.")

# Exact documented free GLM identifier is distinct from its priced sibling.
glm=pro_pilot.ONEAI_MODELS["oneai_glm"]
assert pro_pilot.oneai_catalog_block("oneai_glm",glm,[{"id":glm,"pricing":{"prompt":"0","completion":"0"}},{"id":glm.removesuffix(":free")}])=="Priced twin blocked"
assert pro_pilot.select_free_glm([{"id":"glm-4.7-flash:free","pricing":{"prompt":"0","completion":"0"}}],glm)=="glm-4.7-flash:free"
assert pro_pilot.select_free_glm([{"id":glm},{"id":glm.removesuffix(":free")}],glm) is None
assert pro_pilot.select_free_glm([{"id":glm,"pricing":{"prompt":"1"}}],glm) is None
assert pro_pilot.oneai_catalog_block("oneai_glm",glm,[{"id":glm.removesuffix(":free")}])
assert pro_pilot.oneai_catalog_block("oneai_glm",glm,[{"id":glm,"pricing":{"prompt":"0.01","completion":"0"}}])
assert pro_pilot.oneai_catalog_block("oneai_glm",glm.removesuffix(":free"),[{"id":glm}])
qwen=pro_pilot.ONEAI_MODELS["oneai_qwen"]
assert pro_pilot.oneai_catalog_block("oneai_qwen",qwen,[{"id":qwen},{"id":qwen.removesuffix(":free")}])=="Priced twin blocked"
print("One AI GLM exact free ID and price safety tests passed.")

# Dynamic consensus applies only to trendline; valid replies are deduplicated upstream.
consensus_ns={"math":math,"MIN_AI_MODELS":2}
consensus_node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="strategy_consensus")
exec(compile(ast.Module(body=[consensus_node],type_ignores=[]),"consensus","exec"),consensus_ns)
check=consensus_ns["strategy_consensus"]
for side,opposite in (("BUY","SELL"),("SELL","BUY")):
    for votes,approved,required in [
        ([side]*3,True,3),([side]*3+["WAIT"],False,4),
        ([side]*2+["UNAVAILABLE"]*6,False,3),
        ([side]*3+["UNAVAILABLE"]*5,True,3),
        ([side]*3+["WAIT"]*2,False,4),
        ([side]*5+["WAIT"]*2,False,6),
        ([side]*6+["WAIT"]*2,False,7),
        ([side]*7+[opposite],False,7)]:
        result=check("trendline",side,votes,8)
        assert result["ai_approved"]==approved and result["ai_required"]==required
        assert result["ai_answered"]==sum(v in ("BUY","SELL","WAIT") for v in votes)
    assert not check("trendline","WAIT",["WAIT"]*8,8)["ai_approved"]
    assert check("trendline","WAIT",["WAIT"]*8,8)["ai_confirmations"]==0
    assert check("ict",side,[side]*3,8)["ai_approved"]
    assert not check("ict",side,[side]*2,8)["ai_approved"]
    assert not check("ict",side,[side]*3+[opposite],8)["ai_approved"]
    for key in ("technical","classic","fibonacci","snr"):
        assert check(key,side,[side]*3,8)["ai_approved"]
        assert not check(key,side,[side]*3+["WAIT"],8)["ai_approved"]
        assert check(key,side,[side]*7,8)["ai_approved"]
        assert not check(key,side,[side]*7+[opposite],8)["ai_approved"]
print("All strategies: minimum three agreeing, 80% valid replies, conflict blocked; no fake votes.")

# Long history merge preserves real candle timestamps and latest values.
history_ns={}
history_node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="merge_trendline_history")
exec(compile(ast.Module(body=[history_node],type_ignores=[]),"history","exec"),history_ns)
merge_history=history_ns["merge_trendline_history"]
long_rows=[[1700000000+i*3600,100,101,99,100] for i in range(2300)]
assert merge_history([],long_rows)==long_rows[-2000:]
assert merge_history(long_rows[:1500],long_rows[1400:])==long_rows[-2000:]
assert merge_history(long_rows[:100],long_rows[1200:])==long_rows[1200:]
changed=[list(b) for b in long_rows[1400:]]
changed[0][4]=100.5
combined=merge_history(long_rows[:1500],changed)
assert next(b for b in combined if b[0]==changed[0][0])==changed[0]
# Verify broad and local searches are still geometrically valid on 2000
# bars and that local anchors stay inside the most recent 400 candles.
long_wave=[]
for i in range(2000):
    center=1000+(i*.08 if i<1000 else 80-(i-1000)*.13 if i<1800 else -24+(i-1800)*.15)
    c=center+5*math.sin(i*math.pi/7)
    long_wave.append([1700000000+i*3600,c,c+.8,c-.8,c])
long_candidates=chart_ns["chart_line_candidates"](long_wave,"XAU/USD")
assert any(c["scope"]=="GLOBAL" for c in long_candidates)
assert any(c["scope"]=="LOCAL" for c in long_candidates)
assert_chart_geometry(long_wave,long_candidates)
for c in long_candidates:
    if c["scope"]=="LOCAL":assert c["start"]>=long_wave[-2000][0]
assert 'native_bars(client,symbol,frame,2400 if symbol=="XAU/USD" else 2000)' in app_text
assert '"history_limit":5000 if strategy=="trendline" and frame=="M5" else 2000' in app_text
print("Trendline 2000-candle fixture: overlap merge, cap, global geometry and expanded local scope passed.")

# Live display is isolated from signal and execution data.
live_ns={"live_provider":lambda symbol:"twelve","LIVE_METRICS":{"BTC/USD":{},"XAU/USD":{}},"LIVE_SECONDS":{"BTC/USD":{},"XAU/USD":{}}, "math":math,"LIVE_QUOTES":{},"LIVE_MINUTES":{"BTC/USD":{},"XAU/USD":{}},"LIVE_STATUS":{"BTC/USD":"CONNECTING","XAU/USD":"CONNECTING"},"TIMEFRAMES":{"M30":("30min",1800),"M5":("5min",300)},"gold_session_open":lambda t:False}
live_nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ("record_live_tick","live_chart_snapshot","live_feed_status","record_live_second")]
exec(compile(ast.Module(body=live_nodes,type_ignores=[]),"live_chart","exec"),live_ns)
record=live_ns["record_live_tick"];snapshot=live_ns["live_chart_snapshot"]
start=1800000000
feed={"bars":[[start-1800,90,105,80,100]],"close":start}
original=json.dumps(feed)
for offset,price in [(1,101),(15,104),(30,99),(65,102)]:
    assert record({"event":"price","symbol":"BTC/USD","timestamp":start+offset,"price":price},start+offset)
result=snapshot("BTC/USD","M30",feed,start+67)
assert result["status"]=="LIVE" and result["forming"]==[start,101,104,99,102]
assert result["ends_at"]==start+1800 and result["partial"]
assert snapshot("BTC/USD","M30",feed,start+100)["status"]=="DELAYED"
assert snapshot("BTC/USD","M30",feed,start+100)["forming"] is None
assert not record({"event":"price","symbol":"BTC/USD","timestamp":start+12,"price":500},start+70)
assert not record({"event":"price","symbol":"BTC/USD","timestamp":start+70,"price":"nan"},start+70)
assert not record({"event":"price","symbol":"XAU/USD","timestamp":start+70,"price":3000},start+70)
assert snapshot("XAU/USD","M30",feed,start+70)["status"]=="MARKET_CLOSED"
assert json.dumps(feed)==original
assert "async def strategy_chart_live" in app_text
print("Live chart display: real tick OHLC, countdown, stale rejection, closed market and immutable closed candles passed.")

# Real-time health telemetry distinguishes continuing updates from repeated/stale ticks.
health_ns={"live_provider":lambda symbol:"twelve","LIVE_METRICS":{"BTC/USD":{},"XAU/USD":{}},"LIVE_QUOTES":{},"LIVE_STATUS":{"BTC/USD":"STREAMING","XAU/USD":"CONNECTING"},"gold_session_open":lambda t:False}
health_nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ("observe_live_tick","live_health_window","live_feed_status")]
exec(compile(ast.Module(body=health_nodes,type_ignores=[]),"health","exec"),health_ns)
observe=health_ns["observe_live_tick"];health=health_ns["live_health_window"]
for t,p,now in [(100,1000,100),(100,1000,101),(105,1001,106),(106,1002,140)]:
    q={"timestamp":t,"price":p}
    health_ns["LIVE_QUOTES"]["BTC/USD"]=q
    observe("BTC/USD",q,now)
h=health(140,30)
assert h["BTC/USD"]["accepted_ticks"]==4 and h["BTC/USD"]["fresh_ticks"]==3 and h["BTC/USD"]["stale_ticks"]==1
assert h["BTC/USD"]["timestamp_advances"]==3 and h["BTC/USD"]["price_changes"]==2
assert h["BTC/USD"]["max_provider_gap_seconds"]==5 and h["BTC/USD"]["last_tick_age_seconds"]==34
assert h["BTC/USD"]["status"]=="DELAYED" and h["XAU/USD"]["status"]=="MARKET_CLOSED"
assert health(170,30)["BTC/USD"]["accepted_ticks"]==0
print("Live continuity telemetry: tick count, timestamp advances, duplicate/stale distinction, age and window reset passed.")

# Chart ranking should prefer current major swings without changing the
# underlying trade candidates or inventing anchors.
display_node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="chart_display_candidates")
display_ns={"CHART_LINE_GROUPS":chart_ns["CHART_LINE_GROUPS"]}
exec(compile(ast.Module(body=[display_node],type_ignores=[]),"display","exec"),display_ns)
fixture_rows=[[i,100,101,99,100] for i in range(2000)]
old={"group":"GLOBAL_DESC","start":100,"anchor2":500,"touch_times":[100,500],"end":700,"status":"BROKEN","touches":2,"score":200}
recent={"group":"GLOBAL_DESC","start":1620,"anchor2":1930,"touch_times":[1620,1930],"end":1999,"status":"ACTIVE","touches":2,"score":80}
local={"group":"LOCAL_ASC","start":1920,"anchor2":1970,"touch_times":[1920,1970],"end":1999,"status":"ACTIVE","touches":2,"score":70}
display_ns["chart_line_candidates"]=lambda rows,symbol:[old,local] if len(rows)>400 else [recent,local]
result=display_ns["chart_display_candidates"](fixture_rows,"BTC/USD")
assert "rows[-400:]" in app_text
assert next(c for c in result if c["group"]=="GLOBAL_DESC")["start"]==1620
assert not next(c for c in result if c["group"]=="GLOBAL_DESC")["historical_only"]
assert "id" not in recent and "id" not in old
display_ns["chart_line_candidates"]=lambda rows,symbol:[old,local] if len(rows)>400 else [local]
fallback=display_ns["chart_display_candidates"](fixture_rows,"BTC/USD")
assert next(c for c in fallback if c["group"]=="GLOBAL_DESC")["historical_only"]
display_ns["chart_line_candidates"]=chart_ns["chart_line_candidates"]
ranked=display_ns["chart_display_candidates"](long_wave,"XAU/USD")
assert ranked
assert_chart_geometry(long_wave,ranked)
print("Current market chart ranking: recent global swings prioritized, historical fallback labeled, geometry preserved.")

# Prove the local window can discover older valid swings, not merely stay in bounds.
local_window_rows=[]
for i in range(500):
    c=1000+i*.1+5*math.sin(i*math.pi/7) if i<350 else 1040+(i-350)*.1
    local_window_rows.append([1700000000+i*300,c,c+.8,c-.8,c])
local_window_candidates=[c for c in chart_ns["chart_line_candidates"](local_window_rows,"BTC/USD") if c["scope"]=="LOCAL"]
assert local_window_candidates
assert all(c["start"]>=local_window_rows[-min(2000,len(local_window_rows))][0] for c in local_window_candidates)
assert any(c["start"]<local_window_rows[-100][0] for c in local_window_candidates)
assert_chart_geometry(local_window_rows,local_window_candidates)
print("Expanded local search: older valid swings discovered; strict geometry preserved.")

# Minute-stamped stream: continuously changing prices must stay visible
# throughout the provider minute without accepting a frozen or old stream.
live_ns["LIVE_QUOTES"].clear()
live_ns["LIVE_MINUTES"]["BTC/USD"].clear()
for offset,p in [(1,101),(20,103),(35,99),(50,105)]:
    assert record({"event":"price","symbol":"BTC/USD","timestamp":start,"price":p},start+offset)
q=snapshot("BTC/USD","M30",feed,start+51)
assert q["status"]=="STREAMING_MINUTE" and q["forming"]==[start,101,105,99,105]
assert q["provider_age_seconds"]==51 and q["arrival_age_seconds"]==1
assert snapshot("BTC/USD","M30",feed,start+62)["status"]=="DELAYED"
assert record({"event":"price","symbol":"BTC/USD","timestamp":start,"price":105},start+63)
assert snapshot("BTC/USD","M30",feed,start+63)["status"]=="DELAYED"
assert record({"event":"price","symbol":"BTC/USD","timestamp":start,"price":106},start+66)
assert snapshot("BTC/USD","M30",feed,start+66)["status"]=="DELAYED"
assert record({"event":"price","symbol":"BTC/USD","timestamp":start+60,"price":107},start+67)
assert snapshot("BTC/USD","M30",feed,start+68)["status"]=="STREAMING_MINUTE"
assert json.dumps(feed)==original
print("Minute-stamped live stream: changing quotes remain visible; stale, frozen and disconnected feed stays blocked.")

# Display-only cache shares histories by symbol and timeframe without
# touching the analysis feed or inventing candles.
display_source_node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="display_source")
shared_rows=[[1700000000+i*300,100,101,99,100] for i in range(2100)]
short={"bars":shared_rows[-400:],"close":shared_rows[-1][0]+300}
shared_ns={"TIMEFRAMES":{"M5":("5min",300),"H1":("1h",3600)},"aggregate":lambda rows,sec:[],"STATES":{"BTC/USD":{"strategy_chart_feed":{"M5":short}},"XAU/USD":{}},"DISPLAY_CANDLE_CACHE":{},"BASE_CACHE":{"BTC/USD":(1,shared_rows)},"TF_CACHE":{},"DISPLAY_HISTORY":{},"merge_trendline_history":merge_history}
exec(compile(ast.Module(body=[display_source_node],type_ignores=[]),"shared_display","exec"),shared_ns)
shared=shared_ns["display_source"]("BTC/USD","M5")
assert len(shared["bars"])==2000 and shared["bars"]==shared_rows[-2000:]
assert len(short["bars"])==400
assert shared_ns["display_source"]("XAU/USD","M5")=={}
assert shared_ns["display_source"]("BTC/USD","H1")=={}
assert shared["close"]==short["close"]
assert 'strategy not in ("chart","views")' in app_text
print("Unified display chart: shared symbol/timeframe history, 2000 cap, instrument isolation and unchanged analysis feed passed.")

# ICT Smart V6: causal sweep -> displaced MSS -> first FVG retest,
# mirrored BUY/SELL fixtures and a calendar blackout; not performance results.
import ict_smart_engine as ict_v5
from research_backtest import simulate_ict
cutoff=1800000000
pattern=[0,.4,.6,.4,0,-.4,-.6,-.4]
m5=[]
for i in range(80):
    p=100+pattern[i%8]
    m5.append([cutoff-(84-i)*300,p,p+1.6,p-1.6,p])
for i,ohlc in enumerate([(99.5,100,97.4,99.1),(99.3,103.4,99.1,103.2),(103.4,104.7,103.0,104.2),(102.7,103.8,102.6,103.5)],80):
    m5.append([cutoff-(84-i)*300,*ohlc])
tf={"M5":m5};ends={"M5":cutoff}
for f in ("D1","H4","H1","M30","M15"):
    sec=ict_v5.SECONDS[f];data=[]
    for i in range(80):
        p=116+i*.15+pattern[i%8]*3
        data.append([cutoff-(80-i)*sec,p,p+.7,p-.7,p])
    tf[f]=data;ends[f]=cutoff
clear={"status":"CLEAR","reason":"synthetic calendar"}
buy=ict_v5.evaluate(tf,ends,"XAU/USD",clear)
assert buy["candidate"]=="BUY",buy
assert buy["signal"]=="WAIT" and buy["research_only"]
lv=buy["levels"]
assert lv["sl"]<lv["sweep_extreme"]<lv["entry"]<lv["tp1"]<=lv["tp2"]
assert lv["sweep_time"]<lv["mss_time"]<lv["fvg_time"]<lv["retest_time"]
assert lv["rr_tp1"]>=1.5
assert 84<=lv["quality_score"]<=100 and lv["tp2"]>lv["tp1"]
assert lv["ote_low"]<lv["ote_705"]<lv["ote_high"]
assert ict_v5.VERSION=="ict-smart-v6"
assert ict_v5.kill_zone(int(dt.datetime(2026,12,7,12,tzinfo=dt.timezone.utc).timestamp()))=="NEW_YORK"
assert ict_v5.kill_zone(int(dt.datetime(2026,7,7,11,tzinfo=dt.timezone.utc).timestamp()))=="NEW_YORK"
mirrored={f:[[b[0],250-b[1],250-b[3],250-b[2],250-b[4]] for b in rows] for f,rows in tf.items()}
sell=ict_v5.evaluate(mirrored,ends,"BTC/USD",clear)
assert sell["candidate"]=="SELL",sell
assert sell["levels"]["tp2"]<=sell["levels"]["tp1"]<sell["levels"]["entry"]<sell["levels"]["sweep_extreme"]<sell["levels"]["sl"]
assert ict_v5.evaluate(tf,ends,"BTC/USD",{"status":"BLOCKED","reason":"CPI"})["candidate"]=="BUY"
assert ict_v5.evaluate(tf,ends,"XAU/USD",{"status":"UNKNOWN"})["candidate"]=="BUY"
assert ict_v5.evaluate(tf,ends,"XAU/USD")["candidate"]=="BUY"
assert ict_v5.evaluate({**tf,"M5":m5[:-1]},{**ends,"M5":cutoff-300},"XAU/USD",clear)["candidate"]=="WAIT"
assert ict_v5.evaluate({**tf,"H4":mirrored["H4"]},ends,"BTC/USD",clear)["candidate"]=="WAIT"
assert ict_v5.evaluate(tf,{**ends,"H1":cutoff+3600},"BTC/USD",clear)["candidate"]=="WAIT"
assert ict_v5.news_state([],cutoff,None)["status"]=="UNKNOWN"
event_time=dt.datetime.fromtimestamp(cutoff,dt.timezone.utc).isoformat()
event={"country":"USD","impact":"High","date":event_time,"title":"Synthetic CPI"}
assert ict_v5.news_state([event],cutoff,cutoff)["status"]=="BLOCKED"
assert ict_v5.news_state([event],cutoff,cutoff-3601)["status"]=="UNKNOWN"
sim_bars=[[cutoff,103.5,104,103,103.5],[cutoff+300,103.5,lv["tp1"]+.2,103,lv["tp1"]]]
sim=simulate_ict([(cutoff,"BUY",lv)],sim_bars,"XAU/USD",cutoff,cutoff+601)
assert sim["trades"]==1 and sim["wins"]==1,sim
assert '"paper_only":True,"research_locked":[]' in app_text
print("ICT Smart V6: mirrored sweep/MSS/FVG, structural SL/TP, news-independent signals, causal replay and execution lock passed.")

# Independent ICT visual context: zones never become signals.
visual=ict_v5.chart_context(m5,300)
assert visual["buy_liquidity"]>visual["sell_liquidity"]
assert "candidate" not in visual and "signal" not in visual
assert visual["bull_fvg_low"]<visual["bull_fvg_high"]
assert all(z["low"]<z["high"] for z in visual["gaps"]+visual["blocks"])
assert "liquidity" in visual and "sessions" in visual
assert "toggleICT" in model_html
assert 'strategy not in ("ict","fibonacci","ob","snr","classic","technical","views","trendline","ai_trade") and timeframe!=configured_timeframes' in app_text
assert 'analysis_frame="M5" if strategy in ("ict","fibonacci","ob","snr","classic","technical","views","trendline","ai_trade") else frame' in app_text
assert 'fibChartFrames' in model_html and 'technicalChartFrames' in model_html
assert 'ict_context=ict_smart_engine.chart_context' in app_text
assert snapshot("BTC/USD","M30",{"bars":[[start-3600,90,105,80,100]],"close":start-1800},start+68)["missing_bars"]==1
print("ICT independent chart timeframe, visual context and explicit history gap passed.")

# Technical V3: synthetic positive and mirrored negative fixtures; causal, no repeat retest.
assert ns["configured_timeframes"]({"strategy_timeframes":{"technical":"H1"}})["technical"]=="M5"
bt=1800000000
def rising_bars(n,step,end,price=2000.0,delta=.2):
    return [[end-(n-i)*step,price+i*delta,price+(i+1)*delta+.15,price+i*delta-.15,price+(i+1)*delta] for i in range(n)]
m15=rising_bars(60,900,bt)
level=max(b[2] for b in m15[-21:-1])
o=m15[-2][4]
m15[-1]=[bt-900,o,level+.55,o-.15,level+.4]
steps=[.30 if i%2==0 else -.20 for i in range(120)]
price=level+.05-sum(steps);m5=[]
for i,change in enumerate(steps):
    end=price+change
    m5.append([bt-(120-i)*300,price,max(price,end)+.12,min(price,end)-.12,end]);price=end
m5.append([bt,level+.05,level+.35,level-.1,level+.3])
fixture={"M5":m5,"M15":m15,"H1":rising_bars(250,3600,bt),"H4":rising_bars(250,14400,bt)}
tech=pro_strategy_engine.evaluate("technical",fixture,"M5")
assert tech["candidate"]=="BUY",(tech["reason"],tech["pro_result"],tech["levels"])
assert tech["signal"]=="WAIT" and tech["engine"]==pro_strategy_engine.TECHNICAL_VERSION
assert 84<=tech["levels"]["quality_score"]<=100
assert abs(tech["levels"]["rr_tp1"]-1)<1e-8 and abs(tech["levels"]["rr_tp2"]-2)<1e-8
mirror={f:[[b[0],5000-b[1],5000-b[3],5000-b[2],5000-b[4]] for b in rows] for f,rows in fixture.items()}
assert pro_strategy_engine.evaluate("technical",mirror,"M5")["candidate"]=="SELL"
missing={**fixture,"H4":fixture["H4"][-199:]}
assert pro_strategy_engine.evaluate("technical",missing,"M5")["candidate"]=="WAIT"
future={**fixture,"H1":fixture["H1"]+[[bt,1000,1001,999,1000]],"M15":fixture["M15"]+[[bt,1000,1001,999,1000]]}
assert pro_strategy_engine.evaluate("technical",future,"M5")==tech
repeat={**fixture,"M5":m5+[[bt+300,level+.05,level+.35,level-.1,level+.3]]}
assert pro_strategy_engine.evaluate("technical",repeat,"M5")["candidate"]=="WAIT"
from research_backtest import simulate_technical
testbars=[[bt,100,100.2,99.8,100],[bt+300,100,100.2,99.8,100],[bt+600,100,101.2,99.8,101],[bt+900,101,102.2,100.8,102]]
sim=simulate_technical([(bt+300,"BUY",{"sl":99,"tp1":101,"tp2":102})],testbars,"XAU/USD",bt,bt+1501)
assert sim["trades"]==1 and sim["wins"]==1 and sim["net_r"]>0,sim
tc=pro_strategy_engine.technical_chart_context(m5,"M5")
assert tc["bb_lower"]<=tc["bb_mid"]<=tc["bb_upper"] and tc["dc_low"]<tc["dc_high"]
assert len(tc["series"]["bb_upper"])==len(m5)-19 and tc["momentum"]
assert "signal" not in tc and "candidate" not in tc
assert pro_strategy_engine.technical_chart_context([],"M5")["series"]=={}
assert pro_strategy_engine.TECHNICAL_VERSION=="smart-technical-ai-v4"
print("Technical V4 causal BUY/SELL, first retest, EMA, Bollinger/Donchian/momentum context and structural 1R/2R passed.")

# Market failover and structural paper execution fixtures; no external calls or orders.
recovery_ns={"math":math}
recovery_nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ("structural_plan","structural_exit")]
exec(compile(ast.Module(body=recovery_nodes,type_ignores=[]),"recovery-fixtures","exec"),recovery_ns)
plan=recovery_ns["structural_plan"]
assert plan("BUY",{"sl":99,"tp1":101,"tp2":102},100,[0,100,100.5,99.5,100])["risk"]==1
assert plan("SELL",{"sl":101,"tp1":99,"tp2":98},100,[0,100,100.5,99.5,100])["risk"]==1
assert plan("BUY",{"sl":99,"tp1":101,"tp2":102},100,[0,100,101.1,99.5,100]) is None
exit_=recovery_ns["structural_exit"]
p={"side":"BUY","sl":99,"tp1":101,"tp2":102,"partial_done":False}
assert exit_(p,[0,100,102.5,98.9,101])==[("SL",99,1.)]
assert exit_(p,[0,100,101.1,99.5,101])==[("TP1",101,.5)]
assert exit_(p,[0,100,102.1,99.5,102])==[("TP1",101,.5),("TP",102,.5)]
assert exit_({**p,"partial_done":True},[0,98,100,97,98])==[("SL",98,.5)]
assert exit_({**p,"partial_done":True},[0,101,102.5,100,102])==[("TP",102,.5)]
assert exit_({"side":"SELL","sl":101,"tp1":99,"tp2":98,"partial_done":False},[0,100,100.5,97.5,98])==[("TP1",99,.5),("TP",98,.5)]
assert "MARKET_QUOTA_COOLDOWN" in app_text and "async def coinbase_bars" not in app_text
print("Structural PAPER ONLY: valid next-bar entry, stop-first, both target halves and risk checks passed.")

# Disabled instruments never enter provider or scan work, even from a direct call.
control_tree=ast.parse(app_text)
control_names={"analysis_enabled","analysis_controls","tick","ai_votes"}
control_nodes=[n for n in control_tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name in control_names]
control_ns={"SYMBOLS":("XAU/USD","BTC/USD"),"STATES":{"XAU/USD":{"analysis_enabled":False,"halted":False,"position":None},"BTC/USD":{"halted":False,"position":None}},"READY":True,"STORE_OK":True,"LOCK":asyncio.Lock(),"asyncio":asyncio}
exec(compile(ast.Module(body=control_nodes,type_ignores=[]),"<analysis-controls>","exec"),control_ns)
assert control_ns["analysis_controls"]()=={"XAU/USD":False,"BTC/USD":True}
assert asyncio.run(control_ns["tick"]("XAU/USD")) is None
assert asyncio.run(control_ns["ai_votes"](None,{},"WAIT","XAU/USD",{}))==[]
control_ns["STATES"]["BTC/USD"]["analysis_enabled"]=False
assert not any(control_ns["analysis_controls"]().values())
assert asyncio.run(control_ns["tick"]("BTC/USD")) is None
assert asyncio.run(control_ns["ai_votes"](None,{},"WAIT","BTC/USD",{}))==[]
print("Disabled-symbol worker and provider paths block analysis; controls independent.")

# Real observed seconds remain separate from closed candles; no synthetic gaps.
seconds_ns={"LIVE_SECONDS":{"BTC/USD":{},"XAU/USD":{}},"live_provider":lambda symbol:"twelve"}
seconds_nodes=[n for n in ast.parse(app_text).body if isinstance(n,ast.FunctionDef) and n.name in ("record_live_second","live_second_history")]
exec(compile(ast.Module(body=seconds_nodes,type_ignores=[]),"<live-seconds>","exec"),seconds_ns)
rec=seconds_ns["record_live_second"];hist=seconds_ns["live_second_history"]
rec("BTC/USD",100,1000.1,"twelve");rec("BTC/USD",103,1000.8,"twelve");rec("BTC/USD",101,1003.2,"twelve")
assert hist("BTC/USD",1003)==[[1000,100,103,100,103],[1003,101,101,101,101]]
assert hist("XAU/USD",1003)==[] and hist("BTC/USD",1200)==[]
rec("BTC/USD",105,1004,"coinbase");assert hist("BTC/USD",1004)==[]
print("1-second observed tick OHLC, gaps, source isolation and retention passed.")

# Production instrument allowlist must reject disabled instruments before any AI or market work.
assert 'SYMBOLS = ("XAU/USD",)' in app_text and 'IDS = {"XAU/USD": 1}' in app_text
assert "async def coinbase_live_worker" not in app_text and "async def coinbase_bars" not in app_text
assert "BTC" not in model_html and "btc" not in model_html
control_ns["STATES"].pop("BTC/USD",None);control_ns["SYMBOLS"]=("XAU/USD",)
assert control_ns["analysis_controls"]()=={"XAU/USD":False}
assert not control_ns["analysis_enabled"]("BTC/USD")
assert asyncio.run(control_ns["ai_votes"](None,{},"WAIT","BTC/USD",{}))==[]
assert asyncio.run(control_ns["tick"]("BTC/USD")) is None
print("XAU-only production allowlist: retired instrument rejected before any AI, market or background analysis; UI removed.")

# A minute-labelled quote may render, but it must not authorize a new paper entry.
execution_ns={"LIVE_QUOTES":{},"live_feed_status":lambda symbol,q,now:"LIVE"}
execution_nodes=[n for n in ast.parse(app_text).body if isinstance(n,ast.FunctionDef) and n.name=="live_execution_ready"]
exec(compile(ast.Module(body=execution_nodes,type_ignores=[]),"live_execution","exec"),execution_ns)
ready=execution_ns["live_execution_ready"]
assert not ready("XAU/USD",1262)
execution_ns["LIVE_QUOTES"]["XAU/USD"]={"timestamp":1260,"received_at":1262,"minute_precision":True}
assert not ready("XAU/USD",1262)
execution_ns["LIVE_QUOTES"]["XAU/USD"]={"timestamp":1260,"received_at":1262,"minute_precision":False}
assert not ready("XAU/USD",1262)
execution_ns["LIVE_QUOTES"]["XAU/USD"]={"timestamp":1261,"received_at":1262,"minute_precision":False}
assert ready("XAU/USD",1262)
assert not ready("XAU/USD",1270)
assert "embed-widget-advanced-chart.js" not in model_html and "strategy=chart&timeframe=" in model_html
print("Unified dashboard data and strict paper entry freshness checks passed.")

# Expanded analysis windows are separate from the existing UI and entry filters.
assert ict_v5.ANALYSIS_LOOKBACK==2000
assert '"outputsize": 128 if incremental else 5000' in app_text
assert '"M1":2000,"M15":3000,"M30":3000,"H1":3000,"H4":3000,"D1":2000' in app_text
assert '"M5":5000,"M15":3000,"M30":3000,"H1":1500,"H4":1500,"D1":1000' in app_text
assert 'local_start=0 if global_scope else max(0,n-2000)' in app_text
assert len(merge_history([],long_rows,5000))==2300
print("Expanded shared history limits and causal strategy windows passed.")

# Independent fixed-size paper orders: mixed sides, no daily/loss/position cap,
# restart-safe dedupe, intact SL/TP, and manual controls.
import datetime as paper_dt
paper_state={"position":None,"pending":None,"balance":9000.0,"day":"1970-01-01","day_start":10000.0,"day_trades":3,"halted":False,"last_bar":0,"journal":[]}
paper_keys=("ict","technical","classic","trendline","fibonacci","ob","snr","views")
paper_auto={"enabled":True,"strategies":{k:True for k in paper_keys}}
paper_ns={"STATES":{"XAU/USD":paper_state},"dt":paper_dt,"math":math,"time":type("Clock",(),{"time":staticmethod(lambda:10600)})(),"PAPER_LOT":.01,"PAPER_XAU_CONTRACT_OZ":100.0,"AUTO_SETTINGS":paper_auto,
          "analysis_enabled":lambda symbol:True,"advance_trials":lambda *args:None,"paper_feed_ready":lambda *args:True,
          "entry":lambda state,kind,**kw:state["journal"].append({"kind":kind,**kw})}
paper_names={"paper_book","cancel_paper_pending","queue_paper_signal","auto_allowed","advance","structural_exit"}
paper_nodes=[n for n in ast.parse(app_text).body if isinstance(n,ast.FunctionDef) and n.name in paper_names]
exec(compile(ast.Module(body=paper_nodes,type_ignores=[]),"paper_independent","exec"),paper_ns)
queue=paper_ns["queue_paper_signal"]
for i,k in enumerate(paper_keys):
    buy=i%2==0;setup={"signal":"BUY" if buy else "SELL","ai_approved":True,"candle_close":9900,"levels":{"sl":90 if buy else 110,"tp1":110 if buy else 90,"tp2":120 if buy else 80}}
    assert queue(paper_state,k,setup,"M5",10001)
    assert not queue(paper_state,k,setup,"M5",10001)
assert len(paper_state["paper_pending"])==8
paper_ns["advance"]([10200,100,102,98,100],"XAU/USD")
assert len(paper_state["paper_positions"])==8 and not paper_state["paper_pending"]
assert {p["side"] for p in paper_state["paper_positions"]}=={"BUY","SELL"}
assert all(p["lot"]==.01 and p["units"]==1 for p in paper_state["paper_positions"])
assert paper_state["day_trades"]==11
paper_ns["advance"]([10500,100,111,89,100],"XAU/USD")
assert len(paper_state["paper_positions"])==0
assert len([j for j in paper_state["journal"] if j["kind"]=="SL"])==8
paper_auto["enabled"]=False
assert not queue(paper_state,"ict",{"signal":"BUY","ai_approved":True,"candle_close":10800,"levels":{"sl":90,"tp1":110,"tp2":120}},"M5",10801)
print("Eight independent fixed 0.01 lot paper entries, mixed directions, duplicate and exit checks passed.")

assert "ICT_NEWS_CACHE" not in app_text and "CLEAR news" not in app_text
assert "technical_only_no_news_v1" in app_text
print("News-independent technical signals: no calendar request or approval gate.")

# Independent AI signal review: a WAIT rule does not skip the model, but a
# trade still needs an observed plan, independent consensus and no conflict.
review_ns={"math":math,"MIN_AI_MODELS":2}
review_names={"strategy_consensus","choose_independent_ai_signal","independent_ai_plans","confirmed_pivots","trend_unit"}
review_nodes=[n for n in ast.parse(app_text).body if isinstance(n,ast.FunctionDef) and n.name in review_names]
exec(compile(ast.Module(body=review_nodes,type_ignores=[]),"independent_review","exec"),review_ns)
pick=review_ns["choose_independent_ai_signal"]
proposal={"candidate":"WAIT","independent_plans":{"BUY":{"entry":100,"sl":95,"tp1":105,"tp2":110}}}
assert pick("ict",proposal,["BUY"]*3,3)=="BUY"
assert pick("ict",proposal,["BUY"]*2,3) is None
assert pick("ict",proposal,["BUY"]*3+["SELL"],4) is None
assert pick("ict",proposal,["SELL"]*3,3) is None
assert pick("ict",{"candidate":"SELL","independent_plans":proposal["independent_plans"]},["BUY"]*3,3) is None
assert review_ns["independent_ai_plans"]({}, {})=={}
assert "selected=actionable" not in app_text
assert 'setup["technical_candidate"]=setup.get("candidate","WAIT")' in app_text
assert 'setup["signal_origin"]="AI_INDEPENDENT"' in app_text
assert 'view["ai_review"]' in app_text
print("Independent M5 AI review: WAIT included, consensus and observed-plan safety passed.")

# M1 review cadence does not change the eight M5 execution frames.
market_budget_names={"AI_REVIEW_INTERVAL_SECONDS","MARKET_OPTIONAL_HOURLY","MARKET_OPTIONAL_REQUESTS"}
market_budget_nodes=[n for n in tree.body if (isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id in market_budget_names for t in n.targets)) or (isinstance(n,ast.FunctionDef) and n.name=="take_optional_market_slot")]
from collections import deque
market_budget_ns={"deque":deque}
exec(compile(ast.Module(body=market_budget_nodes,type_ignores=[]),"<market-budget>","exec"),market_budget_ns)
cadence=market_budget_ns["AI_REVIEW_INTERVAL_SECONDS"]
optional_per_hour=market_budget_ns["MARKET_OPTIONAL_HOURLY"]
assert cadence==300
assert 2*(86400//cadence)+24*optional_per_hour<=800
take_slot=market_budget_ns["take_optional_market_slot"]
assert all(take_slot(10000) for _ in range(optional_per_hour))
assert not take_slot(13599)
assert take_slot(13600)
assert 'priority=frame=="M1"' in app_text
assert 'optional=not priority' in app_text
assert "poll_seconds=AI_REVIEW_INTERVAL_SECONDS" in app_text
assert 'minute_close=ends.get("M1")' in app_text
assert 'scans.get(key,{}).get("review_close")!=minute_close' in app_text
assert 'if minute_ready and fresh and (is_new or changed):' in app_text
assert 'frames={"M1"}' in app_text
assert 'state.setdefault("minute_signal_ids",[])' in app_text
emit_node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="emit_strategy_signal")
emissions=[]
emit_ns={"PAPER_LOT":.01,"remember_strategy_signal":lambda *a:None,
         "entry":lambda *a,**kw:emissions.append(kw["signal_id"]),"queue_paper_signal":lambda *a:None}
exec(compile(ast.Module(body=[emit_node],type_ignores=[]),"<dedupe>","exec"),emit_ns)
memo={}
for _ in range(2):emit_ns["emit_strategy_signal"](memo,"ict",{"signal":"BUY","candle_close":900,"reason":"fixture"},"M5",1000)
assert emissions==["ict:M5:900:BUY"]
assert 'STRATEGY_DEFAULTS={"ict":"M5","technical":"M5","classic":"M5","trendline":"M5","fibonacci":"M5","ob":"M5","snr":"M5","views":"M5","ai_trade":"M5","master_trade":"M5"}' in app_text
print("M1 AI review cadence with M5 entries and duplicate protection passed.")

# Older pages must overlap and may never overwrite the newer observed prices.
archive_ns={"merge_trendline_history":merge_history}
archive_node=next(n for n in ast.parse(app_text).body if isinstance(n,ast.FunctionDef) and n.name=="merge_older_page")
exec(compile(ast.Module(body=[archive_node],type_ignores=[]),"archive_overlap","exec"),archive_ns)
older_merge=archive_ns["merge_older_page"]
current=[[t,10,12,9,11] for t in (300,600,900)]
page=[[t,20,22,19,21] for t in (0,300)]
assert older_merge(current,page,5)==[page[0]]+current
assert older_merge(current,[[0,20,22,19,21]],5)==current
assert older_merge(current,page,3)==current
assert 'params["end_date"]=history_end' in app_text
assert "signalx_history_archive" in app_text
assert "HISTORY_BACKFILL_NEXT=now+900" in app_text
print("Persistent analysis history and overlapping page safety passed.")

# AI Trade reuses one observed model reply and does not count correlated strategies twice.
fusion_names={"ai_fusion_sources","ai_fusion_model_vote","ai_trade_wait","ai_trade_setup"}
fusion_nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in fusion_names or isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id in ("AI_FAMILIES","AI_REGIME_KEYS","AI_TRADE_VERSION") for t in n.targets)]
fusion_ns={"math":math}
exec(compile(ast.Module(body=fusion_nodes,type_ignores=[]),"<fusion>","exec"),fusion_ns)
fvote=fusion_ns["ai_fusion_model_vote"]
assert fvote({"strategies":{"ict":"BUY","ob":"BUY"}},["ict","ob"],"BUY")=="WAIT"
assert fvote({"strategies":{"ict":"BUY","technical":"BUY"}},["ict","technical"],"BUY")=="BUY"
assert fvote({"strategies":{"ict":"BUY","technical":"SELL"}},["ict","technical"],"BUY")=="SELL"
assert fvote({"strategies":{}},["ict","technical"],"BUY") is None
assert fusion_ns["ai_trade_setup"]({}, {}, {})["candidate"]=="WAIT"
assert pick("ai_trade",{"candidate":"WAIT","independent_plans":{"BUY":{}}},["BUY"]*4,4) is None
print("AI Trade V1: correlation-family deduplication, reused model votes, conflict, no data and independent WAIT bypass blocked.")

# Individual model controls, discovery and deduplicated fallback aliases.
model_nodes=[n for n in ast.parse(app_text).body if isinstance(n,ast.FunctionDef) and n.name in ("exp_model_key","exp_model_enabled","unique_free","model_identity","experiential_model_rows")]
fixture_settings={"free":True,"disabled_experiential":[]}
fixture_catalog={"models":[{"id":"gpt-6-luna:free","free":True,"text":True},{"id":"vendor/gpt-6-luna:free","free":True,"text":True},{"id":"new-model:free","free":True,"text":True},{"id":"paid","free":False,"text":True}]}
model_ns={"AI_SETTINGS":fixture_settings,"CATALOG":fixture_catalog,"STATES":{"XAU/USD":{"model_attempts":{}}},"EXPLABS":"fixture","EXPLABS_PROBE_HISTORY":{},"COOLDOWN":{},"EXPLABS_RETRY_UNTIL":0,"time":pro_pilot.time,"math":math,"dt":dt}
exec(compile(ast.Module(body=model_nodes,type_ignores=[]),"<model-control>","exec"),model_ns)
assert model_ns["unique_free"]()==["gpt-6-luna:free","new-model:free"]
fixture_settings["disabled_experiential"]=["gpt-6-luna"]
assert model_ns["unique_free"]()==["new-model:free"]
assert model_ns["model_identity"]("nvidia-deepseek-v4-1-flash:free")==model_ns["model_identity"]("deepseek-v4.1-flash:free")
assert model_ns["model_identity"]("qwen-qwen3.8-27b:free")==model_ns["model_identity"]("qwen/qwen3.8-27b")
model_ns["COOLDOWN"]["new-model:free"]=pro_pilot.time.time()+120
display={r["id"]:r for r in model_ns["experiential_model_rows"]("XAU/USD")}
assert display["gpt-6-luna:free"]["status"]=="OFF" and display["vendor/gpt-6-luna:free"]["status"]=="OFF"
assert display["new-model:free"]["status"]=="COOLDOWN" and display["new-model:free"]["retry_seconds"]>0
assert display["paid"]["status"]=="BLOCKED_FREE_POLICY"
with patch.dict(pro_pilot.os.environ,oneai_env,clear=True),patch.dict(pro_pilot.ENABLED,{},clear=True):
    assert pro_pilot.control("oneai_qwen",False)
    rows={r["id"]:r for r in pro_pilot.providers()}
    assert rows["oneai_qwen"]["display_status"]=="OFF" and rows["oneai_deepseek"]["enabled"]
    assert pro_pilot.control("oneai_qwen",True)
assert '"disabled_experiential"' in app_text and '"external_enabled"' in app_text
print("Per-model switches, alias deduplication, new free model discovery and status fixtures passed.")

# Master Trade tests: real source final confirmations, model identity, no ninth source.
master_names={"master_wait","master_trade_decision","ai_fusion_model_vote","trend_unit","strategy_consensus"}
master_nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in master_names or isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id in ("AI_FAMILIES","MASTER_TRADE_VERSION","MIN_AI_MODELS") for t in n.targets)]
master_ns={"math":math}
exec(compile(ast.Module(body=master_nodes,type_ignores=[]),"<master>","exec"),master_ns)
bars=[[300*i,100,100.5,99.5,100] for i in range(1,31)]
close=bars[-1][0]+300
minute=close+60
def master_source(side="BUY"):
    return {"candle_close":close,"review_candle_close":minute,"ai_approved":True,"signal":side,"signal_origin":"TECHNICAL","ai_confirmations":4,"levels":{"entry":100,"sl":99 if side=="BUY" else 101,"tp1":101 if side=="BUY" else 99,"tp2":102 if side=="BUY" else 98}}
vv=[{"model":str(i),"strategies":{"ict":"BUY","technical":"BUY"}} for i in range(4)]
def decide(src,votes=vv,ready=True):
    return master_ns["master_trade_decision"](src,votes,{"M5":bars},{"M5":close},minute,4,minute+1,ready)
assert decide({"ict":master_source(),"technical":master_source()})["signal"]=="BUY"
assert decide({"ict":master_source(),"ob":master_source(),"ai_trade":master_source()})["signal"]=="WAIT"
assert decide({"ict":master_source(),"technical":master_source("SELL")})["signal"]=="WAIT"
assert decide({"ict":master_source(),"technical":{**master_source(),"review_candle_close":minute-60}})["signal"]=="WAIT"
assert decide({"ict":master_source(),"technical":master_source()},vv[:2])["signal"]=="WAIT"
assert decide({"ict":master_source(),"technical":master_source()},ready=False)["signal"]=="WAIT"
assert decide({"ict":master_source(),"technical":master_source()},vv+[{"model":"conflict","strategies":{"ict":"SELL","technical":"BUY"}}])["signal"]=="WAIT"
sv=[{"model":str(i),"strategies":{"ict":"SELL","technical":"SELL"}} for i in range(4)]
assert decide({"ict":master_source("SELL"),"technical":master_source("SELL")},sv)["signal"]=="SELL"
assert "master_trade" not in master_ns["AI_FAMILIES"] and "ai_trade" not in master_ns["AI_FAMILIES"]
print("Master Trade V1: mirrored final signals, source family, AI Trade exclusion, stale/conflict/low quorum and feed safety passed.")

assert "if updated==AI_SETTINGS:return settings_view()" in app_text
assert "parallel_task=asyncio.gather" in app_text and "cached_strategy_snapshot" in app_text
assert "AI_REVIEW_DONE" in app_text
print("AI analysis recovery: unchanged settings preserve state, parallel free fallback, closed candle cache and quorum diagnostics passed.")

# Temporary technical confirmation bypass is explicit, fail-closed and paper-only.
demo_nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in {"paper_technical_only","technical_demo_candidate","queue_paper_signal"}]
from types import SimpleNamespace
demo_env={}
demo_entries=[]
demo_ns={"os":SimpleNamespace(getenv=lambda k,default:demo_env.get(k,default)), "math":math,
    "AI_FAMILIES":{"trendline":"trend"}, "paper_book":lambda s:([],s.setdefault("orders",[])),
    "auto_allowed":lambda keys:True, "PAPER_LOT":.01, "entry":lambda *a,**kw:demo_entries.append((a,kw))}
exec(compile(ast.Module(body=demo_nodes,type_ignores=[]),"<paper-technical>","exec"),demo_ns)
now=1000
plan={"candidate":"BUY","technical_candidate":"BUY","candle_close":900,"signal":"BUY","ai_approved":False,
    "signal_origin":"TECHNICAL_DEMO","levels":{"entry":100,"sl":99,"tp1":101,"tp2":102}}
queue=demo_ns["queue_paper_signal"]
allowed=demo_ns["technical_demo_candidate"]
assert not allowed("trendline",plan,now) and not queue({},"trendline",plan,"M5",now)
demo_env["SIGNALX_PAPER_TECHNICAL_UNTIL"]="invalid"
assert not allowed("trendline",plan,now)
demo_env["SIGNALX_PAPER_TECHNICAL_UNTIL"]="90000"
assert not allowed("trendline",plan,now)
demo_env["SIGNALX_PAPER_TECHNICAL_UNTIL"]="1100"
assert not allowed("ai_trade",plan,now) and not allowed("master_trade",plan,now)
assert not allowed("trendline",{**plan,"technical_candidate":"WAIT"},now)
assert not allowed("trendline",{**plan,"levels":{**plan["levels"],"sl":101}},now)
assert not allowed("trendline",{**plan,"levels":{**plan["levels"],"entry":float("nan")}},now)
demo_state={}
assert allowed("trendline",plan,now) and queue(demo_state,"trendline",plan,"M5",now)
assert demo_state["orders"][0]["signal_origin"]=="TECHNICAL_DEMO" and not plan["ai_approved"]
assert not queue(demo_state,"trendline",plan,"M5",now)
assert not queue({},"trendline",plan,"M5",1100)
assert queue({},"trendline",{**plan,"ai_approved":True,"signal_origin":"TECHNICAL"},"M5",1100)
print("Temporary paper bypass: valid setup only, no synthetic AI confirmation, duplicate and expiry safety passed.")

# Technical demo must publish while M1 or AI provider replies are unavailable.
preview_nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="publish_technical_demo"]
demo_env["SIGNALX_PAPER_TECHNICAL_UNTIL"]="1100"
emitted=[]
demo_ns.update(paper_feed_ready=lambda symbol,now: True,TIMEFRAMES={"M5":("5min",300)},
               emit_strategy_signal=lambda state,key,setup,frame,now:emitted.append((key,setup["signal"])))
exec(compile(ast.Module(body=preview_nodes,type_ignores=[]),"<paper-preview>","exec"),demo_ns)
preview=demo_ns["publish_technical_demo"]
p=dict(plan,reason="fixture")
assert preview({},{"trendline":p},{"trendline":"M5"},{"M5":900},"XAU/USD",1000)==["trendline"]
assert emitted==[("trendline","BUY")] and p["ai_approved"] is False
assert not preview({},{"trendline":p},{"trendline":"M5"},{"M5":100},"XAU/USD",1000)
assert not preview({},{"trendline":p},{"trendline":"M5"},{"M5":900},"XAU/USD",1100)
demo_ns["paper_feed_ready"]=lambda symbol,now:False
assert not preview({},{"trendline":p},{"trendline":"M5"},{"M5":900},"XAU/USD",1000)
assert len(emitted)==1
assert app_text.index("demo_signals=publish_technical_demo") < app_text.index("votes=await ai_votes(client,vote_fs")
print("Early technical demo publication: live M5, no M1 or model dependency, strict quote and expiry guards.")

# Independent local scope: real lower-frame observations only, no HTF veto.
local_nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ("local_strategy_setups","publish_local_demo")]
local_keys=("ict","technical","classic","trendline","fibonacci","ob","snr","views")
local_ns={"math":math,"AI_FAMILIES":dict.fromkeys(local_keys,"LOCAL"),
          "trend_unit":lambda a:2.0,
          "ema":lambda v,n: v[-1]+(1 if n==8 else 0),
          "confirmed_pivots":lambda a,f,n:[(len(a)-10,90 if f==3 else 110),(len(a)-6,92 if f==3 else 112)],
          "momentum_indicators":lambda a:(99,97,95,60,25),
          "trendline_trade_setup":lambda *a:{"candidate":"WAIT"},
          "paper_technical_only":lambda now:True,
          "paper_feed_ready":lambda *a:True,
          "technical_demo_candidate":lambda k,s,now:s["candidate"] in ("BUY","SELL") and s["levels"]["sl"]<s["levels"]["entry"]<s["levels"]["tp1"]<s["levels"]["tp2"]}
exec(compile(ast.Module(body=local_nodes,type_ignores=[]),"<local-scope>","exec"),local_ns)
cut=90000
fixture={f:[[cut-(80-i)*sec,98,99,97,98.5] for i in range(80)] for f,sec in (("M1",60),("M5",300),("M15",900))}
fixture["M5"][-1]=[cut-300,99,101,98.9,100.8]
fixture["H4"]=[[cut-14400,120,121,89,90]]
local=local_ns["local_strategy_setups"](fixture,{"M5":cut},"XAU/USD",cut+15)
assert set(local)==set(local_keys)
assert local["technical"]["candidate"]=="BUY",local["technical"]
assert local["technical"]["levels"]["sl"]<100.8<local["technical"]["levels"]["tp1"]<local["technical"]["levels"]["tp2"]
assert all(v["trade_scope"]=="LOCAL" for v in local.values())
# Opposite M1 does not veto a valid M5/M15 continuation.
fixture["M1"][-1]=[cut-60,70,71,69,70]
local_ns["ema"]=lambda v,n:v[-1]+((-1 if v[-1]==70 else 1) if n==8 else 0)
mixed=local_ns["local_strategy_setups"](fixture,{"M5":cut},"XAU/USD",cut+15)
assert mixed["technical"]["candidate"]=="BUY",mixed["technical"]
assert mixed["technical"]["levels"]["m1_bias"]==-1
fixture["M15"][-1]=[cut-900,70,71,69,70]
blocked=local_ns["local_strategy_setups"](fixture,{"M5":cut},"XAU/USD",cut+15)
assert all(v["candidate"]=="WAIT" for v in blocked.values())
fixture["M15"][-1]=[cut-900,98,99,97,98.5]

missing=local_ns["local_strategy_setups"]({"M5":fixture["M5"]},{"M5":cut},"XAU/USD",cut+15)
assert all(v["candidate"]=="WAIT" for v in missing.values())
local_emits=[]
local_ns["emit_strategy_signal"]=lambda state,key,s,frame,now:local_emits.append((key,s["trade_scope"]))
local_state={}
local_ns["publish_local_demo"](local_state,local,"XAU/USD",cut+15)
assert ("technical","LOCAL") in local_emits
local_ns["paper_technical_only"]=lambda now:False
local_emits.clear()
local_ns["publish_local_demo"](local_state,local,"XAU/USD",cut+15)
assert not local_emits and all(v["signal"]=="WAIT" for v in local_state["local_strategies"].values())
# Same candle/side, different scope: each signal once. Legacy ID remains stable.
emissions.clear()
memo={}
for scope in ("GLOBAL","LOCAL","LOCAL","GLOBAL"):
    emit_ns["emit_strategy_signal"](memo,"ict",{"signal":"BUY","candle_close":900,"reason":"fixture","trade_scope":scope},"M5",1000)
assert emissions==["ict:M5:900:BUY","ict:M5:900:BUY:LOCAL"],emissions
print("Independent local/global paper scopes, missing-data gate and scoped deduplication passed.")

# Dashboard must not hide already emitted local signals and queued paper orders.
assert "function dashboardSignal(s)" in model_html
assert "function dashboardHistoryRows(journal)" in model_html
assert "function dashboardPerformance(s,now=Date.now())" in model_html
assert "s?.local_active_signals||[]" in model_html
assert "page==='dashboard'?dashboardHistoryRows(journal)" in model_html
assert "QUEUED · keyingi sham" in model_html
assert "Number.isFinite(x.partial_pnl)?x.partial_pnl:x.pnl" in model_html
assert model_html.count('id="dash-performance-note"')==1
print("Dashboard local signal, queued history and realized P/L display wiring passed.")
