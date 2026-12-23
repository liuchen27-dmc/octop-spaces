FROM python:3.12-slim
WORKDIR /app
COPY server/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY server/ /app/server/
COPY frontend/ /app/frontend/
ENV OCTOP_SPACES_DATA=/data \
    OCTOP_SPACES_FRONTEND=/app/frontend \
    OCTOP_SPACES_HOST=0.0.0.0 \
    OCTOP_SPACES_PORT=8765 \
    PYTHONPATH=/app/server
VOLUME ["/data"]
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8765/api/health')"
CMD ["python", "/app/server/run.py"]
