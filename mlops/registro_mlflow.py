
import sys
import json
import shutil
import joblib
import mlflow
import mlflow.sklearn
import numpy as np
import pandas as pd

from pathlib import Path
from time import perf_counter
from mlflow.tracking import MlflowClient
from mlflow.models import infer_signature

inicio = perf_counter()

# Recuperación del contexto experimental.
globals().update(
    joblib.load(sys.argv[1])
)

print("=" * 65)
print("FASE III - Registro de experimentos MLflow")
print("=" * 65)

print(f"MLflow: {mlflow.__version__}")
print(f"Ejecución: {id_ejecucion}")

# Configuración de MLFLOW tracking

ruta_mlflow = (
    Path("/content/mlflow_fase3")
    / id_ejecucion
)

ruta_mlflow.mkdir(
    parents=True,
    exist_ok=False
)

ruta_bd = ruta_mlflow / "mlflow.db"

ruta_artefactos_mlflow = (
    ruta_mlflow / "artifacts"
)

ruta_artefactos_mlflow.mkdir(
    parents=True,
    exist_ok=True
)

tracking_uri = f"sqlite:///{ruta_bd}"

mlflow.set_tracking_uri(tracking_uri)
mlflow.set_registry_uri(tracking_uri)

client = MlflowClient()

nombre_experimento = (
    "FASE_III_Ciberseguridad_ABG"
)

experiment_id = client.create_experiment(
    nombre_experimento,
    artifact_location=ruta_artefactos_mlflow.as_uri()
)

mlflow.set_experiment(nombre_experimento)

print(f"\nExperimento: {nombre_experimento}")
print(f"ID: {experiment_id}")
print(f"Tracking URI: {tracking_uri}")

# Registro de experimentos

registro_runs = []

run_seleccionado = None
uri_modelo_seleccionado = None

for _, fila in df_seleccion.iterrows():

    clave = fila["Experimento"]

    modelo = todos_modelos[clave]

    predictores = configuraciones_variables[
        fila["Configuracion"]
    ]

    es_seleccionado = clave == clave_final

    with mlflow.start_run(
        run_name=clave,
        experiment_id=experiment_id
    ) as run:

        mlflow.set_tags({
            "fase": "III",
            "proyecto": "Ciberseguridad ABG",
            "dataset": "CSE-CIC-IDS2018",
            "id_ejecucion": id_ejecucion,
            "tipo_registro": "Retrospectivo",
            "seleccionado": str(es_seleccionado),
            "entorno": "Google Colab CPU"
        })

        mlflow.log_params({
            "algoritmo": fila["Modelo"],
            "configuracion": fila["Configuracion"],
            "numero_variables": len(predictores),
            "semilla": SEMILLA,
            "incluye_puerto": "Dst Port" in predictores,
            "convergencia": bool(fila["Convergencia"]),
            "registros_train": len(idx_train),
            "registros_val": len(idx_val),
            "registros_test": len(idx_test)
        })

        # Registro de hiperparámetros.
        for parametro, valor in modelo.get_params(
            deep=True
        ).items():

            if isinstance(
                valor,
                (str, int, float, bool, type(None))
            ):

                mlflow.log_param(
                    f"modelo_{parametro}",
                    str(valor)
                )

        # Registro de métricas de validación.
        columnas_metricas = [
            "Accuracy",
            "Precision_macro",
            "Recall_macro",
            "F1_macro",
            "F1_macro_por_patron",
            "Entrenamiento_s",
            "Inferencia_ms"
        ]

        for metrica in columnas_metricas:

            if (
                metrica in fila
                and pd.notna(fila[metrica])
            ):

                mlflow.log_metric(
                    f"val_{metrica.lower()}",
                    float(fila[metrica])
                )

        mlflow.log_dict(
            {"variables": predictores},
            "variables_predictoras.json"
        )

        # Se conserva el esquema de entrada del modelo.
        ejemplo = datos.iloc[
            idx_train[:5]
        ][predictores]

        firma = infer_signature(
            ejemplo,
            modelo.predict(ejemplo)
        )

        mlflow.sklearn.log_model(
            sk_model=modelo,
            artifact_path="modelo",
            signature=firma
        )

        # Las métricas de prueba corresponden únicamente
        # al modelo seleccionado durante la validación.
        if es_seleccionado:

            run_seleccionado = run.info.run_id

            uri_modelo_seleccionado = (
                f"runs:/{run_seleccionado}/modelo"
            )

            for metrica, valor in metricas_prueba.items():

                mlflow.log_metric(
                    f"test_{metrica.lower()}",
                    float(valor)
                )

            for metrica, valor in metricas_por_patron.items():

                mlflow.log_metric(
                    f"test_patron_{metrica.lower()}",
                    float(valor)
                )

            for metrica, valor in metricas_binarias.items():

                mlflow.log_metric(
                    f"binario_{metrica.lower()}",
                    float(valor)
                )

            for metrica, valor in metricas_priorizacion.items():

                mlflow.log_metric(
                    f"priorizacion_{metrica.lower()}",
                    float(valor)
                )

            # Registro de evidencias académicas.
            archivos_evidencia = [
                "configuracion_datos.json",
                "resumen_entrenamiento.json",
                "evaluacion_final.json",
                "metricas_prueba.csv",
                "reporte_clasificacion.csv",
                "reporte_ponderado_patrones.csv",
                "matriz_confusion.csv",
                "metricas_priorizacion.json",
                "rendimiento_inferencia.csv",
                "resumen_rendimiento.json",
                "casos_extremos_fase3.csv",
                "configuracion_seleccion.json",
                "dependencias_mlops.json"
            ]

            for nombre in archivos_evidencia:

                ruta = ruta_respaldo / nombre

                assert ruta.exists(), (
                    f"Evidencia no encontrada: {nombre}"
                )

                mlflow.log_artifact(
                    str(ruta),
                    artifact_path="evaluacion"
                )

            mlflow.log_artifacts(
                str(ruta_graficas),
                artifact_path="graficas"
            )

        registro_runs.append({
            "Experimento": clave,
            "Run_ID": run.info.run_id,
            "Seleccionado": es_seleccionado,
            "F1_macro": float(fila["F1_macro"]),
            "F1_por_patron": float(
                fila["F1_macro_por_patron"]
            )
        })

        print(f"Registrado: {clave}")

assert run_seleccionado is not None

assert len(registro_runs) == len(df_seleccion)

# MLFLOW Model Registry

nombre_modelo_registrado = (
    "ABG_Clasificador_Ciberseguridad"
)

modelo_registrado = mlflow.register_model(
    model_uri=uri_modelo_seleccionado,
    name=nombre_modelo_registrado
)

version_registrada = str(
    modelo_registrado.version
)

client.set_registered_model_alias(
    nombre_modelo_registrado,
    "champion",
    version_registrada
)

fila_seleccionada = df_seleccion.loc[
    df_seleccion["Experimento"].eq(clave_final)
].iloc[0]

client.update_model_version(
    name=nombre_modelo_registrado,
    version=version_registrada,
    description=(
        f"Modelo académico: {clave_final}. "
        f"Variables: {fila_seleccionada['Variables']}. "
        "Seleccionado mediante métricas de validación. "
        "Requiere supervisión humana. "
        "No constituye una aprobación para producción."
    )
)

print("\nModelo registrado correctamente:")
print(f"Nombre: {nombre_modelo_registrado}")
print(f"Versión: {version_registrada}")
print("Alias: champion")

# Recuperación y validación del modelo

uri_champion = (
    f"models:/{nombre_modelo_registrado}@champion"
)

modelo_mlflow = mlflow.sklearn.load_model(
    uri_champion
)

predicciones_mlflow = modelo_mlflow.predict(
    X_test_3
)

assert np.array_equal(
    pred_test_3,
    predicciones_mlflow
), "Las predicciones recuperadas no coinciden."

version_alias = client.get_model_version_by_alias(
    nombre_modelo_registrado,
    "champion"
)

assert str(version_alias.version) == version_registrada

print("\nRecuperación del modelo: CORRECTA")
print("Alias champion: VERIFICADO")
print(
    "Predicciones verificadas:",
    len(predicciones_mlflow)
)

# Verificación de experimentos registrados
runs_registrados = client.search_runs(
    experiment_ids=[experiment_id]
)

assert len(runs_registrados) == len(registro_runs)

assert all(
    run.info.status == "FINISHED"
    for run in runs_registrados
)

df_runs_mlflow = pd.DataFrame(
    registro_runs
)

print("\nExperimentos registrados:")
print(
    df_runs_mlflow.round(4).to_string(index=False)
)

df_runs_mlflow.to_csv(
    ruta_respaldo / "registro_experimentos_mlflow.csv",
    index=False
)

# Respaldo persistente de MLflow.
ruta_zip_mlflow = shutil.make_archive(
    str(
        ruta_respaldo / "MLflow_Fase_III_ABG"
    ),
    "zip",
    root_dir=ruta_mlflow
)

resumen_mlflow = {
    "id_ejecucion": id_ejecucion,
    "version_mlflow": mlflow.__version__,
    "experimento": nombre_experimento,
    "experimentos_registrados": len(registro_runs),
    "modelo_registrado": nombre_modelo_registrado,
    "version_modelo": version_registrada,
    "alias": "champion",
    "run_id": run_seleccionado,
    "experimento_seleccionado": clave_final,
    "predicciones_verificadas": len(
        predicciones_mlflow
    ),
    "recuperacion_correcta": True,
    "registro_retrospectivo": True,
    "ruta_original_mlflow": str(ruta_mlflow),
    "respaldo_zip": str(ruta_zip_mlflow)
}

with open(
    ruta_respaldo / "resumen_mlflow.json",
    "w",
    encoding="utf-8"
) as archivo:

    json.dump(
        resumen_mlflow,
        archivo,
        ensure_ascii=False,
        indent=4
    )

# Resumen del registro
print("\n" + "=" * 65)
print("RESUMEN DE MLFLOW")
print("=" * 65)

print(f"Experimentos registrados: {len(registro_runs)}")
print(f"Modelo seleccionado: {clave_final}")
print(f"Modelo registrado: {nombre_modelo_registrado}")
print(f"Versión registrada: {version_registrada}")
print("Alias: champion")
print("Recuperación del modelo: CORRECTA")
print(f"Respaldo: {ruta_zip_mlflow}")
print(f"Tiempo total: {perf_counter() - inicio:.2f}s")

print("\nEstado: MLflow y versionamiento completados.")
