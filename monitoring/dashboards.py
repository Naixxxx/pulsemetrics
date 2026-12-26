"""Generate importable Grafana dashboards from shared panel defaults."""

import json
from pathlib import Path

OUT = Path(__file__).parent / "dashboards"
PROM = {"type": "prometheus", "uid": "pulse-prometheus"}


def chart(title, unit, queries, *, stat=False, limits=(), floor=0):
    steps = [{"color": "green", "value": None}]
    steps.extend({"color": color, "value": value} for value, color in limits)
    defaults = {
        "unit": unit,
        "color": {"mode": "thresholds" if stat and limits else "palette-classic"},
        "thresholds": {"mode": "absolute", "steps": steps},
        "min": floor,
    }
    if stat:
        options = {
            "reduceOptions": {"calcs": ["lastNotNull"], "values": False},
            "colorMode": "value",
            "graphMode": "area",
            "textMode": "value",
        }
    else:
        defaults["custom"] = {
            "drawStyle": "line",
            "fillOpacity": 10,
            "lineWidth": 2,
            "showPoints": "never",
            "thresholdsStyle": {"mode": "dashed" if limits else "off"},
        }
        options = {
            "legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
            "tooltip": {"mode": "multi", "sort": "desc"},
        }
    return {
        "type": "stat" if stat else "timeseries",
        "title": title,
        "datasource": PROM,
        "fieldConfig": {"defaults": defaults, "overrides": []},
        "options": options,
        "targets": [
            {"refId": chr(65+i), "expr": expr, "legendFormat": legend, "range": True}
            for i, (legend, expr) in enumerate(queries.items())
        ],
    }


def dashboard(uid, title, *rows):
    panels = []
    y = 0
    for row in rows:
        width = 24 // len(row)
        height = 4 if row[0]["type"] == "stat" else 9
        for i, panel in enumerate(row):
            panel["id"] = len(panels) + 1
            panel["gridPos"] = {"x": width*i, "y": y, "w": width, "h": height}
            panels.append(panel)
        y += height
    model = {
        "uid": f"pulse-{uid}", "title": f"PulseMetrics · {title}",
        "tags": ["pulsemetrics"], "schemaVersion": 39, "version": 1,
        "refresh": "5s", "time": {"from": "now-15m", "to": "now"},
        "timezone": "browser", "panels": panels,
    }
    (OUT / f"{uid}.json").write_text(json.dumps(model, ensure_ascii=False, indent=2) + "\n")


def quantile(q):
    return (f"histogram_quantile({q}, sum by (le) "
            '(rate(pulse_http_duration_seconds_bucket{route="ingest"}[1m])))')


def signal(key):
    return {
        "Измерение · {{instance}}": f'pulse_observed{{signal="{key}"}}',
        "Прогноз · {{instance}}": f'pulse_forecast{{signal="{key}"}}',
    }


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    errors = ('sum(rate(pulse_http_requests_total{route="ingest",status!~"2.."}[1m])) '
              'or vector(0)')
    dashboard("traffic", "HTTP и задержки",
        [
            chart("Успешные записи", "reqps", {"RPS": "pulse:ingest_requests:rate1m"}, stat=True),
            chart("Задержка p95", "s", {"p95": "pulse:ingest_latency_seconds:p95"},
                  stat=True, limits=[(0.05, "red")]),
            chart("Ошибки записи", "reqps", {"Ошибки": errors}, stat=True, limits=[(0.01, "red")]),
        ], [
            chart("Входящий поток по экземплярам", "reqps", {
                "{{instance}}": 'sum by (instance) (rate(pulse_http_requests_total{route="ingest"}[1m]))'}),
            chart("Время обработки записи", "s",
                  {f"p{p}": quantile(p/100) for p in (50, 95, 99)}, limits=[(0.05, "red")]),
        ], [
            chart("Ответы HTTP", "reqps", {
                "{{route}} · {{status}}": "sum by (route,status) (rate(pulse_http_requests_total[1m]))"}),
            chart("Очередь заданий", "short", {"{{instance}}": "pulse_queue_depth"}),
        ])
    dashboard("analytics", "Прогноз и аномалии",
        [
            chart("Доля аномальных событий", "percentunit", {"Аномалии": "pulse:anomalies:ratio1m"}, stat=True),
            chart("Проверено за минуту", "short", {"Проверено": "sum(increase(pulse_evaluated_total[1m]))"}, stat=True),
            chart("Аномалии за минуту", "short", {"Аномалии": "round(sum(increase(pulse_anomalies_total[1m])))"},
                  stat=True, limits=[(6, "red")]),
        ], [
            chart("Источник 0 · CPU", "percent", signal("cpu")),
            chart("Источник 0 · RPS", "reqps", signal("rps")),
        ], [
            chart("Доля аномалий после прогрева", "percentunit", {"Все источники": "pulse:anomalies:ratio1m"}),
            chart("Аномальные события за минуту", "short",
                  {"События": "round(sum(increase(pulse_anomalies_total[1m])))"}, limits=[(5, "orange")]),
        ])
    app = 'namespace="pulsemetrics",deployment="pulsemetrics"'
    hpa = 'namespace="pulsemetrics",horizontalpodautoscaler="pulsemetrics"'
    dashboard("resources", "Ресурсы и масштабирование",
        [
            chart("Реплики Deployment", "short", {
                "Готовы": f"kube_deployment_status_replicas_ready{{{app}}}",
                "Запрошено HPA": f"kube_horizontalpodautoscaler_status_desired_replicas{{{hpa}}}"}),
            chart("Загрузка CPU относительно запроса", "percent", {
                "CPU": '100 * sum(rate(container_cpu_usage_seconds_total{namespace="pulsemetrics",container="api"}[1m])) '
                       '/ sum(kube_pod_container_resource_requests{namespace="pulsemetrics",container="api",resource="cpu"})'},
                  limits=[(70, "orange")]),
        ], [
            chart("Память процесса Go", "bytes", {"{{instance}}": 'process_resident_memory_bytes{job="pulsemetrics"}'}),
            chart("Горутины", "short", {"{{instance}}": 'go_goroutines{job="pulsemetrics"}'}),
        ], [
            chart("Чтение сводок Redis", "reqps", {
                "{{outcome}}": "sum by (outcome) (rate(pulse_cache_total[1m]))"}),
            chart("Оперативная память Redis", "bytes", {
                "{{pod}}": 'container_memory_working_set_bytes{namespace="pulsemetrics",container="redis"}'}),
        ])
