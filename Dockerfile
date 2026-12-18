# API image (pushed to ECR, run on ECS Fargate)
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git default-jdk-headless \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY unitforge unitforge
COPY examples examples
EXPOSE 8000
CMD ["uvicorn", "unitforge.api:app", "--host", "0.0.0.0", "--port", "8000"]
