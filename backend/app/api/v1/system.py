from __future__ import annotations

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import AppContext, get_ctx
from app.core.events import event_hub
from app.core.exceptions import NotFoundError
from app.database.session import get_db
from app.document_processing.ocr.provider import get_ocr_provider, is_docling_available
from app.document_processing.validators import resolve_safe_child
from app.modules.registry import ModuleStatusResponse
from app.schemas.system import (
    BackupOut,
    DashboardSummaryOut,
    HealthOut,
    ModuleToggleRequest,
    SettingsResponse,
    SettingsUpdateRequest,
    StorageStatsOut,
)
from app.services.dashboard_service import get_dashboard_summary
from app.services.document_service import reindex_all_documents
from app.services.settings_service import (
    check_storage_integrity,
    create_local_backup,
    delete_local_backup,
    get_settings_response,
    get_storage_stats,
    list_local_backups,
    update_settings,
    wipe_all_data,
)

router = APIRouter()


@router.get("/health", response_model=HealthOut, tags=["system"])
def health_check(db: Session = Depends(get_db), ctx: AppContext = Depends(get_ctx)) -> HealthOut:
    db_ok = True
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        db_ok = False
    ocr = get_ocr_provider(ctx.settings.ocr_engine)
    return HealthOut(
        status="ok" if db_ok else "degraded",
        app=ctx.settings.app_name,
        version=ctx.settings.app_version,
        database_ok=db_ok,
        vector_store_status=ctx.vector_store.status,
        ocr_engine=ocr.name if ocr.is_available else "none",
        docling_available=is_docling_available(),
    )


@router.get("/dashboard/summary", response_model=DashboardSummaryOut, tags=["dashboard"])
def dashboard_summary(
    db: Session = Depends(get_db), ctx: AppContext = Depends(get_ctx)
) -> DashboardSummaryOut:
    return get_dashboard_summary(db, ctx.settings)


@router.get("/modules", response_model=list[ModuleStatusResponse], tags=["modules"])
def list_modules(
    db: Session = Depends(get_db), ctx: AppContext = Depends(get_ctx)
) -> list[ModuleStatusResponse]:
    return ctx.module_registry.get_all_with_state(db)


@router.patch("/modules/{module_id}", response_model=ModuleStatusResponse, tags=["modules"])
def toggle_module(
    module_id: str,
    payload: ModuleToggleRequest,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> ModuleStatusResponse:
    return ctx.module_registry.set_enabled(db, module_id, payload.enabled)


@router.get("/settings", response_model=SettingsResponse, tags=["settings"])
def read_settings(db: Session = Depends(get_db)) -> SettingsResponse:
    return get_settings_response(db)


@router.patch("/settings", response_model=SettingsResponse, tags=["settings"])
def write_settings(
    payload: SettingsUpdateRequest, db: Session = Depends(get_db)
) -> SettingsResponse:
    return update_settings(
        db,
        general_patch=payload.general,
        profile_patch=payload.learner_profile,
    )


@router.get("/storage/stats", response_model=StorageStatsOut, tags=["storage"])
def storage_stats(
    db: Session = Depends(get_db), ctx: AppContext = Depends(get_ctx)
) -> StorageStatsOut:
    return get_storage_stats(db, ctx.settings, ctx.vector_store)


@router.post("/storage/integrity-check", tags=["storage"])
def storage_integrity(db: Session = Depends(get_db)) -> dict[str, object]:
    return check_storage_integrity(db)


@router.post("/storage/reindex", tags=["storage"])
async def storage_reindex(
    mode: str = "embed_only",
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> dict[str, object]:
    safe_mode = "reprocess" if mode == "reprocess" else "embed_only"
    queued = await reindex_all_documents(db, worker=ctx.worker, mode=safe_mode)
    return {"queued_documents": queued, "mode": safe_mode}


@router.post("/processing/stop-all", tags=["storage"])
async def stop_all_processes(ctx: AppContext = Depends(get_ctx)) -> dict[str, object]:
    return await ctx.worker.cancel_all_jobs()


@router.post("/storage/backup", response_model=BackupOut, tags=["storage"])
def storage_backup(
    db: Session = Depends(get_db), ctx: AppContext = Depends(get_ctx)
) -> BackupOut:
    return create_local_backup(ctx.settings, db)


@router.get("/storage/backups", response_model=list[BackupOut], tags=["storage"])
def storage_backups(ctx: AppContext = Depends(get_ctx)) -> list[BackupOut]:
    return list_local_backups(ctx.settings)


@router.get("/storage/backups/{filename}", tags=["storage"])
def download_backup(filename: str, ctx: AppContext = Depends(get_ctx)) -> FileResponse:
    path = resolve_safe_child(ctx.settings.backups_dir, filename)
    if not path.is_file() or path.suffix.lower() != ".zip":
        raise NotFoundError("Backup", filename)
    return FileResponse(path, media_type="application/zip", filename=path.name)


@router.delete("/storage/backups/{filename}", status_code=204, tags=["storage"])
def remove_backup(filename: str, ctx: AppContext = Depends(get_ctx)) -> None:
    delete_local_backup(ctx.settings, filename)


class DeleteAllDataRequest(BaseModel):
    keep_providers: bool = True


@router.post("/storage/delete-all", tags=["storage"])
def delete_all_data(
    payload: DeleteAllDataRequest,
    db: Session = Depends(get_db),
    ctx: AppContext = Depends(get_ctx),
) -> dict[str, object]:
    return wipe_all_data(
        db,
        ctx.settings,
        ctx.vector_store,
        keep_providers=payload.keep_providers,
    )


@router.websocket("/ws/events")
async def ws_events(websocket: WebSocket) -> None:
    await event_hub.connect(websocket)
    try:
        while True:
            # Keep connection alive; ignore client pings gracefully
            await websocket.receive_text()
    except WebSocketDisconnect:
        await event_hub.disconnect(websocket)
    except Exception:
        await event_hub.disconnect(websocket)
