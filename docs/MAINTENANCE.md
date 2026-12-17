# Bảo trì cây nguồn hợp nhất

## Sửa ở đâu

- Giao diện user/admin: `frontend/src/features/<chức năng>`; điều phối ngày/phiên/ảnh ở `features/inventory/InventoryWorkspace.jsx`. Hàm điều phối lớn vẫn giữ nguyên để bảo toàn hành vi; chưa tách tiếp các trạng thái nghiệp vụ trong đợt sắp xếp.
- Giao diện chung: `shared/ui`, API chung: `shared/api`, định dạng/phân trang: `shared`. CSS ở `styles/application.css`, có chú thích từng phần theo đúng thứ tự cascade.
- API, quyền kho và lưu trữ: `backend/app`; tra đúng module trong `backend/app/README.md`. Không đổi tên module backend chỉ để làm cây thư mục đẹp hơn vì công cụ kiểm thử và import còn dùng các đường dẫn này.
- Phát hiện kiện: `backend/app/box_analysis.py`, `package_surface.py`; đọc marker: `aruco_reader.py`; so ngoại quan: `visual_similarity.py`, quyết định trùng: `duplicate_check.py`.
- Chẩn đoán, sao lưu và rà soát: `tools`. Bộ thử, ảnh thử và baseline được duy trì ở `tests`, không cài nối tiếp thư mục cập nhật theo ngày.

`docs/file_guide/INDEX.html` cho phép tìm tên/chức năng; CSV có từng file, gồm thư viện. `docs/file_roles.json` lưu ghi chú nguồn chính. Thêm file thì thêm ghi chú tương ứng, chạy `python -B tools/project.py audit` để làm mới danh mục.

## Giữ, chuyển và lưu lịch sử

| Nhóm | Quyết định |
|---|---|
| Nguồn đang vận hành | Giữ một bản chuẩn; hợp nhất các thay đổi đã cài vào cây nguồn mới. |
| Bộ cài nhỏ lẻ, payload cũ, test đi kèm bộ cài | Bài kiểm tra còn giá trị được chuyển vào tests. Bản nguồn cũ được lưu một ZIP phục hồi ngoài dự án rồi mới bỏ bản rời. |
| Dataset thị giác | Một bản dùng chung cho mỗi bộ; giữ nguyên ảnh và đáp án tham chiếu. |
| Môi trường Python, CUDA, React dependencies, trọng số | Giữ nguyên. Không xóa riêng DLL/LIB hoặc một phần package để giảm dung lượng. |
| Kho thật, cấu hình, ảnh và bản nháp | Giữ nguyên. Gói nguồn không thay thế sao lưu mã hóa dữ liệu. |
| archive và nghiên cứu cũ | Giữ để truy nguyên và tái lập; chưa đủ căn cứ xóa chỉ vì không được import. |
| 12 file bytecode chưa tìm được mã Python tương ứng | Giữ nguyên, không dọn cache hàng loạt. |
| README/biên bản gốc không nằm trong bản xuất nguồn | Giữ nguyên; danh mục ghi rõ phạm vi chưa đối chiếu byte. Dùng hướng dẫn mới khi thao tác cấu trúc mới. |

Dung lượng kiểm kê ban đầu là kích thước logic 8.663.229.099 byte của riêng thư mục dự án, không xác nhận con số 17,3 GB của toàn thư mục cha. .venv chiếm phần lớn dung lượng. Việc chuyển bản cũ sang ZIP phục hồi làm gọn cây đang làm việc nhưng không giải phóng toàn bộ dung lượng sao lưu trên ổ đĩa.

## Kiểm tra và khôi phục

Sau chỉnh sửa, chạy `python -B tools/project.py check --ui` (cài test dependencies riêng theo tests/README.md). Chạy nghiệm thu CUDA/camera hoặc bài tải tương ứng khi thay đổi phần đó; không dùng unit test thay kết luận độ chính xác hoặc FPS.

Trình cài bản phát hành ở bên ngoài dự án bắt buộc kiểm tra nguồn, build trước/sau, CSS, bộ kiểm thử, SELECT PostgreSQL chỉ đọc và Edge/Chrome native trên API fixture trước khi thay nguồn. Dừng đúng backend và frontend khi áp dụng; giữ PostgreSQL chạy. Bản sao nguồn cũ và biên bản nằm ở `warehouse_inventory_backups/source_consolidation` cạnh dự án. Không xóa ZIP này cùng đợt dọn nguồn. Khôi phục bằng trình cài cùng phiên bản với `--restore <install_receipt.json> --project <dự án>`; nếu nguồn đã được sửa tiếp, trình cài sẽ dừng để tránh ghi đè.

Giới hạn: bản tổng hợp bảo toàn thuật toán và hành vi đã có; không khẳng định AI chính xác tuyệt đối. Bộ ảnh thật hiện có đã dùng chỉnh lỗi, thiếu marker và chưa là bộ kiểm thử độc lập.
