# FASE III - Sistema inteligente de clasificación y priorización
# Gestión de Proyectos de Inteligencia Artificial

import json
import hashlib
import logging
import math
import uuid

from pathlib import Path
from datetime import datetime, timezone
from time import perf_counter
from typing import Annotated

import joblib
import pandas as pd

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ConfigDict

from prometheus_client import (
    Counter,
    Histogram,
    Gauge,
    generate_latest,
    CONTENT_TYPE_LATEST
)

from modelo.politica_priorizacion import prioridad_fase3
from app.gobernanza import persistir, instalar_endpoints


# ==========================================================
# 1. CONFIGURACIÓN GENERAL Y RUTAS
# ==========================================================

RUTA_BASE = Path(__file__).resolve().parent.parent

RUTA_MODELO = (
    RUTA_BASE / "modelo"
    / "modelo_clasificacion_fase3.joblib"
)

RUTA_CONFIGURACION = (
    RUTA_BASE / "modelo"
    / "configuracion_modelo.json"
)

RUTA_METRICAS = (
    RUTA_BASE / "modelo"
    / "metricas_finales.json"
)

RUTA_EJEMPLOS = (
    RUTA_BASE / "ejemplos"
    / "ejemplos_api.json"
)

RUTA_HTML = (
    RUTA_BASE / "app"
    / "static" / "index.html"
)

VERSION_API = "2.0.0"


# ==========================================================
# 2. CONFIGURACIÓN DE AUDITORÍA
# ==========================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(message)s"
)

auditoria = logging.getLogger("auditoria_fase3")


def registrar_auditoria(accion, **detalles):

    registro = {
        "fecha_utc": datetime.now(
            timezone.utc
        ).isoformat(),
        "accion": accion,
        **detalles
    }

    persistir(registro)

    auditoria.info(
        json.dumps(
            registro,
            ensure_ascii=False,
            allow_nan=False
        )
    )


# ==========================================================
# 3. CARGA Y VERIFICACIÓN DEL MODELO
# ==========================================================

def leer_json(ruta):

    with open(
        ruta,
        encoding="utf-8"
    ) as archivo:

        return json.load(archivo)


def calcular_sha256(ruta):

    huella = hashlib.sha256()

    with open(ruta, "rb") as archivo:

        for bloque in iter(
            lambda: archivo.read(1024 * 1024),
            b""
        ):

            huella.update(bloque)

    return huella.hexdigest()


configuracion = leer_json(RUTA_CONFIGURACION)

metricas_modelo = leer_json(RUTA_METRICAS)

ejemplos_api = leer_json(RUTA_EJEMPLOS)

VARIABLES = configuracion["variables_entrada"]

CATEGORIAS = configuracion["categorias_evento"]

VERSION_MODELO = configuracion[
    "version_aplicacion_modelo"
]

HASH_MODELO = calcular_sha256(RUTA_MODELO)

# Se comprueba la integridad antes de cargar el modelo.

if HASH_MODELO != configuracion["sha256_modelo"]:

    raise RuntimeError(
        "La huella SHA-256 del modelo no coincide."
    )

# Solo se carga el artefacto local previamente verificado.
modelo = joblib.load(RUTA_MODELO)

if list(modelo.feature_names_in_) != VARIABLES:

    raise RuntimeError(
        "Las variables del modelo no coinciden "
        "con su configuración."
    )

if set(modelo.classes_) != set(CATEGORIAS):

    raise RuntimeError(
        "Las categorías del modelo no coinciden "
        "con su configuración."
    )

registrar_auditoria(
    "modelo_cargado",
    version=VERSION_MODELO,
    experimento=configuracion["experimento"],
    variables=len(VARIABLES),
    sha256=HASH_MODELO
)


# ==========================================================
# 4. INICIALIZACIÓN DE FASTAPI
# ==========================================================

app = FastAPI(
    title=(
        "Sistema inteligente de clasificación "
        "y priorización de eventos"
    ),
    description=(
        "Prototipo académico de ciberseguridad "
        "con inteligencia artificial, MLOps, "
        "monitoreo y supervisión humana."
    ),
    version=VERSION_API
)


# ==========================================================
# 5. MÉTRICAS OPERATIVAS PARA PROMETHEUS
# ==========================================================

SOLICITUDES_HTTP = Counter(
    "abg_http_requests_total",
    "Solicitudes HTTP recibidas",
    ["metodo", "endpoint", "estado"]
)

LATENCIA_HTTP = Histogram(
    "abg_http_request_duration_seconds",
    "Duración de las solicitudes HTTP",
    ["endpoint"]
)

PREDICCIONES = Counter(
    "abg_predictions_total",
    "Predicciones realizadas",
    ["clasificacion", "prioridad"]
)

LATENCIA_INFERENCIA = Histogram(
    "abg_inference_duration_seconds",
    "Tiempo de inferencia del modelo"
)

MODELO_DISPONIBLE = Gauge(
    "abg_model_ready",
    "Disponibilidad del modelo predictivo"
)

MODELO_DISPONIBLE.set(1)


# ==========================================================
# 6. MONITOREO Y TRAZABILIDAD DE SOLICITUDES
# ==========================================================

@app.middleware("http")
async def monitorear_solicitudes(
    request: Request,
    call_next
):

    inicio = perf_counter()

    id_solicitud = str(uuid.uuid4())

    request.state.id_solicitud = id_solicitud

    estado = 500

    try:

        respuesta = await call_next(request)

        estado = respuesta.status_code

        respuesta.headers[
            "X-Request-ID"
        ] = id_solicitud

        return respuesta

    finally:

        ruta = request.scope.get("route")

        endpoint = getattr(
            ruta,
            "path",
            "desconocido"
        )

        duracion = perf_counter() - inicio

        # Se evita contabilizar las consultas del
        # propio sistema de monitoreo.

        if endpoint != "/metrics":

            SOLICITUDES_HTTP.labels(
                metodo=request.method,
                endpoint=endpoint,
                estado=str(estado)
            ).inc()

            LATENCIA_HTTP.labels(
                endpoint=endpoint
            ).observe(duracion)


# ==========================================================
# 7. VALIDACIÓN DE LOS DATOS DE ENTRADA
# ==========================================================

NumeroFinito = Annotated[
    float,
    Field(strict=True, allow_inf_nan=False)
]

IndicadorBinario = Annotated[
    int,
    Field(strict=True, ge=0, le=1)
]

NivelCriticidad = Annotated[
    int,
    Field(strict=True, ge=0, le=2)
]


class Evento(BaseModel):

    model_config = ConfigDict(
        extra="forbid"
    )

    trafico: dict[str, NumeroFinito]

    criticidad_activo: NivelCriticidad

    exposicion_internet: IndicadorBinario

    cuenta_privilegiada: IndicadorBinario


def validar_variables(trafico):

    recibidas = set(trafico)

    esperadas = set(VARIABLES)

    faltantes = sorted(
        esperadas - recibidas
    )

    adicionales = sorted(
        recibidas - esperadas
    )

    if faltantes or adicionales:

        raise HTTPException(
            status_code=422,
            detail={
                "mensaje": (
                    "Las características de tráfico "
                    "no coinciden con el modelo."
                ),
                "variables_faltantes": faltantes,
                "variables_adicionales": adicionales
            }
        )

    if not all(
        math.isfinite(valor)
        for valor in trafico.values()
    ):

        raise HTTPException(
            status_code=422,
            detail="Se detectaron valores no finitos."
        )


# ==========================================================
# 8. ENDPOINTS DE DISPONIBILIDAD
# ==========================================================

@app.get("/health")
def verificar_estado():

    return {
        "estado": "operativo",
        "version_api": VERSION_API
    }


@app.get("/ready")
def verificar_modelo():

    return {
        "estado": "disponible",
        "modelo_cargado": True,
        "integridad_verificada": True,
        "version_modelo": VERSION_MODELO,
        "variables": len(VARIABLES)
    }


# ==========================================================
# 9. INFORMACIÓN Y VERSIONAMIENTO DEL MODELO
# ==========================================================

@app.get("/model-info")
def informacion_modelo():

    return {
        "version_api": VERSION_API,
        "version_modelo": VERSION_MODELO,
        "algoritmo": configuracion["modelo"],
        "experimento": configuracion["experimento"],
        "configuracion": configuracion["configuracion"],
        "dataset": configuracion["dataset"],
        "numero_variables": len(VARIABLES),
        "variables_entrada": VARIABLES,
        "categorias": CATEGORIAS,
        "sha256": HASH_MODELO,
        "version_mlflow": configuracion[
            "mlflow"
        ]["version_modelo"],
        "metricas": metricas_modelo,
        "limitaciones": configuracion["limitaciones"],
        "supervision_humana": "requerida"
    }


# ==========================================================
# 10. CLASIFICACIÓN Y PRIORIZACIÓN PREDICTIVA
# ==========================================================

@app.post("/predict")
def predecir_evento(
    evento: Evento,
    request: Request
):

    validar_variables(evento.trafico)

    # Se respeta el orden original de las variables
    # utilizado durante el entrenamiento.

    datos = pd.DataFrame(
        [evento.trafico],
        columns=VARIABLES
    )

    inicio = perf_counter()

    try:

        categoria = str(
            modelo.predict(datos)[0]
        )

        probabilidades = modelo.predict_proba(
            datos
        )[0]

        distribucion = {
            str(clase): float(probabilidad)
            for clase, probabilidad in zip(
                modelo.classes_,
                probabilidades
            )
        }

    except Exception as error:

        registrar_auditoria(
            "error_inferencia",
            id_solicitud=request.state.id_solicitud,
            tipo_error=type(error).__name__
        )

        raise HTTPException(
            status_code=500,
            detail="No fue posible realizar la inferencia."
        ) from error

    duracion = perf_counter() - inicio

    LATENCIA_INFERENCIA.observe(duracion)

    clasificacion = (
        "Benigno"
        if categoria == "Benign"
        else "Malicioso"
    )

    prioridad = prioridad_fase3(
        categoria,
        evento.criticidad_activo,
        evento.exposicion_internet,
        evento.cuenta_privilegiada
    )

    puntuacion_modelo = distribucion[categoria]

    probabilidad_malicioso = (
        1.0 - distribucion.get("Benign", 0.0)
    )

    advertencias = [
        "La predicción requiere validación humana."
    ]

    if categoria in (
        "FTP-BruteForce",
        "DoS attacks-SlowHTTPTest"
    ):

        advertencias.append(
            "El modelo presenta limitaciones para "
            "distinguir FTP-BruteForce de SlowHTTPTest."
        )

    PREDICCIONES.labels(
        clasificacion=clasificacion,
        prioridad=prioridad
    ).inc()

    registrar_auditoria(
        "prediccion_realizada",
        id_solicitud=request.state.id_solicitud,
        version_modelo=VERSION_MODELO,
        sha256_modelo=HASH_MODELO,
        categoria_predicha=categoria,
        clasificacion_binaria=clasificacion,
        prioridad_sugerida=prioridad,
        criticidad_activo=evento.criticidad_activo,
        exposicion_internet=evento.exposicion_internet,
        cuenta_privilegiada=evento.cuenta_privilegiada,
        puntuacion_modelo=round(
            puntuacion_modelo, 6
        ),
        latencia_ms=round(
            duracion * 1000, 4
        ),
        supervision_humana="requerida"
    )

    return {
        "id_solicitud": request.state.id_solicitud,
        "fecha_utc": datetime.now(
            timezone.utc
        ).isoformat(),
        "categoria_predicha": categoria,
        "clasificacion_binaria": clasificacion,
        "prioridad_sugerida": prioridad,
        "puntuacion_modelo": round(
            puntuacion_modelo, 6
        ),
        "probabilidad_malicioso": round(
            probabilidad_malicioso, 6
        ),
        "probabilidades_por_categoria": {
            clase: round(valor, 6)
            for clase, valor in distribucion.items()
        },
        "puntuacion_contextual": (
            evento.criticidad_activo
            + evento.exposicion_internet
            + evento.cuenta_privilegiada
        ),
        "modelo": configuracion["modelo"],
        "version_modelo": VERSION_MODELO,
        "latencia_inferencia_ms": round(
            duracion * 1000, 4
        ),
        "supervision_humana": "requerida",
        "advertencias": advertencias
    }


# ==========================================================
# 11. EJEMPLOS PARA PRUEBAS Y DEMOSTRACIONES
# ==========================================================

@app.get("/examples")
def obtener_ejemplos():

    return {
        "total": len(ejemplos_api),
        "ejemplos": ejemplos_api
    }


# ==========================================================
# 12. ENDPOINT DE MONITOREO PROMETHEUS
# ==========================================================

@app.get("/metrics", include_in_schema=False)
def obtener_metricas():

    return Response(
        content=generate_latest(),
        headers={
            "Content-Type": CONTENT_TYPE_LATEST
        }
    )


# ==========================================================
# 13. INTERFAZ GRÁFICA
# ==========================================================

@app.get("/", include_in_schema=False)
def mostrar_interfaz():

    return FileResponse(
        RUTA_HTML,
        media_type="text/html"
    )


instalar_endpoints(app)
