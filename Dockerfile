# syntax=docker/dockerfile:1.7
# UnitForge API image (pushed to ECR, run on ECS Fargate).
FROM python:3.12-slim AS build
WORKDIR /build
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.12-slim
# git: PR checkout. JDK: javac + java for JUnit / JaCoCo runs.
RUN apt-get update \
    && apt-get install -y --no-install-recommends git default-jdk-headless curl \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 unitforge
COPY --from=build /install /usr/local
WORKDIR /app
COPY unitforge unitforge
COPY examples examples
ENV PYTHONUNBUFFERED=1 UNITFORGE_RUNS_DIR=/tmp/unitforge-runs UNITFORGE_TOOLS_DIR=/home/unitforge/.unitforge
USER unitforge
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD curl -fsS http://localhost:8000/healthz || exit 1
CMD ["uvicorn", "unitforge.api:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
