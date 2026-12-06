"""Shared deterministic PRO strategy functions, with no legacy app startup or I/O.
The explicit allow-list is compiled from the deployed legacy source, so both
interfaces use the same formulas. Only pure named functions are executed.
"""
import ast
import datetime as dt
import math
from pathlib import Path
from statistics import mean
from typing import Any

_NAMES=set("""rsi atr calculate_pivot_levels build_key_level_signal
technical_analysis _ema _classic_trade _adaptive_regime _linear_slope
_normalize_swing_point _swing_points _structure_state _fibonacci_analysis
_trendline_point_value _trendline_analysis _snr_zone_analysis
_ict_swings _ict_fvg _ict_displacement _ict_mss _ict_liquidity_sweep
_ict_premium_discount _ict_order_block _ict_target_liquidity build_ict_m30_m5
_target_candidates_from_item _structural_target_ladder _normalize_auto_trade_levels""".split())
_source=Path(__file__).with_name("legacy").joinpath("main.py")
_tree=ast.parse(_source.read_text(encoding="utf-8"))
_nodes=[n for n in _tree.body if isinstance(n,ast.FunctionDef) and n.name in _NAMES]
if {n.name for n in _nodes} != _NAMES:
    raise RuntimeError("PRO shared function missing")
# Same defaults as PRO child, whose environment deliberately excludes these overrides.
class MarketDataError(ValueError):pass
CORE={"Any":Any,"mean":mean,"math":math,"datetime":dt.datetime,"timezone":dt.timezone,
      "MarketDataError":MarketDataError,"PIVOT_NO_TRADE_PCT":0.0010,"SL_BUFFER_PCT":0.0015}
exec(compile(ast.Module(body=_nodes,type_ignores=[]),str(_source),"exec"),CORE)
NAMES={"ict":"ICT Trade","technical":"Technical Trade","classic":"Classic Trade",
       "trendline":"Trendline Trade","fibonacci":"Fibonacci Trade","snr":"SNR Trade"}
VERSION="pro-shared-v1"

def candles(rows,limit):
    return [{"time":int(b[0]),"open":float(b[1]),"high":float(b[2]),
             "low":float(b[3]),"close":float(b[4])} for b in rows[-limit:]]

def get_levels(r):
    return {k:v for k,v in r.items() if isinstance(v,(float,int)) and not isinstance(v,bool) and math.isfinite(v)}

def plan(result, data, side, structural=False):
    # PRO trendline/Fibonacci endpoints contain direction and zones, not a
    # complete trade plan. Use the existing PRO structural level helper only
    # for those two; never fabricate targets or repair an invalid explicit SL.
    if side not in ("BUY","SELL"):return {}
    if structural:
        e,sl,tps,_=CORE["_normalize_auto_trade_levels"](result,data,side)
    else:
        e,sl,tps=result.get("entry"),result.get("stop_loss"),result.get("take_profit") or []
    if not isinstance(tps,(tuple,list)) or len(tps)<2:return {}
    t1,t2=tps[:2]
    if not all(isinstance(x,(int,float)) and math.isfinite(x) and x>0 for x in (e,sl,t1,t2)):return {}
    if not (sl<e<t1<t2 if side=="BUY" else sl>e>t1>t2):return {}
    risk=abs(e-sl)
    return {"entry":e,"sl":sl,"tp1":t1,"tp2":t2,"rr_tp1":abs(t1-e)/risk,"rr_tp2":abs(t2-e)/risk}

def evaluate(key,tf,frame):
    def result(raw=None,lv=None,data=None,reason=None,structural=False):
        raw=raw or {};lv=dict(lv or {})
        side=raw.get("signal","WAIT")
        if side not in ("BUY","SELL"):side="WAIT"
        why=reason or raw.get("reason") or "PRO confirmation pending"
        p=plan(raw,data,side,structural) if data else {}
        if side!="WAIT" and not p:
            why+=" | AI paper safety: invalid or incomplete ENTRY/SL/TP";side="WAIT"
        lv.update(p)
        return {"name":NAMES[key],"candidate":side,"signal":"WAIT","reason":why,"levels":lv,
                "ai_confirmations":0,"engine":VERSION,"pro_signal":raw.get("signal","WAIT"),
                "pro_result":raw}
    if key=="ict":
        # The original PRO module is explicitly M30 -> M5, not arbitrary TF.
        d=candles(tf.get("M5",[]),260);h=candles(tf.get("M30",[]),260)
        if len(d)<80 or len(h)<60:return result(reason="PRO ICT: M30 >=60 and M5 >=80 closed candles required")
        raw=CORE["build_ict_m30_m5"](h,d)
        ob=raw["m30"]["order_block"];gap=raw["m5"]["fvg"]
        lv={"score":raw["score"],"confidence":raw["confidence"],"sweep_price":raw["liquidity"]["level"],
            "sweep_time":h[-1]["time"] if raw["liquidity"]["type"]!="NONE" else None,
            "mss":raw["m5"]["mss_level"],"ob_low":ob.get("low"),"ob_high":ob.get("high"),
            "fvg_low":gap.get("low"),"fvg_high":gap.get("high"),"equilibrium":raw["premium_discount"]["equilibrium"]}
        return result(raw,lv,d)
    d=candles(tf.get(frame,[]),320 if key in ("trendline","fibonacci") else 220)
    minimum={"technical":40,"classic":60,"trendline":40,"fibonacci":40,"snr":35}[key]
    if len(d)<minimum:return result(reason=f"PRO {NAMES[key]}: {minimum} closed candles required")
    if key in ("technical","classic"):
        ref=d[-2];pivot=CORE["calculate_pivot_levels"](ref["high"],ref["low"],ref["close"],d[-1]["close"])
        lv=get_levels(pivot);lv.update(support=pivot["s1"],resistance=pivot["r1"])
        if key=="technical":
            raw=CORE["build_key_level_signal"](d,pivot,news_blocked=False)
            raw["technical"]=CORE["technical_analysis"](d,pivot,raw)
            lv.update(get_levels(raw["technical"]))
        else:
            raw=CORE["_classic_trade"](d,pivot);lv.update(get_levels(raw))
        for k in ("entry","stop_loss"):lv.pop(k,None)
        return result(raw,lv,d)
    if key=="trendline":
        raw=CORE["_trendline_analysis"](d);lv={}
        if raw.get("available"):
            p1,p2=raw["p1"],raw["p2"]
            lv={"anchor1_time":p1["time"],"anchor1_price":p1["price"],"anchor2_time":p2["time"],
                "anchor2_price":p2["price"],"trendline_now":raw["current_line"],"touches":raw["touches"],
                "quality_score":raw["trend_power"]}
            for name in ("breakout","retest"):
                idx=raw.get(name+"_index")
                if idx is not None:lv[name+"_time"]=d[idx]["time"]
        return result(raw,lv,d,structural=True)
    if key=="fibonacci":
        raw=CORE["_fibonacci_analysis"](d);lv={}
        if raw.get("available"):
            low,high=raw["anchor_low"],raw["anchor_high"]
            first,last=(low,high) if low["index"]<high["index"] else (high,low)
            zone=raw["retracement_zone"]
            lv={"swing_start":first["price"],"swing_start_time":first["time"],"swing_end":last["price"],
                "swing_end_time":last["time"],"ote_low":zone["low"],"ote_high":zone["high"],"rsi":raw["rsi"]}
            lv.update({"fib_"+k:v for k,v in raw["levels"].items()})
        return result(raw,lv,d,structural=True)
    raw=CORE["_snr_zone_analysis"](d)
    sup,res=raw["support"],raw["resistance"]
    lv={"support":sup["mid"],"resistance":res["mid"],"support_low":sup["low"],"support_high":sup["high"],
        "resistance_low":res["low"],"resistance_high":res["high"],"support_touches":sup["retests"],
        "resistance_touches":res["retests"],"support_strength":sup["strength"],"resistance_strength":res["strength"],
        "confidence":raw["confidence"]}
    return result(raw,lv,d)

def strategy_set(tf,fs,entry_tf="M15",trend_frames=(),research_trend=None):
    # Research must replay the same source, never force old trend variants.
    return {k:evaluate(k,tf,"M5" if k=="ict" else entry_tf) for k in NAMES}
