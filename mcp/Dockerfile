# The MCP server over HTTP: one file with its own small set of packages (no backend code: it calls the backend's
# API, http://backend:8000 in compose.yml).
FROM python:3.12-slim
RUN pip install --no-cache-dir mcp==2.3.0 httpx==0.28.1 uvicorn==0.54.0
COPY mcp_server.py /app/
