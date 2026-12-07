"""Pure indicator functions extracted unchanged from the existing strategy source. No app, network, or database startup."""

def rsi(candles: list[dict[str, Any]], period: int = 14) -> float:
    closes = [float(c["close"]) for c in candles]
    if len(closes) <= period:
        return 50.0
    gains, losses = [], []
    for i in range(-period, 0):
        delta = closes[i] - closes[i - 1]
        gains.append(max(delta, 0))
        losses.append(max(-delta, 0))
    avg_gain, avg_loss = mean(gains), mean(losses)
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))

def atr(candles: list[dict[str, Any]], period: int = 14) -> float:
    if len(candles) < 2:
        return 0.0
    values = []
    for i in range(max(1, len(candles) - period), len(candles)):
        c, prev = candles[i], candles[i - 1]["close"]
        values.append(max(c["high"] - c["low"], abs(c["high"] - prev), abs(c["low"] - prev)))
    return sum(values) / len(values) if values else 0.0

def calculate_pivot_levels(high: float, low: float, close: float, current: float) -> dict[str, Any]:
    pivot = (high + low + close) / 3.0
    return {
        "bias": "BULLISH" if current >= pivot else "BEARISH",
        "pivot": round(pivot, 2),
        "r1": round((2 * pivot) - low, 2),
        "r2": round(pivot + (high - low), 2),
        "r3": round(high + 2 * (pivot - low), 2),
        "s1": round((2 * pivot) - high, 2),
        "s2": round(pivot - (high - low), 2),
        "s3": round(low - 2 * (high - pivot), 2),
        "reference_high": round(high, 2),
        "reference_low": round(low, 2),
        "reference_close": round(close, 2),
    }

def build_key_level_signal(candles: list[dict[str, Any]], levels: dict[str, Any], news_blocked: bool = False) -> dict[str, Any]:
    current = candles[-1]
    prev = candles[-2] if len(candles) > 1 else current
    pivot = levels["pivot"]
    bias = levels["bias"]
    average_range = atr(candles)
    pivot_buffer = max(abs(pivot) * PIVOT_NO_TRADE_PCT, average_range * 0.15)
    near_pivot = abs(current["close"] - pivot) <= pivot_buffer
    result = {
        "signal": "WAIT", "setup": "NO_TRADE", "entry": None, "stop_loss": None,
        "take_profit": [], "reason": "No confirmed Pivot retest/breakout setup.",
        "pivot_filter": bias, "pivot_zone": round(pivot_buffer, 2),
    }
    if news_blocked:
        result.update(setup="NEWS_BLACKOUT", reason="High-impact news window is active; new entries are blocked.")
        return result
    if near_pivot:
        result.update(setup="PIVOT_NO_TRADE", reason="Price is inside the Pivot no-trade zone.")
        return result

    bearish_retest = prev["close"] < pivot and current["high"] >= pivot and current["close"] < pivot and current["close"] < current["open"]
    bullish_retest = prev["close"] > pivot and current["low"] <= pivot and current["close"] > pivot and current["close"] > current["open"]
    bearish_breakout = current["close"] < levels["s1"] and prev["close"] >= levels["s1"]
    bullish_breakout = current["close"] > levels["r1"] and prev["close"] <= levels["r1"]

    if bias == "BEARISH" and (bearish_retest or bearish_breakout):
        entry = float(current["close"])
        sl = max(float(current["high"]), float(pivot)) * (1 + SL_BUFFER_PCT)
        # Never place a SELL target above/at entry. If S1 is already behind price,
        # advance to the next valid support; if no valid support remains, WAIT.
        sell_targets = [float(levels["s1"]), float(levels["s2"]), float(levels["s3"])]
        sell_targets = [x for x in sell_targets if x < entry]
        if len(sell_targets) >= 2:
            result.update(signal="SELL", setup="PIVOT_RETEST" if bearish_retest else "S1_BREAKOUT", entry=round(entry, 2), stop_loss=round(sl, 2), take_profit=[round(sell_targets[0], 2), round(sell_targets[1], 2)], reason="Bearish Pivot filter confirmed with rejection/breakdown.")
        else:
            result.update(setup="TARGET_REACHED", reason="Bearish setup has no valid support target below entry; fresh SELL entry blocked.")
    elif bias == "BULLISH" and (bullish_retest or bullish_breakout):
        entry = float(current["close"])
        sl = min(float(current["low"]), float(pivot)) * (1 - SL_BUFFER_PCT)
        # Never place a BUY target below/at entry. If R1 is already behind price,
        # advance to the next valid resistance; if no valid resistance remains, WAIT.
        buy_targets = [float(levels["r1"]), float(levels["r2"]), float(levels["r3"])]
        buy_targets = [x for x in buy_targets if x > entry]
        if len(buy_targets) >= 2:
            result.update(signal="BUY", setup="PIVOT_RETEST" if bullish_retest else "R1_BREAKOUT", entry=round(entry, 2), stop_loss=round(sl, 2), take_profit=[round(buy_targets[0], 2), round(buy_targets[1], 2)], reason="Bullish Pivot filter confirmed with rejection/breakout.")
        else:
            result.update(setup="TARGET_REACHED", reason="Bullish setup has no valid resistance target above entry; fresh BUY entry blocked.")
    elif bias == "BEARISH" and current["close"] <= levels["s2"]:
        result.update(setup="TARGET_REACHED", reason="S2/S3 target zone reached; fresh SELL entries are blocked.")
    elif bias == "BULLISH" and current["close"] >= levels["r2"]:
        result.update(setup="TARGET_REACHED", reason="R2/R3 target zone reached; fresh BUY entries are blocked.")
    return result

def technical_analysis(candles_data: list[dict[str, Any]], levels: dict[str, Any], setup: dict[str, Any]) -> dict[str, Any]:
    current = candles_data[-1]["close"]
    r = rsi(candles_data)
    a = atr(candles_data)
    if r >= 70:
        rsi_state = "OVERBOUGHT"
    elif r <= 30:
        rsi_state = "OVERSOLD"
    else:
        rsi_state = "NEUTRAL"
    regime=_adaptive_regime(candles_data)
    closes=[float(c["close"]) for c in candles_data]
    ema20=_ema(closes[-80:],20); ema50=_ema(closes[-120:],50)
    macd=_ema(closes[-120:],12)-_ema(closes[-120:],26)
    technical_bias="BULLISH" if ema20>ema50 and macd>=0 else "BEARISH" if ema20<ema50 and macd<=0 else "MIXED"
    return {
        "rsi": round(r, 2), "rsi_state": rsi_state, "atr": round(a, 4),
        "ema20":round(ema20,4), "ema50":round(ema50,4), "macd":round(macd,6),
        "pivot": levels["pivot"], "support": [levels["s1"], levels["s2"], levels["s3"]],
        "resistance": [levels["r1"], levels["r2"], levels["r3"]],
        "trend": levels["bias"], "technical_bias":technical_bias, "signal": setup["signal"],
        "market_regime":regime,
        "summary": f"RSI {r:.1f} ({rsi_state}); EMA20/50 {technical_bias}; Pivot {levels['pivot']:.2f}; trend {levels['bias']}; setup {setup['setup']}."
    }

def _ema(values: list[float], period: int) -> float:
    if not values:
        return 0.0
    k = 2.0 / (period + 1)
    e = values[0]
    for v in values[1:]:
        e = v * k + e * (1 - k)
    return e

def _classic_trade(candles: list[dict[str, Any]], levels: dict[str, Any]) -> dict[str, Any]:
    closes = [float(c["close"]) for c in candles]
    # Base the Classic decision on the last COMPLETED candle; the newest candle may still be forming.
    cur = candles[-2]; prev = candles[-3]
    price = closes[-1]
    r = rsi(candles); a = atr(candles)
    ema20 = _ema(closes[-80:], 20); ema50 = _ema(closes[-120:], 50)
    macd_line = _ema(closes[-120:], 12) - _ema(closes[-120:], 26)
    macd_prev = _ema(closes[-121:-1], 12) - _ema(closes[-121:-1], 26) if len(closes) > 121 else macd_line
    macd_state = "BULLISH" if macd_line > macd_prev else "BEARISH"
    body = abs(float(cur["close"])-float(cur["open"]))
    rng = max(float(cur["high"])-float(cur["low"]), 1e-9)
    bullish_candle = float(cur["close"]) > float(cur["open"]) and body/rng >= 0.45
    bearish_candle = float(cur["close"]) < float(cur["open"]) and body/rng >= 0.45
    prev_body = abs(float(prev["close"])-float(prev["open"]))
    bullish_engulf = bullish_candle and float(prev["close"]) < float(prev["open"]) and float(cur["open"]) <= float(prev["close"]) and float(cur["close"]) >= float(prev["open"])
    bearish_engulf = bearish_candle and float(prev["close"]) > float(prev["open"]) and float(cur["open"]) >= float(prev["close"]) and float(cur["close"]) <= float(prev["open"])
    pattern = "BULLISH ENGULFING" if bullish_engulf else "BEARISH ENGULFING" if bearish_engulf else "BULLISH CANDLE" if bullish_candle else "BEARISH CANDLE" if bearish_candle else "NEUTRAL CANDLE"
    score = 0; reasons=[]
    trend = "BULLISH" if ema20 > ema50 and price > ema20 else "BEARISH" if ema20 < ema50 and price < ema20 else "MIXED"
    if trend == "BULLISH": score += 2; reasons.append("EMA20 > EMA50 / price above EMA20")
    elif trend == "BEARISH": score -= 2; reasons.append("EMA20 < EMA50 / price below EMA20")
    if price >= levels["pivot"]: score += 1; reasons.append("price above Pivot")
    else: score -= 1; reasons.append("price below Pivot")
    if r >= 55 and r < 70: score += 1; reasons.append("RSI bullish zone")
    elif r <= 45 and r > 30: score -= 1; reasons.append("RSI bearish zone")
    if macd_state == "BULLISH": score += 1; reasons.append("MACD bullish")
    else: score -= 1; reasons.append("MACD bearish")
    if bullish_engulf: score += 2; reasons.append("bullish engulfing")
    elif bearish_engulf: score -= 2; reasons.append("bearish engulfing")
    # Classic S/R context: reward rejection near a level, but avoid chasing extended moves.
    near_r1 = abs(price-levels["r1"]) <= max(a*0.35, 0.5)
    near_s1 = abs(price-levels["s1"]) <= max(a*0.35, 0.5)
    if near_s1 and bullish_candle: score += 2; reasons.append("support rejection")
    if near_r1 and bearish_candle: score -= 2; reasons.append("resistance rejection")
    zone=_snr_zone_analysis(candles)
    near_strong_support=zone["support"]["strength"]>=82 and zone["support"]["distance_pct"]<=0.75
    near_strong_resistance=zone["resistance"]["strength"]>=82 and zone["resistance"]["distance_pct"]<=0.75
    if near_strong_support and bullish_candle: score += 2; reasons.append("strong support zone")
    if near_strong_resistance and bearish_candle: score -= 2; reasons.append("strong resistance zone")
    direction = "BUY" if score >= 4 else "SELL" if score <= -4 else "WAIT"
    # Classic entries are only permitted from a strong zone, never in the middle of a range.
    if direction=="BUY" and not near_strong_support: direction="WAIT"; reasons.append("no strong entry zone")
    if direction=="SELL" and not near_strong_resistance: direction="WAIT"; reasons.append("no strong entry zone")
    regime=_adaptive_regime(candles)
    if direction=="BUY" and regime["regime"]=="TRENDING_DOWN": direction="WAIT"; reasons.append("adaptive regime conflict")
    if direction=="SELL" and regime["regime"]=="TRENDING_UP": direction="WAIT"; reasons.append("adaptive regime conflict")
    confidence = min(97, 50 + abs(score)*7 + (5 if (near_strong_support or near_strong_resistance) else 0))
    strategy_quality=int(max(0,min(100,confidence + (8 if abs(score)>=6 else 0) + (5 if regime["trend_strength"]>=65 else 0))))
    entry = round(price, 2)
    if direction == "BUY":
        sl = round(min(float(cur["low"]), levels["s1"]) - max(a*0.15, 0.1), 2)
        tp = [round(levels["r1"],2), round(levels["r2"],2)]
    elif direction == "SELL":
        sl = round(max(float(cur["high"]), levels["r1"]) + max(a*0.15, 0.1), 2)
        tp = [round(levels["s1"],2), round(levels["s2"],2)]
    else: sl=None; tp=[]
    return {"signal":direction,"confidence":confidence,"score":score,"entry":entry,"stop_loss":sl,"take_profit":tp,
            "trend":trend,"rsi":round(r,2),"rsi_state":"OVERBOUGHT" if r>=70 else "OVERSOLD" if r<=30 else "NEUTRAL",
            "ema20":round(ema20,2),"ema50":round(ema50,2),"macd":round(macd_line,5),"macd_state":macd_state,
            "pattern":pattern,"pivot":levels["pivot"],"support":[levels["s1"],levels["s2"],levels["s3"]],"resistance":[levels["r1"],levels["r2"],levels["r3"]],
            "reason":"; ".join(reasons),"method":"Classic · Adaptive Trend/Pivot/SNR/Momentum/Candlestick",
            "market_regime":regime,"strategy_engine":"Adaptive Classic Strategy","strategy_quality":strategy_quality,"decision_state":"CONFIRMED" if direction in {"BUY","SELL"} else "WAIT"}

def _adaptive_regime(candles: list[dict[str, Any]]) -> dict[str, Any]:
    """Deterministic market-regime layer used by the upgraded strategy engines.
    It is deliberately based only on the supplied timeframe candles."""
    closes=[float(c["close"]) for c in candles]
    if len(closes)<40:
        return {"regime":"UNKNOWN","trend_strength":0,"volatility":"UNKNOWN","momentum":"NEUTRAL"}
    av=max(atr(candles), 1e-9)
    fast=_linear_slope(closes[-30:]); slow=_linear_slope(closes[-100:])
    price=closes[-1]
    slope_ratio=abs(fast)/max(av/10.0,1e-9)
    recent_ranges=[max(float(c["high"])-float(c["low"]),0.0) for c in candles[-20:]]
    base_ranges=[max(float(c["high"])-float(c["low"]),0.0) for c in candles[-100:-20]] or recent_ranges
    vr=sum(recent_ranges)/max(len(recent_ranges),1) / max(sum(base_ranges)/max(len(base_ranges),1),1e-9)
    trend_strength=int(max(0,min(100,round(min(1.0,slope_ratio/3.0)*100))))
    if vr>=1.55: vol="HIGH"
    elif vr<=0.72: vol="LOW"
    else: vol="NORMAL"
    if trend_strength>=62 and fast*slow>0: regime="TRENDING_UP" if fast>0 else "TRENDING_DOWN"
    elif vr>=1.35 and trend_strength<55: regime="BREAKOUT_VOLATILE"
    else: regime="RANGE"
    mom="BULLISH" if fast>0 and price>=_ema(closes[-80:],20) else "BEARISH" if fast<0 and price<=_ema(closes[-80:],20) else "NEUTRAL"
    return {"regime":regime,"trend_strength":trend_strength,"volatility":vol,"volatility_ratio":round(vr,2),"momentum":mom}

def _linear_slope(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    n=len(values); xm=(n-1)/2
    ym=sum(values)/n
    den=sum((i-xm)**2 for i in range(n)) or 1.0
    return sum((i-xm)*(v-ym) for i,v in enumerate(values))/den

def _normalize_swing_point(point: Any) -> tuple[int, float] | None:
    """Normalize swing points from any legacy/current representation to (index, price)."""
    try:
        if isinstance(point, dict):
            idx = point.get("index", point.get("i"))
            val = point.get("price", point.get("value", point.get("v")))
            if idx is None or val is None:
                return None
            # Some legacy payloads nested the index inside a tuple/list.
            if isinstance(idx, (tuple, list)):
                idx = idx[0]
            return int(idx), float(val)
        if isinstance(point, (tuple, list)) and len(point) >= 2:
            idx, val = point[0], point[1]
            if isinstance(idx, (tuple, list)):
                idx = idx[0]
            if isinstance(val, (tuple, list)):
                val = val[-1]
            return int(idx), float(val)
    except (TypeError, ValueError, IndexError):
        return None
    return None

def _swing_points(candles: list[dict[str, Any]], left: int = 2, right: int = 2) -> tuple[list[tuple[int,float]], list[tuple[int,float]]]:
    highs=[]; lows=[]
    n=len(candles)
    for i in range(left, n-right):
        hi=float(candles[i]["high"]); lo=float(candles[i]["low"])
        if hi >= max(float(candles[j]["high"]) for j in range(i-left,i+right+1)):
            highs.append((int(i),hi))
        if lo <= min(float(candles[j]["low"]) for j in range(i-left,i+right+1)):
            lows.append((int(i),lo))
    return highs, lows

def _structure_state(candles: list[dict[str, Any]]) -> dict[str, Any]:
    highs,lows=_swing_points(candles)
    last=candles[-1]
    recent_high=highs[-1][1] if highs else float(last["high"])
    recent_low=lows[-1][1] if lows else float(last["low"])
    prev_high=highs[-2][1] if len(highs)>1 else recent_high
    prev_low=lows[-2][1] if len(lows)>1 else recent_low
    close=float(last["close"])
    bos="BULLISH" if close > recent_high else "BEARISH" if close < recent_low else "NONE"
    # CHOCH: current break contradicts prior swing sequence.
    prior="BULLISH" if recent_high >= prev_high and recent_low >= prev_low else "BEARISH" if recent_high <= prev_high and recent_low <= prev_low else "MIXED"
    choch="NONE"
    if prior=="BEARISH" and close>recent_high: choch="BULLISH"
    elif prior=="BULLISH" and close<recent_low: choch="BEARISH"
    internal_high=max((float(c["high"]) for c in candles[-8:]),default=recent_high)
    internal_low=min((float(c["low"]) for c in candles[-8:]),default=recent_low)
    internal="BULLISH" if close>internal_high*0.9999 else "BEARISH" if close<internal_low*1.0001 else "RANGE"
    return {"bos":bos,"choch":choch,"prior_structure":prior,"internal_structure":internal,"swing_high":round(recent_high,4),"swing_low":round(recent_low,4)}

def _fibonacci_analysis(candles: list[dict[str, Any]]) -> dict[str, Any]:
    """Strict per-timeframe Fibonacci engine.

    The Fibonacci is calculated ONLY from the candles supplied for this
    timeframe.  It is anchored to the latest confirmed dominant impulse:
    bullish = swing low -> later swing high, bearish = swing high -> later
    swing low.  The anchor is changed only when a newer valid structural
    impulse appears; ordinary candles do not drag the anchors around.
    """
    n = len(candles)
    if n < 40:
        return {"available": False, "direction": "NEUTRAL", "reason": "Yetarli candle yo'q"}

    raw_highs, raw_lows = _swing_points(candles)
    highs = []
    lows = []
    for pt in raw_highs:
        norm = _normalize_swing_point(pt)
        if norm and 2 <= norm[0] < n - 2:
            highs.append(norm)
    for pt in raw_lows:
        norm = _normalize_swing_point(pt)
        if norm and 2 <= norm[0] < n - 2:
            lows.append(norm)
    if not highs or not lows:
        return {"available": False, "direction": "NEUTRAL", "reason": "Valid swing topilmadi"}

    structure = _structure_state(candles)
    # Determine direction from confirmed swing sequence first, then BOS/CHOCH.
    direction = "NEUTRAL"
    if len(highs) >= 2 and len(lows) >= 2:
        hh = highs[-1][1] > highs[-2][1]
        hl = lows[-1][1] > lows[-2][1]
        lh = highs[-1][1] < highs[-2][1]
        ll = lows[-1][1] < lows[-2][1]
        if hh and hl:
            direction = "BULLISH"
        elif lh and ll:
            direction = "BEARISH"
    if direction == "NEUTRAL":
        if structure.get("choch") == "BULLISH" or structure.get("bos") == "BULLISH":
            direction = "BULLISH"
        elif structure.get("choch") == "BEARISH" or structure.get("bos") == "BEARISH":
            direction = "BEARISH"

    anchor_low = None
    anchor_high = None

    if direction == "BULLISH":
        # Latest confirmed swing high and the latest confirmed swing low BEFORE it.
        for high in reversed(highs):
            before = [low for low in lows if low[0] < high[0]]
            if before:
                candidate_low = before[-1]
                # Ignore tiny/noisy impulses; prefer the latest meaningful leg.
                if high[1] > candidate_low[1]:
                    anchor_low, anchor_high = candidate_low, high
                    break
    elif direction == "BEARISH":
        # Latest confirmed swing low and the latest confirmed swing high BEFORE it.
        for low in reversed(lows):
            before = [high for high in highs if high[0] < low[0]]
            if before:
                candidate_high = before[-1]
                if candidate_high[1] > low[1]:
                    anchor_high, anchor_low = candidate_high, low
                    break

    if anchor_low is None or anchor_high is None:
        return {"available": False, "direction": direction, "reason": "Yangi valid dominant impulse topilmadi"}

    low = float(anchor_low[1])
    high = float(anchor_high[1])
    rng = abs(high - low)
    if rng <= 0:
        return {"available": False, "direction": direction, "reason": "Fibonacci range nol"}

    # Standard retracement + extension levels from the supplied strategy.
    levels = [0.0, 0.236, 0.382, 0.5, 0.618, 0.786, 1.0, 1.272, 1.618]
    if direction == "BULLISH":
        prices = {str(x): high - rng * x for x in levels}
    else:
        prices = {str(x): low + rng * x for x in levels}

    current = float(candles[-1]["close"])
    key = [0.382, 0.5, 0.618, 0.786]
    nearest = min(key, key=lambda x: abs(current - prices[str(x)]))

    # The key entry zone is strictly 50%-61.8%. Keep the zone narrow and
    # proportional to this timeframe's own impulse, rather than extending it
    # across the entire chart with a large volatility padding.
    zone_base_low = min(prices["0.5"], prices["0.618"])
    zone_base_high = max(prices["0.5"], prices["0.618"])
    zone_pad = min(rng * 0.012, max(rng * 0.004, current * 0.00012))
    zone_lo = zone_base_low - zone_pad
    zone_hi = zone_base_high + zone_pad
    in_zone = zone_lo <= current <= zone_hi

    prev_close = float(candles[-2]["close"]) if n > 1 else current
    last_open = float(candles[-1]["open"])
    bullish_candle = current > last_open and current > prev_close
    bearish_candle = current < last_open and current < prev_close
    confirmation = (
        "BUY" if direction == "BULLISH" and in_zone and bullish_candle
        else "SELL" if direction == "BEARISH" and in_zone and bearish_candle
        else "WAIT"
    )

    closes = [float(c["close"]) for c in candles[-15:]]
    gains, losses = [], []
    for a, b in zip(closes[:-1], closes[1:]):
        d = b - a
        gains.append(max(d, 0.0)); losses.append(max(-d, 0.0))
    avg_gain = sum(gains) / max(len(gains), 1)
    avg_loss = sum(losses) / max(len(losses), 1)
    rsi = 100.0 if avg_loss == 0 else 100.0 - (100.0 / (1.0 + avg_gain / avg_loss))
    rsi_ok = (direction == "BULLISH" and rsi >= 50) or (direction == "BEARISH" and rsi <= 50)

    # Only draw the Fibonacci over the current structural impulse window, not
    # from the first candle in the chart. This keeps the visual zones short.
    draw_start_index = min(anchor_low[0], anchor_high[0])
    draw_end_index = n - 1
    retracement_zone = {
        "low": round(zone_lo, 4),
        "high": round(zone_hi, 4),
        "base_low": round(zone_base_low, 4),
        "base_high": round(zone_base_high, 4),
        "padding": round(zone_pad, 4),
    }

    return {
        "available": True,
        "direction": direction,
        "anchor_low": {"index": anchor_low[0], "time": candles[anchor_low[0]].get("time"), "price": round(low, 4)},
        "anchor_high": {"index": anchor_high[0], "time": candles[anchor_high[0]].get("time"), "price": round(high, 4)},
        "range": round(rng, 4),
        "levels": {k: round(v, 4) for k, v in prices.items()},
        "retracement_zone": retracement_zone,
        "nearest_level": nearest,
        "price_at_level": round(prices[str(nearest)], 4),
        "current_price": round(current, 4),
        "in_zone": in_zone,
        "signal": confirmation,
        "confirmation": confirmation,
        "price_action_confirmation": bullish_candle if direction == "BULLISH" else bearish_candle,
        "rsi": round(rsi, 2),
        "rsi_ok": rsi_ok,
        "extension_targets": {"1.272": round(prices["1.272"], 4), "1.618": round(prices["1.618"], 4)},
        "structure": structure,
        "draw_start_index": draw_start_index,
        "draw_end_index": draw_end_index,
        "draw_start_time": candles[draw_start_index].get("time"),
        "draw_end_time": candles[draw_end_index].get("time"),
        "reason": f"{direction} structure · dominant impulse · Fibonacci {nearest:.3f} · "
                  f"{'50-61.8% ZONE' if in_zone else 'WAIT'} · "
                  f"{'CANDLE CONFIRMED' if confirmation != 'WAIT' else 'WAIT CONFIRMATION'}"
    }

def _trendline_point_value(p1: tuple[int,float], p2: tuple[int,float], idx: int) -> float:
    i1,v1=p1; i2,v2=p2
    if i2 == i1:
        return v2
    return v1 + (v2-v1) * ((idx-i1)/(i2-i1))

def _trendline_analysis(candles: list[dict[str, Any]]) -> dict[str, Any]:
    """Strict per-timeframe trend-line engine.

    IMPORTANT: this function receives candles from ONE validated timeframe only.
    It never mixes M5/M15/H1/H4/D1 candles.  The line is anchored to confirmed
    swing points of that same series and is selected from the current structural
    direction, not from an arbitrary recent line with the most touches.

    Rules:
      * bullish structure -> support through higher swing lows
      * bearish structure -> resistance through lower swing highs
      * minimum 2 anchor touches; extra touches increase quality
      * breakout is close-based (wick alone is not a breakout)
      * retest must occur after the breakout
    """
    n=len(candles)
    base={"available":False,"trend":"NEUTRAL","type":"NONE","touches":0,"trend_power":0,
          "breakout":"NO","retest":"NO","confirmation":"WAIT","signal":"WAIT"}
    if n < 40:
        return {**base,"reason":"Yetarli candle yo'q"}

    raw_highs,raw_lows=_swing_points(candles)
    highs=[]; lows=[]
    for pt in raw_highs:
        norm=_normalize_swing_point(pt)
        if norm and 2 <= norm[0] < n-2: highs.append(norm)
    for pt in raw_lows:
        norm=_normalize_swing_point(pt)
        if norm and 2 <= norm[0] < n-2: lows.append(norm)
    if len(highs)<2 and len(lows)<2:
        return {**base,"reason":"Valid swing topilmadi"}

    atrv=max(atr(candles), float(candles[-1]["close"])*0.0003)
    tol=max(atrv*0.16, float(candles[-1]["close"])*0.00030)

    def structure_direction():
        # Use the latest two confirmed highs/lows. This prevents an old line from
        # being selected just because it happens to have many historical touches.
        hh = len(highs)>=2 and highs[-1][1] > highs[-2][1]
        hl = len(lows)>=2 and lows[-1][1] > lows[-2][1]
        lh = len(highs)>=2 and highs[-1][1] < highs[-2][1]
        ll = len(lows)>=2 and lows[-1][1] < lows[-2][1]
        if hh and hl: return "BULLISH"
        if lh and ll: return "BEARISH"
        # If one side is ambiguous, use the latest confirmed sequence as a
        # secondary tie-breaker, while still requiring two pivots.
        if hl and not lh: return "BULLISH"
        if lh and not hl: return "BEARISH"
        return "NEUTRAL"

    direction=structure_direction()

    def line_candidate(points, mode):
        if len(points)<2: return None
        # Prefer the latest two structurally valid pivots. If those fail the
        # touch test, search a small recent window, but never older than 12 pivots.
        candidates=[]
        recent=points[-12:]
        for a in range(max(0,len(recent)-8),len(recent)-1):
            for b in range(a+1,len(recent)):
                p1,p2=recent[a],recent[b]
                if p2[0]-p1[0] < 4: continue
                if mode=="UP" and p2[1] <= p1[1]: continue
                if mode=="DOWN" and p2[1] >= p1[1]: continue
                slope=(p2[1]-p1[1])/(p2[0]-p1[0])
                # Count touches on the actual swing points plus intervening
                # candles. Anchors are always counted as touches.
                touch_idxs=[p1[0],p2[0]]
                for i in range(p1[0]+1,n):
                    if i in (p2[0],): continue
                    lv=_trendline_point_value(p1,p2,i)
                    price=float(candles[i]["low"] if mode=="UP" else candles[i]["high"])
                    if abs(price-lv)<=tol: touch_idxs.append(i)
                touch_idxs=sorted(set(touch_idxs))
                # A candidate must not be badly crossed by price after p2.
                violations=0
                for i in range(p2[0]+1,n):
                    lv=_trendline_point_value(p1,p2,i)
                    if mode=="UP" and float(candles[i]["close"]) < lv-tol*0.9: violations+=1
                    if mode=="DOWN" and float(candles[i]["close"]) > lv+tol*0.9: violations+=1
                # At least the two anchors. Prefer recent anchors, more touches,
                # longer clean support/resistance, and fewer structural violations.
                span=n-p2[0]
                recency=max(0,20-(n-p2[0]))
                quality=(touch_idxs.__len__()*28 + min(20,span/5) + recency
                         - min(35,violations*4) + min(10,abs(slope)*700))
                candidates.append((quality,p1,p2,slope,touch_idxs,violations))
        if not candidates: return None
        # Primary priority: most recent p2, then touches, then quality.
        candidates.sort(key=lambda x:(x[2][0],len(x[4]),x[0]),reverse=True)
        return candidates[0]

    # Directional line first. In a neutral structure we may show the strongest
    # valid line, but it cannot produce a directional signal by itself.
    if direction=="BULLISH":
        chosen=line_candidate(lows,"UP"); mode="UP"
    elif direction=="BEARISH":
        chosen=line_candidate(highs,"DOWN"); mode="DOWN"
    else:
        up=line_candidate(lows,"UP"); down=line_candidate(highs,"DOWN")
        if up and down:
            chosen=up if up[2][0]>=down[2][0] else down
            mode="UP" if chosen is up else "DOWN"
        elif up:
            chosen=up; mode="UP"
        elif down:
            chosen=down; mode="DOWN"
        else:
            chosen=None; mode="NONE"

    if chosen is None:
        return {**base,"reason":"Valid 2-touch trend line topilmadi"}

    quality,p1,p2,slope,touch_idxs,violations=chosen
    touches=len(touch_idxs)
    current_i=n-1; prev_i=n-2
    line_prev=_trendline_point_value(p1,p2,prev_i); line_cur=_trendline_point_value(p1,p2,current_i)
    prev_close=float(candles[prev_i]["close"]); cur_close=float(candles[current_i]["close"])
    breakout="NO"; retest="NO"; confirmation="WAIT"; breakout_idx=None; retest_idx=None

    # Confirmed close breakout only. The current candle is already closed by the
    # caller, so it is safe to use its close here.
    if mode=="UP" and prev_close >= line_prev-tol and cur_close < line_cur-tol*0.35:
        breakout="BEARISH_BREAK"; breakout_idx=current_i
    elif mode=="DOWN" and prev_close <= line_prev+tol and cur_close > line_cur+tol*0.35:
        breakout="BULLISH_BREAK"; breakout_idx=current_i

    # Look for the most recent close-based breakout in the last 12 candles if the
    # current candle itself did not break. This keeps the retest sequence causal.
    if breakout_idx is None:
        look_start=max(p2[0]+1,n-12)
        for i in range(look_start,n-1):
            lp=_trendline_point_value(p1,p2,i)
            prev_c=float(candles[i-1]["close"]) if i>0 else float(candles[i]["close"])
            c=float(candles[i]["close"])
            if mode=="UP" and prev_c>=lp-tol and c<lp-tol*0.35:
                breakout_idx=i; breakout="BEARISH_BREAK"
            elif mode=="DOWN" and prev_c<=lp+tol and c>lp+tol*0.35:
                breakout_idx=i; breakout="BULLISH_BREAK"
            if breakout_idx is not None: break

    if breakout_idx is not None and breakout_idx < n-1:
        for i in range(breakout_idx+1,n):
            lv=_trendline_point_value(p1,p2,i)
            c=float(candles[i]["close"]); hi=float(candles[i]["high"]); lo=float(candles[i]["low"])
            # Retest can touch the line with wick, but the close must remain on
            # the broken side for confirmation.
            touched=lo<=lv+tol and hi>=lv-tol
            if not touched: continue
            if mode=="UP" and c < lv-tol*0.15:
                retest="YES"; retest_idx=i; confirmation="CONFIRMED_SELL"
            elif mode=="DOWN" and c > lv+tol*0.15:
                retest="YES"; retest_idx=i; confirmation="CONFIRMED_BUY"
            if retest_idx is not None: break

    if breakout=="NO":
        if mode=="UP" and cur_close > line_cur-tol*0.15: confirmation="BULLISH_HOLD"
        elif mode=="DOWN" and cur_close < line_cur+tol*0.15: confirmation="BEARISH_HOLD"

    # In neutral structure, the line is informational only.
    if direction=="NEUTRAL" and confirmation in {"BULLISH_HOLD","BEARISH_HOLD"}:
        confirmation="WAIT"

    power=int(max(0,min(99,round(
        45 + min(30,touches*9) + min(12,max(0,(n-p2[0]))/5)
        + (10 if breakout!="NO" else 0) + (8 if retest=="YES" else 0)
        - min(20,violations*2)
    ))))
    trend="BULLISH" if mode=="UP" else "BEARISH" if mode=="DOWN" else "NEUTRAL"
    sig="BUY" if confirmation in {"CONFIRMED_BUY","BULLISH_HOLD"} and direction=="BULLISH" else "SELL" if confirmation in {"CONFIRMED_SELL","BEARISH_HOLD"} and direction=="BEARISH" else "WAIT"

    swing_highs=[{"index":pt[0],"time":candles[pt[0]].get("time"),"price":round(pt[1],4)} for pt in highs[-20:]]
    swing_lows=[{"index":pt[0],"time":candles[pt[0]].get("time"),"price":round(pt[1],4)} for pt in lows[-20:]]
    return {"available":True,"trend":trend,"type":"SUPPORT" if mode=="UP" else "RESISTANCE" if mode=="DOWN" else "NONE",
            "p1":{"index":p1[0],"time":candles[p1[0]].get("time"),"price":round(p1[1],4)},
            "p2":{"index":p2[0],"time":candles[p2[0]].get("time"),"price":round(p2[1],4)},
            "slope":round(slope,8),"touches":touches,"touch_indices":touch_idxs[-12:],
            "swing_highs":swing_highs,"swing_lows":swing_lows,
            "breakout_index":breakout_idx,"retest_index":retest_idx,
            "trend_power":power,"breakout":breakout,"retest":retest,"confirmation":confirmation,
            "current_line":round(line_cur,4),"signal":sig,
            "timeframe_candles":n,
            "reason":f"{('Support' if mode=='UP' else 'Resistance' if mode=='DOWN' else 'Neutral')} trend line · {touches} touch · power {power}% · structure {direction} · {breakout} · retest {retest}."}

def _snr_zone_analysis(candles: list[dict[str, Any]]) -> dict[str, Any]:
    current=float(candles[-1]["close"]); highs,lows=_swing_points(candles,2,2); avtr=max(atr(candles), current*0.0004)
    high_vals=[float(v) for _,v in highs[-24:]] or [float(candles[-1]["high"])]
    low_vals=[float(v) for _,v in lows[-24:]] or [float(candles[-1]["low"])]
    width=max(avtr*0.28, current*0.00045)
    def best_cluster(vals, side):
        # Score each swing level by repeated touches, recency and separation from price.
        candidates=[]
        for level in vals:
            lo,hi=level-width,level+width
            touches=sum(1 for v in vals if lo<=v<=hi)
            recency=sum(1 for c in candles[-60:] if lo<=float(c["low" if side=="support" else "high"])<=hi)
            distance=abs(current-level)/max(current,1e-9)
            candidates.append((touches*12+min(recency,10)*3-min(distance*1000,18),level,touches,recency))
        return max(candidates,key=lambda x:x[0]) if candidates else (0,float(candles[-1]["close"]),0,0)
    _,support,sret,srec=best_cluster(low_vals,"support")
    _,resistance,rret,rrec=best_cluster(high_vals,"resistance")
    def zone(level,side,retests,recency):
        lo,hi=level-width,level+width
        in_zone=lo<=current<=hi
        dist=abs(current-level)/max(current,1e-9)*100
        proximity=max(0,18-dist*160)
        strength=min(99,round(48+retests*7+min(recency,10)*2.5+proximity+(10 if in_zone else 0)))
        if side=="support": status="IN ZONE" if in_zone else "BROKEN" if current<lo else "ACTIVE"
        else: status="IN ZONE" if in_zone else "BROKEN" if current>hi else "ACTIVE"
        return {"mid":round(level,4),"low":round(lo,4),"high":round(hi,4),"retests":int(retests),"strength":int(strength),"distance_pct":round(dist,3),"status":status,"quality":"STRONG" if strength>=82 else "GOOD" if strength>=72 else "WEAK"}
    sup,res=zone(support,"support",sret,srec),zone(resistance,"resistance",rret,rrec)
    # A signal is allowed only at a strong zone or a clean breakout of a strong zone.
    bullish_zone=sup["strength"]>=82 and (sup["status"]=="IN ZONE" or current>sup["high"])
    bearish_zone=res["strength"]>=82 and (res["status"]=="IN ZONE" or current<res["low"])
    if sup["status"]=="IN ZONE" and sup["strength"]>=82: signal="BUY"
    elif res["status"]=="IN ZONE" and res["strength"]>=82: signal="SELL"
    elif current>res["high"] and res["strength"]>=82: signal="BUY"
    elif current<sup["low"] and sup["strength"]>=82: signal="SELL"
    else: signal="WAIT"
    confidence=max(sup["strength"],res["strength"]) if signal!="WAIT" else round((sup["strength"]+res["strength"])/2)
    pos="ABOVE RESISTANCE" if current>res["high"] else "BELOW SUPPORT" if current<sup["low"] else "NEAR SUPPORT" if current<=sup["mid"] else "NEAR RESISTANCE" if current>=res["mid"] else "BETWEEN ZONES"
    if signal=="BUY": entry=current; stop_loss=sup["low"]; take_profit=[res["mid"],res["high"]]
    elif signal=="SELL": entry=current; stop_loss=res["high"]; take_profit=[sup["mid"],sup["low"]]
    else: entry=current; stop_loss=None; take_profit=[]
    strongest=max(sup,res,key=lambda z:z["strength"])
    reason=f"{pos.lower()}; strongest zone {strongest['strength']}% ({strongest['quality']}); Support {sup['strength']}% · Resistance {res['strength']}%."
    return {"support":sup,"resistance":res,"signal":signal,"confidence":confidence,"position":pos,
            "entry":round(entry,4),"stop_loss":round(stop_loss,4) if stop_loss is not None else None,
            "take_profit":[round(v,4) for v in take_profit],
            "strongest_zone":strongest,"reason":reason,"method":"Strong-zone SNR · clustered swings + retests + proximity + volatility"}

def _ict_swings(candles: list[dict[str, Any]], window: int = 2):
    highs, lows = [], []
    for i in range(window, len(candles)-window):
        h=float(candles[i]["high"]); l=float(candles[i]["low"])
        if h >= max(float(candles[j]["high"]) for j in range(i-window,i+window+1)):
            highs.append((i,h))
        if l <= min(float(candles[j]["low"]) for j in range(i-window,i+window+1)):
            lows.append((i,l))
    return highs,lows

def _ict_fvg(candles: list[dict[str, Any]], lookback: int = 30):
    start=max(2,len(candles)-lookback)
    found=[]
    for i in range(start,len(candles)):
        a,b,c=candles[i-2],candles[i-1],candles[i]
        ah,al=float(a["high"]),float(a["low"])
        ch,cl=float(c["high"]),float(c["low"])
        if cl > ah:
            found.append({"type":"BULLISH","low":ah,"high":cl,"index":i})
        elif ch < al:
            found.append({"type":"BEARISH","low":ch,"high":al,"index":i})
    return found[-1] if found else {"type":"NONE","low":None,"high":None,"index":None}

def _ict_displacement(candles: list[dict[str, Any]], direction: str, period: int=14):
    if len(candles)<period+2: return False, 0.0
    a=max(atr(candles,period),float(candles[-1]["close"])*0.0002)
    c=candles[-1]
    body=abs(float(c["close"])-float(c["open"]))
    rng=max(float(c["high"])-float(c["low"]),1e-9)
    directional=(float(c["close"])>float(c["open"])) if direction=="BUY" else (float(c["close"])<float(c["open"]))
    return directional and body >= a*1.05 and body/rng >= 0.55, body/a

def _ict_mss(candles: list[dict[str, Any]], direction: str):
    highs,lows=_ict_swings(candles[:-1],2)
    if direction=="BUY" and highs:
        level=highs[-1][1]
        return float(candles[-1]["close"]) > level, level
    if direction=="SELL" and lows:
        level=lows[-1][1]
        return float(candles[-1]["close"]) < level, level
    return False,None

def _ict_liquidity_sweep(candles: list[dict[str, Any]], lookback:int=12):
    highs,lows=_ict_swings(candles[:-2],2)
    cur=candles[-1]
    hi=float(cur["high"]); lo=float(cur["low"]); close=float(cur["close"])
    recent_h=[x for x in highs if x[0] >= max(0,len(candles)-lookback-8)]
    recent_l=[x for x in lows if x[0] >= max(0,len(candles)-lookback-8)]
    if recent_h:
        level=recent_h[-1][1]
        if hi > level and close < level:
            return {"type":"BSL_SWEEP","level":level,"extreme":hi}
    if recent_l:
        level=recent_l[-1][1]
        if lo < level and close > level:
            return {"type":"SSL_SWEEP","level":level,"extreme":lo}
    return {"type":"NONE","level":None,"extreme":None}

def _ict_premium_discount(candles:list[dict[str,Any]], lookback:int=80):
    data=candles[-lookback:]
    hi=max(float(c["high"]) for c in data); lo=min(float(c["low"]) for c in data)
    mid=(hi+lo)/2
    price=float(candles[-1]["close"])
    return {"high":hi,"low":lo,"equilibrium":mid,
            "zone":"PREMIUM" if price>mid else "DISCOUNT",
            "position_pct":round((price-lo)/max(hi-lo,1e-9)*100,2)}

def _ict_order_block(candles:list[dict[str,Any]], direction:str, atr_value:float):
    # Last opposite candle before a strong directional candle.
    for i in range(len(candles)-2,max(-1,len(candles)-25),-1):
        c,n=candles[i],candles[i+1]
        co,cc=float(c["open"]),float(c["close"])
        no,nc=float(n["open"]),float(n["close"])
        body=abs(nc-no)
        if direction=="BUY" and cc<co and nc>no and body>=atr_value*0.8:
            return {"type":"BULLISH","low":float(c["low"]),"high":float(c["high"]),"index":i}
        if direction=="SELL" and cc>co and nc<no and body>=atr_value*0.8:
            return {"type":"BEARISH","low":float(c["low"]),"high":float(c["high"]),"index":i}
    return {"type":"NONE","low":None,"high":None,"index":None}

def _ict_target_liquidity(candles:list[dict[str,Any]], direction:str, entry:float):
    highs,lows=_ict_swings(candles,2)
    if direction=="BUY":
        vals=[v for _,v in highs if v>entry]
        return min(vals) if vals else None
    vals=[v for _,v in lows if v<entry]
    return max(vals) if vals else None

def build_ict_m30_m5(candles30:list[dict[str,Any]], candles5:list[dict[str,Any]]) -> dict[str,Any]:
    if len(candles30)<60 or len(candles5)<80:
        raise MarketDataError("ICT M30→M5 uchun kamida M30=60 va M5=80 candle kerak")
    p30=float(candles30[-1]["close"]); p5=float(candles5[-1]["close"])
    a30=max(atr(candles30),p30*0.0003); a5=max(atr(candles5),p5*0.0002)
    pd=_ict_premium_discount(candles30)
    h30,l30=_ict_swings(candles30[:-1],2)
    # HTF bias: structure plus EMA relationship, without forcing a trade.
    ema20=_ema([float(c["close"]) for c in candles30[-80:]],20)
    ema50=_ema([float(c["close"]) for c in candles30[-120:]],50)
    hvals=[v for _,v in h30[-3:]]; lvals=[v for _,v in l30[-3:]]
    bull_structure=len(hvals)>=2 and hvals[-1]>hvals[-2] and len(lvals)>=2 and lvals[-1]>lvals[-2]
    bear_structure=len(hvals)>=2 and hvals[-1]<hvals[-2] and len(lvals)>=2 and lvals[-1]<lvals[-2]
    bias="BULLISH" if bull_structure or (ema20>ema50 and p30>ema20) else "BEARISH" if bear_structure or (ema20<ema50 and p30<ema20) else "NEUTRAL"
    sweep=_ict_liquidity_sweep(candles30)
    fvg30=_ict_fvg(candles30)
    direction="BUY" if sweep["type"]=="SSL_SWEEP" else "SELL" if sweep["type"]=="BSL_SWEEP" else bias
    if direction not in ("BUY","SELL"): direction="WAIT"
    # Require HTF alignment where possible; a sweep can override a neutral bias but not a strong opposite structure.
    if direction=="BUY" and bias=="BEARISH" and bear_structure: direction="WAIT"
    if direction=="SELL" and bias=="BULLISH" and bull_structure: direction="WAIT"
    score=0; checks=[]; reasons=[]
    def add(name,pts,ok,reason):
        nonlocal score
        if ok: score+=pts; checks.append({"name":name,"points":pts,"status":"PASS"}); reasons.append(reason)
        else: checks.append({"name":name,"points":0,"status":"MISS"})
    add("M30 Bias",15,(direction=="BUY" and bias=="BULLISH") or (direction=="SELL" and bias=="BEARISH"),f"M30 bias {bias}")
    add("Liquidity Sweep",20,(direction=="BUY" and sweep["type"]=="SSL_SWEEP") or (direction=="SELL" and sweep["type"]=="BSL_SWEEP"),f"{sweep['type']} detected")
    add("Premium/Discount",10,(direction=="BUY" and pd["zone"]=="DISCOUNT") or (direction=="SELL" and pd["zone"]=="PREMIUM"),f"Price is in {pd['zone'].lower()} zone")
    add("M30 FVG",10,(fvg30["type"]==("BULLISH" if direction=="BUY" else "BEARISH")),f"M30 {fvg30['type']} FVG")
    ob30=_ict_order_block(candles30,"BUY" if direction=="BUY" else "SELL",a30) if direction!="WAIT" else {"type":"NONE"}
    add("M30 Order Block",10,ob30.get("type")==("BULLISH" if direction=="BUY" else "BEARISH"),f"M30 {ob30.get('type')} order block")
    disp5,disp_ratio=_ict_displacement(candles5,"BUY" if direction=="BUY" else "SELL") if direction!="WAIT" else (False,0)
    mss5,mss_level=_ict_mss(candles5,"BUY" if direction=="BUY" else "SELL") if direction!="WAIT" else (False,None)
    fvg5=_ict_fvg(candles5)
    add("M5 MSS",15,mss5,f"M5 {'bullish' if direction=='BUY' else 'bearish'} structure shift")
    add("M5 Displacement",10,disp5,f"M5 displacement ratio {disp_ratio:.2f} ATR")
    add("M5 FVG",10,fvg5["type"]==("BULLISH" if direction=="BUY" else "BEARISH"),f"M5 {fvg5['type']} FVG")
    target=_ict_target_liquidity(candles30 if direction!="WAIT" else candles5,direction,p5) if direction!="WAIT" else None
    # Entry uses the active M5 FVG midpoint when present; otherwise current price.
    entry=p5
    if direction!="WAIT" and fvg5["type"]==("BULLISH" if direction=="BUY" else "BEARISH"):
        entry=(fvg5["low"]+fvg5["high"])/2
    extreme=sweep["extreme"] if sweep["type"]!="NONE" else (min(float(c["low"]) for c in candles5[-8:]) if direction=="BUY" else max(float(c["high"]) for c in candles5[-8:]))
    if direction=="BUY":
        sl=min(extreme,entry-a5*1.1); risk=max(entry-sl,a5*0.7)
        tp1=target if target and target>entry+risk else entry+risk*1.5
        tp2=max(entry+risk*2.5,tp1+risk*0.5)
    elif direction=="SELL":
        sl=max(extreme,entry+a5*1.1); risk=max(sl-entry,a5*0.7)
        tp1=target if target and target<entry-risk else entry-risk*1.5
        tp2=min(entry-risk*2.5,tp1-risk*0.5)
    else:
        sl=None;tp1=tp2=None;risk=None
    confidence=min(99,score)
    signal=direction if score>=85 and direction!="WAIT" else "WAIT"
    rr=round(abs((tp1-entry)/(entry-sl)),2) if signal=="BUY" else round(abs((entry-tp1)/(sl-entry)),2) if signal=="SELL" else 0
    return {
        "signal":signal,"confidence":confidence,"score":score,"current_price":round(p5,4),
        "entry":round(entry,4) if direction!="WAIT" else None,
        "stop_loss":round(sl,4) if sl is not None else None,
        "take_profit":[round(tp1,4),round(tp2,4)] if tp1 is not None else [],
        "risk_reward":rr,"bias":bias,"draw_on_liquidity":sweep["type"],
        "premium_discount":pd,"m30":{"fvg":fvg30,"order_block":ob30,"atr":round(a30,4),"ema20":round(ema20,4),"ema50":round(ema50,4)},
        "m5":{"mss":mss5,"mss_level":mss_level,"displacement":disp5,"displacement_atr":round(disp_ratio,2),"fvg":fvg5,"atr":round(a5,4)},
        "liquidity":{"type":sweep["type"],"level":round(sweep["level"],4) if sweep["level"] else None,"extreme":round(sweep["extreme"],4) if sweep["extreme"] else None},
        "checks":checks,"reason":"; ".join(dict.fromkeys(reasons)) if reasons else "No ICT confluence",
        "model":"ICT M30 → M5","note":"85% is a confluence score, not a guaranteed win probability.",
        "evaluated_at":datetime.now(timezone.utc).isoformat()
    }

def _target_candidates_from_item(item: dict[str, Any], direction: str) -> list[float]:
    """Collect structural targets supplied by a module, in directional order."""
    vals: list[float] = []
    def add(v: Any):
        try:
            if v is not None:
                vals.append(float(v))
        except (TypeError, ValueError):
            pass
    def walk(v: Any):
        if isinstance(v, dict):
            for key, value in v.items():
                k=str(key).lower()
                if any(x in k for x in ("resistance", "support", "target", "take_profit", "tp", "extension", "r1", "r2", "r3", "s1", "s2", "s3")):
                    if isinstance(value, (list, tuple)):
                        for x in value: walk(x)
                    elif isinstance(value, dict):
                        walk(value)
                    else: add(value)
                elif isinstance(value, (dict, list, tuple)):
                    walk(value)
        elif isinstance(v, (list, tuple)):
            for x in v: walk(x)
    walk(item)
    # De-duplicate while preserving numeric order later.
    out=[]; seen=set()
    for v in vals:
        key=round(v,4)
        if key not in seen:
            seen.add(key); out.append(v)
    return out

def _structural_target_ladder(item: dict[str, Any], candles: list[dict[str, Any]], direction: str, entry: float, atr_now: float) -> list[float]:
    """Find the next real structural targets; never invent a target from risk math."""
    candidates=_target_candidates_from_item(item,direction)
    # Always include the live pivot ladder so a stale/invalid R1/S1 is skipped in
    # favour of the next valid resistance/support (R2/R3 or S2/S3).
    try:
        ref=candles[-2] if len(candles)>1 else candles[-1]
        levels=calculate_pivot_levels(float(ref["high"]),float(ref["low"]),float(ref["close"]),entry)
        candidates.extend([levels.get("r1"), levels.get("r2"), levels.get("r3")] if direction=="BUY" else [levels.get("s1"), levels.get("s2"), levels.get("s3")])
    except Exception:
        pass
    if direction=="BUY":
        candidates=[v for v in candidates if v is not None and v>entry]
    else:
        candidates=[v for v in candidates if v is not None and v<entry]
    # Add recent confirmed swing levels as fallback resistance/support.
    try:
        lookback=candles[-80:-1] if len(candles)>2 else candles
        highs=sorted({round(float(c["high"]),4) for c in lookback if float(c["high"])>entry}, reverse=False)
        lows=sorted({round(float(c["low"]),4) for c in lookback if float(c["low"])<entry}, reverse=True)
        candidates.extend(highs if direction=="BUY" else lows)
    except Exception:
        pass
    # Filter out levels too close to entry to avoid treating noise as a target.
    min_gap=max(atr_now*0.20, abs(entry)*0.00025)
    candidates=[v for v in candidates if abs(v-entry)>=min_gap]
    if direction=="BUY":
        candidates=sorted(set(round(v,4) for v in candidates))
    else:
        candidates=sorted(set(round(v,4) for v in candidates), reverse=True)
    return candidates[:2]

def _normalize_auto_trade_levels(item: dict[str, Any], candles: list[dict[str, Any]], direction: str, interval: str | None = None) -> tuple[float, float, list[float], bool]:
    """Prepare execution levels after geometry has passed.

    IMPORTANT: this function does not repair a wrong-side Entry/SL. Geometry is a
    hard gate and is checked by _execution_gate before this function is called.
    A missing SL may still be derived from recent structure; an existing invalid SL
    is never silently moved to make a bad signal tradable. Invalid/missing targets are
    handled separately by searching the next structural resistance/support.
    """
    if not candles:
        raise MarketDataError("No live candles available for auto-trade levels")
    current=float(candles[-1]["close"])
    avg_range=sum(abs(float(c["high"])-float(c["low"])) for c in candles[-20:])/max(1,min(20,len(candles)))
    atr_now=max(avg_range,current*0.00015)
    try: entry=float(item.get("entry")) if item.get("entry") is not None else current
    except Exception: entry=current
    repaired=False
    if entry<=0 or abs(entry-current)>max(atr_now*2.5,current*0.0025):
        entry=current; repaired=True
    try: sl=float(item.get("stop_loss")) if item.get("stop_loss") is not None else None
    except Exception: sl=None
    if sl is None:
        if direction=="BUY":
            lows=[float(c["low"]) for c in candles[-5:]]
            buf=max(atr_now*1.15,entry*0.0005)
            sl=min(lows)-buf
        else:
            highs=[float(c["high"]) for c in candles[-5:]]
            buf=max(atr_now*1.15,entry*0.0005)
            sl=max(highs)+buf
        repaired=True

    try: original_tps=[float(v) for v in (item.get("take_profit") or []) if v is not None]
    except Exception: original_tps=[]
    if direction=="BUY":
        valid_original=sorted({round(v,4) for v in original_tps if v>entry})
    else:
        valid_original=sorted({round(v,4) for v in original_tps if v<entry}, reverse=True)
    if valid_original:
        return round(entry,4),round(sl,4),valid_original[:2],repaired

    # Invalid/missing TP: skip R1/S1 when it is on the wrong side and search the
    # next valid structural resistance/support (R2/R3, S2/S3, Fib, swings).
    structural=_structural_target_ladder(item,candles,direction,entry,atr_now)
    return round(entry,4),round(sl,4),structural,repaired
