from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from auth.dependencies import get_current_user
from database.assets_database import get_assets_db
from models import Usuario
from services.tac_checkpoint import evidencias as storage
from services.tac_checkpoint.repository import (
    EDITABLE, ENTIDADES, EVIDENCE_TABLE, SELECT_CASOS, SLA_SQL, TABLE, ValidacionError, build_filters, copia_json,
    existe_requerimiento, hoy, log_events, rows, texto_historial, validar,
)

from .common import db_error

router = APIRouter()

ESTADO_FILTRO = "^(SIN_ATENDER|EN_ATENCION|CERRADO|ABIERTOS)$"
ORDENES = {
    "ingreso_desc": "c.fecha_ingreso DESC, c.id DESC",
    "ingreso_asc": "c.fecha_ingreso ASC, c.id ASC",
    "sla_desc": f"{SLA_SQL} DESC, c.id DESC",
    "sla_asc": f"{SLA_SQL} ASC, c.id ASC",
    "requerimiento": "LOWER(c.numero_requerimiento), c.id",
    "severidad": ("CASE c.severidad WHEN 'CRITICA' THEN 1 WHEN 'ALTA' THEN 2 WHEN 'MEDIA' THEN 3 "
                  "WHEN 'BAJA' THEN 4 ELSE 5 END, c.fecha_ingreso, c.id"),
    "actualizacion_asc": "c.fecha_ultima_actualizacion ASC NULLS FIRST, c.id",
    "seguimiento_asc": "c.proximo_seguimiento ASC NULLS LAST, c.id",
}


def _caso(db: Session, caso_id: int) -> dict:
    found = rows(db, SELECT_CASOS + " WHERE c.id = :id", {"id": caso_id})
    if not found:
        raise HTTPException(status_code=404, detail="Caso no encontrado")
    return found[0]


@router.get("/casos")
def listar(
    q: Optional[str] = Query(default=None, max_length=200),
    estado: Optional[str] = Query(default=None, pattern=ESTADO_FILTRO),
    solicitante: Optional[str] = Query(default=None, max_length=200),
    desde: Optional[str] = Query(default=None, max_length=10),
    hasta: Optional[str] = Query(default=None, max_length=10),
    evidencia: Optional[str] = Query(default=None, pattern="^(con|sin)$"),
    severidad: Optional[str] = Query(default=None, pattern="^(CRITICA|ALTA|MEDIA|BAJA|SIN)$"),
    entidad: Optional[str] = Query(default=None, pattern="^(CHECK_POINT|EBTEL)$"),
    orden: str = Query(default="ingreso_desc", pattern="^(" + "|".join(ORDENES) + ")$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=5000),
    db: Session = Depends(get_assets_db),
):
    """Matriz de casos con búsqueda, filtros y paginación (page_size hasta 5000 para exportar)."""
    try:
        where, params = build_filters(q=q, estado=estado, solicitante=solicitante, desde=desde, hasta=hasta,
                                      evidencia=evidencia, severidad=severidad, entidad=entidad)
    except ValidacionError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    try:
        total = db.execute(text(f"SELECT COUNT(*) FROM {TABLE} c WHERE 1 = 1 {where}"), params).scalar()
        items = rows(db, SELECT_CASOS + f" WHERE 1 = 1 {where} ORDER BY {ORDENES[orden]} LIMIT :limit OFFSET :offset",
                     {**params, "limit": page_size, "offset": (page - 1) * page_size})
        solicitantes = [r["s"] for r in rows(db, f"""
            SELECT MIN(TRIM(solicitante)) AS s FROM {TABLE}
             WHERE TRIM(COALESCE(solicitante, '')) <> '' GROUP BY LOWER(TRIM(solicitante)) ORDER BY 1""")]
    except SQLAlchemyError as exc:
        raise db_error(exc)
    return {"total": int(total or 0), "page": page, "page_size": page_size, "items": items,
            "opciones": {"solicitante": solicitantes}}


@router.get("/casos/{caso_id}")
def detalle(caso_id: int, db: Session = Depends(get_assets_db)):
    try:
        caso = _caso(db, caso_id)
        caso["archivos"] = _archivos(db, caso_id)
        return caso
    except SQLAlchemyError as exc:
        raise db_error(exc)


def _archivos(db: Session, caso_id: int) -> list:
    return rows(db, f"""
        SELECT id, nombre_archivo, tamanio_bytes, descripcion, subido_por, subido_en
          FROM {EVIDENCE_TABLE} WHERE caso_id = :id ORDER BY subido_en DESC, id DESC""", {"id": caso_id})


@router.post("/casos", status_code=201)
def crear(
    data: Dict[str, Any] = Body(...),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Alta de un caso. Obligatorios: numero_requerimiento y fecha_ingreso (AAAA-MM-DD)."""
    try:
        limpio = validar({k: v for k, v in data.items() if k in EDITABLE}, None, hoy(db))
        if existe_requerimiento(db, limpio["numero_requerimiento"], limpio["entidad"]):
            raise HTTPException(status_code=409, detail=f"El requerimiento {limpio['numero_requerimiento']} "
                                                        f"ya está registrado en {ENTIDADES[limpio['entidad']]}")
        campos = [c for c in EDITABLE if c in limpio]
        nuevo_id = db.execute(text(
            f"INSERT INTO {TABLE} ({', '.join(campos)}, creado_por) "
            f"VALUES ({', '.join(':' + c for c in campos)}, :usuario) RETURNING id"),
            {**limpio, "usuario": current.username}).scalar()
        log_events(db, [{"usuario": current.username, "operacion": "CREACION", "caso_id": nuevo_id,
                         "numero_requerimiento": limpio["numero_requerimiento"]}])
        db.commit()
        return _caso(db, nuevo_id)
    except ValidacionError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="El número de requerimiento ya está registrado")
    except SQLAlchemyError as exc:
        db.rollback()
        raise db_error(exc)


@router.patch("/casos/{caso_id}")
def editar(
    caso_id: int,
    data: Dict[str, Any] = Body(...),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Edita los campos enviados. Cada campo modificado queda en el historial (anterior -> nuevo)."""
    try:
        actual = _caso(db, caso_id)
        limpio = validar({k: v for k, v in data.items() if k in EDITABLE}, actual, hoy(db))
        numero = limpio.get("numero_requerimiento") or actual["numero_requerimiento"]
        entidad = limpio.get("entidad") or actual["entidad"]
        if ({"numero_requerimiento", "entidad"} & set(limpio)) and existe_requerimiento(db, numero, entidad, caso_id):
            raise HTTPException(status_code=409, detail=f"El requerimiento {numero} ya está registrado en {ENTIDADES[entidad]}")
        cambios = {c: v for c, v in limpio.items()
                   if texto_historial(c, v) != texto_historial(c, actual.get(c))}
        if not cambios:
            return actual
        sets = ", ".join(f"{c} = :{c}" for c in cambios)
        db.execute(text(f"UPDATE {TABLE} SET {sets}, actualizado_por = :usuario, actualizado_en = NOW() WHERE id = :id"),
                   {**cambios, "usuario": current.username, "id": caso_id})
        log_events(db, [{
            "usuario": current.username, "operacion": "EDICION", "caso_id": caso_id,
            "numero_requerimiento": limpio.get("numero_requerimiento") or actual["numero_requerimiento"],
            "campo": c, "valor_anterior": texto_historial(c, actual.get(c)), "valor_nuevo": texto_historial(c, v),
        } for c, v in cambios.items()])
        db.commit()
        return _caso(db, caso_id)
    except ValidacionError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="El número de requerimiento ya está registrado")
    except SQLAlchemyError as exc:
        db.rollback()
        raise db_error(exc)


@router.delete("/casos/{caso_id}")
def eliminar(
    caso_id: int,
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Elimina el caso y sus evidencias. El historial guarda una copia completa (JSON)."""
    try:
        actual = _caso(db, caso_id)
        archivos = rows(db, f"SELECT id, nombre_archivo, ruta_relativa FROM {EVIDENCE_TABLE} WHERE caso_id = :id",
                        {"id": caso_id})
        log_events(db, [{"usuario": current.username, "operacion": "ELIMINACION", "caso_id": caso_id,
                         "numero_requerimiento": actual["numero_requerimiento"],
                         "valor_anterior": copia_json(actual, archivos)}])
        db.execute(text(f"DELETE FROM {TABLE} WHERE id = :id"), {"id": caso_id})
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise db_error(exc)
    for a in archivos:  # Los archivos se borran solo después de confirmar la base.
        storage.borrar(a["ruta_relativa"])
    return {"ok": True, "id": caso_id, "evidencias_eliminadas": len(archivos)}
