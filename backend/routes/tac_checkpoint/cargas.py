from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from auth.dependencies import get_current_user
from database.assets_database import get_assets_db
from models import Usuario
from services.activos_expuestos.archivo_reader import ArchivoError
from services.tac_checkpoint import importacion

from .common import db_error

router = APIRouter()


async def _contenido(archivo: UploadFile) -> bytes:
    content = await archivo.read(importacion.MAX_BYTES + 1)
    if len(content) > importacion.MAX_BYTES:
        raise HTTPException(status_code=413,
                            detail=f"El archivo supera {importacion.MAX_BYTES // (1024 * 1024)} MB")
    return content


@router.post("/cargas")
async def cargar(
    archivo: UploadFile = File(...),
    aplicar: bool = Form(default=False),
    entidad: str = Form(default="CHECK_POINT", pattern="^(CHECK_POINT|EBTEL)$"),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Matriz de seguimiento (.xlsx o .csv). aplicar=false devuelve la vista previa sin guardar;
    aplicar=true crea los casos nuevos y actualiza solo los campos que cambiaron en los existentes.
    entidad: la de las filas que no traen columna Entidad."""
    nombre = (archivo.filename or "archivo").replace("\\", "/").split("/")[-1]
    content = await _contenido(archivo)
    try:
        if aplicar:
            return importacion.aplicar(db, nombre, content, current.username, entidad)
        return importacion.analizar(db, nombre, content, entidad)
    except ArchivoError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))
    except SQLAlchemyError as exc:
        db.rollback()
        raise db_error(exc)


@router.get("/cargas")
def cargas(limite: int = Query(default=20, ge=1, le=100), db: Session = Depends(get_assets_db)):
    try:
        return {"items": importacion.cargas_recientes(db, limite)}
    except SQLAlchemyError as exc:
        raise db_error(exc)
