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
