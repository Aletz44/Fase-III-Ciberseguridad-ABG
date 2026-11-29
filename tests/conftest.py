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
