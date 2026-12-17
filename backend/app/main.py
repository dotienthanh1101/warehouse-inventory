"""FastAPI application, service lifecycle and shared read endpoints."""
import asyncio
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError

from backend.app.auth.auth_middleware import AccountMiddleware
from backend.app.auth.auth_api import router as account_router, safe_validation_error
from backend.app.camera.camera_api import router as camera_router
from backend.app.camera.reader import CAPTURE_DIR, camera
from backend.app.core.database import get_connection
from backend.app.legacy.inventory_service import get_session


def load_packages():
    with get_connection() as connection:
        rows = connection.execute("""
            SELECT marker_id, package_code, product_code, product_name
            FROM packages
            ORDER BY marker_id
        """).fetchall()

    return [dict(row) for row in rows]


def require_session(session_id):
    try:
        return get_session(session_id)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error))


@asynccontextmanager
async def lifespan(app):
    from backend.app.auth.auth_settings import load_settings
    from backend.app.auth.auth_store import AuthStore
    store = AuthStore(load_settings())
    await asyncio.to_thread(store.open)
    tasks = None
    try:
        await asyncio.to_thread(store.initialize)
        app.state.auth_store = store
        from backend.app.support.support_service import SupportService
        app.state.support_service = SupportService(store)
        await asyncio.to_thread(app.state.support_service.initialize)
        camera.settings = store.settings
        camera.store = store
        from backend.app.tasks.image_tasks import ImageTasks
        tasks = ImageTasks(store)
        tasks.app = app
        await tasks.start()
        app.state.image_tasks = tasks
        from backend.app.vision.optimized.runtime import preload_capture
        app.state.capture_preload = asyncio.get_running_loop().run_in_executor(None, preload_capture)
        yield
    finally:
        try:
            if tasks is not None:
                await tasks.close()
        finally:
            try:
                await asyncio.to_thread(camera.close_all)
            finally:
                await asyncio.to_thread(store.close)


app = FastAPI(
    title="Warehouse Inventory API",
    description="Thu ảnh, đọc ArUco và ghi nhận phiên kiểm kê.",
    version="0.7.0",
    lifespan=lifespan,
)

app.add_middleware(AccountMiddleware)
app.include_router(account_router)
app.add_exception_handler(RequestValidationError, safe_validation_error)

@app.get('/api/captures/{filename}', tags=['Private images'])
def private_capture(filename: str):
    import re
    from fastapi.responses import FileResponse
    if not re.fullmatch(r'[A-Za-z0-9_.-]+\.(jpg|jpeg|png)', filename):
        raise HTTPException(404, 'Không tìm thấy ảnh.')
    from backend.app.core.warehouse_scope import checked_file
    try:
        path=checked_file(CAPTURE_DIR / filename)
    except (OSError,ValueError):
        raise HTTPException(404, 'Không tìm thấy ảnh.')
    return FileResponse(path, headers={'Cache-Control': 'no-store'})


@app.exception_handler(sqlite3.Error)
async def database_error_handler(request: Request, error: sqlite3.Error):
    from fastapi.responses import JSONResponse

    return JSONResponse(
        status_code=503,
        content={
            "detail": "Không truy cập được cơ sở dữ liệu. Hãy thử lại."
        },
    )


@app.get("/api/health", tags=["System"])
def health(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return {
        "status": "ok",
        "service": "warehouse-inventory",
        "accounts_enabled": True,
        "version": app.version,
        "server_time": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/api/packages", tags=["Packages"])
def list_packages(response: Response):
    response.headers["Cache-Control"] = "no-store"
    packages = load_packages()
    return {
        "status": "ok",
        "total": len(packages),
        "packages": packages,
    }


@app.get("/api/inventory/sessions", tags=["Inventory"])
def list_inventory_sessions(response: Response):
    response.headers["Cache-Control"] = "no-store"

    with get_connection() as connection:
        rows = connection.execute("""
            SELECT
                s.session_id,
                s.name,
                s.status,
                s.started_at,
                s.ended_at,
                (
                    SELECT COUNT(*)
                    FROM inventory_items AS i
                    WHERE i.session_id = s.session_id
                ) AS item_count
            FROM inventory_sessions AS s
            ORDER BY s.started_at DESC, s.session_id DESC
        """).fetchall()

    return {
        "sessions": [dict(row) for row in rows],
    }


@app.get("/api/inventory/sessions/{session_id}", tags=["Inventory"])
def inventory_session_detail(session_id: str, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return require_session(session_id)


app.include_router(camera_router)
