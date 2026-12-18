from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from database.assets_database import get_assets_db
from services.tac_checkpoint.repository import HISTORY_TABLE, TABLE, rows

from .common import db_error

router = APIRouter()

OPERACIONES = "^(CREACION|EDICION|ELIMINACION|EVIDENCIA_CARGA|EVIDENCIA_ELIMINACION)$"

# Cada requerimiento se agrupa por su caso (caso_id); si un evento no tuviera caso,
# queda como grupo propio con el id del evento en negativo.
GRUPO = "COALESCE(caso_id, -id)"


def filtros(q: Optional[str], operacion: Optional[str]):
    where, params = "", {}
    if q and q.strip():
        where += " AND (numero_requerimiento ILIKE :q OR usuario ILIKE :q OR valor_nuevo ILIKE :q OR valor_anterior ILIKE :q)"
        params["q"] = f"%{q.strip()}%"
    if operacion:
        where += " AND operacion = :operacion"
        params["operacion"] = operacion
    return where, params


@router.get("/historial")
def historial(
    q: Optional[str] = Query(default=None, max_length=200),
    operacion: Optional[str] = Query(default=None, pattern=OPERACIONES),
    caso_id: Optional[int] = Query(default=None),
    grupo: Optional[int] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=500),
    db: Session = Depends(get_assets_db),
):
    """Bitácora de cambios: altas, ediciones (campo anterior -> nuevo), eliminaciones y evidencias."""
    where, params = filtros(q, operacion)
    if caso_id is not None:
        where += " AND caso_id = :caso_id"
        params["caso_id"] = caso_id
    if grupo is not None:
        where += f" AND {GRUPO} = :grupo"
        params["grupo"] = grupo
    try:
        total = db.execute(text(f"SELECT COUNT(*) FROM {HISTORY_TABLE} WHERE 1 = 1 {where}"), params).scalar()
        items = rows(db, f"""
            SELECT id, fecha, usuario, operacion, caso_id, numero_requerimiento, campo, valor_anterior, valor_nuevo
              FROM {HISTORY_TABLE} WHERE 1 = 1 {where}
             ORDER BY fecha DESC, id DESC LIMIT :limit OFFSET :offset""",
                     {**params, "limit": page_size, "offset": (page - 1) * page_size})
    except SQLAlchemyError as exc:
        raise db_error(exc)
    return {"total": int(total or 0), "page": page, "page_size": page_size, "items": items}


@router.get("/historial/requerimientos")
def historial_por_requerimiento(
    q: Optional[str] = Query(default=None, max_length=200),
    operacion: Optional[str] = Query(default=None, pattern=OPERACIONES),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    db: Session = Depends(get_assets_db),
):
    """Un renglón por requerimiento con su último cambio; el detalle se pide con /historial?grupo=."""
    where, params = filtros(q, operacion)
    base = f"""
        WITH h AS (SELECT *, {GRUPO} AS grupo FROM {HISTORY_TABLE}),
             g AS (SELECT DISTINCT grupo FROM h WHERE 1 = 1 {where})"""
    try:
        total = db.execute(text(f"{base} SELECT COUNT(*) FROM g"), params).scalar()
        items = rows(db, f"""{base},
             ultimo AS (
                SELECT DISTINCT ON (h.grupo) h.grupo, h.caso_id, h.numero_requerimiento,
                       h.fecha AS ultima_fecha, h.usuario AS ultimo_usuario, h.operacion AS ultima_operacion
                  FROM h JOIN g ON g.grupo = h.grupo
                 ORDER BY h.grupo, h.fecha DESC, h.id DESC),
             resumen AS (
                SELECT h.grupo, COUNT(*) AS total_cambios, MIN(h.fecha) AS primera_fecha,
                       BOOL_OR(h.operacion = 'ELIMINACION') AS eliminado
                  FROM h JOIN g ON g.grupo = h.grupo GROUP BY h.grupo)
            SELECT u.*, r.total_cambios, r.primera_fecha, r.eliminado, c.estado AS estado_actual, c.entidad
              FROM ultimo u
              JOIN resumen r ON r.grupo = u.grupo
              LEFT JOIN {TABLE} c ON c.id = u.caso_id
             ORDER BY u.ultima_fecha DESC, u.grupo DESC
             LIMIT :limit OFFSET :offset""",
                     {**params, "limit": page_size, "offset": (page - 1) * page_size})
    except SQLAlchemyError as exc:
        raise db_error(exc)
    return {"total": int(total or 0), "page": page, "page_size": page_size, "items": items}
