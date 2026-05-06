# ── Stage 1: base image ──────────────────────────────────────────────────────
# We use the official Python 3.12 slim image (small = faster downloads)
FROM python:3.12-slim

# ── Stage 2: working directory ────────────────────────────────────────────────
# All commands below will run inside /app inside the container
WORKDIR /app

# ── Stage 3: install dependencies ────────────────────────────────────────────
# Copy requirements FIRST (before the rest of the code).
# Docker caches each step — if requirements.txt doesn't change,
# this layer is reused and you don't reinstall packages every build.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# ── Stage 4: copy source code ─────────────────────────────────────────────────
COPY main.py .
COPY db.json .

# ── Stage 5: expose & run ─────────────────────────────────────────────────────
# Tell Docker which port the app listens on (documentation + networking)
EXPOSE 8000

# Start the FastAPI app with Uvicorn
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]