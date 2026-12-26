FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
RUN useradd --system --uid 10001 --no-create-home crm

FROM base AS pruebas
COPY requirements-dev.txt .
RUN pip install -r requirements-dev.txt
COPY . .
USER crm
CMD ["python", "-m", "pytest", "-v", "-p", "no:cacheprovider"]

FROM base AS final
# pip no hace falta para servir la web y arrastra bibliotecas con avisos de seguridad
RUN pip uninstall -y --root-user-action=ignore pip
COPY migraciones ./migraciones
COPY crm ./crm
USER crm
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=5 \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/salud', timeout=2)"]
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "2", "--threads", "4", "--worker-tmp-dir", "/dev/shm", "crm:crear_app()"]
