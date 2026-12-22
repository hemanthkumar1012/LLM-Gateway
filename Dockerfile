FROM node:22-slim AS website
WORKDIR /app/web
COPY web/package*.json ./
RUN npm ci
COPY web ./
COPY bench/*.json ../bench/
COPY evals/baselines ../evals/baselines
COPY docs/decisions.md ../docs/
RUN npm run build

FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt requirements-agent.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-agent.txt
COPY gateway gateway
COPY agent agent
COPY workspaces workspaces
COPY simulator simulator
COPY --from=website /app/web/dist web/dist
COPY config.yaml .
RUN useradd -r app && mkdir /data && chown app /data
ENV SQLITE_PATH=/data/workspaces.db
USER app
EXPOSE 8000
CMD ["uvicorn", "--factory", "gateway.main:create_app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--timeout-keep-alive", "75"]
