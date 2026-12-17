# Kiểm thử được duy trì

| Vị trí | Phạm vi | Cách chạy |
|---|---|---|
| backend | 46 tình huống API, dấu vết, cách ly kho, storage và điều kiện local. Bài HTTP chạy ASGI với tài khoản thử, không cần httpx/httpx2. | python -B -m unittest discover -s tests/backend -v |
| ../tools/check_local_integrity.py | 26 giao dịch SQLite thật trong kho tạm, cạnh tranh ghi, rollback, ngày/phiên. | python -B tools/check_local_integrity.py |
| vision/tests | 42 trường hợp nhãn/chính sách vùng và an toàn phân loại trùng; có mô hình giả lập trong test, không thay nghiệm thu CUDA. | python -B -m unittest discover -s tests/vision/tests -v |
| vision/datasets | Một bản ảnh mô phỏng và một bản camera thật đã dùng sửa lỗi. | Xem vision/README.md |
| frontend | 60 thao tác user/admin, 5 vòng đời camera, logic biểu đồ và trình duyệt native đa kích thước. | python -B tools/project.py check --ui |
| sessions | Kiểm thử chỉ số phiên SQLite và SELECT PostgreSQL chỉ đọc. | python -B tests/sessions/check_session_insights.py --project . |
| load/api_100 | 100 tài khoản đọc API, DB/kho thử riêng. | python -B tests/load/api_100/run.py |
| load/detection_gpu | Hàng đợi phân tích ảnh CUDA. | python -B tests/load/detection_gpu/run.py |
| load/duplicate_gpu | Hàng đợi so sánh trùng CUDA. | python -B tests/load/duplicate_gpu/run.py |
| structure | Hợp đồng đường dẫn, helper, nguồn AI bất biến, manifest và phạm vi gói. | python -B -m unittest discover -s tests/structure -v |

Chạy bộ kiểm tra cơ bản: `python -B tools/project.py check`.

Trên Windows, bài dùng metadata kiểm tra việc bỏ qua junction và mục phi chuẩn. Hai bài tích hợp symlink/FIFO thật chỉ được bỏ qua nếu không đủ quyền hoặc hệ điều hành không hỗ trợ.
Muốn kiểm tra UI bằng Node, cài công cụ kiểm thử riêng một lần: `npm ci --prefix tests/frontend --ignore-scripts --no-audit --no-fund`, rồi chạy với `--ui`. Không dùng bộ test làm dữ liệu kho thật. Không chạy worker GPU trực tiếp.

Các tệp baseline.json trong tests/load lưu mốc lịch sử. Kiểm thử tải kiểm tra cú pháp và các điểm vào backend trước khi tạo kho tạm. Hai bài GPU vẫn đối chiếu mã xử lý ảnh với tests/vision/source_manifest.json.

Chạy `python -B tests/load/storage_scale.py` để tạo kho tạm có 5.000 ảnh mẫu và 5.000 bản nháp, so sánh với quét đầy đủ và tự dọn dữ liệu thử. Lệnh `python -B tests/load/soak.py` kiểm tra ASGI và SQLite cách ly trong 24 giờ. Tệp progress.json cập nhật mỗi 30 giây. Trạng thái running với thời gian cập nhật đã cũ không chứng minh bài thử còn chạy. Chỉ sử dụng kết quả passed khi đủ thời gian.
