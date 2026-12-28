FROM python:3.12.14-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/backend
WORKDIR /app
COPY backend/requirements.in /app/backend/requirements.in
# make demo writes a fully resolved lockfile in a disposable Python container first.
COPY backend/requirements.lock /app/backend/requirements.lock
RUN pip install --no-cache-dir -r backend/requirements.lock
RUN useradd -m -u 1000 trustmesh
COPY backend /app/backend
COPY fixtures /app/fixtures
COPY scripts /app/scripts
COPY n8n /app/n8n
USER trustmesh
EXPOSE 8000
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8000","--workers","1","--no-access-log"]
