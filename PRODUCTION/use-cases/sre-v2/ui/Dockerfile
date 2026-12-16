# SRE v2 agent UI: FastAPI BFF plus static SPA (linux/arm64). Build context is the sre-v2 folder:
#   DOCKERFILE=ui/Dockerfile scripts/build-push.sh ui .   (see scripts/build-ui.sh)
FROM public.ecr.aws/docker/library/python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv
COPY ui/requirements.txt .
RUN pip install --no-compile -r requirements.txt
COPY ui/app ./app
COPY ui/static ./static
FROM base AS test
RUN pip install --no-compile jsonschema==4.23.0
COPY ui/tests ./tests
COPY contracts ./contracts
RUN CONTRACTS_DIR=/srv/contracts python -m unittest discover -s tests -t . -v
FROM base AS final
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app
USER 10001
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "app.server:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-server-header"]
