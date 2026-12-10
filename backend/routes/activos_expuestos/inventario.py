import json
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from auth.dependencies import get_current_user
from database.assets_database import get_assets_db
from models import Usuario
from services.activos_expuestos.repository import (
    COLUMNS, FIELD_LIMITS, TABLE, build_filters, clean_value, log_events, resumen, rows,
)

from .common import db_error

router = APIRouter()

CON_SIN = "^(con|sin)$"


@router.get("/inventario")
def listar(
    q: Optional[str] = Query(default=None, max_length=200),
    equipo: Optional[str] = Query(default=None, max_length=200),
    tipo: Optional[str] = Query(default=None, max_length=100),
    waf: Optional[str] = Query(default=None, pattern=CON_SIN),
    dominio: Optional[str] = Query(default=None, pattern=CON_SIN),
    comentario: Optional[str] = Query(default=None, pattern=CON_SIN),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=500),
    db: Session = Depends(get_assets_db),
):
    """Filas con búsqueda, filtros y paginación, más las tarjetas del resumen.

    Las tarjetas siguen la búsqueda y el equipo, no los filtros de las etiquetas,
    para que no se vacíen al hacer clic en una de ellas."""
    where, params = build_filters(q=q, equipo=equipo, tipo=tipo, waf=waf, dominio=dominio, comentario=comentario)
    where_resumen, params_resumen = build_filters(q=q, equipo=equipo)
    try:
        total = rows(db, f"SELECT COUNT(*) AS total FROM {TABLE} WHERE 1 = 1 {where}", params)[0]["total"]
        items = rows(
            db,
            f"SELECT {COLUMNS} FROM {TABLE} WHERE 1 = 1 {where} "
            "ORDER BY LOWER(equipo), LOWER(COALESCE(aplicacion, '')), id LIMIT :limit OFFSET :offset",
            {**params, "limit": page_size, "offset": (page - 1) * page_size},
        )
        equipos = [r["equipo"] for r in rows(db, f"SELECT DISTINCT TRIM(equipo) AS equipo FROM {TABLE} ORDER BY 1")]
        tipos = [r["tipo"] for r in rows(
            db, f"SELECT DISTINCT TRIM(tipo) AS tipo FROM {TABLE} WHERE tipo IS NOT NULL AND TRIM(tipo) <> '' ORDER BY 1")]
        tarjetas = resumen(db, where_resumen, params_resumen)
    except SQLAlchemyError as exc:
        raise db_error(exc)

    return {
        "total": int(total or 0),
        "page": page,
        "page_size": page_size,
        "items": items,
        "resumen": tarjetas,
        "opciones": {"equipo": equipos, "tipo": tipos},
    }


def _payload(data: Any) -> Dict[str, Optional[str]]:
    """Valida el cuerpo: solo columnas de la tabla, valores de texto o null."""
    if not isinstance(data, dict):
        raise HTTPException(status_code=422, detail="Se esperaba un objeto con los campos del registro")
    unknown = sorted(set(data) - set(FIELD_LIMITS))
    if unknown:
        raise HTTPException(status_code=422, detail=f"Campos no permitidos: {', '.join(unknown)}")
    result = {}
    for field, value in data.items():
        if value is not None and not isinstance(value, (str, int, float)):
            raise HTTPException(status_code=422, detail=f"Valor inválido en {field}")
        result[field] = clean_value(field, value)
    return result


def _fila(db: Session, fila_id: int) -> Optional[dict]:
    found = rows(db, f"SELECT {COLUMNS} FROM {TABLE} WHERE id = :id", {"id": fila_id})
    return found[0] if found else None


@router.post("/inventario", status_code=201)
def crear(
    data: Any = Body(...),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Agrega una fila (alta rápida desde la tabla). Equipo es obligatorio."""
    values = _payload(data)
    if not values.get("equipo"):
        raise HTTPException(status_code=422, detail="El campo Equipo es obligatorio")
    fields = list(FIELD_LIMITS)
    record = {f: values.get(f) for f in fields}
    try:
        new_id = db.execute(
            text(f"INSERT INTO {TABLE} ({', '.join(fields)}) VALUES ({', '.join(':' + f for f in fields)}) RETURNING id"),
            record,
        ).scalar_one()
        log_events(db, [{
            "usuario": current.username, "operacion": "CREACION", "origen": "WEB", "fila_id": new_id,
            "equipo": record["equipo"], "campo": "registro_completo",
            "valor_nuevo": json.dumps({k: v for k, v in record.items() if v is not None}, ensure_ascii=False),
        }])
        db.commit()
        created = _fila(db, new_id)
    except SQLAlchemyError as exc:
        db.rollback()
        raise db_error(exc)
    return {"item": created}


@router.patch("/inventario/{fila_id}")
def actualizar(
    fila_id: int,
    data: Any = Body(...),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Edita los campos enviados; vacío deja el campo en NULL (salvo Equipo, obligatorio).

    Cada campo que cambia queda en el historial con su valor anterior y el nuevo."""
    values = _payload(data)
    if "equipo" in values and not values["equipo"]:
        raise HTTPException(status_code=422, detail="El campo Equipo no puede quedar vacío")
    try:
        before = _fila(db, fila_id)
        if before is None:
            raise HTTPException(status_code=404, detail="Registro no encontrado")
        changes = {f: v for f, v in values.items() if v != before.get(f)}
        if not changes:
            return {"item": before, "actualizado": False}
        assignments = ", ".join(f"{f} = :{f}" for f in changes)
        db.execute(text(f"UPDATE {TABLE} SET {assignments} WHERE id = :id"), {**changes, "id": fila_id})
        equipo = changes.get("equipo", before["equipo"])
        log_events(db, [{
            "usuario": current.username, "operacion": "EDICION", "origen": "WEB", "fila_id": fila_id,
            "equipo": equipo, "campo": f, "valor_anterior": before.get(f), "valor_nuevo": v,
        } for f, v in changes.items()])
        db.commit()
        updated = _fila(db, fila_id)
    except SQLAlchemyError as exc:
        db.rollback()
        raise db_error(exc)
    return {"item": updated, "actualizado": True, "campos": list(changes)}


@router.delete("/inventario/{fila_id}")
def eliminar(
    fila_id: int,
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Elimina la fila; el historial guarda una copia completa del registro."""
    try:
        before = _fila(db, fila_id)
        if before is None:
            raise HTTPException(status_code=404, detail="Registro no encontrado")
        db.execute(text(f"DELETE FROM {TABLE} WHERE id = :id"), {"id": fila_id})
        log_events(db, [{
            "usuario": current.username, "operacion": "ELIMINACION", "origen": "WEB", "fila_id": fila_id,
            "equipo": before["equipo"], "campo": "registro_completo",
            "valor_anterior": json.dumps({k: v for k, v in before.items() if v is not None}, ensure_ascii=False, default=str),
        }])
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise db_error(exc)
    return {"eliminado": True, "id": fila_id}
