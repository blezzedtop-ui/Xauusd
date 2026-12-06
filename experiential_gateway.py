"""Experiential gateway adapter. Never silently fall through from free to paid."""
import os
import time
import asyncio
import httpx

KEY = os.getenv("EXPLABS_API_KEY", "").strip() or os.getenv("EXPERIENTIAL_API_KEY", "").strip()
BASE = "https://api.experientiallabs.ai"
CORE = ("gpt-6-luna", "deepseek-v4.1-flash", "clef")
enabled = {"free": True, "paid": False}
selected = {"free": "", "paid": ""}
_cache = []
_cache_at = 0.0
_lock = asyncio.Lock()
_status = {}

async def _get(path):
    if not KEY:
        raise RuntimeError("EXPLABS_API_KEY not configured")
    async with httpx.AsyncClient(timeout=12) as client:
        response = await client.get(BASE + path, headers={"Authorization": "Bearer " + KEY})
        response.raise_for_status()
        return response.json()

async def catalog():
    global _cache, _cache_at
    if not KEY:
        return []
    async with _lock:
        if _cache and time.monotonic() - _cache_at < 300:
            return _cache
        data = (await _get("/v1/models")).get("data")
        if not isinstance(data, list):
            raise RuntimeError("Invalid Experiential model list")
        _cache = [m for m in data if isinstance(m, dict) and isinstance(m.get("id"), str)]
        _cache_at = time.monotonic()
        return _cache

async def core_status():
    data = (await _get("/api/v1/credits")).get("data") or {}
    return ((data.get("plan") or {}).get("free_core") or {})

def groups(models, core):
    # Only explicit free aliases or verified Free-core models with continuation OFF.
    core_ids = {m.get("slug") for m in core.get("models", []) if isinstance(m, dict)}
    safe_core = core_ids if core.get("continue_on_credits") is False else set()
    ids = {m["id"] for m in models}
    free, paid = [], []
    for m in models:
        ident = m["id"]
        if ident.endswith(":free"):
            free.append(ident)
        else:
            paid.append(ident)
            if ident in safe_core and ident + ":free" not in ids:
                free.append(ident)
    return {"free": sorted(set(free)), "paid": sorted(set(paid))}

def _price(m, kind):
    direct = m.get(kind + "_cost_per_million_tokens_usd")
    if isinstance(direct, (int, float)) and not isinstance(direct, bool):
        return direct
    val = (m.get("pricing") or {}).get(kind + "_nano_usd_per_million_tokens")
    return val / 1_000_000_000 if isinstance(val, (int, float)) else None

async def snapshot():
    models, core, error = [], {}, ""
    if KEY:
        try:
            models = await catalog()
        except Exception:
            error = "Model katalogini yuklab bo‘lmadi. API key va ulanishni tekshiring."
        try:
            core = await core_status()
        except Exception:
            pass
    else:
        error = "Render Environment bo‘limida EXPLABS_API_KEY sozlanmagan."
    g = groups(models, core)
    by_id = {m["id"]: m for m in models}
    return {"configured": bool(KEY), "enabled": dict(enabled), "selected": dict(selected),
            "status": dict(_status), "error": error, "core_today": core.get("today"),
            "core_continue": core.get("continue_on_credits"), "core_names": list(CORE),
            "models": {k: [{"id": i, "input": 0 if k == "free" else _price(by_id[i], "input"),
                            "output": 0 if k == "free" else _price(by_id[i], "output")}
                           for i in g[k]] for k in g}}

async def control(group, value=None, model=None):
    if group not in enabled:
        raise ValueError("Unknown model group")
    if model is not None or value is True:
        if not KEY:
            raise ValueError("EXPLABS_API_KEY sozlanmagan")
        models = await catalog()
        core = {}
        if group == "free":
            try:
                core = await core_status()
            except Exception:
                pass
        choices = groups(models, core)[group]
        candidate = model if model is not None else selected[group]
        if candidate and candidate not in choices:
            raise ValueError("Model ushbu guruhda mavjud emas")
        if group == "paid" and value is True and not candidate:
            raise ValueError("Avval pullik modelni tanlang")
        if value is True and not choices:
            raise ValueError("Ushbu guruhda xavfsiz mavjud model yo‘q")
        if model is not None:
            selected[group] = model
    if value is not None:
        enabled[group] = bool(value)
    return {"ok": True, "enabled": dict(enabled), "selected": dict(selected)}

async def complete(group, prompt):
    if not KEY or not enabled.get(group):
        raise RuntimeError("Experiential group disabled or not configured")
    models = await catalog()
    core = {}
    if group == "free":
        try:
            core = await core_status()
        except Exception:
            pass
    choices = groups(models, core)[group]
    model = selected[group]
    if not model and group == "free":
        model = next((i for c in CORE for i in (c + ":free", c) if i in choices), choices[0] if choices else "")
    if not model or model not in choices:
        raise RuntimeError("No eligible Experiential model selected")
    # Recheck the provider's no-paid-continuation flag on every unsuffixed free call.
    if group == "free" and not model.endswith(":free"):
        if core.get("continue_on_credits") is not False or (core.get("today") or {}).get("remaining_tokens", 0) <= 0:
            raise RuntimeError("Free allowance unavailable; paid continuation blocked")
    if not enabled[group]:
        raise RuntimeError("Experiential group disabled")
    try:
        async with httpx.AsyncClient(timeout=45) as client:
            response = await client.post(BASE + "/v1/chat/completions",
                headers={"Authorization": "Bearer " + KEY},
                json={"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": 2048})
            response.raise_for_status()
            text = (response.json()["choices"][0]["message"].get("content") or "").strip()
            if not text:
                raise RuntimeError("Empty model response")
        _status[group] = {"model": model, "status": "ONLINE"}
        return text, "experiential_" + group
    except Exception:
        _status[group] = {"model": model, "status": "ERROR"}
        raise
