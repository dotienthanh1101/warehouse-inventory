# Bộ ảnh hiện có — 14 ảnh, 3 vật thật

Người chụp xác nhận A/B là cùng lon đóng/mở nắp. Đáp án đúng là A xuyên suốt 6 ảnh của lon; C là lọ muối chấm, D là chai tương ớt. Ảnh chung gồm C và D. Ảnh nền không vật là img-09. Không cần bổ sung ảnh.

Gói bản 3 có sẵn file đã sửa `tests/vision/datasets/real_camera_20261117.json`, giữ nguyên byte ảnh và vùng khoanh. Không dùng bản JSON cũ còn gán B thành một lon thứ hai. A/C/D là đáp án vật lý để chấm, không cấp mã hàng cho hệ thống.

## Kiểm tra dữ liệu nếu muốn, chưa chạy mô hình

Giữ backend/React/PostgreSQL chạy:

```powershell
Set-Location -LiteralPath "D:\Hệ thống kiểm kê kho bằng hình ảnh\warehouse_inventory"
$env:PYTHONUTF8 = "1"
.\.venv\Scripts\python.exe .\tools\local_acceptance_20261113\run_real.py --validate ".\docs\cv_dataset_real_no_markers.json" --without-markers --current-set
```

Thông báo phạm vi partial và missing_coverage là ghi nhận bộ hiện có chỉ có 3 vật. Tùy chọn --current-set cho phép đo đúng tập được yêu cầu, vẫn giữ kiểm tra byte/kích thước ảnh, nhãn, tọa độ, nguồn mã, nguồn ảnh thật và có lượt mới/chụp lại. Không tự biến bộ này thành nghiệm thu đầy đủ.

## Đo AI trên GPU đang cài

Đợi tác vụ ảnh kết thúc. Dừng **backend cổng 8000 bằng Ctrl+C**, giữ React và PostgreSQL:

```powershell
Set-Location -LiteralPath "D:\Hệ thống kiểm kê kho bằng hình ảnh\warehouse_inventory"
$env:PYTHONUTF8 = "1"
try {
    .\.venv\Scripts\python.exe .\tools\local_acceptance_20261113\run_real.py --evaluate ".\docs\cv_dataset_real_no_markers.json" --without-markers --current-set
} finally {
    .\.venv\Scripts\python.exe -m uvicorn backend.app.daily_api:app --host 127.0.0.1 --port 8000 --no-access-log
}
```

Gửi `results.json` ở dòng GUI LAI. Dùng mô hình/cache hiện cài; không tải qua mạng hoặc sửa thuật toán/ngưỡng. Không gọi API kho/database hoặc ghi/chốt phiên. Nếu mã xử lý ảnh không khớp, dừng và gửi thông báo, không tự sửa hash.

## Đọc đúng kết quả

Phạm vi đầu vào: 14 ảnh, 3 vật, 14 lượt vật xuất hiện; 3 truy vấn mới, 11 truy vấn chụp lại, 39 cặp đối chiếu. Đây không phải điểm chính xác. Công cụ sẽ đo và ghi vùng thiếu/thừa, nhầm mới khi chụp lại, tỷ lệ cần duyệt và thời gian.

Không có marker: đọc mã/đúng loại, một vật nhiều nhãn và marker rời là chưa kiểm tra. Không có cặp hai vật riêng giống bao bì đã được xác nhận: chưa kết luận trường hợp đó. Mở/đóng nắp của cùng lon là thay đổi ngoại quan của **một vật**, không phải cặp hai vật mới.

Gallery đối chiếu cố định và vùng gán đúng dùng để đo đối chiếu riêng; không thay thế nghiệm thu toàn luồng kiểm kê, chất lượng mọi kho, mạng camera hay tải 100 người dùng. Nguồn ảnh/tính độc lập do người thu thập xác nhận.

Trạng thái readiness đã nhận: mã nhận dạng 14/11 khớp; nguồn UI/bản build khớp biên bản 734 kiểm tra trình duyệt đạt. Readiness không chứa phép đo chất lượng AI trên bộ ảnh này.

Các chế độ kiểm định chuẩn trước vẫn giữ nguyên; --current-set không được dùng ở chế độ có marker. Nếu mở trang gán nhãn để sửa tiếp, nạp lại dataset hiện có; không tạo mã B cho trạng thái mở nắp.
