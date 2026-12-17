# Hệ thống kiểm kê kho bằng hình ảnh — bản local hợp nhất

Phần mềm nhận ảnh camera IP, phát hiện kiện/marker, hiệu chỉnh, hạn chế ghi trùng, kiểm kê theo phiên/ngày và xuất báo cáo. Không điều khiển phương tiện.

## Bắt đầu

Giữ PostgreSQL chạy, mở `start_project.bat` một lần để khởi động backend cổng8000 và React cổng5173. Dừng bằng Ctrl+C trong từng cửa sổ. Cấu hình thật ở config, dữ liệu ở data/captures được giữ nguyên khi hợp nhất.

## Bản đồ nguồn

| Vị trí | Vai trò |
|---|---|
| backend/app | API, xác thực/quyền kho, nghiệp vụ, lưu trữ và pipeline thị giác; xem README trong thư mục. |
| frontend/src | React chia theo app/features/shared/styles; xem README trong thư mục. |
| tools | Sao lưu/phục hồi, kiểm tra local, chẩn đoán camera và các lệnh bảo trì ổn định. |
| tests | Tất cả bộ kiểm thử đang duy trì và dữ liệu thử dùng chung; xem tests/README.md. |
| docs | Kiến trúc, ghi chú từng file, quyết định giữ/chuyển/lưu trữ và minh chứng. |
| data, captures, config | Dữ liệu kho và cấu hình thật; không xóa thủ công. |
| .venv, frontend/node_modules | Môi trường đang dùng; không bóc DLL/LIB/CUDA để giảm dung lượng. |
| archive | Nghiên cứu/minh chứng lịch sử còn cần giữ. |

## Tra cứu file

Mở `docs/file_guide/INDEX.html`; CSV từng file là `docs/file_guide/FILES.csv`. Vai trò mã nguồn có ở docs/file_roles.json. Danh sách quyết định cho toàn bộ kiểm kê ban đầu ở docs/file_decisions.csv. Quét lại ghi chú: `python -B tools/project.py audit`.

## Kiểm tra

Chạy `python -B tools/project.py check`; các bài thử tách khỏi kho thật. UI/native, GPU, tải và PostgreSQL có phạm vi riêng trong tests/README.md. Kiểm tra không đạt thì đọc báo cáo, không đổi hash cho qua.

## Bảo trì

Cập nhật tiếp theo dùng một bản phát hành đầy đủ và một trình cài bên ngoài dự án. Các module chức năng được duy trì ở đường dẫn ổn định, không tạo lại hàng loạt thư mục bộ cài theo từng chỉnh sửa. Trình cài hợp nhất lưu toàn bộ nguồn cũ vào một ZIP phục hồi có kiểm chứng trước khi bỏ bản rời; giữ biên bản và bản phục hồi đó. Bản phát hành nguồn không thay thế sao lưu mã hóa đầy đủ cơ sở dữ liệu/mô hình.
