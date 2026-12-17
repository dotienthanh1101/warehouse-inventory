# Backend kiểm kê kho

Chạy ứng dụng từ thư mục dự án bằng `backend.app.daily_api:app`. Tệp `main.py` tạo đối tượng FastAPI và quản lý vòng đời dịch vụ. Tệp `daily_api.py` ghép các nhóm API nghiệp vụ vào cùng ứng dụng.

| Gói | Phạm vi |
|---|---|
| core | Cơ sở dữ liệu SQLite và phạm vi dữ liệu từng kho |
| auth | Xác thực, phiên đăng nhập, cấu hình tài khoản và khôi phục mật khẩu |
| admin | Quản trị kho |
| inventory | Ngày, phiên, kiểm kê, duyệt bản nháp, chốt và đối soát |
| catalog | Danh mục hàng |
| camera | Đọc luồng, quản lý camera theo kho và các API xem trước |
| vision | Nhận diện vật, nhãn và vùng đề xuất |
| comparison | Truy xuất lịch sử ảnh và kiểm tra trùng |
| tasks | Hàng đợi xử lý ảnh |
| storage | Dung lượng kho, hạn mức và quản lý tệp |
| reports | Truy vết và xuất báo cáo |
| support | Hội thoại hỗ trợ |
| legacy | Đọc dữ liệu phiên cũ và lưu các hàm tương thích |

Các mô-đun nội bộ sử dụng đường dẫn có tên gói, ví dụ `from backend.app.core.database import get_connection`. Các công cụ ngoài dự án dùng đường dẫn cũ cần cập nhật import theo bảng dưới đây. Dữ liệu và cấu hình vẫn nằm tại thư mục gốc của dự án.

## Tra cứu tệp

| Tệp | Chức năng |
|---|---|
| backend/app/__init__.py | Module backend __init__; giữ đường dẫn ổn định để API, công cụ và kiểm thử dùng chung. |
| backend/app/admin/admin_warehouse_api.py | API quản trị xem kho và dữ liệu theo phạm vi quyền; giữ kiểm soát cách ly kho. Điểm vào: access, warehouse_root, readonly_db, require_row, records, days, day_detail, sessions. |
| backend/app/auth/account_gate.py | Chặn thao tác khi tài khoản hoặc kho không đáp ứng điều kiện truy cập. |
| backend/app/auth/auth_api.py | API đăng nhập, đăng xuất và quản lý phiên xác thực. Điểm vào: Registration, Login, admin_identity, config, register, login, me, logout. |
| backend/app/auth/auth_middleware.py | Kiểm tra xác thực và quyền truy cập trên các yêu cầu HTTP. Điểm vào: AccountMiddleware. |
| backend/app/auth/auth_settings.py | Nạp cấu hình xác thực, kết nối dữ liệu và đường dẫn vận hành; không xóa hoặc công khai cấu hình. Điểm vào: Settings, load_settings. |
| backend/app/auth/auth_store.py | Lớp lưu trữ tài khoản, phiên đăng nhập và thông tin liên quan đến quyền kho. Điểm vào: token_digest, hash_password, verify_password, AuthStore. |
| backend/app/auth/recovery_email.py | Xử lý email phục hồi tài khoản theo cấu hình hiện có. Điểm vào: normalize_email, recovery_status. |
| backend/app/camera/camera_api.py | Kết nối, ngắt kết nối, đọc trạng thái và xem trước camera mạng. |
| backend/app/camera/reader.py | Đọc luồng camera mạng, mã hóa JPEG và quản lý trạng thái camera theo kho. |
| backend/app/camera/warehouse_camera.py | Quản lý camera theo kho và kết nối với luồng thu nhận ảnh local. Điểm vào: validate_camera_address, WarehouseCamera. |
| backend/app/catalog/catalog_api.py | API danh mục loại hàng. Điểm vào: ProductFields, ProductCreate, ProductUpdate, RevisionRequest, call, list_products, create_product, update_product. |
| backend/app/catalog/catalog_service.py | Quy tắc và lưu trữ danh mục loại hàng. Điểm vào: list_products, get_product, create_product, update_product, delete_product, activate_product. |
| backend/app/comparison/duplicate_check.py | Đối chiếu kiện hiện tại với lịch sử trong phiên, phân loại mới/nghi trùng/chưa đủ bằng chứng. Điểm vào: review_fingerprint, save_check, load_check, create_check, current_reference_heads, validate_decisions. |
| backend/app/comparison/duplicate_repository.py | Đọc và lưu dữ liệu đối chiếu trùng, liên kết ảnh/kiện/phiên. Điểm vào: draft_history, load_session_history, reference_rows, load_reference_boxes. |
| backend/app/comparison/occlusion_evidence.py | Bằng chứng che khuất, lọc vùng riêng biệt bằng CPU. |
| backend/app/comparison/visual_similarity.py | So ngoại quan DINOv2 và xác minh hình học LoFTR/RANSAC; áp dụng điều kiện chất lượng ảnh. Điểm vào: choose_outcome, bounds, prepare_scene, appearance_views, SimilarityEngine, comparison_engine, inside, region_mask. |
| backend/app/core/database.py | Mở SQLite và quản lý cấu trúc dữ liệu nghiệp vụ; không di chuyển độc lập. Điểm vào: product_code_for, get_connection, initialize_database, print_database_summary. |
| backend/app/core/warehouse_scope.py | Xác định kho theo tài khoản/ngữ cảnh, cách ly đường dẫn và dữ liệu giữa các kho. Điểm vào: current_warehouse_id, warehouse_scope, ScopedPath. |
| backend/app/daily_api.py | Điểm chạy FastAPI local, ghép các API nghiệp vụ; backend khởi động từ module này. Điểm vào: OpeningItem, CreateDayRequest, CreateDailySessionRequest, FinalizeSessionRequest, FinalizeDayRequest, is_legacy_session_write, legacy_create_session_disabled, list_inventory_days. |
| backend/app/inventory/box_inventory_service.py | Ghi kết quả kiện đã duyệt vào phiên và bảo toàn quan hệ đơn vị hàng. Điểm vào: validate_review, get_review_receipt, record_review, get_box_session_summary, main. |
| backend/app/inventory/daily_inventory_service.py | Dữ liệu kiểm kê theo ngày và các thao tác nghiệp vụ liên quan. Điểm vào: get_day, get_open_day, create_day. |
| backend/app/inventory/daily_reconciliation_service.py | Đối soát số lượng theo ngày/phiên và mốc tồn. Điểm vào: get_session_reconciliation. |
| backend/app/inventory/daily_session_service.py | Tạo, chọn và quản lý nhiều phiên kiểm kê trong một ngày. Điểm vào: create_daily_session. |
| backend/app/inventory/day_closing_service.py | Chốt ngày, xác định tồn cuối ngày từ phiên đã chốt. Điểm vào: get_day_report, finalize_day. |
| backend/app/inventory/inventory_provenance.py | Theo dõi nguồn gốc ghi nhận và tính nhất quán giữa bản nháp, ảnh và đơn vị hàng. Điểm vào: actor_snapshot. |
| backend/app/inventory/review_api.py | API bản nháp kiểm tra ảnh, hiệu chỉnh và các thao tác duyệt. Điểm vào: CorrectedBox, ExcludedRegion, CorrectionRequest, DuplicateCheckRequest, BoxDecision, ConfirmRequest, review_path, read_review. |
| backend/app/inventory/session_finalize_service.py | Kiểm tra điều kiện và chốt phiên; không cộng dồn tồn giữa các phiên. Điểm vào: finalize_session. |
| backend/app/inventory/session_insights_api.py | API số liệu tóm tắt và công việc cần xử lý trong phiên. Điểm vào: active_session_tasks, read_value, session_insights, session_insight_details. |
| backend/app/inventory/session_insights_service.py | Tính chỉ số ghi nhận, loại trùng, ảnh đang xử lý và đối soát phiên. Điểm vào: compare_quantities, get_session_insights, public_insights, insight_details. |
| backend/app/legacy/inventory_service.py | Các thao tác kiểm kê nền và dữ liệu ghi nhận. Điểm vào: utc_now, validate_expected_ids, create_session, build_reconciliation, get_session, record_scan, close_session. |
| backend/app/legacy/legacy_inventory.py | Giữ các hàm chụp và ghi phiên đời cũ tách biệt. Ứng dụng đang chạy không nhập mô-đun này. |
| backend/app/main.py | Khởi tạo ứng dụng, quản lý vòng đời dịch vụ và cung cấp các API đọc dùng chung. |
| backend/app/reports/inventory_trace_api.py | API truy xuất dấu vết kiểm kê. Điểm vào: trace_day. |
| backend/app/reports/inventory_trace_service.py | Liên kết số lượng ghi nhận với phiên, kiện và ảnh minh chứng. Điểm vào: actor, image, get_day_trace. |
| backend/app/reports/report_export_api.py | API tải báo cáo xuất file. Điểm vào: export_day. |
| backend/app/reports/report_export_service.py | Tổng hợp dữ liệu và tạo file báo cáo kiểm kê. Điểm vào: load_closed_report, validate_report, local_time, metadata, data_rows, safe_csv_text, render_csv, render_xlsx. |
| backend/app/storage/directory_usage.py | Theo dõi thay đổi trong thư mục ảnh và bản nháp trên Windows. Đo lại toàn bộ nếu thông báo mất, có thư mục con, đổi tên không rõ ràng hoặc hệ thống tệp không hỗ trợ. |
| backend/app/storage/server_capacity.py | Thông tin và quy tắc ngân sách tài nguyên máy chủ. Điểm vào: disk_snapshot, require_disk_space, capacity_status, require_quota_increase, require_new_warehouse. |
| backend/app/storage/storage_api.py | API hiển thị/quản lý dung lượng theo quyền. Điểm vào: server_storage, StorageLimit, owner, own_storage, warehouse_storage. |
| backend/app/storage/storage_quota.py | Hạn mức lưu trữ kho, kiểm tra ngân sách trước khi ghi dữ liệu. Điểm vào: current_id, root_for, storage_lock, policy_path, usage, require_capture_capacity, write_capture, atomic_policy. |
| backend/app/support/support_api.py | API hỗ trợ và thông báo liên quan đến người dùng. Điểm vào: Content, CreateTicket, GuestTicket, GuestAccess, GuestMessage, StateChange, service, token. |
| backend/app/support/support_service.py | Nghiệp vụ lưu/đọc các yêu cầu hỗ trợ. Điểm vào: digest, fingerprint, SupportService. |
| backend/app/tasks/image_task_api.py | API gửi, xem trạng thái và nhận kết quả tác vụ xử lý ảnh. Điểm vào: SubmitTask, require_open_session, prepare. |
| backend/app/tasks/image_tasks.py | Hàng đợi và worker xử lý ảnh/GPU; giới hạn tác vụ đồng thời. Điểm vào: ImageTasks. |
| backend/app/vision/aruco_reader.py | Đọc marker ArUco từ ảnh và trả ID cùng tọa độ nhãn. Điểm vào: create_detector, detect_frame, positions_match, scan_three_frames. |
| backend/app/vision/optimized/runtime.py | Điểm vào mặc định cho nhận diện và đối chiếu. Xem [kiểm tra và cách quay về bản gốc](../../docs/test_reports/local_integrated_20261216/AI.md). |
| backend/app/vision/box_analysis.py | Bộ nhận diện gốc dùng khi đặt `WAREHOUSE_AI_MODE=baseline` trước lúc khởi động. |
| backend/app/vision/package_surface.py | Tinh chỉnh bề mặt kiện, lọc vùng nền và hỗ trợ chuẩn bị vùng ảnh để đối chiếu. Điểm vào: marker_rects, filter_prompt_proposals, smooth_full_frame_background, surface_evidence, refine_proposals. |
| backend/app/vision/proposal_review_candidate.py | Đề xuất lại vùng bị bỏ sót và lọc nền đáng ngờ. |
| backend/app/vision/proposal_review_policy.py | Quy tắc khôi phục vùng và lọc khung nghi vấn. |

Không di chuyển module vision hay đổi ngưỡng/model để làm đẹp cấu trúc. Thay đổi nghiệp vụ phải có kiểm thử tương ứng.
