FROM python:3.11-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY sipscan ./sipscan
COPY config.yaml .

# Production safety: deploy guard ON (refuses synthetic data), Alpaca provider.
# Secrets (ALPACA_API_KEY/SECRET, SIP_DASH_PASSWORD) are injected at runtime by
# the host — never bake them into the image.
ENV SIP_DEPLOY=1 \
    SIP_PROVIDER=alpaca \
    PORT=8000

EXPOSE 8000
CMD ["sh", "-c", "python -m sipscan serve --provider alpaca --host 0.0.0.0 --port ${PORT:-8000}"]
