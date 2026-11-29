# FASE III - Reconciliacion del despliegue.

import json
import os
import subprocess
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
os.chdir(BASE)

estado = json.loads(
    subprocess.check_output(
        ["git", "show",
         "HEAD:gitops/estado_deseado.json"],
        text=True
    )
)

imagen = estado["imagen"]

assert imagen.startswith(
    "ghcr.io/aletz44/fase-iii-ciberseguridad-abg@sha256:"
)

entorno = os.environ.copy()
entorno["ABG_IMAGE"] = imagen

def ejecutar(*args):
    subprocess.run(
        args,
        env=entorno,
        check=True
    )

print("=" * 65)
print("FASE III - RECONCILIACION GITOPS")
print("=" * 65)
print("Estado deseado:", imagen)

ejecutar("docker", "pull", imagen)
ejecutar("docker", "compose", "config", "--quiet")
ejecutar("docker", "compose", "up", "-d", "--wait")

contenedor = subprocess.check_output(
    ["docker", "compose", "ps", "-q", "api"],
    env=entorno,
    text=True
).strip()

actual = subprocess.check_output(
    ["docker", "inspect", contenedor,
     "--format", "{{.Image}}"],
    text=True
).strip()

esperado = subprocess.check_output(
    ["docker", "image", "inspect", imagen,
     "--format", "{{.Id}}"],
    text=True
).strip()

assert actual == esperado, "Despliegue no reconciliado."

ejecutar("docker", "compose", "ps")

print("Imagen desplegada:", actual)
print("Estado deseado y real: COINCIDENTES")
print("Reconciliacion: CORRECTA")
