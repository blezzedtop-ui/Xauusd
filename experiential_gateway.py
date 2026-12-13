"""Experiential gateway adapter. Never silently fall through from free to paid."""
import os
import time
import asyncio
import logging
import re
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone
import httpx

KEY = os.getenv("EXPLABS_API_KEY", "").strip() or os.getenv("EXPERIENTIAL_API_KEY", "").strip()
BASE = "https://api.experientiallabs.ai"
CORE = ("gpt-6-luna", "deepseek-v4.1-flash", "clef")
CATALOG_TTL = 300
_catalog_updated_at = None
_catalog_error = ""
_refresh_task = None
enabled = {"free": True, "paid": False}
selected = {"free": "", "paid": ""}
_cache = []
_cache_at = 0.0
_lock = asyncio.Lock()
_status = {}
_request_guard = asyncio.Lock()
_next_request_at = 0.0
log = logging.getLogger("uvicorn.error")

def safe_error(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        try:
            code = str((exc.response.json().get("error") or {}).get("code") or "")
        except Exception:
            code = ""
        code = code if re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", code) else "unknown"
        subtype = ""
        try:
            err = exc.response.json().get("error") or {}
            msg = str(err.get("message") or "")
            hit = re.search(r"\b(?:org_token_rate_limit(?:_hour|_day)?|org_rate_limit|per_location_rate_limit|key_rate_limit|identity_rate_limit)\b", msg)
            if hit:
                subtype = " · " + hit.group(0)
        except Exception:
            pass
        return f"HTTP {status} ({code})" + subtype
    if isinstance(exc, httpx.RequestError):
        return type(exc).__name__
    if isinstance(exc, RuntimeError):
        return "No eligible model or invalid response"
    return type(exc).__name__

async def _get(path):
    if not KEY:
        raise RuntimeError("EXPLABS_API_KEY not configured")
    async with httpx.AsyncClient(timeout=12) as client:
        response = await client.get(BASE + path, headers={"Authorization": "Bearer " + KEY})
        response.raise_for_status()
        return response.json()

async def catalog():
    global _cache, _cache_at, _catalog_updated_at, _catalog_error
    if not KEY:
        return []
    async with _lock:
        # Cache successful empty catalogs too; do not serve expired access grants.
        if _catalog_updated_at is not None and time.monotonic() - _cache_at < CATALOG_TTL:
            return _cache
        try:
            payload = await _get("/v1/models")
            data = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(data, list):
                raise RuntimeError("Invalid Experiential model list")
            unique = {}
            for m in data:
                if isinstance(m, dict) and isinstance(m.get("id"), str) and m["id"].strip():
                    unique[m["id"]] = m
            _cache = list(unique.values())
            _cache_at = time.monotonic()
            _catalog_updated_at = datetime.now(timezone.utc).isoformat()
            _catalog_error = ""
            return _cache
        except Exception as exc:
            _catalog_error = safe_error(exc)
            raise

async def catalog_refresh_loop():
    # Refresh actual grants in the background, even when the admin panel is closed.
    # This is a read-only API call and never consumes completion credits.
    while True:
        try:
            await catalog()
        except Exception as exc:
            log.warning("Experiential catalog refresh: %s", safe_error(exc))
        await asyncio.sleep(CATALOG_TTL)


async def core_status():
    data = (await _get("/api/v1/credits")).get("data") or {}
    return ((data.get("plan") or {}).get("free_core") or {})

def groups(models, core):
    # Only explicit free aliases or verified Free-core models with continuation OFF.
    core_ids = {m.get("slug") for m in (core.get("models") or []) if isinstance(m, dict) and isinstance(m.get("slug"), str)}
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
    pricing = m.get("pricing")
    val = pricing.get(kind + "_nano_usd_per_million_tokens") if isinstance(pricing, dict) else None
    return val / 1_000_000_000 if isinstance(val, (int, float)) and not isinstance(val, bool) and val >= 0 else None

async def snapshot():
    models, core, error = [], {}, ""
    if KEY:
        try:
            models = await catalog()
        except Exception as exc:
            error = "Model katalogi: " + safe_error(exc)
        try:
            core = await core_status()
        except Exception as exc:
            error += ("; " if error else "") + "Kredit holati: " + safe_error(exc)
    else:
        error = "Render Environment bo‘limida EXPLABS_API_KEY sozlanmagan."
    g = groups(models, core)
    if KEY and not error and not g["free"]:
        error = ("Bepul core uchun Keep going on credits sozlamasini OFF qiling."
                 if core.get("continue_on_credits") is True else
                 "Kalit uchun bepul model topilmadi. Karta tasdiqlanishi va Free core huquqini tekshiring.")
    by_id = {m["id"]: m for m in models}
    return {"configured": bool(KEY), "enabled": dict(enabled), "selected": dict(selected),
            "status": dict(_status), "error": error, "core_today": core.get("today"),
            "core_continue": core.get("continue_on_credits"),
            "core_names": sorted({m["slug"] for m in (core.get("models") or [])
                                  if isinstance(m, dict) and isinstance(m.get("slug"), str)}),
            "catalog_updated_at": _catalog_updated_at, "catalog_error": _catalog_error,
            "catalog_refresh_seconds": CATALOG_TTL,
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

def retry_seconds(response):
    value = response.headers.get("Retry-After", "")
    try:
        return max(12.0, float(value))
    except (ValueError, TypeError):
        try:
            return max(12.0, (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds())
        except Exception:
            return 60.0

async def _chat_request(model, prompt, max_tokens):
    global _next_request_at
    async with _request_guard:
        now = time.monotonic()
        if now < _next_request_at:
            raise RuntimeError("Experiential locally throttled")
        # At most five starts per rolling minute across all SignalX modules.
        _next_request_at = now + 12.5
        async with httpx.AsyncClient(timeout=45) as client:
            response = await client.post(BASE + "/v1/chat/completions",
                headers={"Authorization": "Bearer " + KEY},
                json={"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": max_tokens})
            if response.status_code == 429:
                delay = retry_seconds(response)
                _next_request_at = max(_next_request_at, time.monotonic() + delay)
                log.warning("Experiential cooldown seconds=%.0f model=%s", delay, model)
            response.raise_for_status()
            return response.json()

async def complete(group, prompt, max_tokens=2048):
    model = ""
    try:
        if not KEY or not enabled.get(group):
            raise RuntimeError("Experiential group disabled or not configured")
        models = await catalog()
        core = {}
        if group == "free":
            try:
                core = await core_status()
            except Exception as exc:
                log.warning("Experiential credits: %s", safe_error(exc))
        choices = groups(models, core)[group]
        model = selected[group]
        if model and model not in choices:
            if group == "paid":
                raise RuntimeError("Selected paid model is not eligible")
            # A removed free alias must not block newly granted free models.
            selected["free"] = ""
            model = ""
        if group == "free":
            candidates = [model] if model else sorted(
                choices, key=lambda i: (0 if i == "gpt-6-luna:free" else
                                        1 if i == "gpt-6-luna" else
                                        2 if "deepseek" in i else
                                        4 if "clef" in i else 3, i))
        else:
            candidates = [model] if model else []
        if not candidates:
            log.warning("Experiential no eligible models: catalog=%d free=%d core=%s continue=%s", len(models), len(choices), bool(core), core.get("continue_on_credits"))
            raise RuntimeError("No eligible Experiential model selected")
        last = None
        for model in candidates[:3]:
            if not enabled[group]:
                raise RuntimeError("Experiential group disabled")
            if group == "free" and not model.endswith(":free"):
                try:
                    fresh = await core_status()
                    if fresh.get("continue_on_credits") is not False or model not in groups(models, fresh)["free"] or (fresh.get("today") or {}).get("remaining_tokens", 0) <= 0:
                        raise RuntimeError("Free allowance unavailable; paid continuation blocked")
                except Exception as exc:
                    last = exc
                    continue
            try:
                data = await _chat_request(model, prompt, max_tokens)
                answer = (data["choices"][0]["message"].get("content") or "").strip()
                if not answer:
                    raise RuntimeError("Empty model response")
                _status[group] = {"model": model, "status": "ONLINE", "error": ""}
                log.info("Experiential completion ONLINE group=%s model=%s", group, model)
                return answer, "experiential_" + group
            except Exception as exc:
                last = exc
                log.warning("Experiential completion failed group=%s model=%s error=%s", group, model, safe_error(exc))
                if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in {401, 403, 429}:
                    break
        if last is not None:
            raise last
        raise RuntimeError("No available model")
    except Exception as exc:
        _status[group] = {"model": model, "status": "ERROR", "error": safe_error(exc)}
        log.warning("Experiential routing failed group=%s error=%s", group, safe_error(exc))
        raise

async def startup_probe():
    global _refresh_task
    if not KEY:
        return
    if _refresh_task is None or _refresh_task.done():
        _refresh_task = asyncio.create_task(catalog_refresh_loop())
    # One small free-only check, no market context or trading action.
    if not enabled["free"]:
        return
    try:
        await complete("free", "Reply with just OK.", max_tokens=64)
        log.info("Experiential free startup probe passed")
    except Exception as exc:
        log.warning("Experiential free startup probe failed: %s", safe_error(exc))
