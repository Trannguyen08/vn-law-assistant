# LegalVN — Postman & Newman API Test Suite

Bộ kiểm thử API tự động gồm 5 nhóm chức năng (**Health**, **Public Updates**, **Calculators & Contract/Diff BVA**, **Chat RAG SSE & Document Viewer**, **Admin Auth Security 401/200**).

## Cách chạy bằng Newman CLI

```bash
# Chạy kiểm thử nhanh qua npx (không cần cài global)
npx --yes newman run tests/postman/LegalVN.postman_collection.json \
  -e tests/postman/LegalVN.local.postman_environment.json \
  --reporters "cli,junit" \
  --reporter-junit-export reports/newman-junit.xml
```

- Bạn cũng có thể import trực tiếp 2 file JSON trong thư mục này vào **Postman Desktop** để chạy Interactive Collection Runner.
