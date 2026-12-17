"""IP camera acquisition, preview encoding and per-warehouse camera state."""
import ipaddress
import logging
import os
import re
import subprocess
import threading
import time
from collections import deque
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit, urlunsplit

import cv2
import numpy as np
from fastapi import HTTPException
from pydantic import BaseModel, Field, SecretStr

from backend.app.camera.warehouse_camera import WarehouseCamera
from backend.app.core.warehouse_scope import ScopedPath

CAPTURE_DIR = ScopedPath("captures")

MAX_FRAME_AGE = 2.0
PREVIEW_WIDTH = 1920
PREVIEW_HEIGHT = 1080
PREVIEW_JPEG_QUALITY = 82
PREVIEW_MAX_FPS = 30.0

BURST_GAP = 0.15
BURST_TIMEOUT = 8.0

capture_lock = threading.RLock()


class CameraConfig(BaseModel):
    address: str = Field(min_length=1, max_length=2048)
    username: str = Field(default="", max_length=128)
    password: SecretStr = Field(default_factory=lambda: SecretStr(""))


class CaptureOptions(BaseModel):
    session_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=64,
    )


def build_camera_url(config):
    address = config.address.strip()

    if "://" not in address:
        address = "http://" + address

    try:
        parts = urlsplit(address)

        if parts.scheme not in {"http", "https"} or not parts.hostname:
            raise ValueError()

        if parts.username is not None or parts.password is not None:
            raise ValueError()

        if parts.query or parts.fragment:
            raise ValueError()

        if any(character.isspace() for character in address):
            raise ValueError()

        _ = parts.port

    except ValueError:
        raise HTTPException(
            status_code=422,
            detail="Địa chỉ không hợp lệ. Ví dụ: http://10.136.31.151:8081",
        )

    path = parts.path if parts.path not in {"", "/"} else "/live.flv"
    public_url = urlunsplit((parts.scheme, parts.netloc, path, "", ""))

    username = config.username
    password = config.password.get_secret_value()

    if password and not username:
        raise HTTPException(
            status_code=422,
            detail="Hãy nhập tên đăng nhập.",
        )

    auth = ""
    if username:
        auth = f"{quote(username, safe='')}:{quote(password, safe='')}@"

    private_url = urlunsplit(
        (parts.scheme, auth + parts.netloc, path, "", "")
    )
    return public_url, private_url


def camera_ping_ms(public_url):
    """One ICMP echo to the configured private IPv4 camera; None means unavailable."""
    try:
        host = ipaddress.IPv4Address(urlsplit(public_url).hostname)
        if not any(host in ipaddress.IPv4Network(net) for net in
                   ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
            return None
        if os.name == "nt":
            command = [os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "PING.EXE"),
                       "-n", "1", "-w", "700", str(host)]
            options = {"creationflags": subprocess.CREATE_NO_WINDOW}
        else:
            command = ["ping", "-n", "-c", "1", "-W", "1", str(host)]
            options = {}
        result = subprocess.run(command, capture_output=True, timeout=2, **options)
        for line in result.stdout.decode("ascii", errors="ignore").splitlines():
            if re.search(r"\bttl\s*=", line, re.I):
                match = re.search(r"[=<]\s*(\d+(?:[.,]\d+)?)\s*ms", line, re.I)
                if match:
                    return float(match.group(1).replace(",", "."))
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        pass
    return None


class CameraReader:
    """One decoder, one JPEG encoder, one latest-frame slot; no frame queue."""

    def __init__(self):
        self.lock = threading.Lock()
        self.updated = threading.Condition(self.lock)
        self.stop_event = threading.Event()
        self.thread = None
        self.encoder_thread = None
        self.ping_thread = None
        self.revision = 0
        self.private_url = None
        self.public_url = ""
        self.state = "disconnected"
        self.message = "Chưa kết nối camera."
        self.sequence = 0
        self.source_fps = None
        self.read_times = deque(maxlen=120)
        self.encode_times = deque(maxlen=120)
        self.clear_frame()

    def start(self):
        if self.thread is not None and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self.run, name="camera-reader", daemon=True)
        self.encoder_thread = threading.Thread(target=self.encode_preview, name="camera-preview", daemon=True)
        self.thread.start()
        self.encoder_thread.start()
        self.ping_thread = threading.Thread(target=self.measure_ping, name="camera-ping", daemon=True)
        self.ping_thread.start()

    def close(self):
        self.stop_event.set()
        with self.updated:
            self.updated.notify_all()
        for worker in (self.thread, self.encoder_thread, self.ping_thread):
            if worker is not None:
                worker.join(timeout=6)

    def clear_frame(self):
        # Called with lock held, except during initialization.
        self.frame = None
        self.frame_time = 0.0
        self.received_at = None
        self.preview_jpeg = None
        self.preview_sequence = -1
        self.preview_time = 0.0
        self.preview_width = 0
        self.preview_height = 0
        self.encode_ms = None
        self.preview_error = ""
        self.source_fps = None
        self.read_times.clear()
        self.encode_times.clear()
        self.preview_bytes = 0
        self.ping_ms = None
        self.ping_time = 0.0

    def configure(self, public_url, private_url):
        with self.updated:
            self.revision += 1
            self.public_url = public_url
            self.private_url = private_url
            self.state = "connecting"
            self.message = "Đang kết nối camera..."
            self.clear_frame()
            self.updated.notify_all()

    def disconnect(self):
        with self.updated:
            self.revision += 1
            self.private_url = None
            self.public_url = ""
            self.state = "disconnected"
            self.message = "Đã ngắt kết nối camera."
            self.clear_frame()
            self.updated.notify_all()

    def is_current(self, revision):
        with self.lock:
            return not self.stop_event.is_set() and self.revision == revision

    def set_error(self, revision):
        with self.updated:
            if self.revision == revision:
                self.state = "error"
                self.message = "Không nhận được ảnh. Kiểm tra camera rồi kết nối lại."
                self.clear_frame()
                self.updated.notify_all()

    @staticmethod
    def measured_fps(samples):
        if len(samples) < 2 or time.monotonic() - samples[-1] > MAX_FRAME_AGE:
            return 0.0
        duration = samples[-1] - samples[0]
        return round((len(samples) - 1) / duration, 1) if duration > 0 else 0.0

    def status(self):
        with self.lock:
            now = time.monotonic()
            age = now - self.frame_time if self.frame is not None else None
            ready = self.state == "online" and age is not None and age <= MAX_FRAME_AGE
            state = self.state
            message = self.message
            if state == "online" and not ready:
                state, message = "stale", "Camera chưa gửi khung hình mới."
            return {
                "state": state, "message": message, "ready": ready,
                "address": self.public_url, "session": self.revision,
                "received_at": self.received_at,
                # Local time since decoding, NOT camera-to-screen latency.
                "frame_age_seconds": round(age, 3) if age is not None else None,
                "source_fps_reported": self.source_fps,
                "received_fps": self.measured_fps(self.read_times),
                "preview_fps": self.measured_fps(self.encode_times),
                "preview_width": self.preview_width,
                "preview_height": self.preview_height,
                "preview_encode_ms": self.encode_ms,
                "preview_bytes": self.preview_bytes,
                "ping_ms": self.ping_ms if now - self.ping_time <= 12 else None,
                "source_width": self.frame.shape[1] if self.frame is not None else 0,
                "source_height": self.frame.shape[0] if self.frame is not None else 0,
                "preview_error": self.preview_error,
                "preview_age_seconds": round(now - self.preview_time, 3) if self.preview_jpeg else None,
            }

    def preview_packet(self):
        with self.lock:
            fresh = (
                self.state == "online" and self.preview_jpeg is not None
                and time.monotonic() - self.preview_time <= MAX_FRAME_AGE
            )
            return self.revision, self.preview_sequence, self.preview_jpeg if fresh else None

    def collect_three_frames(self):
        started = time.monotonic()

        with self.lock:
            if (
                self.state != "online"
                or self.frame is None
                or started - self.frame_time > MAX_FRAME_AGE
            ):
                raise HTTPException(
                    status_code=503,
                    detail="Camera chưa sẵn sàng để chụp và đọc mã.",
                )

            session = self.revision
            last_sequence = self.sequence

        frames = []
        metadata = []
        next_frame_time = started

        while len(frames) < 3:
            if time.monotonic() - started >= BURST_TIMEOUT:
                raise HTTPException(
                    status_code=504,
                    detail="Không nhận đủ ba khung hình mới trong thời gian chờ.",
                )

            with self.lock:
                if self.revision != session:
                    raise HTTPException(
                        status_code=409,
                        detail="Camera đã thay đổi trong lúc chụp. Hãy thử lại.",
                    )

                if self.stop_event.is_set() or self.state != "online":
                    raise HTTPException(
                        status_code=503,
                        detail="Camera mất kết nối trong lúc chụp.",
                    )

                fresh = (
                    self.frame is not None
                    and time.monotonic() - self.frame_time <= MAX_FRAME_AGE
                )

                if (
                    fresh
                    and self.sequence > last_sequence
                    and self.frame_time >= next_frame_time
                ):
                    frames.append(self.frame.copy())
                    metadata.append({
                        "frame_index": len(frames) - 1,
                        "sequence": self.sequence,
                        "received_at": self.received_at,
                    })
                    last_sequence = self.sequence
                    next_frame_time = self.frame_time + BURST_GAP

            if len(frames) < 3:
                self.stop_event.wait(0.01)

        return frames, metadata, session

    def measure_ping(self):
        while not self.stop_event.is_set():
            with self.lock:
                revision, address = self.revision, self.public_url
            if not address:
                self.stop_event.wait(0.2)
                continue
            value = camera_ping_ms(address)
            with self.lock:
                if revision == self.revision and not self.stop_event.is_set():
                    self.ping_ms = value
                    self.ping_time = time.monotonic()
            self.stop_event.wait(5)

    def run(self):
        attempted_revision = -1
        retry_at = 0.0
        while not self.stop_event.is_set():
            with self.updated:
                revision, url = self.revision, self.private_url
                if url is None or (revision == attempted_revision and (self.state != "error" or time.monotonic() < retry_at)):
                    self.updated.wait(timeout=0.1)
                    continue
            attempted_revision = revision
            cap = None
            try:
                cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG, [
                    cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 5000,
                    cv2.CAP_PROP_READ_TIMEOUT_MSEC, 5000,
                ])
                if not cap.isOpened():
                    self.set_error(revision)
                    continue
                reported = cap.get(cv2.CAP_PROP_FPS)
                with self.lock:
                    if self.revision == revision:
                        self.source_fps = round(reported, 2) if np.isfinite(reported) and 1 <= reported <= 240 else None
                while self.is_current(revision):
                    success, frame = cap.read()
                    if not success or frame is None:
                        self.set_error(revision)
                        break
                    frame_time = time.monotonic()
                    received_at = datetime.now(timezone.utc).isoformat()
                    # Publish raw frame immediately. Never resize/encode in reader.
                    with self.updated:
                        if self.revision != revision or self.stop_event.is_set():
                            break
                        self.frame = frame
                        self.frame_time = frame_time
                        self.received_at = received_at
                        self.sequence += 1
                        self.read_times.append(frame_time)
                        self.state = "online"
                        self.message = "Đang nhận ảnh từ camera."
                        self.updated.notify_all()
            except Exception as error:
                logging.getLogger(__name__).warning("Camera read failed (%s)", type(error).__name__)
                self.set_error(revision)
            finally:
                if cap is not None:
                    cap.release()
                retry_at = time.monotonic() + 2.0

    def encode_preview(self):
        last_key = None
        next_encode = 0.0
        profile_revision = None
        changed_at = 0.0
        pressure = 0.0
        quality = PREVIEW_JPEG_QUALITY
        while not self.stop_event.is_set():
            with self.updated:
                key = (self.revision, self.sequence)
                remaining = next_encode - time.monotonic()
                if (self.state != "online" or self.frame is None
                        or key == last_key or remaining > 0):
                    self.updated.wait(timeout=min(0.1, max(0.001, remaining)) if remaining > 0 else 0.1)
                    continue
                revision, sequence = key
                # A local reference keeps this immutable decoded array alive.
                frame = self.frame
                frame_time = self.frame_time
                target_fps = PREVIEW_MAX_FPS
                if revision != profile_revision:
                    profile_revision = revision
                    changed_at = time.monotonic()
                    pressure = 0.0
                    quality = PREVIEW_JPEG_QUALITY
            last_key = key
            started = time.monotonic()
            period = 1.0 / target_fps
            next_encode = max(started - period / 2, next_encode) + period
            if started - frame_time > MAX_FRAME_AGE:
                continue
            try:
                height, width = frame.shape[:2]
                preview = frame
                limit_w, limit_h = (PREVIEW_WIDTH, PREVIEW_HEIGHT) if width >= height else (PREVIEW_HEIGHT, PREVIEW_WIDTH)
                scale = min(1.0, limit_w / width, limit_h / height)
                if scale < 1.0:
                    preview = cv2.resize(frame, (max(1, round(width * scale)), max(1, round(height * scale))), interpolation=cv2.INTER_AREA)
                ok, encoded = cv2.imencode(".jpg", preview, [cv2.IMWRITE_JPEG_QUALITY, quality])
                if not ok:
                    raise ValueError("JPEG encode failed")
                jpeg = encoded.tobytes()
                completed = time.monotonic()
                pressure = 0.95 * pressure + 0.05 * (completed - started)
                # Hysteresis changes JPEG quality only; resolution stays fixed.
                if pressure > 0.024 and quality != 75:
                    quality = 75
                    changed_at = completed
                elif pressure < 0.012 and quality != PREVIEW_JPEG_QUALITY and completed - changed_at >= 5:
                    quality = PREVIEW_JPEG_QUALITY
                    changed_at = completed
                with self.lock:
                    if (self.revision != revision or self.state != "online"
                            or self.stop_event.is_set() or completed - frame_time > MAX_FRAME_AGE):
                        continue
                    self.preview_jpeg = jpeg
                    self.preview_bytes = len(jpeg)
                    self.preview_sequence = sequence
                    self.preview_time = frame_time
                    self.preview_height, self.preview_width = preview.shape[:2]
                    self.encode_ms = round((completed - started) * 1000, 1)
                    self.encode_times.append(completed)
                    self.preview_error = ""
            except Exception:
                with self.lock:
                    if self.revision == revision:
                        self.preview_error = "Không mã hóa được ảnh xem trước."
                self.stop_event.wait(0.1)


camera = WarehouseCamera(CameraReader)


def encode_jpeg(image):
    success, encoded = cv2.imencode(
        ".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 95]
    )
    if not success:
        raise ValueError("Không mã hóa được ảnh.")
    return encoded


def save_jpeg(path, image):
    from backend.app.storage.storage_quota import write_capture
    write_capture(path, encode_jpeg(image))
