from typing import List, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from auth.dependencies import get_current_user
from database.assets_database import get_assets_db
from models import Usuario
from services.tac_checkpoint import evidencias as storage
from services.tac_checkpoint.repository import EVIDENCE_TABLE, TABLE, log_events, rows

from .common import db_error

router = APIRouter()
MAX_ARCHIVOS = 20


def _http(exc: storage.EvidenciaError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.detail)


@router.post("/casos/{caso_id}/evidencias", status_code=201)
def subir(
    caso_id: int,
    archivos: List[UploadFile] = File(...),
    descripcion: Optional[str] = Form(default=None, max_length=500),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Sube una o varias evidencias (.msg, .eml, .pdf, imágenes, .txt, .docx, .xlsx, .zip).
    Si algo falla no queda nada a medias: se borran los archivos ya copiados y la base no cambia."""
    if len(archivos) > MAX_ARCHIVOS:
        raise HTTPException(status_code=400, detail=f"Máximo {MAX_ARCHIVOS} archivos por envío")
    try:
        caso = rows(db, f"SELECT id, numero_requerimiento FROM {TABLE} WHERE id = :id", {"id": caso_id})
    except SQLAlchemyError as exc:
        raise db_error(exc)
    if not caso:
        raise HTTPException(status_code=404, detail="Caso no encontrado")

    guardados = []
    try:
        for archivo in archivos:
            nombre = storage.nombre_seguro(archivo.filename or "")
            storage.validar_extension(nombre)
            relativa, size, sha = storage.guardar(caso_id, nombre, archivo.file)
            guardados.append({"caso_id": caso_id, "nombre_archivo": nombre, "ruta_relativa": relativa,
                              "tamanio_bytes": size, "sha256": sha,
                              "descripcion": (descripcion or "").strip()[:500] or None,
                              "subido_por": current.username})
        for g in guardados:
            g["id"] = db.execute(text(f"""
                INSERT INTO {EVIDENCE_TABLE} (caso_id, nombre_archivo, ruta_relativa, tamanio_bytes, sha256,
                                              descripcion, subido_por)
                VALUES (:caso_id, :nombre_archivo, :ruta_relativa, :tamanio_bytes, :sha256, :descripcion, :subido_por)
                RETURNING id"""), g).scalar()
        log_events(db, [{"usuario": current.username, "operacion": "EVIDENCIA_CARGA", "caso_id": caso_id,
                         "numero_requerimiento": caso[0]["numero_requerimiento"], "campo": "evidencia",
                         "valor_nuevo": g["nombre_archivo"]} for g in guardados])
        db.commit()
    except storage.EvidenciaError as exc:
        db.rollback()
        for g in guardados:
            storage.borrar(g["ruta_relativa"])
        raise _http(exc)
    except SQLAlchemyError as exc:
        db.rollback()
        for g in guardados:
            storage.borrar(g["ruta_relativa"])
        raise db_error(exc)
    return {"ok": True, "subidos": [{"id": g["id"], "nombre_archivo": g["nombre_archivo"],
                                     "tamanio_bytes": g["tamanio_bytes"]} for g in guardados]}


def _evidencia(db: Session, evidencia_id: int) -> dict:
    try:
        found = rows(db, f"""
            SELECT e.id, e.caso_id, e.nombre_archivo, e.ruta_relativa, c.numero_requerimiento
              FROM {EVIDENCE_TABLE} e JOIN {TABLE} c ON c.id = e.caso_id WHERE e.id = :id""", {"id": evidencia_id})
    except SQLAlchemyError as exc:
        raise db_error(exc)
    if not found:
        raise HTTPException(status_code=404, detail="Evidencia no encontrada")
    return found[0]


@router.get("/evidencias/{evidencia_id}/descargar")
def descargar(evidencia_id: int, db: Session = Depends(get_assets_db)):
    ev = _evidencia(db, evidencia_id)
    try:
        path = storage.ruta(ev["ruta_relativa"])
    except storage.EvidenciaError as exc:
        raise _http(exc)
    if not path.is_file():
        raise HTTPException(status_code=410, detail="El archivo ya no está en el servidor")
    ext = path.suffix.lower()
    nombre = ev["nombre_archivo"]
    return FileResponse(
        path,
        media_type=storage.MEDIA_TYPES.get(ext, "application/octet-stream"),
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(nombre)}",
                 "X-Content-Type-Options": "nosniff"},
    )


@router.delete("/evidencias/{evidencia_id}")
def eliminar(
    evidencia_id: int,
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    ev = _evidencia(db, evidencia_id)
    try:
        db.execute(text(f"DELETE FROM {EVIDENCE_TABLE} WHERE id = :id"), {"id": evidencia_id})
        log_events(db, [{"usuario": current.username, "operacion": "EVIDENCIA_ELIMINACION", "caso_id": ev["caso_id"],
                         "numero_requerimiento": ev["numero_requerimiento"], "campo": "evidencia",
                         "valor_anterior": ev["nombre_archivo"]}])
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise db_error(exc)
    storage.borrar(ev["ruta_relativa"])
    return {"ok": True}
