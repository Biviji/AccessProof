FROM mcr.microsoft.com/playwright/python:v1.66.0-noble

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    ACCESSPROOF_HEADLESS=true \
    ACCESSPROOF_PUBLIC_MODE=true \
    ACCESSPROOF_DATA_DIR=/tmp/accessproof \
    ACCESSPROOF_LLM_PROVIDER=gemini \
    FORWARDED_ALLOW_IPS=* \
    PORT=7860

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY accessproof ./accessproof
COPY server ./server
COPY scenarios ./scenarios

RUN useradd --create-home --uid 1000 app 2>/dev/null || true
USER 1000

EXPOSE 7860
CMD ["sh", "-c", "python -m accessproof serve --host 0.0.0.0 --port ${PORT}"]
