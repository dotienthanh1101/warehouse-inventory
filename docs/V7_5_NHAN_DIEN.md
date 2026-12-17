# V7.5 — kế thừa tối ưu V7.4, chưa nghiệm thu GPU
- Nâng trực tiếp từ V7.2, vì V7.4 đã không đạt tiêu chí tăng độ chính xác.
- Giữ nguyên engine đối chiếu V7.4: đo thực tế 38/41 cặp nghi trùng đúng, P95 1.132 s, VRAM 2222.3 MiB.
- Bổ sung khôi phục vùng lồng nhau từ nhiều nhóm prompt và đường biên thật, không phụ thuộc khung cha khớp tuyệt đối; chỉ đưa ra vùng cần kiểm tra.
- Bổ sung kiểm tra nền theo hàng ảnh, ranh giới thích nghi nhiễu và vùng ảnh có khung nền bao quanh vật mang marker. Chuyển khung nghi vấn sang vùng có thể khôi phục, không xóa vĩnh viễn.
- Không thêm lượt inference. Không đổi camera hay logic ghi nhận kho.
- Kiểm tra ảnh D04 bằng đề xuất AI cũ; T02c/T04b bằng ảnh thật và tọa độ giả định. Chưa xác nhận cải thiện qua inference GPU.
- Bộ cài dùng runner/manifest chuẩn không đổi, lưu detection_details.json chứa khung, marker, chẩn đoán riêng. Nếu không đạt, quay lại V7.2; chưa làm backup mới.
