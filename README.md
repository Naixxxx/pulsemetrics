# PulseMetrics

Сервис на Go для обработки потоковых метрик CPU и RPS. Принимает данные по HTTP, хранит историю в Redis, рассчитывает прогноз и определяет аномалии. Развёрнут в локальном Kubernetes (Kind) с автоматическим масштабированием и мониторингом.

## Результаты

| Показатель | Результат |
|---|---:|
| Пропускная способность локально | 1250,60 RPS |
| Пропускная способность в Kubernetes | 1249,81 RPS |
| p95 задержки в Kubernetes на пике | 26 мс |
| Успешные запросы в кластерном тесте | 100% (526 361 запрос) |
| Точность прогноза CPU / RPS | 99,13% / 99,17% |
| Обнаружение аномалий | 51 из 51 |
| Доля ложных срабатываний | 8,27% |
| Снижение средней задержки повторного GET с кэшем | 69,64% |
| Масштабирование API | 2 → 4 → 5 реплик |
| Размер Docker-образа | 12,88 МБ |

Точность прогноза измерялась на 3000 синтетических событиях с допуском относительной ошибки 10%. Результаты кэша относятся к повторному чтению неизменного окна. На пике кластерной нагрузки p99 составил 54 мс.

## Архитектура

```mermaid
flowchart LR
    Client[Клиент / Locust] --> Ingress[NGINX Ingress]
    subgraph K8s[Kubernetes / Kind]
        Ingress --> Service[Service]
        Service --> API[Go API Pods: 2–5 реплик]
        API <--> Redis[(Redis: история и кэш)]
        MS[Metrics Server] --> HPA[HPA: CPU 70%]
        HPA -. Масштабирование .-> API
        API --> P[Prometheus]
        KSM[kube-state-metrics] --> P
        P --> A[Alertmanager]
        P --> G[Grafana]
    end
```

HTTP-обработчик проверяет JSON и передаёт событие через канал одному из 12 рабочих обработчиков. Redis хранит последние 51 измерение каждого источника. Прогноз вычисляется как среднее предыдущих 50 значений. После заполнения окна новое значение считается аномальным, если оно отличается от среднего более чем на два стандартных отклонения. Результат повторного чтения `/analyze` кэшируется на 30 секунд.

Стек: Go, Redis, Docker, Kind, NGINX Ingress, Metrics Server, Prometheus, Grafana, Alertmanager, Locust.

## Локальный запуск

Нужны Go 1.26+, Redis, Make, Bash, GCC, curl и Python 3.10+. Для нагрузочных тестов нужен Locust, для ApacheBench отдельно требуется `ab`.

```bash
make test
make local
```

Первая команда выполняет `go vet` и Go-тесты с детектором гонок. Вторая запускает временные Redis и API, проверяет прогноз и кэш, сохраняет результаты в `.local/` и останавливает процессы.

Для ручной проверки запустить в двух терминалах:

```bash
# Терминал 1
make redis
# Терминал 2
make run
```

Пример записи и чтения:

```bash
curl -sS -H 'Content-Type: application/json' \
  -d '{"timestamp":"2026-12-19T10:00:00Z","cpu":48.5,"rps":920}' \
  'http://127.0.0.1:8080/metrics?source=7'
curl -sS 'http://127.0.0.1:8080/analyze?source=7'
```

| Метод | Назначение |
|---|---|
| `POST /metrics` | Запись события и расчёт прогноза |
| `GET /analyze` | Последний результат аналитики (`cache=off` отключает чтение кэша) |
| `GET /metrics` | Метрики Prometheus |
| `GET /healthz` | Проверка HTTP-сервера |
| `GET /readyz` | Проверка готовности сервиса и Redis |

Параметр `source` задаёт номер источника от 0 до 255. Входное поле `rps` содержит метрику наблюдаемого источника, а не производительность самого API.

### NixOS

На стенде использовался NixOS. Файл `shell.nix` позволяет получить инструменты через Nix (при настроенном nixpkgs):

```bash
nix-shell --run 'make test'
nix-shell --run 'make local'
```

Для обычного Linux Nix не требуется.

## Развёртывание в Kubernetes

Дополнительно нужны Docker Engine, Kind, kubectl и jq. Docker должен быть запущен, порт `127.0.0.1:18080` свободен. При использовании NixOS предварительно открыть `LOAD_TEST=1 nix-shell`. Команды выполняются из корня проекта.

```bash
make image
bash deploy/install.sh
export KUBECONFIG="$PWD/evidence/kind/kubeconfig"
bash deploy/verify.sh
kubectl -n pulsemetrics get pods,svc,ingress,hpa
curl -i http://127.0.0.1:18080/readyz
```

Манифесты находятся в `deploy/`. Скрипт создаёт отдельный кластер `pulsemetrics`, загружает образы и применяет YAML через `kubectl apply`. Helm в проверенном варианте не используется. HPA настроен на 2–5 реплик с целевым CPU 70%. При первом запуске необходим интернет для загрузки отсутствующих зависимостей и образов.

## Мониторинг и тестирование

Grafana доступна после проброса порта:

```bash
kubectl -n pulsemetrics port-forward svc/grafana 3000:3000
```

Открыть <http://127.0.0.1:3000>. Настроены три дашборда: HTTP и задержки, прогноз и аномалии, ресурсы и масштабирование. Alertmanager получает оповещение `PulseAnomalyBurst` при более чем пяти аномалиях за минуту. Внешняя доставка уведомлений не настроена.

Нагрузочные тесты (Locust должен быть установлен; для NixOS использовать оболочку `LOAD_TEST=1 nix-shell`):

```bash
LOAD_TEST=1 PROFILE=1 make local
bash tests/cluster-load.sh
```

Кластерный сценарий выполняет две ступени по 301 секунде (500 и 1250 целевых RPS). Новые результаты сохраняются в `tests/cluster-runs/`. Сохранённые результаты итогового прогона находятся отдельно в `evidence/kind/run/`. Автоматическое получение PNG через Grafana Renderer зависит от его доступности; дашборды можно открыть в браузере.

| Тест | Фактический RPS | p95, мс | Ошибки |
|---|---:|---:|---:|
| Локально, 500 | 500,09 | 37 | 0 |
| Локально, 1250 | 1250,60 | 49 | 0 |
| Kind, 500 | 500,06 | 37 | 0 |
| Kind, 1250 | 1249,81 | 26 | 0 |

## Доказательства и документация

- [Отчёт](docs/report.docx) и [презентация](docs/presentation.pptx)
- [Результаты проверки аналитики](evidence/local/quality.json) и [кэша](evidence/local/cache.json)
- [Локальные тесты и профиль CPU](evidence/locust/)
- [Итоговый тест Kubernetes](evidence/kind/run/summary.json) и [хронология HPA](evidence/kind/run/scaling-timeline.tsv)
- [Скриншоты Grafana и масштабирования](evidence/kind/run/screenshots/)
- [Манифесты Kubernetes](deploy/resources.yaml)

![Нагрузка в Grafana](evidence/kind/run/screenshots/pulse-traffic.png)

## Остановка стенда

```bash
KIND_EXPERIMENTAL_DOCKER_NETWORK=pulsemetrics-kind kind delete cluster --name pulsemetrics
docker network rm pulsemetrics-kind
rm -f evidence/kind/kubeconfig
unset KUBECONFIG
```
