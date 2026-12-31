FROM node:22-bookworm-slim

ENV NODE_ENV=production \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH \
    NEXUS_CBC_DB=/app/modules/nexus-cbc/data/nexus_cbc.sqlite \
    NEXUS_CBC_BASE=/cbc-records \
    NEXUS_CBC_URL=http://127.0.0.1:5050

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
      python3 \
      python3-pip \
      python3-venv \
      libreoffice-writer \
      fonts-liberation \
    && rm -rf /var/lib/apt/lists/* \
    && corepack enable

COPY package.json pnpm-lock.yaml ./
COPY patches ./patches
RUN pnpm install --frozen-lockfile

COPY modules/nexus-cbc/requirements.txt modules/nexus-cbc/requirements.txt
RUN python3 -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir -r modules/nexus-cbc/requirements.txt gunicorn

COPY . .
RUN /opt/venv/bin/python -c 'import flask, joblib, numpy, pdfplumber, scipy, sklearn; print("CBC Python dependencies OK")' \
    && pnpm build \
    && chmod +x /app/start-production.sh

EXPOSE 3000
CMD ["/app/start-production.sh"]
