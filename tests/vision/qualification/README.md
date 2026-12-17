# Kiểm định AI trên ảnh kho mới

Chạy từ thư mục gốc dự án. Công cụ làm việc ngoại tuyến, không tự triển khai. Xem [kết quả trên ảnh công khai mới](../../../docs/test_reports/parcel2d_e31f08df68/report.md) và [kết quả trên các tập cũ](../../../docs/test_reports/combined_a8ab73f732/report.md).

## Đo lại trên bộ công khai đã tải

Dùng các phần ZIP trong docs/test_reports, giữ backend dừng khi đo GPU. Chạy lần lượt trong PowerShell.

```powershell
$python = ".\.venv\Scripts\python.exe"
$folder = "tests/vision/qualification"
& $python -X utf8 -B "$folder/gallery_audit.py"
& $python -X utf8 -B "$folder/parcel_audit.py"
& $python -X utf8 -B "$folder/tampar_audit.py"
& $python -X utf8 -B "$folder/overlap_audit.py"
& $python -X utf8 -B "$folder/edge_audit.py"
& $python -X utf8 -B "$folder/tampar_edges.py"
```

Hai lệnh cuối phát lại khung đã lưu của đợt đo đầu để so đa giác trên cùng đầu vào. Không cộng thời gian các lệnh này vào mức tăng tốc. Bộ kiểm tra danh tính dùng hai lượt đảo thứ tự, kiểm tra kết quả từng cặp khi bật lưu đặc trưng rồi tính trung vị.

## Đo trên camera kho

1. Mở [trang nhập nhãn cho bộ có mã](../../../docs/real_camera_20261216_134223_8cb61aea/label_real.html). Dùng ảnh lưu từ camera mạng kho. Hướng dẫn HUONG_DAN.md cạnh trang này dành cho bộ cũ không mã.
2. Nên chuẩn bị 16 ảnh độc lập, ít nhất 4 kiện thật, mỗi kiện xuất hiện từ 3 ảnh. Lấy hai kiện cùng loại, cùng mã và giống nhau. Bổ sung cảnh nhiều kiện, mã lặp, góc nghiêng, che khuất, thiếu sáng, nền trống và tem rời. Giữ một ID vật lý xuyên suốt cho từng kiện. Khoanh đủ từng vật, ghi các mã nhìn thấy và xuất dataset_real.json.
3. Kiểm tra nhãn trước. Thay đường dẫn trong lệnh bằng vị trí tệp đã xuất.

```powershell
$dataset = ".\dataset_real.json"
.\.venv\Scripts\python.exe -X utf8 -B tests/vision/qualification/warehouse.py $dataset --validate-only
```

Công cụ kiểm tra nguồn khai báo, độ phủ, điểm ảnh trùng với các mẫu đã đo và phiên bản mã nguồn. Ảnh cũ bị nén mất dữ liệu hoặc đổi kích thước có thể vượt qua kiểm tra. Không dùng lại cảnh đã tinh chỉnh.

4. Khi backend đã dừng, dùng máy có CUDA và sẵn trọng số cục bộ để đo hai bản trên cùng ảnh.

```powershell
.\.venv\Scripts\python.exe -X utf8 -B tests/vision/qualification/warehouse.py $dataset
```

Đọc report.json trong thư mục warehouse_candidate_* mới dưới docs/test_reports. Trạng thái hold giữ bản chính. Nếu một trong hai bản còn thiếu vật để lập đủ cặp, phép đối chiếu danh tính chưa hoàn tất. Trạng thái eligible_for_release_review chỉ mở bước xem xét kết quả. Kiểm tra cả thời gian từng bước, số vùng cảnh báo và số vùng phải duyệt tay. Tổng thời gian trong báo cáo cộng hai phép đo phân tích và so sánh, chưa gồm truyền ảnh và giao diện.

Khi đánh giá tích hợp, giữ riêng comparison_markers dùng để che mã lúc so sánh. Không dùng toàn bộ mã đọc bổ sung để che ảnh. Nhánh surface.py là thử nghiệm riêng và chưa tham gia phép đo này.
