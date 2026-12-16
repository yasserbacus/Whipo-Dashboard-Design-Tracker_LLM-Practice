# The official python image via AWS's public mirror: Docker Hub throttles shared CI runner addresses.
FROM public.ecr.aws/docker/library/python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# uid 1000 matches the default login user on Ubuntu and Amazon Linux, so the mounted data folder stays writable.
RUN useradd --uid 1000 --create-home app && mkdir data && chown app:app data

# Standard library only: no requirements.txt. config.toml, the design rules and .env are mounted at run time.
COPY whipo_audit/ whipo_audit/
COPY dashboard/ dashboard/

USER app
EXPOSE 8765

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8765/healthz', timeout=4)"]

CMD ["python", "-m", "whipo_audit", "serve", "--host", "0.0.0.0", "--port", "8765", "--auto", "30"]
