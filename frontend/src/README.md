# Frontend React

| Thư mục | Trách nhiệm |
|---|---|
| app | Khung đăng nhập, quyền user/admin, điều hướng chính. |
| features/inventory | InventoryWorkspace điều phối trạng thái dùng chung. CameraPanel, ReviewPanel, SessionPanel và DayReportPanel hiển thị từng màn hình. Các màn hình vẫn được giữ khi chuyển tab để bảo toàn thao tác đang thực hiện. |
| features/camera | Vòng xem camera local, hủy request và giải phóng frame. |
| features/review | Tạo/kiểm tra trạng thái hiệu chỉnh và ảnh minh chứng. |
| features/dashboard | Tổng quan, chỉ số và biểu đồ tồn cuối ngày 7 ngày. |
| features/sessions | Chỉ số vận hành và đối soát phiên. |
| features/catalog, reports, tasks, storage, support, admin, auth | Giao diện theo từng chức năng. |
| shared/api | Gọi API, xác thực, CSRF và ngữ cảnh kho. |
| shared/ui | Icon, bảng, phân trang và thông báo dùng chung. |
| styles/application.css | Nạp các tệp CSS theo chức năng. Giữ thứ tự import để bảo toàn thứ tự ưu tiên khi các quy tắc trùng nhau. |

main.jsx là điểm nạp. Không tạo file CSS/gói cài riêng cho từng tinh chỉnh. Thêm thay đổi vào module chức năng và chạy bộ hồi quy.
