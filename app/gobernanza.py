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
