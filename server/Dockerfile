FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY server/requirements.txt /app/server/requirements.txt
RUN pip install --no-cache-dir -r /app/server/requirements.txt \
    && mkdir /data /app/config && chown 10001:10001 /data
COPY client/ /app/client/
COPY server/ /app/server/
USER 10001:10001

FROM base AS test
ENV HOME=/tmp/rime-test-home
COPY tests/ /app/tests/

COPY sync-manifest.json third-party.json paths.json native-sync.json automation.json /app/
COPY remote.json.example /app/remote.json.example
COPY remote.json.example /app/remote.json
CMD ["python", "-m", "unittest", "discover", "-s", "tests", "-v"]

FROM base AS runtime
ENV RIME_SETTINGS=/config/settings.json
EXPOSE 8080
CMD ["gunicorn", "--config", "/app/server/gunicorn.conf.py", "server.app:create_app()"]
