# ── Stage 1: Build frontend ───────────────────────────────────────────────
FROM node:22-alpine AS frontend-builder
WORKDIR /build

COPY frontend/package*.json ./
RUN npm ci

COPY frontend/ ./

# Empty string = relative URLs (same-origin). Override via --build-arg if needed.
ARG VITE_API_BASE_URL=""
ENV VITE_API_BASE_URL=$VITE_API_BASE_URL

# Supabase public credentials — set these in Railway as env vars; they are
# embedded into the frontend bundle at build time (Vite import.meta.env).
ARG VITE_SUPABASE_URL=""
ENV VITE_SUPABASE_URL=$VITE_SUPABASE_URL
ARG VITE_SUPABASE_ANON_KEY=""
ENV VITE_SUPABASE_ANON_KEY=$VITE_SUPABASE_ANON_KEY

RUN npm run build

# ── Stage 2: Python backend ───────────────────────────────────────────────
FROM python:3.12-slim

WORKDIR /app

# Install deps before copying source (better layer caching)
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

# Copy backend source
COPY backend/ backend/

# Copy built frontend (served by FastAPI from /app/frontend/dist)
COPY --from=frontend-builder /build/dist frontend/dist

RUN mkdir -p backend/data \
    && chmod +x /app/backend/start.sh

# Migrations and app run from the backend directory
WORKDIR /app/backend

# Roda como root: o Volume do Railway (ex.: /data) monta como root, e um usuario
# nao-root nao conseguiria gravar o binario do agente no upload. Rodar como root e
# o padrao na plataforma e mantem o upload do download funcionando.

EXPOSE 8000

CMD ["/app/backend/start.sh"]
