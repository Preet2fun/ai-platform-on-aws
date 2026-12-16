# SRE v2 proposal agent for AgentCore Runtime (linux/arm64). Build context is the sre-v2 folder:
#   docker build -f agents/proposal/Dockerfile .
FROM public.ecr.aws/docker/library/python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    AGENT_NAME=proposal PROMPT_PATH=/srv/prompt/system.md
WORKDIR /srv
COPY agents/proposal/requirements.txt .
RUN pip install --no-compile -r requirements.txt
COPY agents/common/sre2agent ./sre2agent
COPY agents/proposal/prompt ./prompt
COPY agents/proposal/main.py .

FROM base AS test
RUN pip install --no-compile jsonschema==4.23.0 httpx==0.27.2
COPY agents/common/tests ./tests
COPY contracts ./contracts
RUN AGENT_NAME=proposal python -m unittest discover -s tests -v

FROM base AS final
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app
USER 10001
EXPOSE 8080
CMD ["opentelemetry-instrument", "python", "main.py"]
