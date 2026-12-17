# V7.7 candidate — 04/12/2026
Từ V7.6, giữ tối ưu tiền xử lý và CPU. Mốc cài/rollback V7.5.
Dữ liệu V7.6: 13 ảnh có 2 lượt AI rà soát; 12 trường hợp không thể đạt điều kiện diện tích và IoU hiện có. Tối ưu chứng minh bất khả thi trước khi gọi AI, bảo toàn cả nhánh khôi phục raw; D04 vẫn chạy 2 lượt. Replay trace 26 -> 2 lượt, kết quả recover cũ/mới giống nhau. Ước tính loại 10.707 s overhead trên 50 ảnh, không phải đo GPU mới. Giữ benchmark và tiêu chí V7.6 ≥10% giảm P95, không giảm độ chính xác V7.5.
