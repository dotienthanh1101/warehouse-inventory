# V8.0 — 08/12/2026 — ứng viên kiểm định
Mốc V7.9.3. Không thay đổi quy tắc chốt phiên/ngày, schema PostgreSQL/SQLite,
luồng camera, trọng số mô hình detector, ngưỡng tương đồng hay nguồn dữ liệu chuẩn.

- Kiểm đếm: 3 trạng thái nghiệp vụ như V7.9.3; lỗi hệ thống riêng và không được ghi.
  +0 không liên kết chỉ khi phiên có kiện thực sự đã ghi và ảnh nghi trùng không phải bản nháp chưa ghi.
  Số xác nhận +0 trong một ảnh không được vượt số kiện vật lý đã ghi trong phiên.
  Lưu manual_unlinked trong biên nhận; không tạo liên kết giả.
  Đọc lịch sử biên nhận và instance trong cùng snapshot SQLite, bỏ qua bản sao JSON đã ghi.
  Từ chối bản nháp hoặc biên nhận không khớp cấu trúc.
  Kiểm tra SHA-256 ảnh mới và ảnh lịch sử trước khi ghi; kiểm tra lại phiên và bản nháp sau suy luận.
  Chỉ trả dữ liệu đối chiếu gọn qua hàng đợi, giữ điểm ghép đầy đủ trong hồ sơ địa phương.
- AI: cache RAM giới hạn 512 vector và 256 nhánh ghép điểm (tối đa 32 MiB cho điểm), phân kho, khóa theo nội dung đầu vào thực,
  thiết bị và đối tượng model. Cache hit không chuyển model lên GPU. Không bỏ qua ứng viên khác ID, không sàng lọc top-k chưa kiểm định.
  Tái sử dụng hình học khi đầu vào hoàn toàn giống; cache giao nhau giới hạn 128 vùng mỗi cảnh.
  Hiển thị lý do thiếu dữ liệu của chính kiện đang xét.
  Chỉ bỏ LoFTR khi mọi cặp trong nhóm chắc chắn không đủ chất lượng theo quy tắc hiện hành.
  Vùng quá nhỏ trả chất lượng kém thay vì lỗi cả nhóm. Giữ cảnh báo giao nhau khi chưa đủ bằng chứng.
- Grounding DINO: bỏ lượt thứ hai khi lượt đầu không có ứng viên hợp lệ; giữ nhánh nested độc lập. Tái dùng tensor CPU cùng crop sau kiểm tra parity theo prompt; giải phóng output cũ giữa forward. LoFTR tái dùng fingerprint cảnh bất biến.
- OSD: biến môi trường WAREHOUSE_OSD_REGION mặc định giữ vùng cũ; JSON null để tắt,
  hoặc [x1,y1,x2,y2] chuẩn hóa 0–1. Không tự sửa cấu hình đang chạy.
- Bảo vệ đọc ảnh, bản nháp, kết quả đối chiếu và DB chỉ đọc admin: từ chối liên kết/reparse point trong kho. Không thay đổi luồng camera.
- API: các endpoint suy luận đồng bộ cũ trả 409 hướng dẫn /api/tasks; worker vẫn dùng lõi cũ.
  Khóa hiệu chỉnh theo 256 nhóm kho, có thể va chạm nhóm nhưng không tăng số khóa vô hạn.
  Giữ một tiến trình, một hàng đợi GPU.
- UI: tách DuplicateReview.jsx, giữ duy nhất ảnh tham chiếu tốt nhất và hai nút quyết định.
- Kiểm thử: cập nhật fixture cũ, bỏ phụ thuộc đường dẫn V5; thêm kiểm tra cache, OSD,
  giao kèo frontend/backend, xác nhận không ghi khi lỗi.
- Môi trường: requirements-vision.txt dựa trên snapshot Windows, không cài đè CUDA.
- Không xóa archive, ảnh, DB, dữ liệu hoặc backup. Không đổi các số đo lịch sử.

Chưa xác nhận: build Vite thực tế, tất cả backend test cần OpenCV/psycopg, GPU thật,
50 ảnh trước/sau, tốc độ phiên nhiều ảnh, camera LAN thực, holdout độc lập mới.
Bộ cài dự kiến tự kiểm định và quay lại V7.9.3 nếu không đạt; không coi việc
cập nhật SHA-256 mô tả nguồn là bằng chứng kiểm định AI. Sàng lọc LoFTR theo
ngoại quan, thay ngưỡng chồng lấn, phân rã toàn bộ UI và dọn archive chưa triển khai:
cần dữ liệu đo và kiểm tra phụ thuộc; ưu tiên độ chính xác và bảo toàn dữ liệu.

- Bộ cài sửa bước kiểm tra chẩn đoán: xác minh riêng báo cáo lịch sử nguyên bản và nguồn hiện tại; không gán kết quả đo cũ cho V8.0. Kiểm định 50 ảnh trước/sau vẫn bắt buộc.
