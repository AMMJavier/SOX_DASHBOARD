from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from database.assets_database import get_assets_db
from services.activos_expuestos.repository import HISTORY_TABLE, equipo_key, rows

from .common import db_error

router = APIRouter()

OPERACIONES = "^(CARGA|CREACION|EDICION|ELIMINACION)$"


def _filtros(q, operacion, usuario, fecha_inicio, fecha_fin) -> tuple:
    if fecha_inicio and fecha_fin and fecha_inicio > fecha_fin:
        raise HTTPException(status_code=422, detail="La fecha inicial no puede ser posterior a la fecha final")
    clauses, params = [], {}
    if q and q.strip():
        params["q"] = f"%{q.strip().lower()}%"
        clauses.append("(LOWER(equipo) LIKE :q OR LOWER(COALESCE(origen, '')) LIKE :q)")
    if operacion:
        params["operacion"] = operacion
        clauses.append("operacion = :operacion")
    if usuario and usuario.strip():
        params["usuario"] = f"%{usuario.strip().lower()}%"
        clauses.append("LOWER(COALESCE(usuario, '')) LIKE :usuario")
    if fecha_inicio:
        params["desde"] = fecha_inicio
        clauses.append("fecha >= :desde")
    if fecha_fin:
        params["hasta"] = fecha_fin + timedelta(days=1)
        clauses.append("fecha < :hasta")
    return "".join(f" AND {c}" for c in clauses), params


@router.get("/historial")
def resumen_por_equipo(
    q: Optional[str] = Query(default=None, max_length=200),
    operacion: Optional[str] = Query(default=None, pattern=OPERACIONES),
    usuario: Optional[str] = Query(default=None, max_length=100),
    fecha_inicio: Optional[date] = None,
    fecha_fin: Optional[date] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_assets_db),
):
    """Un renglón por equipo con su último movimiento; el detalle se pide aparte."""
    where, params = _filtros(q, operacion, usuario, fecha_inicio, fecha_fin)
    try:
        conteo = rows(db, f"""
            SELECT COUNT(DISTINCT LOWER(TRIM(equipo))) AS equipos, COUNT(*) AS eventos
            FROM {HISTORY_TABLE} WHERE 1 = 1 {where}""", params)[0]
        items = rows(db, f"""
            SELECT DISTINCT ON (k) k AS clave, equipo, fecha, usuario, operacion, origen, total
            FROM (
                SELECT LOWER(TRIM(equipo)) AS k, equipo, fecha, usuario, operacion, origen, id,
                       COUNT(*) OVER (PARTITION BY LOWER(TRIM(equipo))) AS total
                FROM {HISTORY_TABLE} WHERE 1 = 1 {where}
            ) s
            ORDER BY k, fecha DESC, id DESC""", params)
    except SQLAlchemyError as exc:
        raise db_error(exc)

    # Más recientes primero; la paginación se hace sobre la lista ya agrupada.
    items.sort(key=lambda r: r["fecha"], reverse=True)
    start = (page - 1) * page_size
    return {
        "total": int(conteo["equipos"] or 0),
        "eventos": int(conteo["eventos"] or 0),
        "page": page,
        "page_size": page_size,
        "total_pages": max(1, -(-len(items) // page_size)),
        "items": [{**r, "total": int(r["total"])} for r in items[start:start + page_size]],
    }


@router.get("/historial/detalle")
def detalle_equipo(
    equipo: str = Query(..., min_length=1, max_length=200),
    q: Optional[str] = Query(default=None, max_length=200),
    operacion: Optional[str] = Query(default=None, pattern=OPERACIONES),
    usuario: Optional[str] = Query(default=None, max_length=100),
    fecha_inicio: Optional[date] = None,
    fecha_fin: Optional[date] = None,
    db: Session = Depends(get_assets_db),
):
    """Todos los movimientos de un equipo (con los mismos filtros del resumen)."""
    where, params = _filtros(q, operacion, usuario, fecha_inicio, fecha_fin)
    try:
        items = rows(db, f"""
            SELECT id, fecha, usuario, operacion, origen, fila_id, equipo, campo, valor_anterior, valor_nuevo
            FROM {HISTORY_TABLE}
            WHERE LOWER(TRIM(equipo)) = :clave {where}
            ORDER BY fecha DESC, id DESC
            LIMIT 2000""", {**params, "clave": equipo_key(equipo)})
    except SQLAlchemyError as exc:
        raise db_error(exc)
    return {"equipo": equipo, "items": items}
