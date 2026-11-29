# FASE III - Sistema inteligente de ciberseguridad.
# Gestión de Proyectos de Inteligencia Artificial.

# Imagen base compatible con el modelo entrenado.
FROM python:3.13-slim

# Metadatos de identificación de la imagen.
LABEL version="2.0.0"
LABEL description="Sistema inteligente de clasificacion y priorizacion de eventos de ciberseguridad"

# Configuración del entorno de ejecución.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# Directorio principal de la aplicación.
WORKDIR /app

# Instalación de dependencias de inferencia.
COPY requirements.txt .

RUN python -m pip install --no-cache-dir -r requirements.txt

# Creación de un usuario sin privilegios administrativos.
RUN groupadd --gid 10001 appgroup && \
    useradd --uid 10001 \
    --gid appgroup \
    --no-create-home \
    --shell /usr/sbin/nologin \
    appuser

# Incorporación del backend y frontend.
COPY app/ ./app/

# Incorporación exclusiva del modelo de FASE III.
COPY modelo/modelo_clasificacion_fase3.joblib ./modelo/
COPY modelo/configuracion_modelo.json ./modelo/
COPY modelo/metricas_finales.json ./modelo/
COPY modelo/politica_priorizacion.py ./modelo/
COPY modelo/requirements_modelo.txt ./modelo/

# Incorporación de ejemplos para demostraciones.
COPY ejemplos/ ./ejemplos/

# Ejecución con un usuario sin privilegios.
COPY modelo/referencia_deriva.json ./modelo/

RUN mkdir -p /app/data && chown 10001:10001 /app/data

ENV ABG_DB_PATH=/app/data/auditoria.db

USER 10001:10001

# Puerto interno de FastAPI.
EXPOSE 8000

# Verificación automatizada de disponibilidad del modelo.
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/ready', timeout=4).close()" || exit 1

# Inicio del servidor de aplicaciones.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
