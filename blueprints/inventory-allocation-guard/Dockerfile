FROM python:3.12-slim
WORKDIR /app
COPY mirapgl.py /app/mirapgl.py
COPY mirapgl /app/mirapgl
COPY spec /app/spec
COPY blueprints/_shared /app/blueprints/_shared
COPY blueprints/inventory-allocation-guard /app/blueprints/inventory-allocation-guard
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health')" || exit 1
CMD ["python", "blueprints/inventory-allocation-guard/server.py"]
