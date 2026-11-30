FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends curl unzip git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Official Databricks CLI installer (installs to /usr/local/bin/databricks)
RUN curl -fsSL https://raw.githubusercontent.com/databricks/setup-cli/main/install.sh | sh

RUN pip install --no-cache-dir uv
WORKDIR /app
COPY requirements-dev.txt .
RUN uv pip install --system --no-cache -r requirements-dev.txt
