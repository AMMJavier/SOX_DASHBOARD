"""Evidencia de los equipos «Por confirmar» de un CVE (ver services/activos_expuestos/evidencias.py)."""
import re
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from auth.dependencies import get_current_user
from database.assets_database import get_assets_db
from models import Usuario
from services.activos_expuestos import evidencias as ev
from services.activos_expuestos.repository import rows
from services.activos_expuestos.seguimiento import etiquetar

from .cves import _audit, _db_error, _fila

router = APIRouter(prefix="/cves")


def _resumen(e: dict) -> dict:
    """Lo que se ve en el historial del CVE."""
    alcance = e["equipo"] or f"todos los equipos con la versión {e['version']}"
    datos = {"equipo": alcance, "version": e["version"], "resultado": ev.RESULTADOS[e["resultado"]],
             "comentario": e["comentario"], "enlace": e["enlace"], "archivo": e["nombre_archivo"]}
    return {k: v for k, v in datos.items() if v}


@router.post("/{cve_id}/evidencias", status_code=201)
def agregar(
    cve_id: int,
    activo_id: int = Form(...),
    resultado: str = Form(...),
    alcance: str = Form(default="equipo"),
    comentario: Optional[str] = Form(default=None, max_length=4000),
    enlace: Optional[str] = Form(default=None, max_length=1000),
    archivo: Optional[UploadFile] = File(default=None),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Registra evidencia para un equipo (alcance=equipo) o para todos los de su misma versión (alcance=version).
    Basta con un comentario, un enlace o un archivo."""
    if resultado not in ev.RESULTADOS or alcance not in ("equipo", "version"):
        raise HTTPException(status_code=422, detail="Resultado o alcance inválido")
    comentario = (comentario or "").strip() or None
    enlace = (enlace or "").strip() or None
    if enlace and not re.match(r"^https?://[^\s/]+\S*$", enlace, re.IGNORECASE):
        raise HTTPException(status_code=422, detail="El enlace debe empezar con http:// o https:// y no llevar espacios")
    con_archivo = archivo is not None and bool(archivo.filename)
    if not (comentario or enlace or con_archivo):
        raise HTTPException(status_code=422, detail="Escriba un comentario, pegue un enlace o adjunte un archivo")

    relativa = None
    try:
        if not ev.hay_tabla(db):
            raise HTTPException(status_code=503, detail=ev.SQL_FALTANTE)
        fila = _fila(db, cve_id)
        if fila is None:
            raise HTTPException(status_code=404, detail="Registro no encontrado")
        activo = next((a for a in etiquetar(db, [fila])[cve_id] if a["id"] == activo_id), None)
        if activo is None:
            raise HTTPException(status_code=404, detail="Ese equipo ya no está relacionado con el CVE. Actualice el detalle.")
        if not activo["evidenciable"]:
            raise HTTPException(status_code=409, detail="La comparación ya da un resultado para este equipo: no está por confirmar")
        version = (activo["version_detectada"] or "").strip() or None
        if alcance == "version" and not version:
            raise HTTPException(status_code=422, detail="Este equipo no tiene versión: registre la evidencia solo para él")
        datos = {"cve_id": cve_id, "equipo": activo["equipo"] if alcance == "equipo" else None, "version": version,
                 "resultado": resultado, "comentario": comentario, "enlace": enlace, "nombre_archivo": None,
                 "ruta_relativa": None, "tamanio_bytes": None, "sha256": None, "usuario": current.username}
        if con_archivo:
            nombre, relativa, tamanio, sha = ev.guardar(cve_id, archivo.filename, archivo.file)
            datos.update(nombre_archivo=nombre, ruta_relativa=relativa, tamanio_bytes=tamanio, sha256=sha)
        nuevo_id = db.execute(text(
            f"INSERT INTO {ev.TABLE} ({', '.join(datos)}) VALUES ({', '.join(':' + k for k in datos)}) RETURNING id"),
            datos).scalar_one()
        _audit(db, cve_id, current.username, "EVIDENCIA", None, _resumen(datos), "Evidencia agregada")
        db.commit()
    except ev.EvidenciaError as exc:
        db.rollback()
        raise HTTPException(status_code=exc.status, detail=exc.detail)
    except SQLAlchemyError as exc:
        db.rollback()
        ev.borrar(relativa)
        raise _db_error(exc)
    return {"id": nuevo_id, "resultado": resultado}


def _evidencia(db: Session, evidencia_id: int) -> dict:
    try:
        if not ev.hay_tabla(db):
            raise HTTPException(status_code=503, detail=ev.SQL_FALTANTE)
        found = rows(db, f"SELECT * FROM {ev.TABLE} WHERE id = :id", {"id": evidencia_id})
    except SQLAlchemyError as exc:
        raise _db_error(exc)
    if not found:
        raise HTTPException(status_code=404, detail="Evidencia no encontrada")
    return found[0]


@router.get("/evidencias/{evidencia_id}/descargar")
def descargar(evidencia_id: int, db: Session = Depends(get_assets_db)):
    e = _evidencia(db, evidencia_id)
    if not e["ruta_relativa"]:
        raise HTTPException(status_code=404, detail="Esta evidencia no tiene archivo")
    try:
        path = ev.ruta(e["ruta_relativa"])
    except ev.EvidenciaError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail)
    if not path.is_file():
        raise HTTPException(status_code=410, detail="El archivo ya no está en el servidor")
    return FileResponse(path, media_type=ev.tipo_mime(e["nombre_archivo"]), headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(e['nombre_archivo'])}",
        "X-Content-Type-Options": "nosniff"})


@router.delete("/evidencias/{evidencia_id}")
def quitar(
    evidencia_id: int,
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Quita una evidencia registrada por error; lo que decía queda en el historial del CVE."""
    e = _evidencia(db, evidencia_id)
    try:
        db.execute(text(f"DELETE FROM {ev.TABLE} WHERE id = :id"), {"id": evidencia_id})
        _audit(db, e["cve_id"], current.username, "EVIDENCIA", _resumen(e), None, "Evidencia quitada")
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_error(exc)
    ev.borrar(e["ruta_relativa"])
    return {"ok": True}
