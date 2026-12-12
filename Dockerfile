
# syntax=docker/dockerfile:1.7

# ==========================================
# UV binary
# ==========================================
FROM ghcr.io/astral-sh/uv:latest AS uv

# ==========================================
# React frontend build
# ==========================================
FROM node:20-alpine AS frontend-builder

WORKDIR /frontend
ENV VITE_ALLOW_SAME_ORIGIN_API=true

# Install frontend dependencies separately for better caching
COPY frontend/package*.json ./
RUN npm ci

# Build React application
COPY frontend/ ./
RUN npm run build

# ==========================================
# FastAPI backend
# ==========================================
FROM python:3.12-slim

# Python configuration
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV HF_HOME=/app/data/huggingface

# UV configuration
ENV UV_LINK_MODE=copy
ENV UV_HTTP_RETRIES=10
ENV UV_HTTP_TIMEOUT=120

WORKDIR /app

# Copy UV binaries
COPY --from=uv /uv /uvx /bin/

# Create persistent application data directory
RUN mkdir -p /app/data

# Copy requirements separately to preserve Docker cache
COPY requirements.txt .

# Install Python dependencies with CPU-only PyTorch
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install \
    --system \
    --torch-backend cpu \
    --index-url https://pypi.org/simple \
    -r requirements.txt

# Copy FastAPI backend source
COPY backend ./backend

# Copy production React build
COPY --from=frontend-builder /frontend/dist ./frontend/dist

# Application port
EXPOSE 8000

# Render provides PORT at runtime.
CMD ["sh", "-c", "python -m uvicorn backend.app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
