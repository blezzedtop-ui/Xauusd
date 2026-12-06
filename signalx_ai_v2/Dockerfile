FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir "fastapi>=0.115,<1" "uvicorn>=0.30,<1" "httpx>=0.27,<1" "psycopg[binary]>=3.2,<4" "tzdata>=2025.2"
COPY vendor_fetch.py ./
RUN python vendor_fetch.py
COPY ict_smart_engine.py app.py index.html strategy_smoke.py strategy_charts.js technical_views.py technical_views.js research_backtest.py pro_pilot.py pro_strategy_engine.py legacy_host.py ./
COPY legacy ./legacy
RUN pip install --no-cache-dir -r legacy/requirements.txt
RUN python -m py_compile ict_smart_engine.py app.py pro_strategy_engine.py technical_views.py research_backtest.py pro_pilot.py legacy_host.py legacy/legacy_boot.py legacy/main.py legacy/book_openai_engine.py legacy/algotrade_strategy.py legacy/mt5_account_gateway.py && python strategy_smoke.py
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
CMD ["sh","-c","uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000}"]
