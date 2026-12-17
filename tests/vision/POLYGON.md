# Phân vùng đa giác ngoại tuyến

Thử nghiệm phương án 3 trong thư mục kiểm thử. Không sửa API, dữ liệu kho, React đang chạy hoặc trọng số Grounding DINO. Các chương trình đọc ảnh từ máy và ghi kết quả mới vào `docs/test_reports`. Không gửi ảnh lên mạng. Tệp HTML và JSON có nhúng ảnh, cần giữ trong phạm vi người được phép xem ảnh đó.

## Mở thử và sửa vùng

Mở [trang mẫu hai kiện](../../docs/test_reports/polygon_demo_52529a5c01/review.html) trên trình duyệt. Trang này đã có kết quả từ Grounding DINO và SlimSAM, không cần bật dịch vụ kho.

1. Chọn kiện trong danh sách hoặc nhấn vào vùng trên ảnh. Nét đứt là hình chữ nhật gốc.
2. Chọn **Sửa đa giác** nếu kiện chỉ có hình chữ nhật. Kéo các đỉnh, nhấp đúp gần cạnh để thêm đỉnh hoặc nhấp phải vào đỉnh để bỏ. Dùng **Vẽ lại** và **Khép vùng** để khoanh thủ công.
3. Dùng **Thêm phần** để khoanh một mảnh rời hoặc tạo lỗ bên trong khi vật bị che. Những đường bao không được cắt nhau. Dùng **Hoàn tác**, **Khung chữ nhật** hoặc **Khôi phục đề xuất ban đầu** nếu cần.
4. Chọn **Xuất bản đã sửa** để tải JSON. Có thể mở lại trong trang. Chỉnh sửa chỉ diễn ra trong khung gốc. Vật bị bỏ sót hoàn toàn cần một khung mới ở bước phát hiện trước đó.

## Tạo kết quả từ ảnh khác

Chạy từng lệnh từ thư mục gốc, bằng Python môi trường dự án. Dừng backend trước khi chạy thử nghiệm GPU. Tệp đầu vào là ảnh có sẵn. Nếu bỏ đường dẫn, trình thử dùng ảnh mô phỏng img-03.

```powershell
.\.venv\Scripts\python.exe -B tests/vision/polygon_demo.py "D:\anh\kien.jpg"
.\.venv\Scripts\python.exe -B tests/vision/polygon_demo.py "D:\anh\kien.jpg" --light docs/test_reports/polygon_light_623a10020b
```

Mỗi lần có thư mục riêng chứa `review.html`, `review.json` và `summary.json`. Bản mặc định chuyển bộ phát hiện sang CPU trước khi tải SlimSAM để giảm áp lực bộ nhớ. Bản nhẹ vẫn cần GPU cho bước Grounding DINO.

Chuyển bản sửa thành các mặt nạ PNG trắng đen bằng cách trỏ đến tệp gốc và tệp đã sửa. Ví dụ sau dùng bản mẫu chưa sửa để kiểm tra lưu và đọc.

```powershell
$source = 'docs/test_reports/polygon_demo_52529a5c01/review.json'
.\.venv\Scripts\python.exe -B tests/vision/polygon_demo.py --source $source --edit $source
.\.venv\Scripts\python.exe -B tests/vision/polygon_pair.py $source $source --current-item 1 --previous-item 2
```

Khi so hai ảnh, thay hai đối số đầu bằng hai tệp gốc tương ứng. Dùng thêm `--current-edit` và `--previous-edit` để chỉ định bản sửa tương ứng. Bộ đo so sánh hai vùng được chọn, không ghi số lượng. Mã đề xuất theo độ phủ chỉ dùng cho thử nghiệm. Nhiều vùng cùng nhận một mã hoặc không đủ bằng chứng thì để người xem quyết định.

## Cách đo

- `polygon_benchmark.py` đo SlimSAM với khung bao nhãn trên toàn bộ tập test Package-seg, sau đó với các dự đoán Grounding DINO đã lưu cho 40 ảnh. Khung nhãn chỉ đo chất lượng đường viền. Khi chấm dự đoán, chỉ tính độ khớp mặt nạ trên vật đã ghép một đối một bằng IoU khung từ 0,5. Công bố cả số thừa và sót.
- `polygon_light.py` huấn luyện CNN trên CPU bằng ảnh cắt 32 × 32, màu sắc, chênh màu so với vùng giữa và tọa độ. Chọn ngưỡng trên tập xác thực với yêu cầu giữ ít nhất 98% pixel thật ở độ phân giải đó. Chấm lại trên mặt nạ nguyên kích thước của tập test. Trọng số thử nghiệm dạng safetensors.
- `polygon_timing.py` luân phiên đo bản đang dùng và bộ nhận diện thử nghiệm đã tối ưu kèm SlimSAM, trên 14 ảnh camera và 16 ảnh mô phỏng. Chỉ một bộ nhận diện nằm trên GPU lúc đo. Việc đổi mô hình giữa hai lượt nằm ngoài thời gian phân tích.
- `polygon_comparison.py` dùng các dự đoán lưu sẵn trong `verify_parallel_81804c6e31` và `small_code_1c196ee16e`. Giữ quyết định mã gốc khi đo DINOv2 và LoFTR để tách tác động của vùng ảnh. Kiểm tra gán mã theo đa giác riêng. Bản so sánh cũ tại `predicted_comparison_a82d78ff35`.
- `polygon_occlusion.py` dùng 5 vật tách theo nhãn Package-seg và tấm chắn chéo mô phỏng. Tỷ lệ phần trăm tính theo diện tích vật, không theo chiều rộng khung. Mỗi mức có 5 trường hợp. Báo riêng độ phủ vật còn nhìn thấy và pixel tấm chắn lọt vào vùng so sánh. Không suy ra độ chính xác danh tính thực từ phép đo này.
- Hai lệnh cuối nhận `--light docs/test_reports/polygon_light_623a10020b` để thử CNN thay SlimSAM. Chạy `node tests/frontend/polygon_review.mjs docs/test_reports/polygon_demo_52529a5c01/review.html` để kiểm tra thao tác trên trình duyệt.

## Nguồn dữ liệu và mô hình

[Package-seg](README.md#thử-nghiệm-phát-hiện-bưu-kiện) của factorypackage qua Ultralytics, CC BY 4.0. Thử nghiệm chuyển nhãn đa giác sang mặt nạ pixel, cắt và thay đổi kích thước trong bộ nhớ. Tập test này từng dùng cho các thử nghiệm trước.

[SlimSAM-uniform-77](https://huggingface.co/Zigeng/SlimSAM-uniform-77/tree/79c09c1ce6b4ae51f00634ed171d9b8e888f6911) tại bản 79c09c1, thư mục `docs/test_reports/slimsam_79c09c1`. Bộ thử kiểm tra SHA-256 của model.safetensors, config.json và preprocessor_config.json trước khi nạp cục bộ, không chạy mã tùy chỉnh từ kho mô hình.
