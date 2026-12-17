"""Historical standalone session and scan helpers. No registered API routes."""
import time
from uuid import uuid4

import cv2
import numpy as np
from fastapi import HTTPException
from pydantic import BaseModel, Field

from backend.app.vision.aruco_reader import scan_three_frames
from backend.app.legacy.inventory_service import close_session, create_session, record_scan
from backend.app.camera.reader import (
    CAPTURE_DIR, CaptureOptions, camera, capture_lock, save_jpeg,
)
from backend.app.main import load_packages, require_session


class SessionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)


def resolve_packages(scan):
    catalog = {
        row["marker_id"]: row
        for row in load_packages()
    }
    recognized = []
    unregistered_ids = []

    for item in scan["confirmed"]:
        marker_id = int(item["id"])
        package = catalog.get(marker_id)

        if package is None:
            item["registration_status"] = "unregistered"
            item["package"] = None
            unregistered_ids.append(marker_id)
            continue

        package_data = {
            "package_code": package["package_code"],
            "product_code": package["product_code"],
            "product_name": package["product_name"],
        }
        item["registration_status"] = "registered"
        item["package"] = package_data

        recognized.append({
            "marker_id": marker_id,
            **package_data,
            "matched_count": item["matched_count"],
            "evidence_image_url": item["evidence_image_url"],
        })

    return {
        "recognized_packages": recognized,
        "recognized_package_count": len(recognized),
        "unregistered_ids": unregistered_ids,
        "pending_ids": [
            int(item["id"]) for item in scan["pending"]
        ],
        "inventory_recorded": False,
    }


def draw_scan_result(frame, frame_index, scan):
    marked = frame.copy()

    confirmed_here = {
        item["id"]
        for item in scan["confirmed"]
        if frame_index in item["matched_frames"]
    }

    for detection in scan["detections_by_frame"][frame_index]:
        marker_id = detection["id"]
        points = np.rint(detection["corners"]).astype(np.int32)

        confirmed = marker_id in confirmed_here
        color = (0, 180, 0) if confirmed else (0, 165, 255)
        label = f"ID {marker_id}: {'OK' if confirmed else 'CHECK'}"

        cv2.polylines(marked, [points], True, color, 3)

        font = cv2.FONT_HERSHEY_SIMPLEX
        (text_width, text_height), baseline = cv2.getTextSize(
            label, font, 0.65, 2
        )
        height, width = marked.shape[:2]
        x = max(0, min(int(points[:, 0].min()), width - text_width - 8))
        y = max(
            text_height + 8,
            min(int(points[:, 1].min()) - 8, height - baseline - 8),
        )

        cv2.rectangle(
            marked,
            (x, y - text_height - 6),
            (x + text_width + 8, y + baseline + 4),
            (255, 255, 255),
            -1,
        )
        cv2.putText(
            marked, label, (x + 4, y), font,
            0.65, color, 2, cv2.LINE_AA,
        )

    return marked


def create_inventory_session(config: SessionCreate):
    try:
        return create_session(config.name)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))


def finish_inventory_session(session_id: str):
    try:
        return close_session(session_id)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error))


def capture_and_scan(options: CaptureOptions | None = None):
    inventory_session_id = options.session_id if options else None

    # Kiểm tra trước khi chụp để tránh chụp vào phiên không hợp lệ.
    if inventory_session_id:
        inventory_session = require_session(inventory_session_id)
        if inventory_session["status"] != "open":
            raise HTTPException(
                status_code=409,
                detail="Phiên kiểm kê đã kết thúc.",
            )

    if not capture_lock.acquire(blocking=False):
        raise HTTPException(
            status_code=409,
            detail="Đang xử lý một lượt chụp. Vui lòng chờ.",
        )

    created_files = []
    completed = False
    inventory_committed = False
    started = time.monotonic()

    try:
        frames, metadata, camera_session = camera.collect_three_frames()
        scan = scan_three_frames(frames)

        if not camera.is_current(camera_session):
            raise HTTPException(
                status_code=409,
                detail="Camera đã thay đổi trong lúc xử lý. Hãy chụp lại.",
            )

        def frame_score(index):
            count = sum(
                index in item["matched_frames"]
                for item in scan["confirmed"]
            )
            return count, index

        primary_index = max(range(3), key=frame_score)

        evidence_indices = {primary_index}
        evidence_indices.update(
            item["evidence_frame_index"] for item in scan["confirmed"]
        )

        capture_id = uuid4().hex
        evidence_images = []

        for index in sorted(evidence_indices):
            original_name = f"{capture_id}_frame{index + 1}.jpg"
            marked_name = f"{capture_id}_frame{index + 1}_marked.jpg"

            original_path = CAPTURE_DIR / original_name
            marked_path = CAPTURE_DIR / marked_name
            created_files.extend([original_path, marked_path])

            save_jpeg(original_path, frames[index])
            marked = draw_scan_result(frames[index], index, scan)
            save_jpeg(marked_path, marked)

            evidence_images.append({
                "frame_index": index,
                "filename": original_name,
                "original_image_url": f"/api/captures/{original_name}",
                "image_url": f"/api/captures/{marked_name}",
                "received_at": metadata[index]["received_at"],
            })

        image_by_index = {
            image["frame_index"]: image for image in evidence_images
        }

        for item in scan["confirmed"]:
            evidence = image_by_index[item["evidence_frame_index"]]
            item["evidence_image_url"] = evidence["image_url"]

        package_lookup = resolve_packages(scan)

        confirmed_count = len(scan["confirmed"])
        pending_count = len(scan["pending"])

        if pending_count:
            outcome = "needs_review"
            message = (
                f"Đã xác nhận {confirmed_count} mã; "
                f"{pending_count} mã cần kiểm tra."
            )
        elif confirmed_count:
            outcome = "confirmed"
            message = f"Đã xác nhận {confirmed_count} mã."
        else:
            outcome = "not_detected"
            message = (
                "Không phát hiện mã ArUco trong ba khung hình. "
                "Chưa thể kết luận không có hàng."
            )

        if confirmed_count:
            known_count = package_lookup["recognized_package_count"]
            unknown_count = len(package_lookup["unregistered_ids"])
            message += f" Tra cứu được {known_count} kiện đã đăng ký."

            if unknown_count:
                message += f" Có {unknown_count} ID chưa đăng ký."

        primary = image_by_index[primary_index]
        height, width = frames[primary_index].shape[:2]

        result = {
            "status": "ok",
            "capture_id": capture_id,
            "filename": primary["filename"],
            "image_url": primary["image_url"],
            "original_image_url": primary["original_image_url"],
            "width": width,
            "height": height,
            "received_at": primary["received_at"],
            "camera_session": camera_session,
            "message": message,
            "scan": {
                "outcome": outcome,
                "confirmed_ids": [
                    item["id"] for item in scan["confirmed"]
                ],
                "pending_ids": [
                    item["id"] for item in scan["pending"]
                ],
                **scan,
            },
            "package_lookup": package_lookup,
            "inventory": None,
            "frames": metadata,
            "evidence_images": evidence_images,
        }

        if not camera.is_current(camera_session):
            raise HTTPException(
                status_code=409,
                detail="Camera đã thay đổi trước khi hoàn tất. Hãy chụp lại.",
            )

        if inventory_session_id:
            try:
                inventory_result = record_scan(
                    inventory_session_id,
                    capture_id,
                    scan,
                )
            except ValueError as error:
                raise HTTPException(status_code=409, detail=str(error))

            # Từ đây ảnh có thể đã được cơ sở dữ liệu tham chiếu.
            # Không xóa ảnh nếu có lỗi sau khi giao dịch đã hoàn tất.
            inventory_committed = True
            result["inventory"] = inventory_result

            recorded_ids = (
                inventory_result["new_ids"]
                + inventory_result["repeated_ids"]
            )
            package_lookup["inventory_recorded"] = bool(recorded_ids)

            result["message"] += (
                f" Thêm mới {len(inventory_result['new_ids'])} kiện;"
                f" gặp lại {len(inventory_result['repeated_ids'])} kiện."
                f" Tổng trong phiên: {inventory_result['total_packages']} kiện."
            )

        result["processing_ms"] = round(
            (time.monotonic() - started) * 1000
        )
        completed = True
        return result

    except (OSError, ValueError, cv2.error):
        raise HTTPException(
            status_code=500,
            detail="Không xử lý hoặc lưu được lượt chụp.",
        )
    finally:
        if not completed and not inventory_committed:
            for path in created_files:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass

        capture_lock.release()
