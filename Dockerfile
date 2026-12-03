FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY app ./app
COPY config ./config
RUN useradd -r -u 10001 loanlens && mkdir -p /srv/data && chown -R loanlens /srv/data
USER loanlens
ENV DB_PATH=/srv/data/loanlens.db BLOB_DIR=/srv/data/blobs PORT=8080
EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*' --ws-max-size 131072"]
