FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Shanghai \
    DATA_DIR=/app/data \
    WEB_PORT=5080

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY telequark/ ./telequark/

EXPOSE 5080
VOLUME ["/app/data"]

CMD ["python", "-u", "-m", "telequark.main"]
