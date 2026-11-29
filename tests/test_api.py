
# FASE III - Pruebas automatizadas de la aplicación.
# Gestión de Proyectos de Inteligencia Artificial.

import json
import hashlib
import math

from copy import deepcopy
from pathlib import Path
from itertools import product

import pytest

from fastapi.testclient import TestClient

from app.main import app
from modelo.politica_priorizacion import prioridad_fase3


# ==========================================================
# 1. CONFIGURACIÓN DEL ENTORNO DE PRUEBAS
# ==========================================================

RUTA_BASE = Path(__file__).resolve().parent.parent

RUTA_MODELO = (
    RUTA_BASE / "modelo"
    / "modelo_clasificacion_fase3.joblib"
)

with open(
    RUTA_BASE / "modelo" / "configuracion_modelo.json",
    encoding="utf-8"
) as archivo:

    configuracion = json.load(archivo)

with open(
    RUTA_BASE / "ejemplos" / "ejemplos_api.json",
    encoding="utf-8"
) as archivo:

    ejemplos = json.load(archivo)

VARIABLES = configuracion["variables_entrada"]
CATEGORIAS = configuracion["categorias_evento"]

cliente = TestClient(app)


@pytest.fixture
def evento_valido():

    return deepcopy(
        ejemplos[0]["entrada_propuesta"]
    )


# ==========================================================
# 2. DISPONIBILIDAD DE LA APLICACIÓN
# ==========================================================

def test_health():

    respuesta = cliente.get("/health")

    assert respuesta.status_code == 200
    assert respuesta.json()["estado"] == "operativo"
    assert respuesta.json()["version_api"] == "2.0.0"


def test_ready():

    respuesta = cliente.get("/ready")

    assert respuesta.status_code == 200

    datos = respuesta.json()

    assert datos["modelo_cargado"] is True
    assert datos["integridad_verificada"] is True
    assert datos["version_modelo"] == "2.0.0"
    assert datos["variables"] == 77


def test_frontend():

    respuesta = cliente.get("/")

    assert respuesta.status_code == 200
    assert "text/html" in respuesta.headers["content-type"]
    assert "Cybersecurity Intelligence" in respuesta.text


def test_documentacion_swagger():

    respuesta = cliente.get("/docs")

    assert respuesta.status_code == 200


def test_esquema_openapi():

    respuesta = cliente.get("/openapi.json")

    assert respuesta.status_code == 200
    assert "/predict" in respuesta.json()["paths"]


# ==========================================================
# 3. INTEGRIDAD Y VERSIONAMIENTO DEL MODELO
# ==========================================================

def test_integridad_sha256():

    huella = hashlib.sha256(
        RUTA_MODELO.read_bytes()
    ).hexdigest()

    assert huella == configuracion["sha256_modelo"]


def test_informacion_modelo():

    respuesta = cliente.get("/model-info")

    assert respuesta.status_code == 200

    datos = respuesta.json()

    assert datos["numero_variables"] == 77
    assert len(datos["categorias"]) == 7
    assert datos["version_modelo"] == "2.0.0"
    assert datos["variables_entrada"] == VARIABLES
    assert datos["sha256"] == configuracion["sha256_modelo"]
    assert datos["supervision_humana"] == "requerida"


def test_exclusion_variables_no_predictoras():

    assert "Label" not in VARIABLES
    assert "Timestamp" not in VARIABLES
    assert "Dst Port" not in VARIABLES

    assert len(set(VARIABLES)) == 77


def test_ejemplos_disponibles():

    respuesta = cliente.get("/examples")

    assert respuesta.status_code == 200
    assert respuesta.json()["total"] == 7
    assert respuesta.json()["ejemplos"] == ejemplos


# ==========================================================
# 4. REPRODUCIBILIDAD DE LAS PREDICCIONES
# ==========================================================

@pytest.mark.parametrize(
    "ejemplo",
    ejemplos,
    ids=[e["categoria_real"] for e in ejemplos]
)
def test_predicciones_reproducibles(ejemplo):

    respuesta = cliente.post(
        "/predict",
        json=ejemplo["entrada_propuesta"]
    )

    assert respuesta.status_code == 200

    datos = respuesta.json()
    esperado = ejemplo["resultado_esperado"]

    assert (
        datos["categoria_predicha"]
        == esperado["categoria_predicha"]
    )

    assert (
        datos["clasificacion_binaria"]
        == esperado["clasificacion_binaria"]
    )

    assert (
        datos["prioridad_sugerida"]
        == esperado["prioridad_sugerida"]
    )

    assert datos["version_modelo"] == "2.0.0"
    assert datos["supervision_humana"] == "requerida"

    probabilidades = datos["probabilidades_por_categoria"]

    assert set(probabilidades) == set(CATEGORIAS)

    assert all(
        0 <= valor <= 1
        for valor in probabilidades.values()
    )

    assert math.isclose(
        sum(probabilidades.values()),
        1.0,
        abs_tol=0.00001
    )

    assert datos["latencia_inferencia_ms"] >= 0

    assert (
        respuesta.headers["X-Request-ID"]
        == datos["id_solicitud"]
    )


# ==========================================================
# 5. VALIDACIÓN DE LA POLÍTICA DE PRIORIZACIÓN
# ==========================================================

# Se construyen las 84 combinaciones posibles:
# 7 categorías x 3 criticidades x 2 exposiciones
# x 2 condiciones de privilegio.

ESCENARIOS = list(
    product(
        CATEGORIAS,
        [0, 1, 2],
        [0, 1],
        [0, 1]
    )
)

# Tabla independiente de resultados esperados
# según la puntuación contextual.

PRIORIDADES_BENIGNAS = {
    0: "Baja",
    1: "Baja",
    2: "Media",
    3: "Media",
    4: "Media"
}

PRIORIDADES_MALICIOSAS = {
    0: "Media",
    1: "Media",
    2: "Alta",
    3: "Crítica",
    4: "Crítica"
}


@pytest.mark.parametrize(
    "categoria,criticidad,internet,privilegio",
    ESCENARIOS
)
def test_politica_priorizacion(
    categoria,
    criticidad,
    internet,
    privilegio
):

    contexto = criticidad + internet + privilegio

    tabla = (
        PRIORIDADES_BENIGNAS
        if categoria == "Benign"
        else PRIORIDADES_MALICIOSAS
    )

    esperado = tabla[contexto]

    obtenido = prioridad_fase3(
        categoria,
        criticidad,
        internet,
        privilegio
    )

    assert obtenido == esperado


@pytest.mark.parametrize(
    "argumentos",
    [
        ("Desconocido", 0, 0, 0),
        ("Benign", -1, 0, 0),
        ("Benign", 3, 0, 0),
        ("Benign", 0, 2, 0),
        ("Benign", 0, 0, 2)
    ]
)
def test_politica_rechaza_contexto_invalido(argumentos):

    with pytest.raises(ValueError):

        prioridad_fase3(*argumentos)


# ==========================================================
# 6. VALIDACIÓN DE ENTRADAS INCORRECTAS
# ==========================================================

def test_variable_faltante(evento_valido):

    evento_valido["trafico"].pop(VARIABLES[0])

    respuesta = cliente.post(
        "/predict",
        json=evento_valido
    )

    assert respuesta.status_code == 422


def test_variable_adicional(evento_valido):

    evento_valido["trafico"]["Variable_Desconocida"] = 1

    respuesta = cliente.post(
        "/predict",
        json=evento_valido
    )

    assert respuesta.status_code == 422


def test_etiqueta_real_no_permitida(evento_valido):

    evento_valido["trafico"]["Label"] = "Benign"

    respuesta = cliente.post(
        "/predict",
        json=evento_valido
    )

    assert respuesta.status_code == 422


@pytest.mark.parametrize(
    "valor",
    [None, "texto", "123", True, [], {}]
)
def test_predictor_invalido(evento_valido, valor):

    evento_valido["trafico"][VARIABLES[0]] = valor

    respuesta = cliente.post(
        "/predict",
        json=evento_valido
    )

    assert respuesta.status_code == 422


@pytest.mark.parametrize(
    "campo,valor",
    [
        ("criticidad_activo", -1),
        ("criticidad_activo", 3),
        ("criticidad_activo", "Alta"),
        ("criticidad_activo", True),
        ("exposicion_internet", -1),
        ("exposicion_internet", 2),
        ("cuenta_privilegiada", -1),
        ("cuenta_privilegiada", 2)
    ]
)
def test_contexto_invalido(evento_valido, campo, valor):

    evento_valido[campo] = valor

    respuesta = cliente.post(
        "/predict",
        json=evento_valido
    )

    assert respuesta.status_code == 422


def test_evento_vacio():

    respuesta = cliente.post(
        "/predict",
        json={}
    )

    assert respuesta.status_code == 422


def test_campo_adicional(evento_valido):

    evento_valido["campo_desconocido"] = 1

    respuesta = cliente.post(
        "/predict",
        json=evento_valido
    )

    assert respuesta.status_code == 422


def test_trafico_vacio(evento_valido):

    evento_valido["trafico"] = {}

    respuesta = cliente.post(
        "/predict",
        json=evento_valido
    )

    assert respuesta.status_code == 422


# ==========================================================
# 7. MONITOREO Y AUDITORÍA
# ==========================================================

def test_endpoint_metricas():

    respuesta = cliente.get("/metrics")

    assert respuesta.status_code == 200

    assert "abg_http_requests_total" in respuesta.text

    assert (
        "abg_inference_duration_seconds"
        in respuesta.text
    )

    assert "abg_model_ready 1.0" in respuesta.text


def obtener_contador_inferencia():

    respuesta = cliente.get("/metrics")

    assert respuesta.status_code == 200

    for linea in respuesta.text.splitlines():

        if linea.startswith(
            "abg_inference_duration_seconds_count "
        ):

            return float(linea.split()[-1])

    pytest.fail("No se encontró el contador de inferencia.")


def test_incremento_metricas(evento_valido):

    antes = obtener_contador_inferencia()

    respuesta = cliente.post(
        "/predict",
        json=evento_valido
    )

    assert respuesta.status_code == 200

    despues = obtener_contador_inferencia()

    assert despues == antes + 1


def test_identificadores_unicos(evento_valido):

    primera = cliente.post(
        "/predict",
        json=evento_valido
    )

    segunda = cliente.post(
        "/predict",
        json=evento_valido
    )

    assert primera.status_code == 200
    assert segunda.status_code == 200

    assert (
        primera.json()["id_solicitud"]
        != segunda.json()["id_solicitud"]
    )


def test_registro_auditoria(evento_valido, caplog):

    with caplog.at_level(
        "INFO",
        logger="auditoria_fase3"
    ):

        respuesta = cliente.post(
            "/predict",
            json=evento_valido
        )

    assert respuesta.status_code == 200

    datos = respuesta.json()

    registros = []

    for registro in caplog.records:

        if registro.name == "auditoria_fase3":

            registros.append(
                json.loads(registro.getMessage())
            )

    coincidencias = [
        registro
        for registro in registros
        if (
            registro.get("accion")
            == "prediccion_realizada"
            and registro.get("id_solicitud")
            == datos["id_solicitud"]
        )
    ]

    assert len(coincidencias) == 1

    auditoria = coincidencias[0]

    assert auditoria["version_modelo"] == "2.0.0"

    assert (
        auditoria["sha256_modelo"]
        == configuracion["sha256_modelo"]
    )

    assert (
        auditoria["prioridad_sugerida"]
        == datos["prioridad_sugerida"]
    )

    assert auditoria["supervision_humana"] == "requerida"

    # Se evita almacenar el tráfico original en auditoría.
    assert "trafico" not in auditoria


# ==========================================================
# 8. LIMITACIONES CONOCIDAS DEL MODELO
# ==========================================================

def test_limitacion_ftp_bruteforce():

    ejemplo = next(
        e for e in ejemplos
        if e["categoria_real"] == "FTP-BruteForce"
    )

    respuesta = cliente.post(
        "/predict",
        json=ejemplo["entrada_propuesta"]
    )

    assert respuesta.status_code == 200

    datos = respuesta.json()

    # Se verifica el comportamiento conocido del modelo
    # 2.0.0, sin confundirlo con una clasificación correcta.

    assert (
        datos["categoria_predicha"]
        == "DoS attacks-SlowHTTPTest"
    )

    assert datos["clasificacion_binaria"] == "Malicioso"

    assert datos["prioridad_sugerida"] == "Crítica"

    assert any(
        "FTP-BruteForce" in aviso
        for aviso in datos["advertencias"]
    )

    assert datos["supervision_humana"] == "requerida"
