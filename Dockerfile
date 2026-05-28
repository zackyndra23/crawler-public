FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Playwright needs a handful of shared libs at runtime; the official install
# command pulls the browser, system deps are layered separately so caching stays useful.
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates wget \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install -r requirements.txt && \
    python -m playwright install --with-deps chromium

COPY . .

# HEADLESS=1 is the right default for container runs; override via .env or
# the compose `environment:` block when an operator needs a visible browser
# for the human-in-the-loop captcha pattern.
ENV HEADLESS=1

CMD ["python", "main.py"]
