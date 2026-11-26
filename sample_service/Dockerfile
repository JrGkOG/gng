# syntax=docker/dockerfile:1
# Pinned Python 3.12 slim base for Dr Doom sample_service (A01)
FROM python:3.12.8-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    PORT=8080

WORKDIR /app

COPY sample_service/requirements.txt /app/sample_service/requirements.txt
COPY flagsmith_integration /app/flagsmith_integration
RUN if [ -f /app/flagsmith_integration/requirements.txt ]; then \
      pip install --no-cache-dir \
        -r /app/sample_service/requirements.txt \
        -r /app/flagsmith_integration/requirements.txt; \
    else \
      pip install --no-cache-dir -r /app/sample_service/requirements.txt; \
    fi

COPY sample_service /app/sample_service

# Non-root runtime user; exec-form ENTRYPOINT ensures PID 1 receives SIGTERM directly.
RUN useradd --create-home --uid 10001 appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8080
STOPSIGNAL SIGTERM

ENTRYPOINT ["python", "-m", "sample_service"]
