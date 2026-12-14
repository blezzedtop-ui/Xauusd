"""Read-only Biquote market data MCP bridge."""
import os
from datetime import datetime, timezone
from typing import Literal
import httpx
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

mcp = FastMCP("Biquote Market Data", host="0.0.0.0", port=int(os.getenv("PORT", "8000")), stateless_http=True, json_response=True)
BASE = "https://biquote.io"
READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True)
async def fetch(path, params=None):
    now = datetime.now(timezone.utc).isoformat()
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
            response = await client.get(BASE + path, params=params)
            response.raise_for_status()
            data = response.json()
        return {"source": BASE, "retrieved_at_utc": now, "data": data, "warning": "Retrieval time is not market data time. Check upstream timestamps, freshness and open candles before analysis."}
    except (httpx.HTTPError, ValueError) as exc:
        return {"source": BASE, "retrieved_at_utc": now, "error": type(exc).__name__, "warning": "No verified market data. Do not generate a trading signal."}

@mcp.tool(annotations=READ)
async def xauusd_quote() -> dict:
    """Read latest XAUUSD quote including provider timestamp, bid/ask and mid when available."""
    return await fetch("/api/XAUUSD")

@mcp.tool(annotations=READ)
async def xauusd_candles(interval: Literal["1m","5m","15m","30m","1h","4h","1d"]="5m", limit: int=100) -> dict:
    """Read XAUUSD OHLC candles. Biquote documents UTC open times; exclude isOpen=true for closed-candle analysis. Rolling history only."""
    if not 1 <= limit <= 500:
        return {"error": "limit must be between 1 and 500"}
    return await fetch("/api/XAUUSD/ohlc", {"interval": interval, "limit": limit})

@mcp.tool(annotations=READ)
async def feed_health() -> dict:
    """Check upstream feed health, not a guarantee of quote freshness."""
    return await fetch("/health")

if __name__ == "__main__":
    mcp.run(transport="streamable-http")
