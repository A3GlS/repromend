FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md LICENSE ./
COPY src ./src

RUN pip install --no-cache-dir ".[daemon]"

EXPOSE 8787

# Dentro do container o daemon escuta em todas as interfaces: por isso o "serve" exige
# REPROMEND_TOKEN e recusa subir sem ele.
CMD ["repromend", "serve", "--host", "0.0.0.0", "--port", "8787"]
