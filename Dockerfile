FROM python:3.11-slim

RUN apt-get update && \
    apt-get install -y --no-install-recommends supervisor curl ca-certificates && \
    update-ca-certificates && \
    curl -sL -o /usr/local/bin/telegram-bot-api \
      "https://github.com/jakbin/telegram-bot-api-binary/releases/download/2026-05-23glibc236/telegram-bot-api" && \
    chmod +x /usr/local/bin/telegram-bot-api && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN mkdir -p /var/tg-bot-data && chmod 777 /var/tg-bot-data

ENV PORT=7860
EXPOSE 7860

COPY supervisord.conf /etc/supervisor/conf.d/supervisord.conf
CMD ["supervisord", "-c", "/etc/supervisor/supervisord.conf", "-n"]
