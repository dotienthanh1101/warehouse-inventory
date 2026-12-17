# Kiến trúc và ranh giới dữ liệu

```mermaid
flowchart TD
  UI["React: user / admin"] --> API["FastAPI: daily_api và các router"]
  API --> BIZ["Ngày, phiên, danh mục, quyền kho"]
  API --> QUEUE["Hàng đợi xử lý ảnh"]
  QUEUE --> CV["Grounding DINO · OpenCV ArUco · tinh chỉnh vùng"]
  QUEUE --> MATCH["DINOv2 · LoFTR · RANSAC"]
  BIZ --> DB["PostgreSQL tài khoản / SQLite từng kho"]
  CV --> REVIEW["Bản nháp: hiệu chỉnh và duyệt"]
  MATCH --> REVIEW
  REVIEW --> BIZ
  API --> FILES["Ảnh và bản nháp trên ổ đĩa"]
```

| Phần | Điểm nguồn | Công cụ và trách nhiệm |
|---|---|---|
| Giao diện | frontend/src/app, features, shared, styles | React/Vite; trạng thái, kiểm tra ảnh, phiên/ngày, admin, báo cáo. |
| Thu nhận camera | backend/app/camera, frontend/src/features/camera | Camera IP LAN qua OpenCV/FFmpeg; canvas xem trước. Không chạy AI trên mọi frame. |
| Phát hiện kiện/nhãn | backend/app/vision | Grounding DINO Tiny và OpenCV ArUco DICT_4X4_250; đề xuất vùng và ID loại hàng. |
| So trùng | backend/app/comparison | DINOv2 Small, LoFTR indoor và hình học RANSAC; không gộp hai vật chỉ vì cùng ID loại hàng. |
| Điều phối GPU | backend/app/tasks | Hàng đợi và worker; giữ giới hạn/cách xử lý đã có. |
| Nghiệp vụ | *_service.py, *_repository.py, database.py | Đơn vị hàng, nguồn gốc ghi nhận, phiên/ngày và đối soát; user chỉ ghi vào kho đúng quyền. |
| Tài khoản/admin | auth_*, admin_warehouse_api.py, warehouse_scope.py | PostgreSQL, phiên xác thực, CSRF, cách ly kho; admin xem dữ liệu theo quyền. |
| Lưu trữ | data, captures, config | Dữ liệu thật và cấu hình riêng, không nằm trong payload cập nhật nguồn. |
| Trọng số/môi trường | .venv, cache Hugging Face/Torch ngoài dự án | Giữ nguyên. Gói nguồn không mang kèm trọng số hay thay CUDA. |
| Kiểm thử | tests; tools/check_local_integrity.py | SQLite/API/React fixture, kiểm tra dữ liệu ảnh và các bài GPU/tải riêng. |

ID marker là ID loại hàng. Định danh từng đơn vị vật lý và quyết định mới/trùng được quản lý theo nghiệp vụ; nhãn tay chỉ là đáp án đánh giá, không cấp ID cho AI.
