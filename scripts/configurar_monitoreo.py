
# FASE III - Configuracion automatizada de observabilidad.

import json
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

    print(f"Generado: {ruta}")


# ==========================================================
# 1. DOCKER COMPOSE
# ==========================================================

guardar("compose.yaml", """
services:

  api:
    image: ${ABG_IMAGE:-fase-iii-ciberseguridad:2.0.0}
    restart: unless-stopped
    ports:
      - "127.0.0.1:8003:8000"
    security_opt:
      - no-new-privileges:true

  prometheus:
    image: prom/prometheus:v3.5.0
    restart: unless-stopped
    ports:
      - "127.0.0.1:9090:9090"
    volumes:
      - ./monitoring/prometheus/prometheus.yml:/etc/prometheus/prometheus.yml:ro
      - prometheus_data:/prometheus
    depends_on:
      api:
        condition: service_healthy

  grafana:
    image: grafana/grafana:12.1.0
    restart: unless-stopped
    ports:
      - "127.0.0.1:3000:3000"
    environment:
      GF_SECURITY_ADMIN_USER: admin
      GF_SECURITY_ADMIN_PASSWORD: ${GRAFANA_ADMIN_PASSWORD:?Configurar password en .env}
      GF_USERS_ALLOW_SIGN_UP: "false"
      GF_AUTH_ANONYMOUS_ENABLED: "false"
    volumes:
      - grafana_data:/var/lib/grafana
      - ./monitoring/grafana/provisioning:/etc/grafana/provisioning:ro
      - ./monitoring/grafana/dashboards:/var/lib/grafana/dashboards:ro
    depends_on:
      - prometheus

volumes:
  prometheus_data:
  grafana_data:
""")


# ==========================================================
# 2. PROMETHEUS
# ==========================================================

guardar("monitoring/prometheus/prometheus.yml", """
global:
  scrape_interval: 5s
  evaluation_interval: 5s

scrape_configs:
  - job_name: fase_iii_api
    metrics_path: /metrics
    static_configs:
      - targets:
          - api:8000

  - job_name: prometheus
    static_configs:
      - targets:
          - localhost:9090
""")


# ==========================================================
# 3. GRAFANA - FUENTE DE DATOS
# ==========================================================

guardar(
    "monitoring/grafana/provisioning/datasources/prometheus.yml",
    """
apiVersion: 1

datasources:
  - name: Prometheus
    uid: abg-prometheus
    type: prometheus
    access: proxy
    url: http://prometheus:9090
    isDefault: true
    editable: false
"""
)


# ==========================================================
# 4. GRAFANA - APROVISIONAMIENTO DEL DASHBOARD
# ==========================================================

guardar(
    "monitoring/grafana/provisioning/dashboards/dashboard.yml",
    """
apiVersion: 1

providers:
  - name: FASE III
    folder: Cybersecurity Intelligence
    type: file
    disableDeletion: false
    editable: false
    updateIntervalSeconds: 10
    options:
      path: /var/lib/grafana/dashboards
"""
)


# ==========================================================
# 5. GRAFANA - DASHBOARD OPERATIVO
# ==========================================================

datasource = {
    "type": "prometheus",
    "uid": "abg-prometheus"
}

paneles = []


def panel(titulo, consulta, tipo, unidad, x, y,
          ancho=12, alto=8):

    paneles.append({
        "id": len(paneles) + 1,
        "title": titulo,
        "type": tipo,
        "datasource": datasource,
        "gridPos": {
            "x": x,
            "y": y,
            "w": ancho,
            "h": alto
        },
        "targets": [{
            "refId": "A",
            "expr": consulta,
            "legendFormat": "{{prioridad}} {{clasificacion}}",
            "datasource": datasource
        }],
        "fieldConfig": {
            "defaults": {
                "unit": unidad
            },
            "overrides": []
        },
        "options": {
            "colorMode": "value",
            "graphMode": "area"
        } if tipo == "stat" else {}
    })


panel(
    "Disponibilidad del modelo",
    "abg_model_ready",
    "stat", "none", 0, 0, 6, 5
)

panel(
    "Disponibilidad de la API",
    'up{job="fase_iii_api"}',
    "stat", "none", 6, 0, 6, 5
)

panel(
    "Predicciones acumuladas",
    "sum(abg_predictions_total) or vector(0)",
    "stat", "short", 12, 0, 6, 5
)

panel(
    "Inferencias registradas",
    "abg_inference_duration_seconds_count",
    "stat", "short", 18, 0, 6, 5
)

panel(
    "Predicciones por prioridad",
    "sum by (prioridad) (abg_predictions_total)",
    "timeseries", "short", 0, 5
)

panel(
    "Clasificacion binaria",
    "sum by (clasificacion) (abg_predictions_total)",
    "timeseries", "short", 12, 5
)

panel(
    "Latencia media de inferencia",
    """
    1000 *
    rate(abg_inference_duration_seconds_sum[1m])
    /
    rate(abg_inference_duration_seconds_count[1m])
    """,
    "timeseries", "ms", 0, 13
)

panel(
    "Latencia P95 de inferencia",
    """
    1000 * histogram_quantile(
      0.95,
      sum by (le) (
        rate(abg_inference_duration_seconds_bucket[1m])
      )
    )
    """,
    "timeseries", "ms", 12, 13
)

panel(
    "Solicitudes HTTP por segundo",
    "sum(rate(abg_http_requests_total[1m]))",
    "timeseries", "reqps", 0, 21
)

panel(
    "Errores HTTP 5xx",
    'sum(rate(abg_http_requests_total{estado=~"5.."}[1m])) or vector(0)',
    "timeseries", "reqps", 12, 21
)

dashboard = {
    "uid": "abg-fase-iii",
    "title": "FASE III - Cybersecurity Intelligence",
    "tags": ["ABG", "MLOps", "Ciberseguridad"],
    "schemaVersion": 39,
    "version": 1,
    "refresh": "5s",
    "timezone": "browser",
    "time": {
        "from": "now-15m",
        "to": "now"
    },
    "panels": paneles
}

guardar(
    "monitoring/grafana/dashboards/fase_iii.json",
    json.dumps(dashboard, indent=2)
)

print("\n" + "=" * 65)
print("FASE III - CONFIGURACION DE OBSERVABILIDAD")
print("=" * 65)
print("Archivos generados: 5")
print("Paneles Grafana:", len(paneles))
print("Estado: configuracion completada.")