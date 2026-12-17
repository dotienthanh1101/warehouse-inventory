"""API quản lý ngày, phiên kiểm kê và báo cáo cuối ngày."""

from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from backend.app.main import app
from backend.app.inventory.review_api import router as review_router
from backend.app.inventory.session_insights_api import router as session_insights_router
from backend.app.core.database import get_connection
from backend.app.catalog.catalog_api import router as catalog_router
from backend.app.inventory.daily_inventory_service import (
    create_day, get_day, get_open_day, VIETNAM_TIMEZONE,
)
from backend.app.inventory.daily_session_service import create_daily_session
from backend.app.inventory.daily_reconciliation_service import get_session_reconciliation
from backend.app.inventory.session_finalize_service import finalize_session
from backend.app.inventory.day_closing_service import get_day_report, finalize_day


from backend.app.tasks.image_task_api import router as image_task_router
from backend.app.admin.admin_warehouse_api import router as admin_warehouse_router
from backend.app.support.support_api import router as support_router
from backend.app.reports.report_export_api import router as report_export_router
from backend.app.storage.storage_api import router as storage_router
from backend.app.reports.inventory_trace_api import router as trace_router

router = APIRouter()


class OpeningItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    marker_id: int = Field(ge=0, le=249, strict=True)
    quantity: int = Field(ge=0, strict=True)


class CreateDayRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    opening_items: list[OpeningItem] | None = None


class CreateDailySessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)


class FinalizeSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm_full_coverage: bool = Field(strict=True)
    expected_receipt_count: int = Field(ge=0, strict=True)
    confirm_empty: bool = Field(default=False, strict=True)


class FinalizeDayRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm_close: bool = Field(strict=True)
    expected_session_count: int = Field(ge=1, strict=True)


@router.post("/api/inventory/sessions", tags=["Daily inventory"])
def legacy_create_session_disabled():
    raise HTTPException(409, "Hãy tạo phiên thuộc ngày kiểm kê bằng POST /api/inventory/days/{day_id}/sessions.")


@router.get("/api/inventory/days", tags=["Daily inventory"])
def list_inventory_days(response: Response):
    """Danh sách ngày, kể cả ngày đã chốt, và danh mục cho ngày đầu."""
    today = datetime.now(VIETNAM_TIMEZONE).date()
    with get_connection() as connection:
        connection.execute("BEGIN")
        days = connection.execute("""
            SELECT day_id, business_date, status, opened_at, closed_at
            FROM inventory_days ORDER BY business_date DESC
        """).fetchall()
        catalog = connection.execute("""
            SELECT marker_id, product_code, product_name, is_active, catalog_revision
            FROM packages ORDER BY marker_id
        """).fetchall()
        week = connection.execute("""
            SELECT d.day_id, d.business_date, COUNT(i.marker_id) AS products,
                   SUM(i.closing_quantity) AS total, MIN(i.closing_quantity) AS minimum
            FROM inventory_days d LEFT JOIN inventory_day_closing_items i ON i.day_id=d.day_id
            WHERE d.status='closed' AND d.business_date BETWEEN ? AND ?
            GROUP BY d.day_id, d.business_date
        """, ((today - timedelta(days=6)).isoformat(), today.isoformat())).fetchall()
    response.headers["Cache-Control"] = "no-store"
    return {
        "days": [dict(day) for day in days],
        "catalog": [dict(item) for item in catalog],
        "business_date_today": today.isoformat(),
        "weekly_stock": {row["day_id"]: {
            "business_date": row["business_date"],
            "total": row["total"] if row["products"] and row["minimum"] >= 0 else None,
        } for row in week},
    }


@router.get("/api/inventory/days/open", tags=["Daily inventory"])
def read_open_day(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return {"day": get_open_day()}


@router.post("/api/inventory/days", status_code=201, tags=["Daily inventory"])
def open_inventory_day(request: CreateDayRequest, response: Response):
    opening_counts = None
    if request.opening_items is not None:
        opening_counts = {}
        for item in request.opening_items:
            if item.marker_id in opening_counts:
                raise HTTPException(422, f"ID {item.marker_id} xuất hiện nhiều lần.")
            opening_counts[item.marker_id] = item.quantity
    try:
        result = create_day(opening_counts)
    except ValueError as error:
        raise HTTPException(409, str(error))
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/api/inventory/days/{day_id}", tags=["Daily inventory"])
def read_inventory_day(day_id: str, response: Response):
    try:
        result = get_day(day_id)
    except ValueError as error:
        raise HTTPException(404, str(error))
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/api/inventory/days/{day_id}/sessions", tags=["Daily inventory"])
def list_daily_sessions(day_id: str, response: Response):
    with get_connection() as connection:
        connection.execute("BEGIN")
        day = connection.execute(
            "SELECT day_id FROM inventory_days WHERE day_id = ?", (day_id,)
        ).fetchone()
        if day is None:
            raise HTTPException(404, "Không tìm thấy ngày kiểm kê.")
        rows = connection.execute("""
            SELECT s.session_id, s.name, s.status, s.started_at, s.ended_at,
                   ds.day_id, ds.session_order, ds.finalized_at
            FROM inventory_day_sessions AS ds
            JOIN inventory_sessions AS s ON s.session_id = ds.session_id
            WHERE ds.day_id = ? ORDER BY ds.session_order
        """, (day_id,)).fetchall()
    response.headers["Cache-Control"] = "no-store"
    return {"day_id": day_id, "sessions": [dict(row) for row in rows]}


@router.post("/api/inventory/days/{day_id}/sessions", status_code=201, tags=["Daily inventory"])
def open_daily_session(day_id: str, request: CreateDailySessionRequest, response: Response):
    try:
        result = create_daily_session(day_id, request.name)
    except ValueError as error:
        raise HTTPException(409, str(error))
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/api/inventory/sessions/{session_id}/reconciliation", tags=["Daily inventory"])
def read_session_reconciliation(session_id: str, response: Response):
    try:
        result = get_session_reconciliation(session_id)
    except ValueError as error:
        raise HTTPException(404 if str(error).startswith("Không tìm thấy") else 409, str(error))
    response.headers["Cache-Control"] = "no-store"
    return result


@router.post("/api/inventory/sessions/{session_id}/finalize", tags=["Daily inventory"])
def finalize_daily_session(session_id: str, request: FinalizeSessionRequest, response: Response):
    try:
        result = finalize_session(
            session_id,
            confirm_full_coverage=request.confirm_full_coverage,
            expected_receipt_count=request.expected_receipt_count,
            confirm_empty=request.confirm_empty,
        )
    except ValueError as error:
        raise HTTPException(409, str(error))
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/api/inventory/days/{day_id}/report", tags=["Daily inventory"])
def read_day_report(day_id: str, response: Response):
    try:
        result = get_day_report(day_id)
    except ValueError as error:
        raise HTTPException(404 if str(error).startswith("Không tìm thấy") else 409, str(error))
    response.headers["Cache-Control"] = "no-store"
    return result


@router.post("/api/inventory/days/{day_id}/finalize", tags=["Daily inventory"])
def close_inventory_day(day_id: str, request: FinalizeDayRequest, response: Response):
    try:
        result = finalize_day(
            day_id,
            confirm_close=request.confirm_close,
            expected_session_count=request.expected_session_count,
        )
    except ValueError as error:
        raise HTTPException(409, str(error))
    response.headers["Cache-Control"] = "no-store"
    return result


# Preserve the registration order of the public API.
for group in (review_router, catalog_router, image_task_router, admin_warehouse_router,
              support_router, report_export_router, storage_router, trace_router,
              session_insights_router, router):
    app.include_router(group)
