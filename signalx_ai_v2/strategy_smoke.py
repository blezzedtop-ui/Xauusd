"""Offline deterministic smoke test of strategy logic; no credentials or market requests."""
import ast
import datetime as dt
import json
import math
import random
from pathlib import Path
from zoneinfo import ZoneInfo

tree=ast.parse(Path("app.py").read_text())
names={"ema","features","confirmed_pivots","momentum_indicators","strategy_set","configured_timeframes","chart_ema_series","save_strategy_chart_feed","remember_strategy_signal","gold_session_open","valid_market_bar"}
nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in names]
ns={"math":math,"dt":dt,"ZoneInfo":ZoneInfo,"utcnow":lambda:dt.datetime.now(dt.timezone.utc),"STRATEGIES":{k:k for k in ("ict","technical","classic","trendline","fibonacci","snr")},
    "TIMEFRAMES":{"M5":None,"M15":None,"H1":None,"H4":None,"M1":None},
    "STRATEGY_DEFAULTS":{"ict":"M5","technical":"M15","classic":"M15","trendline":"M5","fibonacci":"M15","snr":"H1"}}
exec(compile(ast.Module(body=nodes,type_ignores=[]),"strategy_smoke","exec"),ns)
def candles(n,seed,drift,scale):
    rng=random.Random(seed)
    rows=[];c=2000.0
    for i in range(n):
        o=c;c=max(10,o+drift+rng.uniform(-scale,scale))
        rows.append([1700000000+i*300,o,max(o,c)+rng.random()*scale,min(o,c)-rng.random()*scale,c])
    return rows
assert ns["configured_timeframes"]({})["ict"]=="M5"
assert ns["configured_timeframes"]({"strategy_timeframes":{"ict":"M1"}})["ict"]=="M1"
for length in (24,50,199,200,250,400):
    for seed in range(12):
        for drift in (-.3,0,.3):
            tf={k:candles(length,seed+i,drift,1.0) for i,k in enumerate(("M5","M15","H1","H4"))}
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
                if length<200:
                    assert output["technical"]["levels"]["ema200"] is None
                    assert output["technical"]["candidate"]=="WAIT"
for price in (0.1,100,4000):
    flat=[[1700000000+i*300,price,price,price,price] for i in range(250)]
    tf={"M5":flat,"H1":flat,"H4":flat};fs={k:ns["features"](v) for k,v in tf.items()}
    result=ns["strategy_set"](tf,fs,"M5",("H1","H4"))
    assert all(x["candidate"]=="WAIT" for x in result.values())
print("Strategy V3 smoke checks passed (synthetic data only; no profitability claims).")

# The chart is a display-only consumer and must exactly reuse the source series.
rows=candles(500,17,.1,1)
feed={}
ns["save_strategy_chart_feed"](feed,{"M15":rows},{"M15":rows[-1][0]+900},{"technical":"M15"})
cached=feed["strategy_chart_feed"]["M15"]
assert cached["bars"]==rows[-400:]
for n in (20,50,200):
    assert cached["ema"][str(n)][-1][1]==ns["ema"]([b[4] for b in rows],n)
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
    assert q["active"] in (-1,1)
    assert 0<=q["indicators"]["rsi"]<=100
assert len(report["charts"]["M5"]["bars"])==400
assert all(x["time"] in {b[0] for b in report["charts"]["M5"]["bars"]} for x in report["charts"]["M5"]["indicators"])
assert build_views({"M30":rows[:20],"M5":base},{"M30":0,"M5":0}) is None
json.dumps(report,allow_nan=False)
print("Technical Views report, level order, aligned M5 and indicators passed.")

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
