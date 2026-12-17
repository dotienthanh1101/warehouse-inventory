# Công cụ vận hành

| Lệnh/file | Vai trò |
|---|---|
| project.py audit | Quét metadata và cập nhật sổ tra cứu HTML/CSV. Không tự xóa. |
| project.py check [--ui] | Chạy bộ kiểm tra local; xem tests/README.md cho dependencies và phạm vi. |
| acceptance.py | Điều phối nghiệm thu/chẩn đoán AI ở tests/vision. |
| check_local_integrity.py | 26 tình huống giao dịch SQLite thật trong kho tạm, không dùng kho thật. |
| check_local_readiness.py | Ghi phiên bản và điều kiện sẵn sàng; không xuất mật khẩu. |
| inspect_storage.py | Chỉ đo dung lượng/hạn mức. |
| check_camera_ui_perf.py | Đo hiển thị camera thật ở phiên Edge riêng; không ghi kiểm kê. Dùng Node test dependencies ở tests/frontend/node_modules nếu đã cài. |
| [check_camera_1080.py](check_camera_1080.py) | Đo camera LAN, FFmpeg và bộ mã hóa. Chạy từ thư mục gốc bằng `python tools/check_camera_1080.py`. |
| camera_helpers.py | Chuẩn bị địa chỉ camera LAN cho check_camera_1080.py. |
| [find_missing_evidence.py](find_missing_evidence.py) | Tìm ảnh minh chứng bị thiếu trong dự án và tệp ZIP. Chạy từ thư mục gốc bằng `python tools/find_missing_evidence.py`. |
| full_project_backup.py, recover_full_project.py | Sao lưu mã hóa/phục hồi toàn dự án, gồm nguồn/môi trường/mô hình và dữ liệu theo cấu hình. Dừng backend khi thao tác. |
| backup_core.py, full_backup_crypto.py, system_backup.py, check_system_backup.py | Thành phần hỗ trợ sao lưu/đối chiếu; không di chuyển lẻ. |
| setup_accounts.py | Cấu hình tài khoản/xác thực; chỉ chạy đúng mục đích. |
| fix_sqlite_import.py | Công cụ sửa sự cố nhập SQLite đã có; không tự chạy lại như một bước khởi động. |

Không tạo thêm thư mục installer theo từng chỉnh sửa. Bản phát hành tiếp theo dùng trình cài duy nhất ở gói phát hành bên ngoài dự án. Các lệnh nêu trên là công cụ chức năng, không phải các gói vá cần cài nối tiếp.
