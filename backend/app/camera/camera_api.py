"""Authenticated connections and preview endpoints for warehouse IP cameras."""
import asyncio
import time

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import StreamingResponse

from backend.app.camera.reader import CameraConfig, build_camera_url, camera

router = APIRouter()


@router.post("/api/camera/connect", tags=["Camera"], status_code=202)
def connect_camera(config: CameraConfig, response: Response):
    public_url, private_url = build_camera_url(config)
    camera.configure(public_url, private_url)
    response.headers["Cache-Control"] = "no-store"
    return camera.status()


@router.get("/api/camera/status", tags=["Camera"])
def camera_status(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return camera.status()


@router.post("/api/camera/disconnect", tags=["Camera"])
def disconnect_camera():
    camera.disconnect()
    return camera.status()


@router.get("/api/camera/preview.jpg", tags=["Camera"])
def preview_image(session: int, after: int = -1):
    """One latest JPEG per request; client requests next after display."""
    revision, sequence, jpeg = camera.preview_packet()
    headers = {
        "Cache-Control": "no-store, no-cache, must-revalidate",
        "X-Frame-Sequence": str(sequence),
        "X-Camera-Session": str(revision),
    }
    if revision != session:
        raise HTTPException(status_code=409, detail="Camera đã thay đổi. Tải lại hình.")
    if jpeg is None:
        raise HTTPException(status_code=503, detail="Chưa có ảnh xem trước mới.")
    if sequence <= after:
        return Response(status_code=204, headers=headers)
    return Response(content=jpeg, media_type="image/jpeg", headers=headers)


@router.get("/api/camera/preview", tags=["Camera"])
async def preview_camera(request: Request, session: int | None = None):
    status = camera.status()
    if not status["ready"]:
        raise HTTPException(
            status_code=503,
            detail="Camera chưa sẵn sàng để xem trực tiếp.",
        )

    if session is not None and session != status["session"]:
        raise HTTPException(status_code=409, detail="Camera đã thay đổi. Tải lại hình.")
    session = status["session"]

    async def frames():
        from backend.app.auth.auth_store import COOKIE
        from backend.app.core.warehouse_scope import current_warehouse_id
        owner = current_warehouse_id()
        requester = request.state.identity['user_id']
        next_auth = 0.0
        last_sequence = -1
        last_packet = time.monotonic()
        while not await request.is_disconnected():
            if time.monotonic() >= next_auth:
                try:
                    identity = await asyncio.to_thread(request.app.state.auth_store.authenticate, request.cookies.get(COOKIE, ''))
                    if (identity['warehouse_id'] != owner or identity['role'] != 'user'
                            or identity['user_id'] != requester
                            or identity.get('must_change_password')):
                        break
                except Exception:
                    break
                next_auth = time.monotonic() + 5
            revision, sequence, jpeg = camera.preview_packet()

            if revision != session:
                break
            if jpeg is None:
                if time.monotonic() - last_packet > 4:
                    break
                await asyncio.sleep(0.02)
                continue

            if sequence != last_sequence:
                last_packet = time.monotonic()
                last_sequence = sequence
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n"
                    b"Content-Length: "
                    + str(len(jpeg)).encode("ascii")
                    + b"\r\n\r\n"
                    + jpeg
                    + b"\r\n"
                )

            await asyncio.sleep(0.005)

    return StreamingResponse(
        frames(),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
