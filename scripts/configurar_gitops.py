# FASE III - Configuracion declarativa de GitOps.

import json
import subprocess
from pathlib import Path
from textwrap import dedent

BASE = Path(__file__).resolve().parent.parent

IMAGEN = (
    "ghcr.io/aletz44/fase-iii-ciberseguridad-abg:"
    "sha-88114cc2894a38aa3fa4f3d53ae23f647197bb50"
)

digest = subprocess.check_output(
    [
        "docker", "image", "inspect", IMAGEN,
        "--format", "{{json .RepoDigests}}"
    ],
    text=True
)

referencia = next(
    x for x in json.loads(digest)
    if x.startswith(
        "ghcr.io/aletz44/fase-iii-ciberseguridad-abg@sha256:"
    )
)

destino = BASE / "gitops"
destino.mkdir(exist_ok=True)

estado = {
    "aplicacion": "Cybersecurity Intelligence",
    "version": "2.0.0",
    "imagen": referencia,
    "commit_origen": (
        "88114cc2894a38aa3fa4f3d53ae23f647197bb50"
    )
}

(destino / "estado_deseado.json").write_text(
    json.dumps(estado, indent=4) + "\n",
    encoding="utf-8"
)

codigo = '''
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
'''

(BASE / "scripts" / "reconciliar_gitops.py").write_text(
    dedent(codigo).strip() + "\n",
    encoding="utf-8"
)

print("Estado deseado generado:", referencia)
print("Script de reconciliacion generado.")
print("Configuracion GitOps: COMPLETADA")