# FASE III - Restauración local de MLflow.
# Gestión de Proyectos de Inteligencia Artificial.

import json
import sqlite3

from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import unquote

# ==========================================================
# 1. CONFIGURACIÓN DE RUTAS
# ==========================================================

RUTA_BASE = Path(__file__).resolve().parent.parent

RUTA_RESTAURACION = (
    RUTA_BASE.parent / "Restauracion_MLflow"
)

RUTA_BD = RUTA_RESTAURACION / "mlflow.db"

RUTA_ARTEFACTOS = RUTA_RESTAURACION / "artifacts"

RUTA_RESPALDO = (
    RUTA_RESTAURACION / "mlflow_original.db"
)

RUTA_RESUMEN = (
    RUTA_RESTAURACION / "resumen_restauracion.json"
)

print("=" * 65)
print("FASE III - Restauración local de MLflow")
print("=" * 65)

assert RUTA_BD.is_file(), "Base de datos no encontrada."

assert RUTA_ARTEFACTOS.is_dir(), (
    "Directorio de artefactos no encontrado."
)

# ==========================================================
# 2. RESPALDO DE LA BASE DE DATOS ORIGINAL
# ==========================================================

if not RUTA_RESPALDO.exists():

    with sqlite3.connect(RUTA_BD) as origen:

        with sqlite3.connect(RUTA_RESPALDO) as destino:

            origen.backup(destino)

    print("\nRespaldo original generado.")

else:

    print("\nRespaldo original existente: CONSERVADO")

# ==========================================================
# 3. CONEXIÓN Y VALIDACIÓN INICIAL
# ==========================================================

conexion = sqlite3.connect(RUTA_BD)

try:

    integridad = conexion.execute(
        "PRAGMA integrity_check"
    ).fetchone()[0]

    assert integridad == "ok"

    total_runs = conexion.execute(
        "SELECT COUNT(*) FROM runs"
    ).fetchone()[0]

    assert total_runs == 18

    print("Integridad inicial: CORRECTA")
    print("Ejecuciones originales:", total_runs)

    # ======================================================
    # 4. ADAPTACIÓN DE RUTAS DE EXPERIMENTOS
    # ======================================================

    experimentos = conexion.execute(
        "SELECT experiment_id, name FROM experiments"
    ).fetchall()

    conexion.execute("BEGIN")

    for experiment_id, nombre in experimentos:

        if experiment_id == 0:

            destino = (
                RUTA_RESTAURACION / "default"
            )

            destino.mkdir(exist_ok=True)

        else:

            destino = RUTA_ARTEFACTOS

        conexion.execute(
            """
            UPDATE experiments
            SET artifact_location = ?
            WHERE experiment_id = ?
            """,
            (
                destino.resolve().as_uri(),
                experiment_id
            )
        )

        print(f"Experimento actualizado: {nombre}")

    # ======================================================
    # 5. ADAPTACIÓN DE RUTAS DE EJECUCIONES
    # ======================================================

    runs = conexion.execute(
        "SELECT run_uuid FROM runs"
    ).fetchall()

    runs_actualizados = 0

    for (run_id,) in runs:

        destino = (
            RUTA_ARTEFACTOS
            / run_id
            / "artifacts"
        )

        assert destino.is_dir(), (
            f"Artefactos no encontrados: {run_id}"
        )

        assert (
            destino / "modelo" / "MLmodel"
        ).is_file(), (
            f"Modelo no encontrado: {run_id}"
        )

        conexion.execute(
            """
            UPDATE runs
            SET artifact_uri = ?
            WHERE run_uuid = ?
            """,
            (
                destino.resolve().as_uri(),
                run_id
            )
        )

        runs_actualizados += 1

    print(
        "Rutas de ejecuciones actualizadas:",
        runs_actualizados
    )

    # ======================================================
    # 6. ADAPTACIÓN DEL REGISTRO DE MODELOS
    # ======================================================

    versiones = conexion.execute(
        """
        SELECT name, version, run_id
        FROM model_versions
        """
    ).fetchall()

    columnas = {
        fila[1]
        for fila in conexion.execute(
            "PRAGMA table_info(model_versions)"
        )
    }

    for nombre, version, run_id in versiones:

        destino = (
            RUTA_ARTEFACTOS
            / run_id
            / "artifacts"
            / "modelo"
        )

        assert (destino / "MLmodel").is_file()

        nueva_uri = destino.resolve().as_uri()

        conexion.execute(
            """
            UPDATE model_versions
            SET source = ?
            WHERE name = ? AND version = ?
            """,
            (nueva_uri, nombre, version)
        )

        # Se adapta también storage_location si existe.
        if "storage_location" in columnas:

            conexion.execute(
                """
                UPDATE model_versions
                SET storage_location = ?
                WHERE name = ? AND version = ?
                """,
                (nueva_uri, nombre, version)
            )

        print(
            f"Modelo actualizado: {nombre} "
            f"| Versión: {version}"
        )

    # ======================================================
    # 7. VALIDACIÓN ANTES DE CONFIRMAR LOS CAMBIOS
    # ======================================================

    alias = conexion.execute(
        """
        SELECT alias, version, name
        FROM registered_model_aliases
        """
    ).fetchall()

    assert (
        "champion",
        1,
        "ABG_Clasificador_Ciberseguridad"
    ) in alias

    assert runs_actualizados == 18

    assert len(versiones) == 1

    assert conexion.execute(
        "PRAGMA integrity_check"
    ).fetchone()[0] == "ok"

    conexion.commit()

    print("\nIntegridad final: CORRECTA")
    print("Alias champion: CONSERVADO")
    print("Cambios confirmados correctamente.")

except Exception:

    conexion.rollback()

    print("\nError: cambios revertidos.")

    raise

finally:

    conexion.close()

# ==========================================================
# 8. REGISTRO DE AUDITORÍA DE LA RESTAURACIÓN
# ==========================================================

resumen = {
    "fecha_utc": datetime.now(
        timezone.utc
    ).isoformat(),
    "origen": "Google Colab",
    "destino": "Windows",
    "base_datos": str(RUTA_BD),
    "respaldo_original": str(RUTA_RESPALDO),
    "experimentos_actualizados": len(experimentos),
    "ejecuciones_actualizadas": runs_actualizados,
    "versiones_actualizadas": len(versiones),
    "alias_champion_conservado": True,
    "integridad_sqlite": "ok"
}

RUTA_RESUMEN.write_text(
    json.dumps(
        resumen,
        ensure_ascii=False,
        indent=4
    ),
    encoding="utf-8"
)

print("\n" + "=" * 65)
print("RESUMEN DE RESTAURACIÓN")
print("=" * 65)

print("Ejecuciones restauradas:", runs_actualizados)
print("Versiones restauradas:", len(versiones))
print("Alias champion: CONSERVADO")
print("Base de datos original: PRESERVADA")
print("Integridad SQLite: CORRECTA")
print("Registro de restauración:", RUTA_RESUMEN)

print("\nEstado: adaptación de rutas completada.")