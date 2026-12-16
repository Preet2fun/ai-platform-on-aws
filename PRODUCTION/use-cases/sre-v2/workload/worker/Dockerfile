# SRE v2 workload service: worker. Build context is the workload folder:
#   docker build -f workload/worker/Dockerfile workload
# The image holds only the shared module app/common.py and this service's module.
FROM public.ecr.aws/docker/library/python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv
COPY worker/requirements.txt .
RUN pip install --no-compile -r requirements.txt
COPY app/__init__.py app/common.py app/worker.py ./app/

FROM base AS test
RUN pip install --no-compile httpx==0.28.1
COPY tests/test_common.py ./tests/
COPY worker/tests/ ./tests/
RUN SRE2_OFFLINE=1 SERVICE_NAME=worker python -m unittest discover -s tests -v

FROM base AS final
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app
USER 10001
CMD ["opentelemetry-instrument", "python", "-m", "app.worker"]
