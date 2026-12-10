# BhojanaMitra: one image with the FastAPI backend and the built React UI.
#
#   docker compose up -d --build        (see docker-compose.yml)
#
# Stage 1 builds the React UI with Node. Stage 2 is a slim Python image that serves both the API
# and the built UI; Node and node_modules never reach the final image.

# ---------- stage 1: build the React UI ----------
FROM node:22-alpine AS frontend
WORKDIR /frontend

# Dependencies first, so this layer is cached until package*.json changes.
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

# Firebase web config (VITE_FIREBASE_*) is read from frontend/.env at build time and baked into the
# JavaScript. These values identify the Firebase project; they are not secrets.
COPY frontend/ ./
RUN npm run build


# ---------- stage 2: the Python app ----------
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    # Listen on every interface inside the container (the app's default, 127.0.0.1, is unreachable from outside).
    HOST=0.0.0.0 \
    PORT=8020

WORKDIR /app

# Python packages first, so code changes don't reinstall them.
COPY requirements.txt .
RUN pip install -r requirements.txt

# App code, the kitchen Q&A it answers from, and the starter shared recipes and pictures.
COPY app/ app/
COPY knowledge/ knowledge/
COPY recipes/ recipes/
COPY media/ media/
COPY --from=frontend /frontend/dist frontend/dist

# Run as an ordinary user, not root. It owns the folders the app writes to.
RUN useradd --create-home --uid 1000 bhojana \
    && mkdir -p data recipes media \
    && chown -R bhojana:bhojana data recipes media
USER bhojana

# Converted recipes, search indexes, chats and the search model; recipe files; pictures.
VOLUME ["/app/data", "/app/recipes", "/app/media"]

EXPOSE 8020

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/api/health', timeout=4)"

CMD ["python", "-m", "app"]
