# Bộ kiểm tra thị giác

[Thử nghiệm khoanh vùng đa giác, sửa đường viền và đối chiếu ảnh](POLYGON.md)

## Thử nghiệm đọc mã song song và so sánh vật

Chạy từng lệnh từ thư mục dự án với backend đã dừng. Mọi mô hình phải có trong bộ nhớ đệm cục bộ. Ứng dụng kiểm kê không tải các tệp thử nghiệm này.

- `python -B tests/vision/small_code_trial.py --parallel` đọc mã với 8 pixel mỗi ô trong lượt bổ sung, chạy song song với bộ nhận diện thử nghiệm. Khi một khung trắng phẳng chứa mã nhỏ và nằm trọn trong một khung lớn, bản thử có thể chuyển khung trong sang danh sách chờ xác nhận và đề xuất mã cho khung ngoài. Cần kiểm tra thùng trắng lồng nhau vì quy tắc có thể chuyển nhầm vật thật.
- `python -B tests/vision/verify_parallel.py` chạy lại trên 15 ảnh lịch sử có mã bản gốc đọc được và 14 ảnh camera không mã. Giữ nguyên dữ liệu và mã nguồn đối chiếu của lần đo `paired_audit_58837cf5a5`.
- `python -B tests/vision/marker_windows.py --fine --challenge` đo riêng tổng công sức CPU cho hai lượt đọc tuần tự. Phép đo GPU ở trên bao gồm lượt đọc bổ sung chạy đồng thời. Thời gian ở hai cách đo không cộng lại với nhau.
- `python -B tests/vision/parcel_gaps.py` thử bổ sung vùng chưa được khoanh từ đầu phát hiện kiện hàng và bộ lọc đã lưu. Chỉ xét khi có ít nhất một vùng mà hai mô hình cùng tìm thấy. Kết quả dùng lại dự đoán khung của lần thử tách khung lớn, không đo tốc độ toàn bộ luồng xử lý.
- `python -B tests/vision/reference_order.py` so thứ tự gợi ý tham chiếu với ảnh đầu và ảnh cuối của từng vật. Cùng một bộ ảnh được đánh giá hai cách, không cộng số lượt. Khi các điểm giống nhau chênh dưới 0,05, so số điểm khớp hình học nếu các ảnh đều đủ chất lượng, có ít nhất 12 điểm khớp và độ giống tối thiểu 0,60. Chỉ thay thứ tự để người xem kiểm tra, không đổi ngưỡng kết luận mới hay trùng.
- `python -B tests/vision/predicted_comparison.py` dùng kết quả đóng băng ở `verify_parallel_81804c6e31` và `small_code_1c196ee16e`. Hình ảnh, vùng dự đoán và mã đề xuất là đầu vào so sánh. Nhãn vật lý dùng để lập tập tham chiếu, ghép và chấm điểm. Vùng thừa được tính vào vùng che lấp và báo riêng, không được gán danh tính giả. Phép đo dừng khi thiếu vật cần truy vấn. Kết quả không kiểm tra ghi cơ sở dữ liệu hay quyết định thủ công của nhân viên kho.

## Kiểm tra mã nhỏ và quyền sở hữu mã

Chạy lần lượt từ thư mục dự án với backend đã dừng. Các lệnh chỉ dùng bộ ảnh cục bộ và khung hình mô phỏng trong bộ nhớ.

- `python -B tests/vision/small_code_trial.py` đo bản gốc và bản thử giảm chu vi tối thiểu xuống 0,02 trước khi tìm vật. Thay đổi OpenCV chỉ áp dụng trong phạm vi mô-đun thử nghiệm. Cả hai bản giữ cửa sổ 3, 13 và 23.
- `python -B tests/vision/small_code_trial.py --late` đo lại với lượt đọc bổ sung sau khi tìm vật. Bản thử giữ các vùng và mã đã đọc, chỉ đề xuất kèm cảnh báo nếu một mã mới nằm trọn trong một vùng chưa xác định, không giao vùng khác và không có mã cạnh tranh. Việc ghi nhận luôn cần xác nhận. Không sử dụng bước tách khung lớn ở thử nghiệm này.
- `python -B tests/vision/marker_windows.py --late --challenge` đo riêng chi phí CPU của hai lượt đọc, không tính tìm vật. Bộ JPEG mới dùng hạt giống 46189, có 36 ảnh 720p và 36 ảnh 1080p. Mỗi độ phân giải có 6 ảnh âm và 30 ảnh có 6 mã mỗi ảnh, gồm hai mã cùng ID. Chấm đúng khi khớp cả ID và vị trí tâm theo từng lượt xuất hiện. Ảnh lịch sử chỉ đối chiếu ID và tâm giữa hai bản do thiếu nhãn mã độc lập.

Hai phép đo GPU dùng 16 ảnh mô phỏng gốc và 15 biến thể có mã. Trên biến thể, vùng mã cũ được phủ trắng và đặt mã thẳng đứng cùng ID ở giữa với cạnh 10, 11, 12 hoặc 14 pixel. Đây là tình huống nhãn trắng lớn mang mã nhỏ. Các biến thể cùng ảnh gốc có liên quan, không phải các quan sát độc lập. Mỗi nhóm luân phiên thứ tự chạy sau khi làm nóng GPU. Các trường trong `small_code_*/rows.jsonl` tách mã đọc được, vùng phát hiện, mã gợi ý và kết quả ghép với vật. Khi tính số gán đúng, lấy `assignment_checked` trừ `wrong_assignment`. Giá trị sau gồm cả trường hợp chưa gán. Thời gian chỉ bao gồm phân tích khung hình.

## Đo ngoại tuyến trước khi cân nhắc tích hợp

Chạy từ thư mục gốc trong môi trường Python của dự án. Dừng backend và chạy lần lượt từng phép đo GPU. Các lệnh sau chỉ dùng dữ liệu đã có trên máy.

1. `python -B tests/vision/label_audit.py` kiểm tra nguồn nhãn lịch sử. Tọa độ trùng với đề xuất AI ban đầu cho thấy nhãn có thể phụ thuộc vào bản gốc. Ảnh đã duyệt dùng để phát hiện lỗi phát sinh khi thử nghiệm.
2. `python -B tests/vision/paired_audit.py` lưu mã nguồn đối chiếu và đo từng cặp trên ảnh lịch sử, camera, mô phỏng và kiện hàng. Thư mục `docs/test_reports/paired_audit_*` chứa dấu vân tay tệp và kết quả từng ảnh. Chỉ đọc kết quả khi trạng thái đã chuyển thành `complete`.
3. `python -B tests/vision/audit_summary.py docs/test_reports/paired_audit_ID` tạo `summary.json` một lần. Thay ID bằng mã lần đo. Nhãn ghép một đối một ở IoU từ 0,5. Một vùng lệch nhiều có thể vừa tạo vùng thừa vừa khiến vật bị bỏ sót. Với ảnh không có nhãn mã, số vùng khớp chỉ phản ánh vị trí. Thời gian đo sau khi làm nóng, tính riêng phân tích khung hình. Các nhóm lỗi dựa trên độ chồng lấn chỉ giúp chọn ảnh cần xem lại.
4. `python -B tests/vision/marker_stress.py` thử giảm chu vi tối thiểu của mã ArUco trên ảnh tạo tự động. Hai tập dùng các ID khác nhau. Mã khớp cần đúng ID và có tâm trong vùng nhãn. Phép thử chỉ đo đọc mã trên CPU.
5. `python -B tests/vision/parcel_filter.py` huấn luyện bộ lọc vùng trên tập train của Package-seg. Giữ nguyên DINOv2 và đầu phát hiện đã lưu. Chọn ngưỡng trên tập val sao cho số vùng khớp lớn nhất với trung bình tối đa 0,5 vùng thừa mỗi ảnh. Đây là giới hạn thử nghiệm. Tập test đã từng được dùng để đánh giá. Kết quả gốc lấy từ `parcel_pair_b51f80684a.json` sau khi kiểm tra mã băm và thứ tự ảnh. Thời gian đo ở các lần chạy khác nhau và bản lọc chỉ khoanh vùng. Không dùng kết quả này để kết luận tốc độ toàn hệ thống.

Các lệnh trên không cập nhật ứng dụng. Cần đánh giá riêng trên ảnh kho mới được gán nhãn độc lập và thử toàn bộ luồng đối chiếu trước khi quyết định tích hợp.

## So sánh với bộ nhận diện gốc

### Thử tách khung gần phủ kín ảnh

`python -B tests/vision/check_frame_review.py` đo lại các ảnh có ít nhất hai khung và có một khung chiếm từ 60% diện tích trong kết quả thử trước. Chương trình cũng đo 24 ảnh kế tiếp theo thứ tự mã băm tên tệp trong tập test Package-seg. Các ảnh này từng dùng để đánh giá mô hình kiện hàng. Bộ đo đối chiếu bản gốc với bản thử có thêm bước tách khung. Chỉ chạy khi backend đã dừng và còn đủ ảnh của lần đo `paired_audit_58837cf5a5`.

Quy tắc trong `frame_review.py` chỉ áp dụng khi không phát hiện mã và mọi khung đều chưa xác định. Khung ngoài phải phủ ít nhất 80% ảnh, mỗi khung bên trong chiếm tối đa 25% khung ngoài, cách biên khung ngoài ít nhất 3% kích thước ảnh theo từng chiều. Khung được chuyển sang danh sách xem xét, vẫn cần người kiểm kê quyết định. Một thùng thật chứa vật nhỏ có thể bị chuyển nhầm.

`python -B tests/vision/frame_replay.py docs/test_reports/frame_review_ID` tính lại kết quả trên 121 ảnh từ dữ liệu đã lưu. Thay ID theo thư mục lần đo. Mọi ảnh có thay đổi phải khớp kết quả chạy trực tiếp. Tệp `replay.json` chỉ dùng đánh giá khoanh vùng. Tệp `summary.json` chứa thời gian đo riêng trên các ảnh chạy lại.

`python -B tests/vision/marker_windows.py` đo đọc ArUco trên một luồng CPU, thử chu vi tối thiểu 0,02 và kích thước cửa sổ tối đa 13. Trên ảnh lịch sử chỉ so số lần đọc từng ID do chưa có nhãn mã độc lập. Nhóm ảnh giảm chất lượng dùng lại bố cục của nhóm kiểm tra.

### Đối chiếu bản thử ban đầu

Lệnh `python -B tools/acceptance.py compare --controls docs/test_reports/package-seg.zip` chạy thêm 14 ảnh camera, 16 ảnh mô phỏng và 16 ảnh từ tập test Package-seg. Mẫu công khai lấy theo thứ tự SHA-256 của tên tệp để giữ nguyên lựa chọn giữa các lần chạy. Chỉ bộ mô phỏng có nhãn mã hàng. Nếu một ảnh mất vùng khớp, tăng số lỗi định vị hoặc mã hàng, hoặc một bộ có trung vị hay P95 chậm hơn hoặc bằng bản gốc, bước này trả mã lỗi. Ảnh lịch sử và ảnh từng dùng để chỉnh thuật toán không thay thế nghiệm thu với dữ liệu kho mới.

Chạy `python -B tools/acceptance.py compare` khi backend đã dừng. Lệnh kiểm tra dấu vân tay của bản gốc, làm nóng cả hai bộ nhận diện, sau đó đảo thứ tự chạy theo từng ảnh trên cùng GPU. Bản thử nằm trong `tests/vision/experimental_detector.py`. Dịch vụ kiểm kê không tải tệp này.

Phép đo ghép một đối một các vùng theo IoU từ 0,5. Để qua bước sàng lọc, bản thử phải tăng cả số vùng khớp và số ảnh khớp toàn bộ, giữ được mọi vùng đã khớp trước đó, không tăng số vùng thừa, vùng thiếu, ảnh đếm thiếu hoặc ảnh đếm thừa. Cả trung vị và P95 thời gian xử lý phải thấp hơn bản gốc. Lệnh trả mã lỗi nếu không đạt và không tự triển khai. Kết quả trên dữ liệu lịch sử chỉ dùng để sàng lọc. Cần kiểm tra riêng danh tính vật, mã hàng và đối chiếu trùng trước khi thay thế bản đang dùng.

`run.py` là evaluator gốc giữ nguyên. `run_real.py` thêm xác nhận nguồn ảnh và kiểm tra manifest. `markerless_20261117.py` đánh giá ảnh không nhãn. `label.html` và hướng dẫn là công cụ gán đáp án tham chiếu, không đưa nhãn tay vào AI.

- Kiểm tra bộ ảnh thật đã có, không chạy GPU: `python -B tools/acceptance.py real --validate tests/vision/datasets/real_camera_20261117.json --without-markers --current-set`. Bộ hiện có 3 vật, báo phạm vi chưa đầy đủ.
- Tạo trang gán nhãn: `python -B tools/acceptance.py real --prepare --without-markers --open`.
- Đo lại bộ thật trên CUDA: dừng backend, chạy `python -B tools/acceptance.py real --evaluate tests/vision/datasets/real_camera_20261117.json --without-markers --current-set`.
- Đo ảnh mô phỏng: `python -B tools/acceptance.py synthetic tests/vision/datasets/synthetic_20261113.json`.
- Kiểm tra ảnh của phiếu đã duyệt bằng `python -B tools/acceptance.py history --audit-only`. Bỏ `--audit-only` để đo CUDA ngoại tuyến. Lệnh chỉ đọc dữ liệu kho và in số liệu tổng hợp. Mỗi ảnh được tính một lần, bỏ ảnh trùng bộ chuẩn, ảnh có nhãn mâu thuẫn và phiếu có vùng loại trừ. Khớp hoàn toàn yêu cầu ghép một đối một mọi vùng với IoU từ 0,5. P95 bỏ lượt đầu. Đây là phép đo hồi quy theo vùng đã duyệt, không chứng minh độ chính xác trên kho mới.

Đây là bộ đã dùng để chỉnh lỗi, không phải holdout độc lập. Chưa có marker trong bộ ảnh thật nên không kết luận độ chính xác đọc ID từ bộ đó. Không tự sửa hash/ngưỡng để cho qua kiểm tra.

Kiểm tra cấu hình chẩn đoán mặc định (không chạy GPU): `python -B tools/acceptance.py diagnose --check`. Mốc mặc định dùng đúng kết quả đã đo sau bản sửa AI ngày 17/11; mốc cũ trong docs vẫn là hồ sơ lịch sử, không đổi số liệu.

## Thử nghiệm phát hiện bưu kiện

Lệnh `python -B tests/vision/compare_parcels.py` đối chiếu bộ nhận diện đang chạy với đầu phát hiện đã lưu ở `docs/test_reports/parcel_dino_01` trên toàn bộ tập test. Cần dừng backend trước khi đo GPU. Lệnh không thay đổi mô hình trong ứng dụng. Mỗi ảnh được giải mã một lần, hai bản luân phiên chạy trước, sau khi đã làm nóng GPU. Kết quả lưu riêng ở `docs/test_reports/parcel_pair_*.json`.

Mỗi vật chỉ ghép với tối đa một vùng dự đoán ở IoU từ 0,5. `extra` đếm vùng thừa, `missed` đếm vật bỏ sót, `lost_matches` đếm vật mà bản gốc tìm thấy nhưng bản thử bỏ sót theo kết quả ghép. Mỗi phần tử `runs` lưu lần lượt kết quả gốc và thử nghiệm, gồm danh sách chỉ số vật ghép được, số vùng dự đoán và thời gian tính bằng mili giây. Bộ ảnh này chỉ có nhãn kiện hàng. Bản gốc chạy toàn bộ luồng phân tích, bản thử chỉ khoanh vùng nên thời gian này không chứng minh tốc độ của một bản tích hợp đầy đủ.

Chạy `python -B tests/vision/parcel_probe.py docs/test_reports/package-seg.zip docs/test_reports/parcel_run_new` với thư mục kết quả chưa tồn tại, CUDA và DINOv2-small đã có trong cache. Lệnh kiểm tra SHA-256, đọc trực tiếp ZIP và từ chối ảnh trùng byte. DINOv2 được giữ nguyên trọng số. Chỉ đầu phát hiện được huấn luyện trên tập train. Epoch và ngưỡng được chọn trên val trước khi đo test ở IoU 0,5. API không tải trọng số thử nghiệm.

Nguồn ảnh và nhãn là [factorypackage, factory_package (2024)](https://universe.roboflow.com/factorypackage/factory_package), được [Ultralytics](https://docs.ultralytics.com/datasets/segment/package-seg/) chỉnh sửa mặt nạ và chia theo bản ghi. [Bản ZIP](https://github.com/ultralytics/assets/releases/download/v0.0.0/package-seg.zip) dùng [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Chương trình đổi đa giác thành khung chữ nhật và đưa ảnh về 392 × 392 pixel trong bộ nhớ. Kết quả chỉ phản ánh bối cảnh của bộ dữ liệu tương ứng.
