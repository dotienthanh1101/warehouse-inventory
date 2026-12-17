# V8.1 — ứng viên ngày 08/12/2026
- Hai trạng thái nghiệp vụ: new và suspected. Lỗi kỹ thuật riêng, không được ghi.
- Ảnh đầu tiên đã duyệt hợp lệ tự chọn +1, kể cả vùng chồng lấn. Lịch sử hỏng không được coi là phiên trống.
- Không bỏ LoFTR vì vùng nhìn thấy nhỏ; giữ điều kiện tự động mới thận trọng khi có lịch sử.
- Nếu chưa đủ căn cứ tự động mới, chọn một ảnh có ngoại quan gần nhất từ toàn bộ ứng viên đã đo, không lọc theo ID. Điểm yếu phải ghi rõ; +0 không được vượt số kiện đã ghi.
- Vùng nhìn thấy nhỏ được phóng theo phần còn lại; nếu mask rỗng, chỉ dùng crop gốc để gợi ý yếu, không coi là bằng chứng xác nhận danh tính. Không tuyên bố đã phân biệt được mọi vật trước/sau.
- Vô hiệu kết quả đối chiếu V8.0 cũ bằng phiên bản chính sách v5.
- Không sửa camera, schema, dữ liệu, trọng số AI. Chưa tạo backup.
- Cần đo thật GPU 50 ảnh và chạy toàn bộ UI trước khi chính thức phát hành.
