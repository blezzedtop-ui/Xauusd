FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY server.py .
RUN python -m py_compile server.py && python -c "import server"
CMD ["python", "server.py"]
