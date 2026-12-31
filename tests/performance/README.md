# LegalVN — k6 Performance Testing Suite

Kịch bản kiểm thử tải chuẩn bằng **k6** với 3 profile (`smoke`, `load`, `stress`) và SLA `thresholds` rõ ràng:
- `http_req_failed < 1%`
- `health` P95 `< 500ms`, `updates` P95 `< 1500ms`, `calculator` P95 `< 1500ms`, `chat` P95 `< 5000ms`.

## Cách chạy

### 1. Dùng k6 cài sẵn trên máy
```bash
# Smoke test (1 VU, 15s)
k6 run -e SCENARIO=smoke -e BASE_URL=http://127.0.0.1:8000 tests/performance/k6_load_test.js

# Load test (tăng dần tới 30 VUs, 60s)
k6 run -e SCENARIO=load -e BASE_URL=http://127.0.0.1:8000 tests/performance/k6_load_test.js

# Stress test (tăng dần tới 100 VUs)
k6 run -e SCENARIO=stress -e BASE_URL=http://127.0.0.1:8000 tests/performance/k6_load_test.js
```

### 2. Dùng Docker (không cần cài k6 trên Windows)
```powershell
New-Item -ItemType Directory -Force reports | Out-Null
docker run --rm -i -v "${PWD}:/work" -w /work grafana/k6 run -e SCENARIO=smoke -e BASE_URL=http://host.docker.internal:8000 tests/performance/k6_load_test.js
```
