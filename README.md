# SmartLog KLTN Source Code

SmartLog is a single-node prototype for centralized log-based service degradation monitoring. The pipeline collects application logs, buffers them through Kafka, classifies log maturity with Vector, stores/query logs in Loki backed by MinIO, computes ServiceHealthScore, and visualizes results in Grafana.

## Components

- `docker-compose.yml`: full single-node deployment stack.
- `vector-agent/`: reads service log files and sends events to Kafka.
- `vector-aggregator/`: parses logs, classifies Log Maturity, rejects low-quality logs, and writes to Loki.
- `scoring-engine/`: Python daemon that queries Loki and pushes ServiceHealthScore events.
- `ai-enricher/`: optional Gemini/Ollama-based ERROR enrichment and Telegram alerting.
- `grafana/`: provisioned dashboards and Loki datasource.
- `loki/`: Loki configuration using MinIO object storage.

## Quick Start

```bash
cp .env.example .env
# Edit .env: set LOG_HOST_PATH, MINIO_ROOT_PASSWORD, GRAFANA_ADMIN_PASSWORD,
# and optional GEMINI/Telegram values.
docker compose up -d
```

By default, `LOG_HOST_PATH=./sample-logs`. For the thesis prototype, point it to the VM log directory:

```env
LOG_HOST_PATH=/var/log/apps
```

Detailed deployment and validation steps are in [HUONG_DAN_TRIEN_KHAI.md](HUONG_DAN_TRIEN_KHAI.md).

## Security Notes

The repository intentionally excludes `.env`, runtime logs, cache files, and thesis documents. Replace the example passwords in `.env.example` before running outside a local demo environment.
