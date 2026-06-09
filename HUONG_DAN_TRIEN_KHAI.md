# HƯỚNG DẪN TRIỂN KHAI SMARTLOG — PROTOTYPE SINGLE-NODE

Phiên bản single-node cho khóa luận, chạy trên 1 VM Linux qua Docker Compose. Toàn bộ pipeline đầy đủ: thu thập log thực từ digitalmarket, P2A, SMSMO → Kafka → Vector Aggregator (Maturity Classification) → Loki + MinIO → Grafana + Scoring Engine.

---

## 1. Yêu cầu VM

| Thành phần | Tối thiểu | Khuyến nghị |
|---|---|---|
| OS | Ubuntu 22.04 / CentOS 8 / Rocky 9 | Ubuntu 22.04 LTS |
| vCPU | 4 | 8 |
| RAM | 8 GB | 16 GB |
| Disk | 50 GB SSD | 100 GB SSD |
| Mạng | NAT/Bridged, có truy cập Internet | — |
| Cổng cần mở (firewall) | 22, 3000, 3100, 8080, 9000, 9001, 9092 | — |

Đăng nhập VM bằng SSH với user có quyền sudo.

---

## 2. Cài đặt Docker và Docker Compose

```bash
# === Ubuntu/Debian ===
sudo apt-get update
sudo apt-get install -y ca-certificates curl gnupg lsb-release
sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
  https://download.docker.com/linux/ubuntu $(lsb_release -cs) stable" | \
  sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

# Cho user hiện tại chạy docker không cần sudo
sudo usermod -aG docker $USER
newgrp docker

# Kiểm tra
docker --version
docker compose version
```

Tăng giới hạn `vm.max_map_count` (Loki và Elasticsearch-style lib cần):

```bash
sudo sysctl -w vm.max_map_count=262144
echo "vm.max_map_count=262144" | sudo tee -a /etc/sysctl.conf
```

---

## 3. Copy mã nguồn vào VM

Từ máy Windows, dùng `scp` hoặc WinSCP để copy thư mục `deploy-single-node/` lên VM:

```bash
# Trên Windows (PowerShell hoặc Git Bash)
scp -r "C:\Users\Quang Anh\Desktop\KLTN\deploy-single-node" user@<VM_IP>:/opt/smartlog/

# Hoặc dùng WinSCP/MobaXterm kéo thả

# Copy log thật để test
scp -r "C:\Users\Quang Anh\Desktop\KLTN\digitalmarket" \
       "C:\Users\Quang Anh\Desktop\KLTN\P2A" \
       "C:\Users\Quang Anh\Desktop\KLTN\SMSMO" \
       user@<VM_IP>:/var/log/apps/
```

Trên VM, kiểm tra cấu trúc:

```bash
ls /opt/smartlog/deploy-single-node/
# docker-compose.yml  grafana  kafka  loki  minio  scoring-engine
# vector-agent  vector-aggregator

ls /var/log/apps/
# digitalmarket  P2A  SMSMO

ls /var/log/apps/digitalmarket/
# app.log.20260304.log  full-03-20-2026-1.log
```

---

## 4. Cấu hình biến môi trường

Tạo file `.env` từ mẫu đi kèm repo:

```bash
cd /opt/smartlog/deploy-single-node
cp .env.example .env
nano .env
```

Các biến tối thiểu cần kiểm tra:

```env
LOG_HOST_PATH=/var/log/apps
MINIO_ROOT_USER=minioadmin
MINIO_ROOT_PASSWORD=<doi-mat-khau-minio>
GRAFANA_ADMIN_USER=admin
GRAFANA_ADMIN_PASSWORD=<doi-mat-khau-grafana>
```

Không commit file `.env` lên GitHub. File này chỉ dùng cho môi trường triển khai.

Nếu chỉ muốn cấu hình nhanh đường dẫn log, sửa biến:

```yaml
LOG_HOST_PATH=/var/log/apps
```

---

## 5. Up stack theo từng giai đoạn

### Giai đoạn 1 — Khởi động hạ tầng (Kafka + MinIO + Loki)

```bash
cd /opt/smartlog/deploy-single-node
docker compose up -d kafka minio init-minio loki

# Đợi 30 giây cho healthcheck pass
sleep 30
docker compose ps

# Nạp biến môi trường để dùng cho các lệnh kiểm tra bên dưới
set -a
source .env
set +a
```

Tất cả phải trong trạng thái `healthy` hoặc `running`. Kiểm tra cụ thể:

```bash
# Kafka
docker compose exec kafka kafka-broker-api-versions --bootstrap-server localhost:9092

# MinIO bucket
curl -u "$MINIO_ROOT_USER:$MINIO_ROOT_PASSWORD" http://localhost:9000/minio/health/live

# Loki
curl http://localhost:3100/ready
```

### Giai đoạn 2 — Khởi động Vector (Aggregator trước, Agent sau)

```bash
docker compose up -d vector-aggregator
sleep 10
docker compose logs vector-aggregator | tail -30
# Kỳ vọng: thấy "Subscribed to topic" hoặc tương tự, không có ERROR

docker compose up -d vector-agent
sleep 10
docker compose logs vector-agent | tail -30
# Kỳ vọng: thấy "Processing files" hoặc "Adding new file source"
```

### Giai đoạn 3 — Grafana + Scoring Engine

```bash
docker compose up -d grafana kafka-ui scoring-engine
sleep 15
docker compose ps
```

Toàn bộ container:

```bash
docker compose ps --format "table {{.Name}}\t{{.Status}}\t{{.Ports}}"
```

---

## 6. Truy cập các giao diện

| Service | URL | Tài khoản |
|---|---|---|
| Grafana | http://VM_IP:3000 | Theo `GRAFANA_ADMIN_USER` / `GRAFANA_ADMIN_PASSWORD` trong `.env` |
| Kafka UI | http://VM_IP:8080 | (không cần) |
| MinIO Console | http://VM_IP:9001 | Theo `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` trong `.env` |
| Loki API | http://VM_IP:3100 | (không cần) |
| Vector API | http://VM_IP:8686 | (không cần) |

Trong Grafana, vào sidebar **Dashboards → Browse → SmartLog** sẽ thấy 3 dashboard đã provision.

---

## 7. Kiểm tra pipeline đã chạy đúng

### 7.1. Verify Kafka đang nhận log

```bash
# Liệt kê topic (phải thấy raw-logs đã tự tạo)
docker compose exec kafka kafka-topics --bootstrap-server localhost:9092 --list

# Đếm message trong topic
docker compose exec kafka kafka-run-class kafka.tools.GetOffsetShell \
  --broker-list localhost:9092 --topic raw-logs
```

Hoặc mở Kafka UI (http://VM_IP:8080) → cluster → Topics → `raw-logs` → tab Messages.

### 7.2. Verify Loki đã nhận log

```bash
# Liệt kê labels
curl -s 'http://localhost:3100/loki/api/v1/labels' | jq

# Liệt kê giá trị label service
curl -s 'http://localhost:3100/loki/api/v1/label/service/values' | jq
# Kỳ vọng: ["digitalmarket","P2A","SMSMO","REJECTED_LOGS"]

# Đếm log của P2A trong 5 phút qua
curl -s --data-urlencode 'query=sum(count_over_time({service="P2A"}[5m]))' \
  'http://localhost:3100/loki/api/v1/query' | jq
```

### 7.3. Verify Maturity Classification

```bash
# Phân bố maturity 1h qua
curl -s --data-urlencode 'query=sum by (maturity) (count_over_time({service!="REJECTED_LOGS"}[1h]))' \
  'http://localhost:3100/loki/api/v1/query' | jq
```

Hoặc trong Grafana **Explore** chọn datasource Loki, paste:

```
sum by (service, maturity) (count_over_time({maturity!="SCORE_EVENT"}[1h]))
```

### 7.4. Verify Scoring Engine

```bash
docker compose logs -f scoring-engine
```

Sau khoảng 5 phút sẽ thấy log dạng:

```
=== Scoring cycle start ===
Service=digitalmarket Score=97 Trend=HEALTHY (lat=100 err=99 func=100 res=100 anom=100 usr=69)
Service=P2A Score=96 Trend=HEALTHY (lat=100 err=100 func=100 res=60 anom=100 usr=100)
Service=SMSMO Score=0 Trend=LOW_MATURITY (log_count_15m thấp, rejected_15m cao)
=== Scoring cycle end ===
```

Trên dashboard **01. Service Health Overview** sẽ thấy heatmap điểm số.

---

## 8. Kịch bản test thu thập số liệu cho Chương 4

Tất cả số liệu dưới đây **phải được đo trực tiếp** và ghi lại — không bịa.

### Test 1: Throughput pipeline end-to-end

```bash
# Đếm tổng dòng đã đẩy vào Kafka trong 10 phút
START=$(date +%s)
docker compose exec kafka kafka-run-class kafka.tools.GetOffsetShell \
  --broker-list localhost:9092 --topic raw-logs --time -1 | tee /tmp/offset_start.txt
sleep 600
docker compose exec kafka kafka-run-class kafka.tools.GetOffsetShell \
  --broker-list localhost:9092 --topic raw-logs --time -1 | tee /tmp/offset_end.txt
# Tính delta = end - start, chia 600 -> events/giây
```

Ghi lại để vào Bảng 4.x.

### Test 2: Độ chính xác Maturity Classification

Trên VM:

```bash
# Lấy 200 mẫu ngẫu nhiên từ Loki có maturity đã được Vector gán
curl -s --data-urlencode 'query={service=~"digitalmarket|P2A|SMSMO|REJECTED_LOGS"} | json' \
  --data-urlencode 'limit=200' \
  'http://localhost:3100/loki/api/v1/query_range?start=NOW-1h&end=NOW' \
  > /tmp/sample_200.json
```

→ Trên máy bạn, **tự gán nhãn ground truth** cho 200 mẫu (mở file JSON, đọc từng dòng, ghi nhãn L0–L5 vào cột riêng). So với cột `maturity` Vector đã gán → tính ma trận nhầm lẫn.

Có thể viết script Python so sánh hai cột.

### Test 3: Latency end-to-end

```bash
# Inject 1 log có timestamp đặc biệt
echo "$(date '+%Y-%m-%d %H:%M:%S.%3N') [INFO] (test.Marker):1 - TEST-LATENCY-$(date +%s)" \
  | sudo tee -a /var/log/apps/digitalmarket/test_latency.log

# Đợi 5 giây, đếm thời gian từ khi inject đến khi log lên Loki
sleep 5
curl -s --data-urlencode 'query={service="digitalmarket"} |= "TEST-LATENCY"' \
  'http://localhost:3100/loki/api/v1/query' | jq '.data.result[0].values[-1][0]'
# Kết quả là timestamp Loki ghi nhận → so với timestamp trong dòng log → ra latency
```

Lặp lại 100 lần để có p50, p95, p99.

### Test 4: Resource utilization

```bash
docker stats --no-stream --format "table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.NetIO}}"
```

Chạy lệnh trên mỗi 1 phút trong 30 phút, lưu vào file CSV.

### Test 5: Dung lượng MinIO theo thời gian

```bash
docker compose exec minio mc du local/loki-chunks
# Ghi lại số bytes mỗi giờ
```

---

## 9. Stop / Restart / Cleanup

```bash
# Tạm dừng (giữ data)
docker compose stop

# Khởi động lại
docker compose start

# Xem log realtime của 1 service
docker compose logs -f vector-aggregator

# Xóa toàn bộ (mất data) - chỉ dùng khi reset hoàn toàn
docker compose down -v
```

---

## 10. Xử lý sự cố thường gặp

| Triệu chứng | Nguyên nhân | Cách xử lý |
|---|---|---|
| Loki không up: `failed to connect to MinIO` | MinIO chưa healthy | `docker compose restart loki` sau khi MinIO sẵn sàng |
| Vector Agent log: `permission denied` | Mount log không có quyền đọc | `sudo chmod -R a+r /var/log/apps` |
| Kafka chậm khởi động | RAM thấp | Tăng RAM VM lên 16 GB, restart Kafka |
| Scoring Engine log `connection refused` | Loki chưa ready | Sẽ tự retry sau 5 phút |
| Grafana không thấy data | Datasource sai URL | Vào Grafana → Configuration → Data Sources → Loki → URL phải là `http://loki:3100` |
| Maturity toàn L5 | Regex không khớp format thật | Sửa `vector-aggregator/vector.toml`, thêm pattern phù hợp |

---

## 11. Sau khi test xong: ghi số liệu cho Chương 4

Tất cả bảng số trong Chương 4 (throughput, latency p50/p95/p99, resource usage, confusion matrix, dung lượng MinIO) **phải lấy từ kết quả test thực** ở Mục 8 — không tái sử dụng số dự đoán từ bản nháp.

Khi đã có số liệu thật, gửi lại cho mình (gửi từng bảng kết quả), mình sẽ viết Chương 4 mới với đúng số đo của bạn.

---

## Phụ lục: Topology container

```
   Host VM (8 vCPU, 16 GB RAM)
   |
   +-- Docker network: smartlog-net
       |
       +-- kafka (9092, 9093)
       +-- kafka-ui (8080)
       +-- minio (9000, 9001)
       +-- loki (3100)
       +-- vector-aggregator (8686)
       +-- vector-agent (mount /var/log/apps:ro)
       +-- grafana (3000)
       +-- scoring-engine (no port - chỉ outbound)
```
