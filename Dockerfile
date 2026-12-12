FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8
COPY requirements.lock.txt ./
RUN pip install --no-cache-dir -r requirements.lock.txt
COPY app app
COPY scripts scripts
COPY migrations migrations
COPY alembic.ini .
RUN useradd -m citylive && mkdir -p /app/runtime && chown -R citylive:citylive /app
USER citylive
CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8000"]
