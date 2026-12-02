"""Document management: upload, ingest jobs, list, delete."""
import logging
import re
import shutil
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile

from app.api.deps import Authorized, get_pipeline, get_registry
from app.api.jobs import job_store
from app.api.schemas import FileOut, IngestRequest, JobOut
from app.config import get_settings
from app.parsers import SUPPORTED_EXTENSIONS

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["documents"], dependencies=[Authorized])

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._\- ()]+")


def _check_department(dept: Optional[str]) -> Optional[str]:
    if dept is None or dept == "":
        return None
    match = next((d for d in get_settings().departments if d.lower() == dept.lower()), None)
    if not match:
        raise HTTPException(400, f"Unknown department '{dept}'. Use one of {get_settings().departments}")
    return match


def _inside_data_dir(path: Path) -> Path:
    root = get_settings().data_dir.resolve()
    p = path.resolve()
    if root not in p.parents:
        raise HTTPException(400, "Invalid path")
    return p


def _run_ingest(job_id: str, pipeline, **kwargs) -> None:
    from app.ingestion.pipeline import IngestionBusyError
    job_store.update(job_id, status="running")
    try:
        report = pipeline.run(**kwargs)
        failed = report.summary()["failed"]
        job_store.update(job_id, status="failed" if failed and failed == len(report.outcomes) else "done",
                         summary=report.summary(), files=report.to_dict()["files"])
    except IngestionBusyError as e:
        job_store.update(job_id, status="busy",
                         detail=f"{e}. The file is saved and will be picked up by the next ingestion.")
    except Exception as e:
        logger.exception("Ingest job %s failed", job_id)
        job_store.update(job_id, status="failed", detail=f"{type(e).__name__}: {e}")


# ---------------------------------------------------------------- ingest
@router.post("/ingest", response_model=JobOut, status_code=202)
def start_ingest(req: IngestRequest, bg: BackgroundTasks, pipeline=Depends(get_pipeline)):
    dept = _check_department(req.department)
    job = job_store.create("ingest", detail=f"department={dept or 'all'} force={req.force}")
    bg.add_task(_run_ingest, job["job_id"], pipeline, department=dept, force=req.force, prune=req.prune)
    return job


@router.get("/jobs", response_model=list[JobOut])
def list_jobs(limit: int = Query(20, ge=1, le=200)):
    return job_store.list(limit)


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: str):
    job = job_store.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return job


# ---------------------------------------------------------------- upload
@router.post("/upload", response_model=JobOut, status_code=202)
async def upload(bg: BackgroundTasks,
                 file: UploadFile = File(...),
                 department: str = Form(...),
                 overwrite: bool = Form(False),
                 pipeline=Depends(get_pipeline)):
    s = get_settings()
    dept = _check_department(department)
    name = _SAFE_NAME.sub("_", Path(file.filename or "").name).strip(" .")
    if not name or Path(name).suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise HTTPException(400, f"Unsupported file. Allowed: {sorted(SUPPORTED_EXTENSIONS)}")

    target = _inside_data_dir(s.data_dir / dept / name)
    if target.exists() and not overwrite:
        raise HTTPException(409, f"{dept}/{name} already exists (send overwrite=true to replace)")

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".upload_{name}")
    max_bytes = s.max_file_size_mb * 1024 * 1024
    written = 0
    try:
        with open(tmp, "wb") as out:
            while chunk := await file.read(1024 * 1024):
                written += len(chunk)
                if written > max_bytes:
                    raise HTTPException(413, f"File larger than {s.max_file_size_mb} MB")
                out.write(chunk)
        shutil.move(str(tmp), str(target))
    finally:
        tmp.unlink(missing_ok=True)

    logger.info("Uploaded %s/%s (%.1f MB)", dept, name, written / 1048576)
    job = job_store.create("upload", detail=f"{dept}/{name}")
    bg.add_task(_run_ingest, job["job_id"], pipeline, paths=[target], prune=False)
    return job


# ---------------------------------------------------------------- files
@router.get("/files", response_model=list[FileOut])
def list_files(department: Optional[str] = None, registry=Depends(get_registry)):
    return [vars(r) for r in registry.list_files(_check_department(department))]


@router.delete("/files/{file_path:path}")
def delete_file(file_path: str, delete_from_disk: bool = True, pipeline=Depends(get_pipeline)):
    disk = _inside_data_dir(get_settings().data_dir / file_path)
    removed = pipeline.delete_file(file_path)
    if delete_from_disk and disk.exists():
        disk.unlink()
    if not removed and not disk.exists():
        raise HTTPException(404, "File not found")
    return {"deleted": file_path, "vectors_removed": removed, "disk_deleted": delete_from_disk}


@router.get("/stats")
def stats(registry=Depends(get_registry)):
    return {"departments": get_settings().departments, "registry": registry.stats()}