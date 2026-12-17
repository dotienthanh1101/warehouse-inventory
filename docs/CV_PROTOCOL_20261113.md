> Tài liệu gốc theo ngày trong tên file; đường dẫn công cụ đã cập nhật cho bản hợp nhất. Kết quả lịch sử không được tính là lần đo mới.

# Bộ ảnh kiểm định mới — FR-17 / NFR-07

## Mục tiêu và nguyên tắc

Đo bằng mã đang chạy, không chỉnh ngưỡng theo bộ kiểm định. Tách số đọc nhãn, tự khoanh vùng và so sánh. Không gọi điểm cosine là phần trăm chính xác. Không dùng lại bộ AD/EH hoặc F/G trước đây như dữ liệu độc lập mới.

Không sửa React/backend hoặc DB. Chỉ thêm công cụ dưới `tests/vision` và tài liệu mới trong `docs`. Khi đo GPU cần dừng backend để hai tiến trình không tranh VRAM; PostgreSQL có thể tiếp tục chạy. Công cụ chỉ dùng mô hình đã có cache, chặn truy cập mạng trong tiến trình đo. Nếu thiếu mô hình hoặc nguồn không khớp, dừng và ghi lý do, không coi đó là vật mới.

## Chuẩn bị 16 ảnh

Dùng 4 vật vật lý mới A, B, C, D. A và B là hai vật khác nhau nhưng giống bao bì/cùng loại, mang cùng ID marker. C và D có thể khác loại. Giữ nguyên ID của từng vật qua các góc chụp.

| Ảnh | Nội dung | Gán nhãn vật và marker |
| --- | --- | --- |
| 01–04 | Mỗi vật A/B/C/D chụp riêng chính diện | Một vùng toàn vật/ảnh; nhập ID thực của marker nhìn thấy. |
| 05–08 | Chụp lại từng vật ở góc nghiêng | Giữ mã vật vật lý A/B/C/D, đánh dấu điều kiện “Góc nghiêng”. |
| 09–12 | Chụp lại từng vật ở điều kiện khó có kiểm soát | Thiếu sáng, mờ nhẹ hoặc che một phần. Ghi đúng điều kiện; không bỏ mẫu lỗi. |
| 13 | A và B cùng một ảnh, tách ranh giới | Hai vùng A/B; cùng ID loại hàng vẫn là hai đơn vị. |
| 14 | Một vật có hai nhãn cùng ID | Một vùng vật; trường ID nhãn ví dụ `23,23`. |
| 15 | Nền trống, không vật/marker | Không vẽ vùng vật; không nhập marker; chọn “Nền trống”. |
| 16 | Nền và marker rời, không có vật mang hàng | Không vẽ vùng vật; nhập ID marker thật; chọn “Chỉ marker rời”. |

Chụp bằng nguồn camera hiện có. Nếu dùng React, chỉ chụp/phân tích và lưu ảnh gốc; **không cần kiểm tra trùng hoặc ghi các ảnh thử vào phiên**. Có thể dùng ảnh chụp bằng camera điện thoại nếu đúng nguồn, điều kiện và chưa dùng chỉnh ngưỡng. Chọn file ảnh gốc, không phải ảnh có khung/nhãn phần mềm vẽ sẵn. Đảm bảo nguồn/quyền ảnh cho phép dùng trong đồ án.

## Gán nhãn

Chạy `run.py --prepare` để tạo `docs/cv_dataset_<mốc>/label.html`, mở bằng Edge/Chrome. Công cụ hoạt động ngoại tuyến:

1. Chọn 16 ảnh gốc. Mỗi ảnh JPEG/PNG tối đa 12 MiB, 16 megapixel; tối đa 24 ảnh cho bộ nhỏ này.
2. Nhập tất cả ID nhãn thực tế nhìn thấy trong ảnh, kể cả nhãn bị che một phần; nhãn lặp ghi lặp, ví dụ `23,23`. Nếu không có nhãn, để trống.
3. Nhập mã **vật vật lý**, ID loại hàng và kéo một khung quanh toàn bộ vật; có thể nhập tọa độ nếu không muốn kéo chuột. Cùng vật đổi góc giữ A; vật khác cùng bao bì dùng B. Mỗi vật chỉ một vùng trong mỗi ảnh.
4. Marker rời/nền trống không khoanh thành vật. Vùng che nhãn là phần riêng nếu nhãn chưa đọc được cần loại khỏi nhánh ngoại quan, không tăng số vật.
5. Xác nhận tính độc lập và có cặp vật giống bao bì. Lưu `dataset.json`; có thể lưu dở và nạp lại. Dữ liệu không tự lưu khi đóng tab. File chứa cả ảnh và nhãn, không gửi ra mạng.
6. Chạy `--validate` trước khi `--evaluate`. Công cụ từ chối ảnh trùng byte, nhãn sai, thiếu các ca tối thiểu hoặc thiếu lượt vật mới có gallery khác vật.

Không coi việc gán nhãn thủ công là kết quả nhận dạng tự động. Công cụ kiểm tra cấu trúc; tính đúng nhãn và tính độc lập vẫn do người thu thập xác nhận.

## Chạy đo trên PowerShell

Sau khi lưu file vào `docs/cv_dataset_latest.json`, chạy kiểm tra nhãn (backend/frontend có thể vẫn chạy):

```powershell
Set-Location -LiteralPath "D:\Hệ thống kiểm kê kho bằng hình ảnh\warehouse_inventory"
.\.venv\Scripts\python.exe .\tools\local_acceptance_20261113\run.py --validate ".\docs\cv_dataset_latest.json"
```

Khi nhãn đủ và không còn tác vụ đang xử lý, dừng **backend bằng Ctrl+C**. Đo và khởi động lại trong cùng cửa sổ:

```powershell
Set-Location -LiteralPath "D:\Hệ thống kiểm kê kho bằng hình ảnh\warehouse_inventory"
try {
    .\.venv\Scripts\python.exe .\tools\local_acceptance_20261113\run.py --evaluate ".\docs\cv_dataset_latest.json"
} finally {
    .\.venv\Scripts\python.exe -m uvicorn backend.app.daily_api:app --host 127.0.0.1 --port 8000 --no-access-log
}
```

Không cần dừng frontend. Nếu frontend chưa chạy, mở PowerShell khác:

```powershell
Set-Location -LiteralPath "D:\Hệ thống kiểm kê kho bằng hình ảnh\warehouse_inventory\frontend"
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Công cụ in tiến độ từng ảnh/cặp cảnh. Lần nạp mô hình đầu chậm hơn; không tự hạ độ phân giải hoặc đổi ngưỡng để làm kết quả đẹp hơn. Không gọi camera hoặc ghi/chốt kho thật.

## Đọc kết quả

- **Đề xuất vùng:** ghép một-một vùng thật với vùng dự đoán tại IoU ≥ 0,5. Một vùng dự đoán không được tính đúng cho hai vật. Báo thiếu/thừa vùng, sai số số lượng và số vùng đúng ID; không gọi đây là mAP.
- **Marker:** so số lần xuất hiện từng ID thật với số lần đọc được, không gộp nhãn trùng ID. Đây không phải chứng nhận định vị góc nhãn.
- **Gallery:** chọn lượt đầu của mỗi vật làm tham chiếu. Lượt vật mới dùng các vật khác; lượt chụp lại dùng cả tham chiếu cùng vật. Không so ảnh với chính nó. Rà toàn bộ các vùng tham chiếu của gallery, không lấy top-k.
- **Tự chọn mới:** chỉ khi mọi cặp tham chiếu đều `new_candidate`. Một cặp chưa rõ hoặc lỗi chặn tự chọn mới. Quy tắc này đã được đối chiếu với thân hàm `create_check` hiện có bằng 39 tổ hợp kết quả trong kiểm thử chuẩn bị.
- **Lỗi quan trọng:** `repeat_false_auto_new` là lượt chụp lại bị đề xuất mới. `novel_auto_new / novel` là tỷ lệ tự chọn mới đúng trên vật mới. `manual_review / total` là tỷ lệ cần người kiểm tra; lỗi chạy báo riêng.
- **Nghi trùng khác vật:** báo riêng số cặp khác vật bị nghi trùng. Hệ thống không tự gộp; không gọi mọi nghi trùng là lỗi cộng tồn.
- **Thời gian:** có lượt đầu, p95 lượt phân tích sau, p95 đối chiếu theo cặp cảnh; không phải độ trễ toàn workflow/người dùng.
- **Trạng thái:** `measured_not_general_certification` nghĩa chạy xong phép đo, không có nghĩa mọi tiêu chí CV đã đạt. `incomplete_runtime_errors` hoặc `incomplete` chưa đủ để nghiệm thu.

Kết quả nằm trong `docs/cv_acceptance_<mốc>/report.html` và `results.json`. Gửi `results.json` để phân tích lỗi cụ thể trước khi quyết định sửa thuật toán. Ngưỡng/mô hình không được tự chỉnh bằng chính bộ kiểm định này rồi gọi kết quả là độc lập.
