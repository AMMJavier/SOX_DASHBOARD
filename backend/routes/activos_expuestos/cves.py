import json
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Body, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from auth.dependencies import get_current_user
from database.assets_database import get_assets_db
from models import Usuario
from services.activos_expuestos.archivo_reader import ArchivoError
from services.activos_expuestos.cves import (
    ACTIVOS_TABLE, APLICABILIDADES, AUDIT_TABLE, CORRELACIONES, EDITABLES, ESTADOS, ESTADOS_CON_EVIDENCIA,
    CVE_RE, FUENTES_TABLE, TABLE, leer_excel_cves,
)
from services.activos_expuestos.repository import TABLE as INVENTARIO_TABLE
from services.activos_expuestos.repository import rows

router = APIRouter(prefix="/cves")

MAX_BYTES = 20 * 1024 * 1024
_SEARCH = ("id_origen", "cve_codigo", "nombre_alerta", "servicio_afectado", "producto_componente",
           "producto_validado", "observacion")
# Columnas que se guardan desde el Excel (las que empiezan con _ son tablas hijas).
_INSERT_FIELDS = (
    "id_origen", "cve_codigo", "nombre_alerta", "producto_componente", "producto_validado",
    "servicio_afectado", "criticidad", "cvss", "exposicion", "responsable_tecnico", "duenio_aplicacion",
    "dependencia", "fecha_deteccion", "aplicabilidad", "revision", "correlacion_estado",
    "observacion_correlacion", "trama_version_afectada", "versiones_afectadas", "version_corregida",
    "accion_preventiva", "accion_preventiva_ejecutada", "mitigacion_verificada",
    "riesgo_neutralizado_verificado", "remediacion_definitiva", "remediacion_verificada",
    "no_aplica_verificado", "estado", "estado_reportado", "proximo_paso", "observacion",
)


def _db_error(exc: SQLAlchemyError) -> HTTPException:
    print(f"[activos-expuestos/cves] error de base de datos: {exc.__class__.__name__}: {exc}")
    return HTTPException(
        status_code=503,
        detail="No se pudo consultar las tablas de CVEs en PostgreSQL. Revise que activos_expuestos_cves_schema.sql esté ejecutado.",
    )


def _json(value) -> Optional[str]:
    return None if value is None else json.dumps(value, ensure_ascii=False, default=str)


def _audit(db: Session, cve_id: int, usuario: str, evento: str, anterior=None, nuevo=None, comentario=None):
    db.execute(text(
        f"INSERT INTO {AUDIT_TABLE} (cve_id, usuario, evento, anterior, nuevo, comentario) "
        "VALUES (:cve_id, :usuario, :evento, CAST(:anterior AS JSONB), CAST(:nuevo AS JSONB), :comentario)"
    ), {"cve_id": cve_id, "usuario": usuario, "evento": evento,
        "anterior": _json(anterior), "nuevo": _json(nuevo), "comentario": comentario})


def _fila(db: Session, cve_id: int) -> Optional[dict]:
    found = rows(db, f"""
        SELECT c.*, (SELECT COUNT(*) FROM {ACTIVOS_TABLE} a WHERE a.cve_id = c.id) AS activos
        FROM {TABLE} c WHERE c.id = :id""", {"id": cve_id})
    return found[0] if found else None


# Evento de auditoría de un cambio de estado hecho a mano desde la web. Una fila con este
# evento ya no se re-sincroniza con el Excel al volver a importarlo.
EVENTO_ESTADO_MANUAL = "ESTADO_MANUAL"


def _actualizar(db: Session, cve_id: int, cambios: dict) -> None:
    assignments = ", ".join(f"{k} = :{k}" for k in cambios)
    db.execute(text(f"UPDATE {TABLE} SET {assignments}, actualizado_en = NOW() WHERE id = :id"),
               {**cambios, "id": cve_id})


def _check_version(before: dict, version: Optional[str]):
    """Control de concurrencia: version = actualizado_en que el usuario tenía en pantalla."""
    if not version:
        return
    try:
        sent = datetime.fromisoformat(str(version).replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=422, detail="version inválida")
    if sent != before["actualizado_en"]:
        raise HTTPException(status_code=409, detail="Otra persona modificó este registro. Vuelve a abrirlo para ver los cambios.")


def _filtros(q, estado, criticidad, aplicabilidad, correlacion, producto, vista) -> tuple:
    clauses, params = [], {}
    if q and q.strip():
        params["q"] = f"%{q.strip().lower()}%"
        clauses.append("(" + " OR ".join(f"LOWER(COALESCE({f}, '')) LIKE :q" for f in _SEARCH) + ")")
    if estado:
        params["estado"] = estado
        clauses.append("estado = :estado")
    if criticidad:
        params["criticidad"] = criticidad.strip().lower()
        clauses.append("LOWER(TRIM(COALESCE(criticidad, ''))) = :criticidad")
    if aplicabilidad:
        params["aplicabilidad"] = aplicabilidad
        clauses.append("aplicabilidad = :aplicabilidad")
    if correlacion:
        params["correlacion"] = correlacion
        clauses.append("correlacion_estado = :correlacion")
    if producto:
        params["producto"] = producto.strip().lower()
        clauses.append("LOWER(TRIM(COALESCE(producto_validado, producto_componente, ''))) = :producto")
    if vista == "riesgo":
        clauses.append("estado = 'PENDIENTE'")
    elif vista == "pendientes":
        clauses.append("correlacion_estado NOT IN ('CONFIRMADA', 'NO_APLICA')")
    return "".join(f" AND {c}" for c in clauses), params


_ESTADO_RE = "^(" + "|".join(ESTADOS) + ")$"
_APLIC_RE = "^(" + "|".join(APLICABILIDADES) + ")$"
_CORR_RE = "^(" + "|".join(CORRELACIONES) + ")$"


@router.get("")
def listar(
    q: Optional[str] = Query(default=None, max_length=200),
    estado: Optional[str] = Query(default=None, pattern=_ESTADO_RE),
    criticidad: Optional[str] = Query(default=None, max_length=30),
    aplicabilidad: Optional[str] = Query(default=None, pattern=_APLIC_RE),
    correlacion: Optional[str] = Query(default=None, pattern=_CORR_RE),
    producto: Optional[str] = Query(default=None, max_length=300),
    vista: Optional[str] = Query(default=None, pattern="^(riesgo|pendientes)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    db: Session = Depends(get_assets_db),
):
    """Listado paginado con filtros, conteos por estado y fecha de última actualización."""
    where, params = _filtros(q, estado, criticidad, aplicabilidad, correlacion, producto, vista)
    try:
        total = rows(db, f"SELECT COUNT(*) AS n FROM {TABLE} WHERE 1 = 1 {where}", params)[0]["n"]
        items = rows(db, f"""
            SELECT c.id, c.id_origen, c.cve_codigo, c.nombre_alerta, c.servicio_afectado, c.producto_componente,
                   c.producto_validado, c.criticidad, c.cvss, c.aplicabilidad, c.correlacion_estado,
                   c.trama_version_afectada, c.versiones_afectadas, c.version_corregida, c.accion_preventiva,
                   c.accion_preventiva_ejecutada, c.remediacion_definitiva, c.estado, c.estado_reportado,
                   c.observacion, c.verificado_por, c.verificado_en, c.actualizado_en,
                   (SELECT COUNT(*) FROM {ACTIVOS_TABLE} a WHERE a.cve_id = c.id) AS activos
            FROM {TABLE} c WHERE 1 = 1 {where}
            ORDER BY CASE LOWER(COALESCE(c.criticidad, '')) WHEN 'crítica' THEN 0 WHEN 'critica' THEN 0
                     WHEN 'alta' THEN 1 WHEN 'media' THEN 2 WHEN 'baja' THEN 3 ELSE 4 END,
                     c.cvss DESC NULLS LAST, c.id_origen
            LIMIT :limit OFFSET :offset""", {**params, "limit": page_size, "offset": (page - 1) * page_size})
        por_estado = {r["estado"]: int(r["n"]) for r in rows(db, f"SELECT estado, COUNT(*) AS n FROM {TABLE} GROUP BY estado")}
        general = rows(db, f"""
            SELECT COUNT(*) AS total,
                   COUNT(*) FILTER (WHERE correlacion_estado NOT IN ('CONFIRMADA', 'NO_APLICA')) AS pendientes_validacion,
                   COUNT(DISTINCT cve_codigo) AS cves_distintos,
                   COUNT(*) FILTER (WHERE cve_codigo IS NULL) AS alertas_sin_cve,
                   MAX(actualizado_en) AS ultima_actualizacion
            FROM {TABLE}""")[0]
        criticidades = [r["v"] for r in rows(db, f"SELECT DISTINCT TRIM(criticidad) AS v FROM {TABLE} WHERE criticidad IS NOT NULL ORDER BY 1")]
        productos = [r["v"] for r in rows(db, f"""
            SELECT DISTINCT TRIM(COALESCE(producto_validado, producto_componente)) AS v FROM {TABLE}
            WHERE COALESCE(producto_validado, producto_componente) IS NOT NULL ORDER BY 1""")]
    except SQLAlchemyError as exc:
        raise _db_error(exc)
    return {
        "total": int(total or 0),
        "page": page,
        "page_size": page_size,
        "items": [{**r, "cvss": float(r["cvss"]) if r["cvss"] is not None else None, "activos": int(r["activos"])} for r in items],
        "estadisticas": {
            "por_estado": {e: por_estado.get(e, 0) for e in ESTADOS},
            "total": int(general["total"] or 0),
            "pendientes_validacion": int(general["pendientes_validacion"] or 0),
            "cves_distintos": int(general["cves_distintos"] or 0),
            "alertas_sin_cve": int(general["alertas_sin_cve"] or 0),
        },
        "ultima_actualizacion": general["ultima_actualizacion"],
        "opciones": {"criticidad": criticidades, "producto": productos},
    }


_CRITICIDADES = ("Crítica", "Alta", "Media", "Baja")


@router.post("", status_code=201)
def crear(
    data: Any = Body(...),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Alta manual de un CVE nuevo. Obligatorios: código CVE (o nombre de la alerta) y
    servicio afectado. Sin ID de origen se genera MAN-001, MAN-002... Queda en auditoría."""
    if not isinstance(data, dict):
        raise HTTPException(status_code=422, detail="Se esperaba un objeto")
    permitidos = set(EDITABLES) | {"id_origen", "cve_codigo", "nombre_alerta", "cvss", "estado"}
    desconocidos = sorted(set(data) - permitidos)
    if desconocidos:
        raise HTTPException(status_code=422, detail=f"Campos no permitidos: {', '.join(desconocidos)}")
    valores = {}
    for k, v in data.items():
        if v is not None and not isinstance(v, (str, int, float)):
            raise HTTPException(status_code=422, detail=f"Valor inválido en {k}")
        valores[k] = (str(v).strip() if v is not None else "") or None

    codigo = (valores.pop("cve_codigo", None) or "").upper() or None
    if codigo and not CVE_RE.match(codigo):
        raise HTTPException(status_code=422, detail="El código debe tener el formato CVE-AAAA-NNNN (ej.: CVE-2024-4577)")
    valores["cve_codigo"] = codigo
    valores["nombre_alerta"] = valores.get("nombre_alerta") or codigo
    if not valores["nombre_alerta"]:
        raise HTTPException(status_code=422, detail="Escriba el código CVE o el nombre de la alerta")
    if not valores.get("servicio_afectado"):
        raise HTTPException(status_code=422, detail="Servicio afectado es obligatorio")
    if valores.get("criticidad") and valores["criticidad"] not in _CRITICIDADES:
        raise HTTPException(status_code=422, detail=f"Criticidad debe ser: {', '.join(_CRITICIDADES)}")
    estado = valores.pop("estado", None) or "PENDIENTE"
    if estado not in ESTADOS or estado in ESTADOS_CON_EVIDENCIA:
        raise HTTPException(status_code=422, detail="Un CVE nuevo empieza como Pendiente o En validación")
    valores["estado"] = estado
    if valores.get("cvss"):
        try:
            cvss = float(valores["cvss"].replace(",", "."))
        except ValueError:
            raise HTTPException(status_code=422, detail="CVSS debe ser un número entre 0 y 10")
        if not 0 <= cvss <= 10:
            raise HTTPException(status_code=422, detail="CVSS debe ser un número entre 0 y 10")
        valores["cvss"] = round(cvss, 1)
    if valores.get("exposicion"):
        valores["exposicion"] = valores["exposicion"][:40]
    if valores.get("id_origen"):
        valores["id_origen"] = valores["id_origen"][:80]

    try:
        if not valores.get("id_origen"):
            n = rows(db, f"""SELECT COALESCE(MAX(CAST(SUBSTRING(id_origen FROM 5) AS INTEGER)), 0) AS n
                             FROM {TABLE} WHERE id_origen ~ '^MAN-[0-9]+$'""")[0]["n"]
            valores["id_origen"] = f"MAN-{int(n) + 1:03d}"
        elif rows(db, f"SELECT 1 AS x FROM {TABLE} WHERE LOWER(id_origen) = LOWER(:i)", {"i": valores["id_origen"]}):
            raise HTTPException(status_code=409, detail=f"Ya existe un registro con ID {valores['id_origen']}")
        campos = [k for k, v in valores.items() if v is not None]
        nuevo_id = db.execute(text(
            f"INSERT INTO {TABLE} ({', '.join(campos)}) VALUES ({', '.join(':' + k for k in campos)}) RETURNING id"
        ), {k: valores[k] for k in campos}).scalar_one()
        _audit(db, nuevo_id, current.username, "CREACION", None,
               {k: valores[k] for k in campos}, "Alta manual desde la web")
        db.commit()
        item = _fila(db, nuevo_id)
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_error(exc)
    item["cvss"] = float(item["cvss"]) if item["cvss"] is not None else None
    item["activos"] = int(item["activos"])
    return {"item": item}


@router.get("/{cve_id}")
def detalle(cve_id: int, db: Session = Depends(get_assets_db)):
    """Fila completa con activos relacionados, fuentes y auditoría."""
    try:
        fila = _fila(db, cve_id)
        if fila is None:
            raise HTTPException(status_code=404, detail="Registro no encontrado")
        activos = rows(db, f"""
            SELECT a.id, a.equipo, a.ip, a.producto_detectado, a.version_detectada, a.aplicabilidad,
                   a.confianza, a.justificacion, a.fuente_deteccion, a.fecha_comprobacion,
                   (SELECT TRIM(i.equipo) FROM {INVENTARIO_TABLE} i
                    WHERE LOWER(TRIM(i.equipo)) = LOWER(TRIM(a.equipo))
                       OR (NULLIF(TRIM(a.ip), '') IS NOT NULL
                           AND (TRIM(i.ip_principal) = TRIM(a.ip) OR TRIM(i.ip_publica) = TRIM(a.ip)))
                    ORDER BY (LOWER(TRIM(i.equipo)) = LOWER(TRIM(a.equipo))) DESC LIMIT 1) AS equipo_inventario
            FROM {ACTIVOS_TABLE} a WHERE a.cve_id = :id ORDER BY a.producto_detectado, LOWER(a.equipo)""", {"id": cve_id})
        for a in activos:
            a["en_inventario"] = a["equipo_inventario"] is not None
        fuentes = rows(db, f"SELECT id, url, proveedor, fecha_consulta FROM {FUENTES_TABLE} WHERE cve_id = :id ORDER BY id", {"id": cve_id})
        auditoria = rows(db, f"""
            SELECT id, usuario, evento, anterior, nuevo, comentario, fecha FROM {AUDIT_TABLE}
            WHERE cve_id = :id ORDER BY fecha DESC, id DESC LIMIT 300""", {"id": cve_id})
        mismos = rows(db, f"""
            SELECT id, id_origen, producto_validado, servicio_afectado FROM {TABLE}
            WHERE cve_codigo = :cve AND id <> :id ORDER BY id_origen""", {"cve": fila["cve_codigo"], "id": cve_id}) if fila["cve_codigo"] else []
    except SQLAlchemyError as exc:
        raise _db_error(exc)
    fila["cvss"] = float(fila["cvss"]) if fila["cvss"] is not None else None
    fila["activos"] = int(fila["activos"])
    return {"item": fila, "activos": activos, "fuentes": fuentes, "auditoria": auditoria, "mismo_cve": mismos}


@router.patch("/{cve_id}")
def editar(
    cve_id: int,
    data: Any = Body(...),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Edita textos (observación, acciones, versiones, responsables...). El estado no se edita
    aquí: va por POST /{id}/estado con motivo."""
    if not isinstance(data, dict):
        raise HTTPException(status_code=422, detail="Se esperaba un objeto")
    version = data.pop("version", None)
    desconocidos = sorted(set(data) - set(EDITABLES))
    if desconocidos:
        raise HTTPException(status_code=422, detail=f"Campos no editables: {', '.join(desconocidos)}")
    valores = {}
    for k, v in data.items():
        if v is not None and not isinstance(v, str):
            raise HTTPException(status_code=422, detail=f"Valor inválido en {k}")
        valores[k] = (v or "").strip() or None
    if "servicio_afectado" in valores and not valores["servicio_afectado"]:
        raise HTTPException(status_code=422, detail="Servicio afectado es obligatorio")
    for k, limit in (("criticidad", 30), ("exposicion", 40)):
        if valores.get(k):
            valores[k] = valores[k][:limit]
    try:
        before = _fila(db, cve_id)
        if before is None:
            raise HTTPException(status_code=404, detail="Registro no encontrado")
        _check_version(before, version)
        cambios = {k: v for k, v in valores.items() if v != before.get(k)}
        if not cambios:
            return {"item": before, "actualizado": False}
        _audit(db, cve_id, current.username, "EDICION",
               {k: before.get(k) for k in cambios}, cambios)
        _actualizar(db, cve_id, cambios)
        db.commit()
        item = _fila(db, cve_id)
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_error(exc)
    return {"item": item, "actualizado": True, "campos": list(cambios)}


@router.post("/{cve_id}/estado")
def cambiar_estado(
    cve_id: int,
    data: Any = Body(...),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Cambia el semáforo a mano: estado = PENDIENTE | EN_VALIDACION | MITIGADO_TEMPORAL | MITIGADO.
    El motivo es obligatorio; marcar como mitigado exige además evidencia. Queda en auditoría."""
    if not isinstance(data, dict) or data.get("estado") not in ESTADOS:
        raise HTTPException(status_code=422, detail="Estado inválido")
    estado = data["estado"]
    evidencia = (str(data.get("evidencia") or "")).strip()
    comentario = (str(data.get("comentario") or "")).strip()
    if len(comentario) < 5:
        raise HTTPException(status_code=422, detail="Indica el motivo del cambio de estado")
    if estado in ESTADOS_CON_EVIDENCIA and len(evidencia) < 5:
        raise HTTPException(status_code=422, detail="Indica la evidencia (ticket, enlace o documento) que respalda la mitigación")
    try:
        before = _fila(db, cve_id)
        if before is None:
            raise HTTPException(status_code=404, detail="Registro no encontrado")
        _check_version(before, data.get("version"))
        if before["estado"] == estado:
            raise HTTPException(status_code=422, detail="El registro ya está en ese estado")
        cambios = {"estado": estado, "verificado_por": current.username}
        if evidencia:
            cambios["evidencia_referencia"] = evidencia[:2000]
        _audit(db, cve_id, current.username, EVENTO_ESTADO_MANUAL,
               {"estado": before["estado"]}, {"estado": estado, "evidencia": evidencia or None}, comentario)
        _actualizar(db, cve_id, cambios)
        db.execute(text(f"UPDATE {TABLE} SET verificado_en = NOW() WHERE id = :id"), {"id": cve_id})
        db.commit()
        item = _fila(db, cve_id)
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_error(exc)
    return {"item": item}


@router.post("/{cve_id}/correlacion")
def revisar_correlacion(
    cve_id: int,
    data: Any = Body(...),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Confirma/descarta la asociación producto-versión con motivo obligatorio."""
    if not isinstance(data, dict):
        raise HTTPException(status_code=422, detail="Se esperaba un objeto")
    correlacion = data.get("correlacion_estado")
    aplicabilidad = data.get("aplicabilidad")
    motivo = (str(data.get("motivo") or "")).strip()
    if correlacion not in CORRELACIONES:
        raise HTTPException(status_code=422, detail="Estado de correlación inválido")
    if aplicabilidad is not None and aplicabilidad not in APLICABILIDADES:
        raise HTTPException(status_code=422, detail="Aplicabilidad inválida")
    if len(motivo) < 5:
        raise HTTPException(status_code=422, detail="Indica el motivo de la revisión")
    try:
        before = _fila(db, cve_id)
        if before is None:
            raise HTTPException(status_code=404, detail="Registro no encontrado")
        _check_version(before, data.get("version"))
        cambios = {"correlacion_estado": correlacion}
        if aplicabilidad:
            cambios["aplicabilidad"] = aplicabilidad
            if aplicabilidad != "NO_APLICA":
                cambios["no_aplica_verificado"] = False
        _audit(db, cve_id, current.username, "CORRELACION", {k: before.get(k) for k in cambios}, cambios, motivo)
        _actualizar(db, cve_id, cambios)
        db.commit()
        item = _fila(db, cve_id)
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_error(exc)
    return {"item": item}


@router.post("/importar")
async def importar(
    file: UploadFile = File(...),
    simular: bool = Query(default=False),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Importa el Excel de seguimiento. Idempotente por ID de origen: una fila cuyo ID ya
    existe no se vuelve a crear ni se pisan sus ediciones. Solo se re-sincroniza su estado con el
    del registro original cuando nadie lo cambió a mano desde la web."""
    content = await file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="El archivo supera 20 MB")
    try:
        data = leer_excel_cves(file.filename, content)
    except ArchivoError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    try:
        if not simular:
            db.execute(text(f"LOCK TABLE {TABLE} IN SHARE ROW EXCLUSIVE MODE"))
        existentes = {r["id_origen"]: r for r in rows(db, f"""
            SELECT c.id, c.id_origen, c.estado, c.estado_reportado,
                   EXISTS (SELECT 1 FROM {AUDIT_TABLE} a WHERE a.cve_id = c.id AND a.evento = :manual) AS manual
            FROM {TABLE} c""", {"manual": EVENTO_ESTADO_MANUAL})}
        nuevos = [r for r in data["registros"] if r["id_origen"] not in existentes]
        omitidos = [r["id_origen"] for r in data["registros"] if r["id_origen"] in existentes]
        sincronizar = []
        for r in data["registros"]:
            e = existentes.get(r["id_origen"])
            if e and not e["manual"] and (e["estado"], e["estado_reportado"]) != (r["estado"], r["estado_reportado"]):
                sincronizar.append((e, r))
        resumen = {
            **data["resumen"],
            "archivo": file.filename,
            "simulado": simular,
            "nuevos": len(nuevos),
            "omitidos": len(omitidos),
            "lista_nuevos": [{"id_origen": r["id_origen"], "cve": r["nombre_alerta"], "estado": r["estado"],
                              "activos": len(r["_activos"])} for r in nuevos],
            "lista_omitidos": omitidos,
            "actualizados": len(sincronizar),
            "lista_actualizados": [{"id_origen": r["id_origen"], "cve": r["nombre_alerta"], "antes": e["estado"],
                                    "estado": r["estado"], "estado_reportado": r["estado_reportado"]}
                                   for e, r in sincronizar],
        }
        if simular:
            db.rollback()
            return resumen

        for e, r in sincronizar:
            _audit(db, e["id"], current.username, "SINCRONIZACION",
                   {"estado": e["estado"], "estado_reportado": e["estado_reportado"]},
                   {"estado": r["estado"], "estado_reportado": r["estado_reportado"], "archivo": file.filename})
            _actualizar(db, e["id"], {"estado": r["estado"], "estado_reportado": r["estado_reportado"]})

        campos = ", ".join(_INSERT_FIELDS)
        valores = ", ".join(f":{f}" for f in _INSERT_FIELDS)
        for r in nuevos:
            cve_id = db.execute(text(f"INSERT INTO {TABLE} ({campos}) VALUES ({valores}) RETURNING id"),
                                {f: r[f] for f in _INSERT_FIELDS}).scalar_one()
            for a in r["_activos"]:
                db.execute(text(f"""
                    INSERT INTO {ACTIVOS_TABLE} (cve_id, equipo, ip, producto_detectado, version_detectada,
                                                 justificacion, fuente_deteccion)
                    VALUES (:cve_id, :equipo, :ip, :producto_detectado, :version_detectada, :justificacion, :fuente)
                    ON CONFLICT DO NOTHING"""), {**a, "cve_id": cve_id, "fuente": "Seguimiento CVE (observación)"})
            for f in r["_fuentes"]:
                db.execute(text(f"""
                    INSERT INTO {FUENTES_TABLE} (cve_id, url, proveedor, fecha_consulta)
                    VALUES (:cve_id, :url, :proveedor, :fecha_consulta) ON CONFLICT DO NOTHING"""), {**f, "cve_id": cve_id})
            _audit(db, cve_id, current.username, "IMPORTACION", None,
                   {"archivo": file.filename, "estado": r["estado"], "estado_reportado": r["estado_reportado"],
                    "correlacion_estado": r["correlacion_estado"]})
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_error(exc)
    return resumen
