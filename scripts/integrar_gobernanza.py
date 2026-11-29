
# FASE III - Integracion de gobernanza y monitoreo.
# Gestion de Proyectos de Inteligencia Artificial.

import csv
import json
import py_compile

from collections import Counter
from pathlib import Path
from textwrap import dedent

BASE = Path(__file__).resolve().parent.parent


def guardar(ruta, contenido):
    archivo = BASE / ruta
    archivo.parent.mkdir(parents=True, exist_ok=True)
    archivo.write_text(
        dedent(contenido).strip() + "\n",
        encoding="utf-8"
    )
    print("Actualizado:", ruta)


# ==========================================================
# 1. REFERENCIA EXPERIMENTAL PARA DETECCION DE DERIVA
# ==========================================================

origen = (
    BASE.parent / "Exportacion_Colab"
    / "resultados" / "predicciones_prueba.csv"
)

with origen.open(encoding="utf-8-sig") as archivo:
    conteos = Counter(
        fila["Prediccion"]
        for fila in csv.DictReader(archivo)
    )

total = sum(conteos.values())

assert total == 17389
assert len(conteos) == 7

referencia = {
    "origen": "Conjunto experimental de prueba",
    "version_modelo": "2.0.0",
    "registros": total,
    "conteos": dict(conteos),
    "distribucion": {
        categoria: cantidad / total
        for categoria, cantidad in conteos.items()
    },
    "minimo_observaciones": 100,
    "ventana_observaciones": 1000,
    "umbral_advertencia": 0.10,
    "umbral_alerta": 0.25
}

guardar(
    "modelo/referencia_deriva.json",
    json.dumps(referencia, indent=4)
)


# ==========================================================
# 2. MODULO DE GOBERNANZA
# ==========================================================

guardar("app/gobernanza.py", '''
import json
import math
import os
import sqlite3

from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, Field, ConfigDict
from prometheus_client import Gauge

BASE = Path(__file__).resolve().parent.parent

REFERENCIA = json.loads(
    (BASE / "modelo/referencia_deriva.json")
    .read_text(encoding="utf-8")
)

DERIVA_PSI = Gauge(
    "abg_prediction_drift_psi",
    "Indice PSI de deriva de predicciones"
)

DERIVA_DISPONIBLE = Gauge(
    "abg_prediction_drift_available",
    "Disponibilidad del calculo PSI"
)

AUDITORIAS = Gauge(
    "abg_audit_records",
    "Registros persistentes de auditoria"
)

REVISIONES = Gauge(
    "abg_human_reviews",
    "Decisiones humanas registradas",
    ["decision"]
)


@contextmanager
def conexion():

    ruta = Path(os.environ.get(
        "ABG_DB_PATH",
        str(BASE / "data/auditoria.db")
    ))

    ruta.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    db = sqlite3.connect(
        ruta,
        timeout=15
    )

    db.row_factory = sqlite3.Row

    try:

        db.execute("PRAGMA foreign_keys=ON")

        db.execute("""
            CREATE TABLE IF NOT EXISTS auditoria (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fecha TEXT NOT NULL,
                accion TEXT NOT NULL,
                solicitud TEXT,
                categoria TEXT,
                version TEXT,
                huella TEXT,
                contenido TEXT NOT NULL
            )
        """)

        db.execute("""
            CREATE TABLE IF NOT EXISTS decisiones (
                solicitud TEXT PRIMARY KEY,
                fecha TEXT NOT NULL,
                analista TEXT NOT NULL,
                decision TEXT NOT NULL,
                prioridad_original TEXT NOT NULL,
                prioridad_final TEXT NOT NULL,
                motivo TEXT NOT NULL
            )
        """)

        db.execute("""
            CREATE INDEX IF NOT EXISTS idx_auditoria_solicitud
            ON auditoria(solicitud, accion)
        """)

        yield db

        db.commit()

    except Exception:

        db.rollback()

        raise

    finally:

        db.close()


def persistir(registro):

    with conexion() as db:

        db.execute(
            """INSERT INTO auditoria
               (fecha, accion, solicitud, categoria,
                version, huella, contenido)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                registro["fecha_utc"],
                registro["accion"],
                registro.get("id_solicitud"),
                registro.get("categoria_predicha"),
                registro.get("version_modelo"),
                registro.get("sha256_modelo"),
                json.dumps(
                    registro,
                    ensure_ascii=False,
                    allow_nan=False
                )
            )
        )

    actualizar_metricas()


def calcular_deriva(db):

    filas = db.execute(
        """SELECT categoria FROM auditoria
           WHERE accion = 'prediccion_realizada'
             AND version = ?
           ORDER BY id DESC LIMIT ?""",
        (
            REFERENCIA["version_modelo"],
            REFERENCIA["ventana_observaciones"]
        )
    ).fetchall()

    n = len(filas)

    conteos = Counter(
        f["categoria"] for f in filas
    )

    resultado = {
        "observaciones": n,
        "referencia": REFERENCIA["registros"],
        "disponible": False,
        "psi": None,
        "estado": "datos_insuficientes",
        "alcance": "Deriva de categorias predichas"
    }

    if n < REFERENCIA["minimo_observaciones"]:

        return resultado

    psi = 0.0

    epsilon = 0.000001

    categorias = sorted(
        set(REFERENCIA["distribucion"])
        | set(conteos)
    )

    referencia_suavizada = {
        categoria: max(
            REFERENCIA["distribucion"].get(
                categoria, 0.0
            ),
            epsilon
        )
        for categoria in categorias
    }

    observada_suavizada = {
        categoria: max(
            conteos.get(categoria, 0) / n,
            epsilon
        )
        for categoria in categorias
    }

    suma_referencia = sum(
        referencia_suavizada.values()
    )

    suma_observada = sum(
        observada_suavizada.values()
    )

    for categoria in categorias:

        p = (
            referencia_suavizada[categoria]
            / suma_referencia
        )

        q = (
            observada_suavizada[categoria]
            / suma_observada
        )

        psi += (q - p) * math.log(q / p)

    estado = (
        "alerta"
        if psi >= REFERENCIA["umbral_alerta"]
        else "advertencia"
        if psi >= REFERENCIA["umbral_advertencia"]
        else "estable"
    )

    resultado.update({
        "disponible": True,
        "psi": round(psi, 6),
        "estado": estado,
        "distribucion_observada": {
            categoria: conteos.get(categoria, 0) / n
            for categoria in categorias
        }
    })

    return resultado


def actualizar_metricas():

    with conexion() as db:

        total = db.execute(
            "SELECT COUNT(*) FROM auditoria"
        ).fetchone()[0]

        AUDITORIAS.set(total)

        for decision in ("aceptada", "corregida"):

            cantidad = db.execute(
                """SELECT COUNT(*) FROM decisiones
                   WHERE decision = ?""",
                (decision,)
            ).fetchone()[0]

            REVISIONES.labels(
                decision=decision
            ).set(cantidad)

        deriva = calcular_deriva(db)

        DERIVA_DISPONIBLE.set(
            int(deriva["disponible"])
        )

        DERIVA_PSI.set(
            deriva["psi"]
            if deriva["disponible"]
            else float("nan")
        )


class DecisionHumana(BaseModel):

    model_config = ConfigDict(extra="forbid")

    id_solicitud: UUID

    analista: str = Field(
        min_length=1,
        max_length=80
    )

    decision: Literal[
        "aceptada",
        "corregida"
    ]

    prioridad_final: Literal[
        "Baja",
        "Media",
        "Alta",
        "Crítica"
    ]

    motivo: str = Field(
        min_length=5,
        max_length=500
    )


def instalar_endpoints(app):

    @app.get("/audit")
    def consultar_auditoria(
        limite: int = 20
    ):

        if not 1 <= limite <= 100:

            raise HTTPException(
                422,
                "Limite permitido: 1 a 100"
            )

        with conexion() as db:

            filas = db.execute(
                """SELECT contenido FROM auditoria
                   ORDER BY id DESC LIMIT ?""",
                (limite,)
            ).fetchall()

        return {
            "registros": [
                json.loads(f["contenido"])
                for f in filas
            ]
        }

    @app.post("/review", status_code=201)
    def registrar_decision(
        revision: DecisionHumana
    ):

        solicitud = str(
            revision.id_solicitud
        )

        with conexion() as db:

            db.execute("BEGIN IMMEDIATE")

            fila = db.execute(
                """SELECT contenido FROM auditoria
                   WHERE solicitud = ?
                   AND accion = 'prediccion_realizada'
                   ORDER BY id DESC LIMIT 1""",
                (solicitud,)
            ).fetchone()

            if fila is None:

                raise HTTPException(
                    404,
                    "Prediccion no encontrada"
                )

            previa = db.execute(
                """SELECT solicitud FROM decisiones
                   WHERE solicitud = ?""",
                (solicitud,)
            ).fetchone()

            if previa:

                raise HTTPException(
                    409,
                    "Prediccion ya revisada"
                )

            original = json.loads(
                fila["contenido"]
            )["prioridad_sugerida"]

            coincide = (
                revision.prioridad_final == original
            )

            if coincide != (
                revision.decision == "aceptada"
            ):

                raise HTTPException(
                    422,
                    "Decision y prioridad inconsistentes"
                )

            fecha = datetime.now(
                timezone.utc
            ).isoformat()

            db.execute(
                """INSERT INTO decisiones
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    solicitud,
                    fecha,
                    revision.analista,
                    revision.decision,
                    original,
                    revision.prioridad_final,
                    revision.motivo
                )
            )

        actualizar_metricas()

        return {
            "estado": "registrada",
            "id_solicitud": solicitud,
            "prioridad_original": original,
            "prioridad_final": revision.prioridad_final,
            "decision": revision.decision
        }

    @app.get("/reviews")
    def consultar_decisiones():

        with conexion() as db:

            filas = db.execute(
                """SELECT * FROM decisiones
                   ORDER BY fecha DESC LIMIT 100"""
            ).fetchall()

        return {
            "decisiones": [
                dict(f) for f in filas
            ]
        }

    @app.get("/drift")
    def consultar_deriva():

        with conexion() as db:

            return calcular_deriva(db)
''')


# ==========================================================
# 3. INTEGRACION CON EL BACKEND EXISTENTE
# ==========================================================

ruta = BASE / "app/main.py"

codigo = ruta.read_text(
    encoding="utf-8-sig"
)

if "from app.gobernanza import" not in codigo:

    ancla = (
        "from modelo.politica_priorizacion "
        "import prioridad_fase3"
    )

    assert ancla in codigo

    codigo = codigo.replace(
        ancla,
        ancla + "\nfrom app.gobernanza import "
        "persistir, instalar_endpoints",
        1
    )

    ancla = "    auditoria.info("

    assert codigo.count(ancla) == 1

    codigo = codigo.replace(
        ancla,
        "    persistir(registro)\n\n" + ancla,
        1
    )

    codigo += "\n\ninstalar_endpoints(app)\n"

    guardar(
        "app/main.py",
        codigo
    )


# ==========================================================
# 4. PERSISTENCIA EN DOCKER
# ==========================================================

ruta = BASE / "Dockerfile"

codigo = ruta.read_text(
    encoding="utf-8-sig"
)

if "ABG_DB_PATH" not in codigo:

    ancla = "USER 10001:10001"

    assert ancla in codigo

    codigo = codigo.replace(
        ancla,
        """COPY modelo/referencia_deriva.json ./modelo/

RUN mkdir -p /app/data && chown 10001:10001 /app/data

ENV ABG_DB_PATH=/app/data/auditoria.db

USER 10001:10001""",
        1
    )

    guardar(
        "Dockerfile",
        codigo
    )


ruta = BASE / "compose.yaml"

codigo = ruta.read_text(
    encoding="utf-8-sig"
)

if "auditoria_data:" not in codigo:

    ancla = "  prometheus:"

    assert ancla in codigo

    codigo = codigo.replace(
        ancla,
        """    volumes:
      - auditoria_data:/app/data

  prometheus:""",
        1
    )

    codigo = (
        codigo.rstrip()
        + "\n  auditoria_data:\n"
    )

    guardar(
        "compose.yaml",
        codigo
    )


# ==========================================================
# 5. AISLAMIENTO DE LA BASE DE DATOS DE PRUEBAS
# ==========================================================

guardar("tests/conftest.py", '''
import os
import tempfile

from pathlib import Path

ENTORNO_ORIGINAL = os.environ.get("ABG_DB_PATH")

DIRECTORIO_PRUEBAS = tempfile.TemporaryDirectory(
    prefix="abg_pytest_"
)

os.environ["ABG_DB_PATH"] = str(
    Path(DIRECTORIO_PRUEBAS.name)
    / "auditoria_pruebas.db"
)


def pytest_sessionfinish(session, exitstatus):

    if ENTORNO_ORIGINAL is None:

        os.environ.pop("ABG_DB_PATH", None)

    else:

        os.environ["ABG_DB_PATH"] = ENTORNO_ORIGINAL

    DIRECTORIO_PRUEBAS.cleanup()
''')


# ==========================================================
# 6. PRUEBAS AUTOMATIZADAS COMPLEMENTARIAS
# ==========================================================

guardar("tests/test_gobernanza.py", '''
import json

import pytest

from pathlib import Path
from fastapi.testclient import TestClient

from app.main import app
from app.gobernanza import conexion, persistir

BASE = Path(__file__).resolve().parent.parent

EJEMPLOS = json.loads(
    (BASE / "ejemplos/ejemplos_api.json")
    .read_text(encoding="utf-8")
)

cliente = TestClient(app)


@pytest.fixture(autouse=True)
def aislar_bd(tmp_path, monkeypatch):

    monkeypatch.setenv(
        "ABG_DB_PATH",
        str(tmp_path / "auditoria.db")
    )


def predecir():

    r = cliente.post(
        "/predict",
        json=EJEMPLOS[0]["entrada_propuesta"]
    )

    assert r.status_code == 200

    return r.json()


def revision(datos, corregir=False):

    original = datos["prioridad_sugerida"]

    final = (
        "Alta" if original != "Alta" else "Baja"
    ) if corregir else original

    return {
        "id_solicitud": datos["id_solicitud"],
        "analista": "analista_demo",
        "decision": (
            "corregida" if corregir else "aceptada"
        ),
        "prioridad_final": final,
        "motivo": "Validacion academica"
    }


def test_auditoria_persistente():

    datos = predecir()

    r = cliente.get("/audit")

    assert r.status_code == 200

    registros = r.json()["registros"]

    assert any(
        x.get("id_solicitud")
        == datos["id_solicitud"]
        for x in registros
    )

    assert all(
        "trafico" not in x
        for x in registros
    )


@pytest.mark.parametrize("limite", [0, 101])
def test_limite_auditoria(limite):

    assert cliente.get(
        f"/audit?limite={limite}"
    ).status_code == 422


@pytest.mark.parametrize("corregir", [False, True])
def test_decision_humana(corregir):

    datos = predecir()

    cuerpo = revision(datos, corregir)

    r = cliente.post(
        "/review",
        json=cuerpo
    )

    assert r.status_code == 201

    assert (
        r.json()["decision"]
        == cuerpo["decision"]
    )

    r = cliente.get("/reviews")

    assert len(
        r.json()["decisiones"]
    ) == 1


def test_revision_duplicada():

    cuerpo = revision(predecir())

    assert cliente.post(
        "/review",
        json=cuerpo
    ).status_code == 201

    assert cliente.post(
        "/review",
        json=cuerpo
    ).status_code == 409


def test_revision_inexistente():

    cuerpo = revision(predecir())

    cuerpo["id_solicitud"] = (
        "00000000-0000-0000-0000-000000000000"
    )

    assert cliente.post(
        "/review",
        json=cuerpo
    ).status_code == 404


def test_revision_inconsistente():

    cuerpo = revision(predecir())

    cuerpo["decision"] = "corregida"

    assert cliente.post(
        "/review",
        json=cuerpo
    ).status_code == 422


def test_deriva_datos_insuficientes():

    predecir()

    r = cliente.get("/drift").json()

    assert r["disponible"] is False

    assert r["psi"] is None


def test_deriva_detectada():

    with conexion() as db:

        db.executemany(
            """INSERT INTO auditoria
               (fecha, accion, categoria,
                version, contenido)
               VALUES (?, ?, ?, ?, ?)""",
            [
                (
                    "2026-01-01",
                    "prediccion_realizada",
                    "Benign",
                    "2.0.0",
                    "{}"
                )
                for _ in range(100)
            ]
        )

    r = cliente.get("/drift").json()

    assert r["disponible"] is True

    assert r["psi"] >= 0.25

    assert r["estado"] == "alerta"


def test_metricas_gobernanza():

    predecir()

    r = cliente.get("/metrics")

    assert "abg_audit_records" in r.text

    assert "abg_human_reviews" in r.text

    assert "abg_prediction_drift_psi" in r.text

    assert "abg_prediction_drift_available" in r.text


def test_persistencia_directa():

    persistir({
        "fecha_utc": "2026-01-01",
        "accion": "prueba"
    })

    with conexion() as db:

        assert db.execute(
            "SELECT COUNT(*) FROM auditoria"
        ).fetchone()[0] == 1
''')


# ==========================================================
# 7. VERIFICACION DE SINTAXIS
# ==========================================================

for archivo in [
    "app/main.py",
    "app/gobernanza.py",
    "tests/conftest.py",
    "tests/test_gobernanza.py"
]:

    py_compile.compile(
        str(BASE / archivo),
        doraise=True
    )

print("\n" + "=" * 65)
print("FASE III - INTEGRACION DE GOBERNANZA")
print("=" * 65)

print("Referencia experimental:", total)
print("Categorias:", len(conteos))
print("Auditoria persistente: IMPLEMENTADA")
print("Supervision humana: IMPLEMENTADA")
print("Deriva de predicciones: IMPLEMENTADA")
print("Aislamiento de pruebas: IMPLEMENTADO")
print("Sintaxis Python: CORRECTA")

print("\nEstado: pendiente de pruebas funcionales.")