# The web app, built, and the server that gives it out. See DEPLOY.md.
FROM node:22-slim AS client
WORKDIR /client
COPY client/package*.json ./
RUN npm ci
COPY client/ ./
RUN npm run build

FROM python:3.13-slim
# libraries that reading pictures needs
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
ENV PYTHONUNBUFFERED=1 HF_HOME=/app/models
WORKDIR /app/server
COPY server/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY server/ ./
COPY --from=client /client/dist /app/client/dist
EXPOSE 8000
# one process only: uploads and login limits are kept in it. Only the proxy reaches it.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
