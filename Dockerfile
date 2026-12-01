FROM python:3.12-slim

LABEL org.opencontainers.image.title="fileshare" \
      org.opencontainers.image.description="Self-hosted LAN text and file sharing in a single page" \
      org.opencontainers.image.source="https://github.com/jiangbkvir/fileshare" \
      org.opencontainers.image.url="https://github.com/jiangbkvir/fileshare" \
      org.opencontainers.image.licenses="MIT"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DATA_DIR=/data \
    PORT=8000 \
    MAX_UPLOAD=8589934592 \
    TZ=Asia/Shanghai

WORKDIR /app
COPY app/ /app/

RUN mkdir -p /data/files /data/texts

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD python3 -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/',timeout=3)" || exit 1

CMD ["python3", "/app/server.py"]
