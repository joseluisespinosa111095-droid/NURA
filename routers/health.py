from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from core.config import IS_PRODUCTION, get_build_git_commit
from core.operations import sample_storage
from dependencies.auth import require_superadmin
from dependencies.db import get_db
from models import UserModel

BASE_DIR = Path(__file__).resolve().parent.parent

router = APIRouter()


# --- HEALTH CHECK & SCHEMA STATUS ENDPOINTS ---
@router.get("/api/health")
def health_check(background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        if IS_PRODUCTION:
            background_tasks.add_task(sample_storage)
        return {
            "status": "healthy",
            "database": "connected",
            "version": "7.4.0",
            "git_commit": get_build_git_commit(),
        }
    except Exception:
        raise HTTPException(status_code=500, detail="Database unhealthy.")


@router.get("/api/admin/schema-status")
def schema_status(
    admin: UserModel = Depends(require_superadmin),
    db: Session = Depends(get_db)
):
    rev = db.execute(text("SELECT version_num FROM alembic_version")).fetchone()
    inspector = inspect(db.bind)
    tables = inspector.get_table_names()
    return {
        "alembic_version": rev[0] if rev else None,
        "tables_verified": sorted(tables),
        "status": "OK"
    }


@router.get("/", response_class=FileResponse)
def home():
    return FileResponse(str(BASE_DIR / "index.html"), headers={"Cache-Control": "no-store, no-cache, must-revalidate"})


@router.get("/privacidad", response_class=FileResponse, include_in_schema=False)
@router.head("/privacidad", include_in_schema=False)
def privacy_notice():
    return FileResponse(BASE_DIR / "privacidad.html", media_type="text/html", headers={
        "Cache-Control": "no-cache, must-revalidate",
        "Referrer-Policy": "no-referrer",
        "Content-Security-Policy": (
            "default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
        ),
        "X-Frame-Options": "DENY",
    })
