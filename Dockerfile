FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ /app/

EXPOSE 8080

# Single worker keeps one generator thread + consistent stats. gthread allows
# the UI to stay responsive while logs are produced. Access logging is left off
# so stdout carries only the generated JSON logs for the Datadog agent.
CMD ["gunicorn", "--bind", "0.0.0.0:8080", "--workers", "1", "--threads", "4", \
     "--worker-class", "gthread", "server:app"]
