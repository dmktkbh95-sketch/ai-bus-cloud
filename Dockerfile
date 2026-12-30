FROM node:24-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends python3 ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY package.json .
RUN npm install --no-audit --no-fund --omit=dev
COPY lab.py server.py n8n-workflow.json index.html start.py gateway.py ./
RUN chown -R node:node /app
USER node
ENV PORT=10000 PYTHONUNBUFFERED=1
CMD ["python3","-B","start.py"]
