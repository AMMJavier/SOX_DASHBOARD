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
    COLUMNS, ES_BAJA_SQL, FIELD_LIMITS, TABLE, build_filters, clean_value, equipo_key, log_events, publicaciones, resumen, rows,
)

from services.activos_expuestos import evidencias
from services.activos_expuestos.correlacion import correlacionar_seguro
from .common import db_error

router = APIRouter()

CON_SIN = "^(con|sin)$"
COMENTARIO = "^(con|sin|baja)$"  # baja = equipos dados de baja


@router.get("/inventario")
def listar(
    q: Optional[str] = Query(default=None, max_length=200),
    equipo: Optional[str] = Query(default=None, max_length=200),
    tipo: Optional[str] = Query(default=None, max_length=100),
    waf: Optional[str] = Query(default=None, pattern=CON_SIN),
    dominio: Optional[str] = Query(default=None, pattern=CON_SIN),
    comentario: Optional[str] = Query(default=None, pattern=COMENTARIO),
    aplicacion: Optional[str] = Query(default=None, max_length=500),
    version: Optional[str] = Query(default=None, max_length=200),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=500),
    db: Session = Depends(get_assets_db),
):
    """Filas con búsqueda, filtros y paginación, más las tarjetas del resumen.

    Las tarjetas siguen la búsqueda y el equipo, no los filtros de las etiquetas,
    para que no se vacíen al hacer clic en una de ellas. Con un equipo elegido, las opciones
    traen sus aplicaciones y versiones (las versiones, de la aplicación elegida si hay una)."""
    where, params = build_filters(q=q, equipo=equipo, tipo=tipo, waf=waf, dominio=dominio, comentario=comentario,
                                  aplicacion=aplicacion, version=version)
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
        aplicaciones, versiones = [], []
        if equipo:
            w_eq, p_eq = build_filters(equipo=equipo)
            aplicaciones = _distintos(db, "aplicacion", w_eq, p_eq)
            w_ver, p_ver = build_filters(equipo=equipo, aplicacion=aplicacion)
            versiones = _distintos(db, "version", w_ver, p_ver)
    except SQLAlchemyError as exc:
        raise db_error(exc)

    return {
        "total": int(total or 0),
        "page": page,
        "page_size": page_size,
        "items": items,
        "resumen": tarjetas,
        "opciones": {"equipo": equipos, "tipo": tipos, "aplicacion": aplicaciones, "version": versiones},
    }


def _distintos(db: Session, campo: str, where: str, params: dict) -> list:
    """Valores distintos (sin vacíos ni repetidos por mayúsculas) de una columna, ordenados."""
    return [r["v"] for r in rows(db, f"""
        SELECT MIN(TRIM({campo})) AS v FROM {TABLE}
        WHERE TRIM(COALESCE({campo}, '')) <> '' {where}
        GROUP BY LOWER(TRIM({campo})) ORDER BY LOWER(TRIM({campo}))""", params)]


# Datos del equipo que se repiten en cada una de sus aplicaciones.
EQUIPO_FIELDS = ("equipo", "dominio", "ip_waf", "ip_publica", "ip_principal", "comentario")


@router.get("/inventario/equipos")
def listar_equipos(
    q: Optional[str] = Query(default=None, max_length=200),
    waf: Optional[str] = Query(default=None, pattern=CON_SIN),
    dominio: Optional[str] = Query(default=None, pattern=CON_SIN),
    tipo: Optional[str] = Query(default=None, max_length=100),
    comentario: Optional[str] = Query(default=None, pattern=COMENTARIO),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_assets_db),
):
    """Vista principal del inventario: un equipo por fila con sus dominios e IPs.

    La búsqueda mira todas las columnas (también aplicación y versión): un equipo aparece si
    alguna de sus filas coincide, y `coincidencias` dice cuántas."""
    where, params = build_filters(q=q, waf=waf, dominio=dominio, tipo=tipo, comentario=comentario)
    where_resumen, params_resumen = build_filters(q=q)
    try:
        total = rows(db, f"SELECT COUNT(DISTINCT LOWER(TRIM(equipo))) AS n FROM {TABLE} WHERE 1 = 1 {where}", params)[0]["n"]
        items = rows(db, f"""
            WITH f AS (
                SELECT LOWER(TRIM(equipo)) AS clave, COUNT(*) AS coincidencias
                FROM {TABLE} WHERE 1 = 1 {where} GROUP BY 1
            )
            SELECT MIN(TRIM(t.equipo)) AS equipo, f.clave, f.coincidencias,
                   MIN(t.dominio) AS dominio, MIN(t.ip_waf) AS ip_waf,
                   MIN(t.ip_publica) AS ip_publica, MIN(t.ip_principal) AS ip_principal,
                   COUNT(*) AS registros,
                   COUNT(NULLIF(TRIM(t.aplicacion), '')) AS aplicaciones,
                   COUNT(DISTINCT COALESCE(t.dominio, '') || chr(31) || COALESCE(t.ip_waf, '') || chr(31)
                         || COALESCE(t.ip_publica, '') || chr(31) || COALESCE(t.ip_principal, '')) AS variantes,
                   -- Comentario del equipo: el que comparten todas sus filas. Los de una sola aplicación
                   -- se ven en «Ver aplicaciones» y aquí solo se cuentan.
                   CASE WHEN COUNT(DISTINCT COALESCE(TRIM(t.comentario), '')) = 1
                        THEN NULLIF(MIN(TRIM(t.comentario)), '') END AS comentario,
                   COUNT(NULLIF(TRIM(t.comentario), '')) AS comentadas,
                   {ES_BAJA_SQL} AS dado_de_baja
            FROM {TABLE} t JOIN f ON LOWER(TRIM(t.equipo)) = f.clave
            GROUP BY f.clave, f.coincidencias
            ORDER BY f.clave LIMIT :limit OFFSET :offset""",
            {**params, "limit": page_size, "offset": (page - 1) * page_size})
        tarjetas = resumen(db, where_resumen, params_resumen)
    except SQLAlchemyError as exc:
        raise db_error(exc)

    for r in items:
        for k in ("coincidencias", "registros", "aplicaciones", "variantes", "comentadas"):
            r[k] = int(r[k] or 0)
        r["publicaciones"] = publicaciones(r["dominio"], r["ip_waf"], r["ip_publica"])
    return {"total": int(total or 0), "page": page, "page_size": page_size, "items": items, "resumen": tarjetas}


@router.patch("/inventario/equipos")
def editar_equipo(
    data: Any = Body(...),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Edita equipo, dominio, IP WAF, IP pública, IP principal y comentario en todas las filas del equipo.

    Cuerpo: {"equipo_actual": "...", "cambios": {"dominio": "...", ...}}. Cada campo que
    cambia queda una vez en el historial (no una vez por aplicación)."""
    if not isinstance(data, dict) or not isinstance(data.get("cambios"), dict):
        raise HTTPException(status_code=422, detail="Se esperaba {equipo_actual, cambios}")
    clave = equipo_key(data.get("equipo_actual") if isinstance(data.get("equipo_actual"), str) else None)
    if not clave:
        raise HTTPException(status_code=422, detail="Falta el equipo a editar")
    unknown = sorted(set(data["cambios"]) - set(EQUIPO_FIELDS))
    if unknown:
        raise HTTPException(status_code=422, detail=f"Campos no permitidos: {', '.join(unknown)}")
    values = _payload(data["cambios"])
    if "equipo" in values and not values["equipo"]:
        raise HTTPException(status_code=422, detail="El campo Equipo no puede quedar vacío")
    try:
        before = rows(db, f"SELECT id, {', '.join(EQUIPO_FIELDS)} FROM {TABLE} WHERE LOWER(TRIM(equipo)) = :clave",
                      {"clave": clave})
        if not before:
            raise HTTPException(status_code=404, detail="Equipo no encontrado")
        nuevo = values.get("equipo")
        if nuevo and equipo_key(nuevo) != clave and rows(
                db, f"SELECT 1 AS x FROM {TABLE} WHERE LOWER(TRIM(equipo)) = :k LIMIT 1", {"k": equipo_key(nuevo)}):
            raise HTTPException(status_code=409, detail=f"Ya existe un equipo llamado {nuevo}. Elija otro nombre.")
        changes = {f: v for f, v in values.items() if any(r[f] != v for r in before)}
        if not changes:
            return {"actualizado": False, "registros": 0, "campos": []}
        assignments = ", ".join(f"{f} = :{f}" for f in changes)
        db.execute(text(f"UPDATE {TABLE} SET {assignments} WHERE LOWER(TRIM(equipo)) = :clave"),
                   {**changes, "clave": clave})
        equipo = changes.get("equipo") or before[0]["equipo"]
        log_events(db, [{
            "usuario": current.username, "operacion": "EDICION",
            "origen": f"WEB · equipo completo ({len(before)} registros)", "fila_id": None,
            "equipo": equipo, "campo": f,
            "valor_anterior": " / ".join(sorted({r[f] or "" for r in before})) or None, "valor_nuevo": v,
        } for f, v in changes.items()])
        correlacion = None
        if "equipo" in changes:
            evidencias.renombrar(db, before[0]["equipo"], equipo)
        if {"equipo", "ip_principal"} & set(changes):
            correlacion = correlacionar_seguro(db, current.username, "Edición del equipo",
                                               equipos=[before[0]["equipo"], equipo])
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise db_error(exc)
    return {"actualizado": True, "registros": len(before), "campos": list(changes), "equipo": equipo,
            "correlacion": correlacion}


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
        correlacion = correlacionar_seguro(db, current.username, "Alta en el inventario", equipos=[record["equipo"]])
        db.commit()
        created = _fila(db, new_id)
    except SQLAlchemyError as exc:
        db.rollback()
        raise db_error(exc)
    return {"item": created, "correlacion": correlacion}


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
        correlacion = None
        if {"equipo", "aplicacion", "version", "ip_principal"} & set(changes):
            correlacion = correlacionar_seguro(db, current.username, "Edición en el inventario",
                                               equipos=[before["equipo"], equipo])
        db.commit()
        updated = _fila(db, fila_id)
    except SQLAlchemyError as exc:
        db.rollback()
        raise db_error(exc)
    return {"item": updated, "actualizado": True, "campos": list(changes), "correlacion": correlacion}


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
        correlacion = correlacionar_seguro(db, current.username, "Eliminación en el inventario", equipos=[before["equipo"]])
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise db_error(exc)
    return {"eliminado": True, "id": fila_id, "correlacion": correlacion}
