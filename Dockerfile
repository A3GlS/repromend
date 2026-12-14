FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    && rm -rf /var/lib/apt/lists/*

# O repositório da aplicação chega montado (:ro) e, num host Linux, tem outro dono: o git
# recusa clonar repositório de outro usuário ("dubious ownership"). O container só clona o
# repositório que você montou nele, então confiar em qualquer pasta aqui é seguro.
RUN git config --system --add safe.directory '*'

COPY pyproject.toml README.md LICENSE ./
COPY src ./src

RUN pip install --no-cache-dir ".[daemon]"

EXPOSE 8787

# Dentro do container o daemon escuta em todas as interfaces: por isso o "serve" exige
# REPROMEND_TOKEN e recusa subir sem ele.
CMD ["repromend", "serve", "--host", "0.0.0.0", "--port", "8787"]
