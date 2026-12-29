from datetime import date, datetime
from typing import Optional, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Body
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from database.assets_database import get_assets_db, set_audit_context
from auth.dependencies import get_current_user
from models import Usuario
from .upload import validate_row, ALLOWED_COLUMNS, INVALID_SERIALS, EOS_SIN_DEFINIR, normalize_eos, eos_valido, soporte_por_eos


def normalize_eos_safe(value):
    try:
        return normalize_eos(value)
    except (ValueError, TypeError):
        return None

router = APIRouter()
# El esquema (autom) lo fija el search_path de la conexión PostgreSQL.
TABLE = "inventario_dispositivos"
# Campos que la edición web puede dejar vacíos (vacío o "-" se guarda como NULL).
CAMPOS_VACIABLES = {"comentario", "fecha_vencimiento_licencia", "vence_blade", "num_blades", "cpu"}
# Estado Licencia: se calcula en cada consulta con la fecha de hoy en Ecuador (no se guarda).
ESTADO_LICENCIA = """CASE
        WHEN fecha_vencimiento_licencia IS NULL THEN NULL
        WHEN fecha_vencimiento_licencia >= (now() AT TIME ZONE 'America/Guayaquil')::date THEN 'Vigente'
        ELSE 'Vencida'
    END"""
SELECT_COLUMNS = f"""
    id, especialidad, plataforma, tipo, dispositivo, estado, soporte_fabricante, criticidad,
    infraestructura, ip, mask, gateway, mac, localidad, piso, lado, ciudad,
    so, version, firmware, fabricante, modelo, serial, licencia, eos, comentario, region,
    soporte_extendido, fecha_soporte_extendido,
    fecha_vencimiento_licencia, {ESTADO_LICENCIA} AS estado_licencia, vence_blade, num_blades, cpu
"""


def _serialize(row) -> dict:
    result = {str(key).lower(): value for key, value in row.items()}
    for key, value in result.items():
        if isinstance(value, (datetime, date)):
            result[key] = value.isoformat()
    return result


# Orden de los filtros en cascada: cada lista solo muestra los valores que existen
# con los filtros anteriores ya elegidos (Plataforma -> Tipo -> Ciudad -> Localidad -> Modelo).
OPTION_FIELDS = ("plataforma", "tipo", "ciudad", "localidad", "modelo")


# Filtro "Buscar por campo": columnas que muestra la tabla y cómo se comparan.
# lista: valor exacto elegido de los que existen; texto: contiene; fecha y numero: valor exacto.
CAMPOS_FILTRO = {
    **dict.fromkeys((
        "especialidad", "plataforma", "tipo", "fabricante", "modelo", "estado", "soporte_fabricante",
        "soporte_extendido", "criticidad", "infraestructura", "mask", "localidad", "piso", "lado",
        "ciudad", "region", "so", "version", "firmware", "estado_licencia",
    ), "lista"),
    **dict.fromkeys(("dispositivo", "ip", "mac", "serial", "licencia", "comentario"), "texto"),
    **dict.fromkeys(("eos", "fecha_soporte_extendido", "fecha_vencimiento_licencia", "vence_blade"), "fecha"),
    **dict.fromkeys(("id", "num_blades", "cpu"), "numero"),
}
# Con más valores distintos que estos, el campo se busca escribiendo en vez de con una lista.
MAX_VALORES_LISTA = 500


def _columna_filtro(campo: str) -> str:
    """Expresión SQL de un campo ya validado contra CAMPOS_FILTRO."""
    return f"({ESTADO_LICENCIA})" if campo == "estado_licencia" else campo


def _condicion_campo(campo: str, valor: str, modo: str) -> tuple:
    """Condición SQL y parámetros del filtro "Buscar por campo"."""
    clase = CAMPOS_FILTRO.get(campo)
    if clase is None:
        raise HTTPException(status_code=422, detail="El campo elegido no existe en el inventario.")
    columna = _columna_filtro(campo)
    if modo == "vacio":
        if campo == "eos":  # EOS nunca es NULL: sin definir se guarda como 2099-12-31.
            return "eos = DATE '2099-12-31'", {}
        if clase in ("fecha", "numero"):
            return f"{columna} IS NULL", {}
        return f"NULLIF(TRIM({columna}), '') IS NULL", {}
    valor = valor.strip()
    if not valor:
        raise HTTPException(status_code=422, detail="Indica un valor para el campo elegido.")
    if clase == "fecha":
        try:
            return f"{columna} = :campo_valor", {"campo_valor": normalize_eos(valor)}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Fecha no reconocida en el filtro por campo.") from exc
    if clase == "numero":
        if not (valor.isascii() and valor.isdigit() and len(valor) <= 18):
            raise HTTPException(status_code=422, detail="Este campo solo admite números enteros.")
        return f"{columna} = :campo_valor", {"campo_valor": int(valor)}
    if modo == "igual":
        return f"UPPER(TRIM({columna})) = UPPER(:campo_valor)", {"campo_valor": valor}
    # POSITION y no LIKE: "_" y "%" se buscan tal cual (son comunes en los hostnames).
    return f"POSITION(UPPER(:campo_valor) IN UPPER({columna})) > 0", {"campo_valor": valor}


@router.get("/inventory/field-values")
def inventory_field_values(
    campo: str = Query(max_length=40),
    db: Session = Depends(get_assets_db),
):
    """Cómo se busca un campo y, si tiene pocos valores, la lista de los que existen en la base."""
    clase = CAMPOS_FILTRO.get(campo)
    if clase is None:
        raise HTTPException(status_code=422, detail="El campo elegido no existe en el inventario.")
    if clase != "lista":
        return {"campo": campo, "clase": clase, "valores": []}
    columna = _columna_filtro(campo)
    try:
        # Un solo valor aunque esté escrito con distintas mayúsculas (la búsqueda no las distingue).
        valores = db.execute(text(f"""
            SELECT MIN(TRIM({columna})) AS valor
            FROM {TABLE}
            WHERE NULLIF(TRIM({columna}), '') IS NOT NULL
            GROUP BY UPPER(TRIM({columna}))
            ORDER BY valor
            LIMIT {MAX_VALORES_LISTA + 1}
        """)).scalars().all()
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=500, detail="No fue posible cargar los valores del campo.") from exc
    if len(valores) > MAX_VALORES_LISTA:
        return {"campo": campo, "clase": "texto", "valores": []}
    return {"campo": campo, "clase": "lista", "valores": valores}


@router.get("/inventory/options")
def inventory_options(
    plataforma: Optional[str] = Query(default=None, max_length=200),
    tipo: Optional[str] = Query(default=None, max_length=200),
    ciudad: Optional[str] = Query(default=None, max_length=200),
    localidad: Optional[str] = Query(default=None, max_length=200),
    db: Session = Depends(get_assets_db),
):
    """Valores reales de la base, sin depender de la página actual.

    Sin filtros devuelve todos los valores. Con plataforma (y/o tipo, ciudad) devuelve
    solo los tipos, ciudades y localidades asociados a lo ya elegido.
    """
    chosen = {"plataforma": plataforma, "tipo": tipo, "ciudad": ciudad, "localidad": localidad}
    try:
        options = {}
        for index, field in enumerate(OPTION_FIELDS):
            # En PostgreSQL '' no es NULL (en Oracle sí): excluir ambos.
            conditions = [f"NULLIF(TRIM({field}), '') IS NOT NULL"]
            params = {}
            for parent in OPTION_FIELDS[:index]:
                value = (chosen.get(parent) or "").strip()
                if value:
                    conditions.append(f"UPPER(TRIM({parent})) = UPPER(:{parent})")
                    params[parent] = value
            rows = db.execute(text(f"""
                SELECT DISTINCT TRIM({field}) AS valor
                FROM {TABLE}
                WHERE {" AND ".join(conditions)}
                ORDER BY valor
            """), params).scalars().all()
            options[field] = [value for value in rows if value]
        return options
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=500, detail="No fue posible cargar las opciones de filtros.") from exc


@router.get("/inventory")
def get_inventory(
    q: Optional[str] = Query(default=None, description="Buscar dispositivo, IP, MAC, serial, fabricante, modelo, comentario o ID"),
    id: Optional[int] = Query(default=None, ge=1),
    ciudad: Optional[str] = None,
    serial: Optional[str] = Query(default=None, description="Serial exacto del equipo"),
    localidad: Optional[str] = None,
    estado: Optional[str] = None,
    plataforma: Optional[str] = None,
    tipo: Optional[str] = None,
    fabricante: Optional[str] = None,
    modelo: Optional[str] = None,
    eos: Optional[str] = Query(default=None, pattern="^(vencido|generico|vigente)$"),
    # Fecha EOS exacta en cualquier formato de la carga: 2099/11/30, 30/11/2099, 30/nov/2099...
    eos_fecha: Optional[str] = Query(default=None, max_length=20),
    # Buscar por campo: cualquier columna de la tabla (CAMPOS_FILTRO) y su valor.
    campo: Optional[str] = Query(default=None, max_length=40),
    valor: Optional[str] = Query(default=None, max_length=500),
    campo_modo: str = Query(default="contiene", pattern="^(contiene|igual|vacio)$"),
    # Etiqueta clicada en las tarjetas del resumen: grupo (tarjeta) + detalle (etiqueta).
    # Filtra la tabla, pero no cambia los números de las tarjetas.
    grupo: Optional[str] = Query(default=None, pattern="^(total|fisico|virtual|suscripciones)$"),
    detalle: Optional[str] = Query(
        default=None,
        pattern="^(activos|inactivos|obsoletos|retirados|eos_vigentes|eos_vencidos|eos_sin_definir)$",
    ),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    db: Session = Depends(get_assets_db),
):
    conditions = []
    params = {}

    if id is not None:
        conditions.append("id = :device_id")
        params["device_id"] = id

    for column, value in (
        ("ciudad", ciudad), ("localidad", localidad), ("estado", estado),
        ("plataforma", plataforma), ("tipo", tipo), ("fabricante", fabricante),
        ("modelo", modelo),
    ):
        if value and value.strip():
            conditions.append(f"UPPER(TRIM({column})) = UPPER(TRIM(:{column}))")
            params[column] = value.strip()

    if eos_fecha and eos_fecha.strip():
        try:
            parsed = normalize_eos(eos_fecha.strip())
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail="Fecha EOS no reconocida. Usa por ejemplo 2099/11/30, 30/11/2099 o 30/nov/2099.",
            ) from exc
        conditions.append("eos = :eos_fecha")
        params["eos_fecha"] = parsed

    if serial and serial.strip():
        conditions.append("UPPER(TRIM(serial)) = :serial_exacto")
        params["serial_exacto"] = serial.strip().upper()

    if campo:
        condicion, valores = _condicion_campo(campo, valor or "", campo_modo)
        conditions.append(condicion)
        params.update(valores)

    if q and q.strip():
        conditions.append(f"""(
            UPPER(COALESCE(dispositivo, ' ')) LIKE :q OR
            UPPER(COALESCE(ip, ' ')) LIKE :q OR
            UPPER(COALESCE(mac, ' ')) LIKE :q OR
            UPPER(COALESCE(serial, ' ')) LIKE :q OR
            UPPER(COALESCE(fabricante, ' ')) LIKE :q OR
            UPPER(COALESCE(modelo, ' ')) LIKE :q OR
            UPPER(COALESCE(ciudad, ' ')) LIKE :q OR
            UPPER(COALESCE(localidad, ' ')) LIKE :q OR
            UPPER(COALESCE(comentario, ' ')) LIKE :q
            {"OR id = :q_id" if q.strip().isdigit() and len(q.strip()) <= 18 else ""}
        )""")
        params["q"] = f"%{q.strip().upper()}%"
        # Un número busca también el ID exacto (no "contiene", para no traer 861, 1861, 8610...).
        if q.strip().isdigit() and len(q.strip()) <= 18:
            params["q_id"] = int(q.strip())

    # Una fecha EOS real manda sobre el comentario "No anunciado": el equipo se
    # clasifica por su fecha. 2099-12-31 es un valor provisional, no una fecha real.
    generic = "POSITION('no anunciado' IN LOWER(COALESCE(comentario, ' '))) > 0"
    real_eos = "(eos IS NOT NULL AND eos <> DATE '2099-12-31')"
    eos_vigente = f"({real_eos} AND eos >= CURRENT_DATE)"
    eos_vencido = f"({real_eos} AND eos < CURRENT_DATE)"
    if eos == "generico":
        conditions.append(generic)
    elif eos == "vencido":
        conditions.append(eos_vencido)
    elif eos == "vigente":
        conditions.append(eos_vigente)

    where_sql = " WHERE " + " AND ".join(conditions) if conditions else ""
    offset = (page - 1) * page_size

    # Tarjetas del resumen y sus etiquetas (métricas). Fisica/Virtual/Cloud está en la columna
    # tipo desde assets_mover_columnas.sql (antes estaba en infraestructura).
    clase = "UPPER(TRIM(COALESCE(tipo, '')))"
    estado_col = "UPPER(TRIM(COALESCE(estado, '')))"
    groups = {"total": "TRUE", "fisico": f"{clase} LIKE 'F_SIC%'",
              "virtual": f"{clase} LIKE '%VIRTUAL%'", "cloud": f"{clase} LIKE '%CLOUD%'"}
    # Mismas reglas que los filtros de Estado EOS (la fecha real manda; 2099-12-31 no cuenta).
    metrics = {
        "activos": f"{estado_col} LIKE 'ACTIVO%'",
        "inactivos": f"{estado_col} LIKE 'INACTIVO%'",
        "eos_vigentes": eos_vigente,
        "eos_vencidos": eos_vencido,
    }
    # Lo que no entra arriba, para que cada par sume el total de la tarjeta:
    # retirados, obsoletos (y cualquier otro estado) y EOS sin definir (sin fecha o 2099-12-31).
    metrics["retirados"] = f"{estado_col} LIKE 'RETIRADO%'"
    # Obsoleto y cualquier otro estado.
    metrics["obsoletos"] = f"NOT ({metrics['activos']} OR {metrics['inactivos']} OR {metrics['retirados']})"
    metrics["eos_sin_definir"] = f"NOT ({metrics['eos_vigentes']} OR {metrics['eos_vencidos']})"

    # Etiqueta clicada: solo filtra la tabla (las tarjetas usan where_sql sin ella).
    selection = []
    if grupo:
        selection.append(groups["cloud" if grupo == "suscripciones" else grupo])
    if detalle:
        selection.append(metrics[detalle])
    selection_sql = " AND ".join(f"({cond})" for cond in selection) if selection else "TRUE"
    rows_where_sql = (where_sql + " AND " if where_sql else " WHERE ") + selection_sql

    try:
        # Total y desglose por tipo (Fisica/Virtual/Cloud) con los mismos filtros, en una sola consulta.
        columns = [f"COUNT(*) FILTER (WHERE {cond}) AS {group}" for group, cond in groups.items()]
        columns += [f"COUNT(*) FILTER (WHERE ({cond}) AND {metric_cond}) AS {group}_{metric}"
                    for group, cond in groups.items() for metric, metric_cond in metrics.items()]
        columns.append(f"COUNT(*) FILTER (WHERE {selection_sql}) AS seleccion")
        counts = db.execute(text(f"""
            SELECT {", ".join(columns)}
            FROM {TABLE}{where_sql}
        """), params).mappings().first() or {}

        def _detail(group):
            return {metric: int(counts.get(f"{group}_{metric}") or 0) for metric in metrics}
        # Registros que muestra la tabla (con la etiqueta clicada, si hay).
        total = int(counts.get("seleccion") or 0)
        rows = db.execute(
            text(f"""
                SELECT {SELECT_COLUMNS}
                FROM {TABLE}
                {rows_where_sql}
                ORDER BY id DESC
                LIMIT :page_size OFFSET :offset
            """),
            {**params, "offset": offset, "page_size": page_size},
        ).mappings()
        return {
            "items": [_serialize(row) for row in rows],
            "pagination": {
                "page": page,
                "page_size": page_size,
                "total": total,
                "total_pages": (total + page_size - 1) // page_size,
            },
            # Hardware físico (Fisica/Física), hardware virtual (Virtual) y suscripciones (Cloud).
            "resumen": {
                "total": int(counts.get("total") or 0),
                "fisico": int(counts.get("fisico") or 0),
                "virtual": int(counts.get("virtual") or 0),
                "suscripciones": int(counts.get("cloud") or 0),
                # Activos, inactivos, EOS vigentes y vencidos de cada tarjeta.
                "detalle": {"total": _detail("total"), "fisico": _detail("fisico"),
                            "virtual": _detail("virtual"), "suscripciones": _detail("cloud")},
            },
        }
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=500, detail="No fue posible consultar el inventario de activos.") from exc


@router.patch("/inventory/{device_id}")
def update_inventory_device(
    device_id: int,
    changes: dict[str, Any] = Body(...),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Actualiza exclusivamente los campos enviados de un activo existente.

    El enrutador /assets ya exige autenticación. Solo assets_admin y el
    administrador general pueden realizar cambios. El historial lo registra el trigger PostgreSQL
    trg_inventario_dispositivos_audit; no se insertan logs desde aquí.
    """
    if current.rol not in ("assets_admin", "administrador"):
        raise HTTPException(status_code=403, detail="Solo Assets Admin o Administrador pueden editar activos.")
    if not isinstance(changes, dict) or not changes:
        raise HTTPException(status_code=422, detail="Debes enviar al menos un campo para modificar.")

    invalid = sorted(set(changes) - ALLOWED_COLUMNS)
    if invalid:
        raise HTTPException(status_code=422, detail=f"Campos no permitidos: {', '.join(invalid)}")

    # En la edición web un EOS mal escrito se avisa (en las cargas queda 2099-12-31).
    eos_txt = str(changes.get("eos") or "").strip()
    if eos_txt and eos_txt not in {"-", "–", "—"}:
        parsed = eos_valido(eos_txt)
        if parsed is None and normalize_eos_safe(eos_txt) != EOS_SIN_DEFINIR:
            raise HTTPException(
                status_code=422,
                detail="Fecha EOS no válida. Usa por ejemplo 2027/11/30 o 30/11/2027 (desde 1990).",
            )

    try:
        normalized, _ = validate_row(changes)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    try:
        set_audit_context(db, current.username, "EDICION_WEB")
        current_row = db.execute(
            text(f"SELECT {SELECT_COLUMNS} FROM {TABLE} WHERE id = :device_id FOR UPDATE"),
            {"device_id": device_id},
        ).mappings().first()
        if current_row is None:
            db.rollback()
            raise HTTPException(status_code=404, detail="El activo no existe.")

        before = {str(k).lower(): v for k, v in current_row.items()}
        altered = {}
        for col, value in normalized.items():
            # El guion o el campo vacío se interpretan como "sin información nueva".
            # En la edición web, EOS 2099-12-31 sí se aplica: es como se vuelve a
            # "EOS sin definir" (p. ej. para deshacer una fecha puesta por error).
            if value is None:
                # Excepción: estos campos sí se pueden dejar vacíos desde la edición web.
                if col in CAMPOS_VACIABLES and before[col] is not None:
                    altered[col] = None
                continue
            previous = before[col]
            if col == "eos" and isinstance(previous, datetime):
                previous = previous.date()
            if isinstance(previous, str) and isinstance(value, str):
                if previous.strip() == value.strip():
                    continue
            if previous != value:
                altered[col] = value

        # El Soporte Fabricante se calcula siempre desde el EOS final del equipo.
        soporte = soporte_por_eos(altered.get("eos", before.get("eos")))
        if (before.get("soporte_fabricante") or "") != soporte:
            altered["soporte_fabricante"] = soporte
        else:
            altered.pop("soporte_fabricante", None)

        # Soporte extendido NO: se borra la fecha de soporte extendido.
        if normalized.get("soporte_extendido") == "NO" and before.get("fecha_soporte_extendido") is not None:
            altered["fecha_soporte_extendido"] = None

        # Impedir que al editar fabricante/serial se cree otra identidad igual.
        if altered and ("serial" in altered or "fabricante" in altered):
            maker = str(normalized.get("fabricante", before.get("fabricante")) or "").strip()
            sn = str(normalized.get("serial", before.get("serial")) or "").strip()
            invalid_ids = INVALID_SERIALS | {"", "-"}
            if maker.upper() not in invalid_ids and sn.upper() not in invalid_ids:
                duplicates = db.execute(text(f"""
                    SELECT COUNT(*) FROM {TABLE}
                    WHERE id <> :device_id
                      AND UPPER(TRIM(fabricante)) = :maker
                      AND UPPER(TRIM(serial)) = :sn
                """), {"device_id": device_id, "maker": maker.upper(), "sn": sn.upper()}).scalar()
                if duplicates:
                    db.rollback()
                    raise HTTPException(status_code=409, detail="Ya existe otro activo con ese fabricante y serial.")

        if altered:
            assignments = ", ".join(f"{col} = :val_{col}" for col in altered)
            binds = {f"val_{col}": val for col, val in altered.items()}
            db.execute(text(f"UPDATE {TABLE} SET {assignments} WHERE id = :device_id"),
                       {**binds, "device_id": device_id})
        # Al confirmar, la auditoría existente (si está habilitada) registra el UPDATE.
        db.commit()
        result = db.execute(text(f"SELECT {SELECT_COLUMNS} FROM {TABLE} WHERE id = :device_id"),
                            {"device_id": device_id}).mappings().first()
        return {"item": _serialize(result), "actualizado": bool(altered), "campos_modificados": list(altered)}
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail="No se pudo actualizar el activo.") from exc


@router.delete("/inventory/{device_id}")
def delete_inventory_device(
    device_id: int,
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Elimina un activo (assets_admin y administrador; la web pide confirmación antes).

    El trigger trg_inventario_dispositivos_audit registra el DELETE (dispositivo / serial).
    Además se guarda en el historial una copia COMPLETA del registro (campo
    'registro_completo', JSON) para poder restaurarlo si se eliminó por error.
    """
    if current.rol not in ("assets_admin", "administrador"):
        raise HTTPException(status_code=403, detail="Solo Assets Admin o Administrador pueden eliminar activos.")
    try:
        set_audit_context(db, current.username, "ELIMINACION_WEB")
        row = db.execute(
            text(f"SELECT {SELECT_COLUMNS} FROM {TABLE} WHERE id = :device_id FOR UPDATE"),
            {"device_id": device_id},
        ).mappings().first()
        if row is None:
            db.rollback()
            raise HTTPException(status_code=404, detail="El activo no existe o ya fue eliminado.")
        db.execute(text(f"""
            INSERT INTO inventario_dispositivos_log
                (dispositivo_id, usuario, operacion, campo_modificado, valor_anterior, valor_nuevo, origen)
            SELECT t.id, :usuario, 'DELETE', 'registro_completo', to_jsonb(t)::text, NULL, 'ELIMINACION_WEB'
              FROM {TABLE} t WHERE t.id = :device_id
        """), {"usuario": current.username, "device_id": device_id})
        db.execute(text(f"DELETE FROM {TABLE} WHERE id = :device_id"), {"device_id": device_id})
        db.commit()
        return {"eliminado": True, "item": _serialize(row)}
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail="No se pudo eliminar el activo.") from exc
