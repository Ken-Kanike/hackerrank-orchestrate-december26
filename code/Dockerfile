# Build from the repository root:  docker build -f code/Dockerfile -t allocation-desk .
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONIOENCODING=utf-8 PIP_DEFAULT_TIMEOUT=60 PIP_RETRIES=10 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv

COPY code/requirements.txt code/
RUN --mount=type=cache,target=/root/.cache/pip pip install --prefer-binary -r code/requirements.txt

COPY dataset/ dataset/
COPY code/ code/

# The published run (output.csv and traces) is rebuilt here with the deterministic path: no keys, no model calls.
RUN python code/main.py --llm-mode off \
    && rm -rf code/runs code/.cache \
    && useradd --create-home app \
    && mkdir -p code/runs code/.cache \
    && chown -R app code output.csv
USER app

# The host's proxy supplies the client address used by the rate limit.
ENV FORWARDED_ALLOW_IPS="*" PORT=8000
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/api/health', timeout=4)"

# Public bind: batch runs and model calls stay disabled unless ADMIN_TOKEN is set.
CMD ["python", "code/serve.py", "--host", "0.0.0.0"]
