"""Data management: uploads, templates, sample data (admin only)."""
from __future__ import annotations

import io

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..deps import require_admin
from ..models import Sale, Upload, User
from ..services import importer
from ..services.seed import clear_sales_data, ensure_admin, seed_sample_data

router = APIRouter(prefix="/api/data", tags=["data"])

TEMPLATES = {
    "sales": ("Date,Order ID,Salesperson,Team,Customer,Customer City,Customer Segment,Product,SKU,Category,"
              "Quantity,Unit Price,Discount,Amount\n"
              "2025-01-15,SO-0001,Rahim Ahmed,Dhaka,Apex Traders,Dhaka,SME,WiFi 6 Access Point,SKU-1003,"
              "Networking,2,18500,0,37000\n"),
    "targets": "Month,Salesperson,Team,Target\n2025-01,Rahim Ahmed,,3000000\n2025-01,,Dhaka,12000000\n",
}


def upload_out(u: Upload) -> dict:
    return {"id": u.id, "filename": u.filename, "kind": u.kind, "status": u.status, "rows_total": u.rows_total,
            "rows_imported": u.rows_imported, "rows_skipped": u.rows_skipped, "rows_rejected": u.rows_rejected,
            "errors": u.errors or [], "summary": u.summary or {}, "created_at": u.created_at.isoformat()}


async def _read(file: UploadFile) -> bytes:
    content = await file.read()
    if len(content) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"File is larger than {settings.max_upload_mb} MB.")
    if not content:
        raise HTTPException(400, "The file is empty.")
    return content


@router.get("/template/{kind}")
def template(kind: str, _: User = Depends(require_admin)):
    if kind not in TEMPLATES:
        raise HTTPException(404, "Unknown template")
    return StreamingResponse(io.BytesIO(TEMPLATES[kind].encode()), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{kind}_template.csv"'})


@router.post("/upload/{kind}")
async def upload(kind: str, file: UploadFile = File(...), dry_run: bool = False,
                 user: User = Depends(require_admin), db: Session = Depends(get_db)):
    if kind not in ("sales", "targets"):
        raise HTTPException(404, "Unknown upload type")
    content = await _read(file)
    try:
        df = importer.read_table(file.filename or "upload.csv", content)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    if df.empty:
        raise HTTPException(400, "The file has no data rows.")
    rec = None
    if not dry_run:
        rec = Upload(filename=file.filename or "upload", kind=kind, uploaded_by_id=user.id, status="processing")
        db.add(rec)
        db.flush()
    try:
        result = (importer.import_sales(db, df, rec, dry_run=dry_run) if kind == "sales"
                  else importer.import_targets(db, df, dry_run=dry_run))
    except ValueError as exc:
        db.rollback()
        raise HTTPException(400, str(exc))
    body = {
        "dry_run": dry_run, "rows_total": result.rows_total, "rows_imported": result.rows_imported,
        "rows_skipped": result.rows_skipped, "rows_rejected": result.rows_rejected,
        "errors": result.errors, "column_mapping": result.column_mapping, "created": result.created,
        "notes": result.notes,
    }
    if dry_run:
        body["preview"] = [{k: ("" if importer._blank(v) else str(v)) for k, v in r.items()}
                           for r in df.head(10).to_dict("records")]
        return body
    rec.rows_total, rec.rows_imported = result.rows_total, result.rows_imported
    rec.rows_skipped, rec.rows_rejected = result.rows_skipped, result.rows_rejected
    rec.errors = result.errors
    rec.status = "completed" if result.rows_rejected == 0 else "completed_with_errors"
    db.flush()
    insights = importer.upload_insights(db, rec.id) if kind == "sales" else {}
    rec.summary = {"insights": insights, "notes": result.notes, "created": result.created,
                   "column_mapping": result.column_mapping}
    db.commit()
    body.update(upload_id=rec.id, insights=insights)
    return body


@router.get("/uploads")
def uploads(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    return [upload_out(u) for u in db.scalars(select(Upload).order_by(Upload.id.desc()).limit(100))]


@router.get("/stats")
def stats(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    lo, hi, n = db.execute(select(func.min(Sale.sale_date), func.max(Sale.sale_date), func.count(Sale.id))).one()
    from ..services.settings_store import get_setting
    return {"sales_rows": n, "from": lo.isoformat() if lo else None, "to": hi.isoformat() if hi else None,
            "sample_data_loaded": get_setting(db, "sample_data_loaded") == "true"}


@router.post("/clear")
def clear(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Delete all sales data, targets, teams and non-admin users (e.g. to replace sample data)."""
    clear_sales_data(db)
    ensure_admin(db)
    return {"ok": True}


@router.post("/load-sample")
def load_sample(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    if db.scalar(select(func.count(Sale.id))):
        raise HTTPException(400, "Clear existing data before loading sample data.")
    return seed_sample_data(db)
