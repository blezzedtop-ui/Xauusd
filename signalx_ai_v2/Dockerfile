FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir "pillow>=11,<14" "pypdf>=6,<9" "fastapi>=0.115,<1" "uvicorn>=0.30,<1" "httpx>=0.27,<1" "psycopg[binary]>=3.2,<4" "tzdata>=2025.2" "websockets>=14,<17"
COPY vendor_fetch.py ./
RUN python vendor_fetch.py
COPY sx_mobile.py test_mobile.py sx_links.py test_links.py sx_research.py xau_dynamic.py xau_alerts.py test_xau.py shokh.py analysis_terminal.py analysis_terminal.html shokhprint_bot.py ict_smart_engine.py app.py index.html strategy_smoke.py strategy_charts.js live_seconds.js technical_views.py technical_views.js research_backtest.py pro_pilot.py pro_strategy_engine.py shared_indicator_source.py ./
RUN python test_mobile.py && python test_links.py && python -m py_compile xau_dynamic.py xau_alerts.py && python test_xau.py && python -c "from websockets.asyncio.client import connect" && python -m py_compile shokh.py shokhprint_bot.py ict_smart_engine.py app.py pro_strategy_engine.py technical_views.py research_backtest.py pro_pilot.py && python analysis_terminal.py && python strategy_smoke.py && python -c "from shokhprint_bot import quote_selftest; quote_selftest()"
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
CMD ["sh","-c","uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000}"]
