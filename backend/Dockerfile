FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 TRACEORY_DATA=/data TRACEORY_WORKERS=2 OPENBLAS_NUM_THREADS=1
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/* && useradd --create-home --uid 10001 traceory && mkdir /data && chown traceory:traceory /data
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py auth.py config.py database.py jobs.py ./
COPY services ./services
COPY web ./web
USER traceory
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=3)"
CMD ["uvicorn","main:app","--host","0.0.0.0","--port","8000","--workers","1","--ws-max-size","262144"]
