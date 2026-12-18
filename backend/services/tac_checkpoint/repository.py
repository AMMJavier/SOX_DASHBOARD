"""Consultas del módulo Casos TAC Checkpoint (PostgreSQL, tablas public.tac_checkpoint_*).

Bitácora de los requerimientos subidos al TAC de Check Point: cuándo entraron, cuánto
llevan abiertos (SLA de atención), quién los pidió, comentarios y evidencias (.msg).
Script de las tablas: backend/sql/postgres/tac_checkpoint_schema.sql.
"""
import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy import column, insert, table, text
from sqlalchemy.orm import Session

TABLE = "tac_checkpoint_casos"
EVIDENCE_TABLE = "tac_checkpoint_evidencias"
HISTORY_TABLE = "tac_checkpoint_historial"

# Fecha de hoy en Ecuador (la base guarda UTC en los TIMESTAMPTZ).
HOY = "(NOW() AT TIME ZONE 'America/Guayaquil')::date"

ESTADOS = ("SIN_ATENDER", "EN_ATENCION", "CERRADO")
ESTADO_LABELS = {"SIN_ATENDER": "Sin atender", "EN_ATENCION": "En atención", "CERRADO": "Cerrado"}

SEVERIDADES = {"CRITICA": "Crítica", "ALTA": "Alta", "MEDIA": "Media", "BAJA": "Baja"}

# Entidad que atiende el caso. Los casos anteriores a este campo son de Check Point.
ENTIDADES = {"CHECK_POINT": "Check Point", "EBTEL": "Ebtel"}
ENTIDAD_DEFECTO = "CHECK_POINT"

# Campos de texto editables y su largo máximo.
TEXT_LIMITS = {
    "numero_requerimiento": 100, "descripcion": 4000, "solicitante": 200, "comentario": 8000,
    "asunto": 1000, "estado_detalle": 200, "motivo_abierto": 4000, "acciones_realizadas": 8000,
    "acciones_pendientes": 8000, "responsable_siguiente": 200, "impacto_operativo": 4000,
    "mitigacion_temporal": 4000, "escalamiento": 4000,
}
DATE_FIELDS = ("fecha_ingreso", "fecha_finalizacion", "proximo_seguimiento", "fecha_estimada_solucion")
# Fecha y hora (hora local de Ecuador, sin zona).
DATETIME_FIELDS = ("fecha_apertura", "fecha_primera_respuesta", "fecha_ultima_actualizacion")
NUMBER_FIELDS = ("compromiso_respuesta_horas", "compromiso_resolucion_dias")
EDITABLE = ("entidad", "numero_requerimiento", "asunto", "descripcion", "fecha_ingreso", "fecha_apertura", "severidad",
            "estado", "estado_detalle", "motivo_abierto", "fecha_primera_respuesta", "compromiso_respuesta_horas",
            "fecha_ultima_actualizacion", "acciones_realizadas", "acciones_pendientes", "responsable_siguiente",
            "proximo_seguimiento", "fecha_estimada_solucion", "fecha_finalizacion", "compromiso_resolucion_dias",
            "impacto_operativo", "mitigacion_temporal", "escalamiento", "solicitante", "comentario")

ETIQUETAS = {
    "entidad": "Entidad", "numero_requerimiento": "N.º caso", "asunto": "Subject", "descripcion": "Descripción del incidente",
    "fecha_ingreso": "Fecha de ingreso", "fecha_apertura": "Fecha apertura", "severidad": "Severidad",
    "estado": "Estado del caso", "estado_detalle": "Estado en la entidad", "motivo_abierto": "Motivo sigue abierto",
    "fecha_primera_respuesta": "Fecha primera respuesta", "compromiso_respuesta_horas": "Compromiso respuesta (h)",
    "fecha_ultima_actualizacion": "Fecha última actualización", "acciones_realizadas": "Acciones realizadas",
    "acciones_pendientes": "Acciones pendientes", "responsable_siguiente": "Responsable siguiente acción",
    "proximo_seguimiento": "Próximo seguimiento", "fecha_estimada_solucion": "Fecha estimada solución",
    "fecha_finalizacion": "Fecha resolución real", "compromiso_resolucion_dias": "Compromiso resolución (días)",
    "impacto_operativo": "Impacto operativo", "mitigacion_temporal": "Mitigación temporal",
    "escalamiento": "Escalamiento", "solicitante": "Solicitante", "comentario": "Observaciones / fuente / compromiso proveedor",
}

# SLA de atención (= "Días abierto" del Excel): días desde el ingreso hasta la finalización,
# o hasta hoy si sigue abierto.
SLA_SQL = f"GREATEST(COALESCE(c.fecha_finalizacion, {HOY}) - c.fecha_ingreso, 0)"

# Columnas calculadas de la matriz de seguimiento (mismas fórmulas que el Excel).
_APERTURA = "COALESCE(c.fecha_apertura, c.fecha_ingreso::timestamp)"
TPR_SQL = (f"CASE WHEN c.fecha_primera_respuesta IS NULL THEN NULL ELSE "
           f"ROUND((GREATEST(EXTRACT(EPOCH FROM (c.fecha_primera_respuesta - {_APERTURA})), 0) / 3600.0)::numeric, 1) END")
TRES_SQL = "CASE WHEN c.fecha_finalizacion IS NULL THEN NULL ELSE GREATEST(c.fecha_finalizacion - c.fecha_ingreso, 0) END"
CALCULADAS_SQL = f"""
           {TPR_SQL} AS tiempo_primera_respuesta_h,
           CASE WHEN c.fecha_primera_respuesta IS NULL OR c.compromiso_respuesta_horas IS NULL THEN 'Sin datos'
                WHEN {TPR_SQL} <= c.compromiso_respuesta_horas THEN 'Cumple' ELSE 'Fuera de plazo' END
               AS cumplimiento_respuesta,
           CASE WHEN c.fecha_ultima_actualizacion IS NULL THEN NULL
                ELSE GREATEST({HOY} - c.fecha_ultima_actualizacion::date, 0) END AS dias_sin_actualizacion,
           {TRES_SQL} AS tiempo_resolucion_dias,
           CASE WHEN c.compromiso_resolucion_dias IS NULL THEN 'No definido'
                WHEN c.fecha_finalizacion IS NULL THEN 'En curso'
                WHEN {TRES_SQL} <= c.compromiso_resolucion_dias THEN 'Cumple' ELSE 'Fuera de plazo' END
               AS cumplimiento_resolucion,"""

SELECT_CASOS = f"""
    SELECT c.id, c.entidad, c.numero_requerimiento, c.asunto, c.descripcion, c.fecha_ingreso, c.fecha_apertura,
           c.fecha_finalizacion, c.estado, c.estado_detalle, c.severidad, c.motivo_abierto,
           c.fecha_primera_respuesta, c.compromiso_respuesta_horas, c.fecha_ultima_actualizacion,
           c.acciones_realizadas, c.acciones_pendientes, c.responsable_siguiente, c.proximo_seguimiento,
           c.fecha_estimada_solucion, c.compromiso_resolucion_dias, c.impacto_operativo,
           c.mitigacion_temporal, c.escalamiento,
           c.solicitante, c.comentario, c.origen, c.creado_por, c.creado_en,
           c.actualizado_por, c.actualizado_en,
           {SLA_SQL} AS sla_dias,{CALCULADAS_SQL}
           (SELECT COUNT(*) FROM {EVIDENCE_TABLE} e WHERE e.caso_id = c.id) AS evidencias,
           (SELECT string_agg(e.nombre_archivo, ' | ' ORDER BY e.subido_en, e.id)
              FROM {EVIDENCE_TABLE} e WHERE e.caso_id = c.id) AS evidencias_nombres
      FROM {TABLE} c
"""

_history = table(
    HISTORY_TABLE,
    *[column(c) for c in ("usuario", "operacion", "caso_id", "numero_requerimiento", "campo",
                          "valor_anterior", "valor_nuevo")],
)


class ValidacionError(ValueError):
    """Dato inválido enviado por el usuario (se responde 422)."""


def serialize(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


def rows(db: Session, sql: str, params: Optional[dict] = None) -> List[dict]:
    return [{k: serialize(v) for k, v in dict(r).items()}
            for r in db.execute(text(sql), params or {}).mappings()]


def hoy(db: Session) -> date:
    return db.execute(text(f"SELECT {HOY}")).scalar()


# ---------------------------------------------------------------------------
# Filtros del inventario
# ---------------------------------------------------------------------------
def build_filters(q: Optional[str] = None, estado: Optional[str] = None, solicitante: Optional[str] = None,
                  desde: Optional[str] = None, hasta: Optional[str] = None,
                  evidencia: Optional[str] = None, severidad: Optional[str] = None,
                  entidad: Optional[str] = None) -> Tuple[str, dict]:
    """estado acepta SIN_ATENDER, EN_ATENCION, CERRADO o ABIERTOS (todo lo no cerrado)."""
    where, params = "", {}
    if q and q.strip():
        where += (" AND (c.numero_requerimiento ILIKE :q OR c.descripcion ILIKE :q OR c.asunto ILIKE :q"
                  " OR c.solicitante ILIKE :q OR c.comentario ILIKE :q OR c.estado_detalle ILIKE :q"
                  " OR c.responsable_siguiente ILIKE :q)")
        params["q"] = f"%{q.strip()}%"
    if estado == "ABIERTOS":
        where += " AND c.estado <> 'CERRADO'"
    elif estado in ESTADOS:
        where += " AND c.estado = :estado"
        params["estado"] = estado
    if entidad in ENTIDADES:
        where += " AND c.entidad = :entidad"
        params["entidad"] = entidad
    if severidad == "SIN":
        where += " AND c.severidad IS NULL"
    elif severidad in SEVERIDADES:
        where += " AND c.severidad = :severidad"
        params["severidad"] = severidad
    if solicitante and solicitante.strip():
        where += " AND LOWER(TRIM(c.solicitante)) = LOWER(TRIM(:solicitante))"
        params["solicitante"] = solicitante
    if desde:
        where += " AND c.fecha_ingreso >= :desde"
        params["desde"] = parse_date(desde, "Desde")
    if hasta:
        where += " AND c.fecha_ingreso <= :hasta"
        params["hasta"] = parse_date(hasta, "Hasta")
    if evidencia == "con":
        where += f" AND EXISTS (SELECT 1 FROM {EVIDENCE_TABLE} e WHERE e.caso_id = c.id)"
    elif evidencia == "sin":
        where += f" AND NOT EXISTS (SELECT 1 FROM {EVIDENCE_TABLE} e WHERE e.caso_id = c.id)"
    return where, params


# ---------------------------------------------------------------------------
# Validación de altas y ediciones
# ---------------------------------------------------------------------------
def parse_date(value: Any, label: str) -> Optional[date]:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, date):
        return value
    try:
        return datetime.strptime(str(value).strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        raise ValidacionError(f"{label}: fecha inválida (use AAAA-MM-DD)")


def parse_datetime(value: Any, label: str) -> Optional[datetime]:
    """Fecha y hora: AAAA-MM-DDTHH:MM[:SS] o solo AAAA-MM-DD (queda a las 00:00)."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None, microsecond=0)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    texto = str(value).strip().replace(" ", "T", 1)
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(texto[:19], fmt)
        except ValueError:
            continue
    raise ValidacionError(f"{label}: fecha y hora inválida (use AAAA-MM-DD HH:MM)")


def parse_number(value: Any, label: str) -> Optional[float]:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        numero = float(str(value).strip().replace(",", "."))
    except ValueError:
        raise ValidacionError(f"{label}: debe ser un número")
    if numero < 0 or numero > 100000:
        raise ValidacionError(f"{label}: valor fuera de rango")
    return round(numero, 2)


def parse_severidad(value: Any) -> Optional[str]:
    if value is None or not str(value).strip():
        return None
    clave = str(value).strip().upper().replace("Í", "I")
    if clave not in SEVERIDADES:
        raise ValidacionError("Severidad inválida (Crítica, Alta, Media o Baja)")
    return clave


def parse_entidad(value: Any) -> str:
    clave = str(value or "").strip().upper().replace(" ", "_")
    if clave in ("CHECKPOINT", "CHECK-POINT"):
        clave = "CHECK_POINT"
    if clave not in ENTIDADES:
        raise ValidacionError("Entidad inválida (Check Point o Ebtel)")
    return clave


def clean_text(field: str, value: Any) -> Optional[str]:
    if value is None:
        return None
    result = str(value).replace("\r\n", "\n").replace("\r", "\n").strip()
    return result[:TEXT_LIMITS[field]] if result else None


def validar(data: Dict[str, Any], actual: Optional[dict], today: date) -> Dict[str, Any]:
    """Devuelve los campos limpios a guardar. actual = fila existente (None en un alta).

    Reglas:
      - Número de requerimiento y fecha de ingreso son obligatorios; la fecha de ingreso
        no puede ser futura.
      - Con fecha de finalización el caso queda CERRADO (no puede ser anterior al ingreso).
      - Marcar CERRADO sin fecha de finalización la pone en hoy.
      - Reabrir (estado distinto de CERRADO) borra la fecha de finalización.
    """
    desconocidos = set(data) - set(EDITABLE)
    if desconocidos:
        raise ValidacionError("Campos no permitidos: " + ", ".join(sorted(desconocidos)))

    limpio: Dict[str, Any] = {}
    for campo, valor in data.items():
        if campo in TEXT_LIMITS:
            limpio[campo] = clean_text(campo, valor)
        elif campo in DATE_FIELDS:
            limpio[campo] = parse_date(valor, ETIQUETAS[campo])
        elif campo in DATETIME_FIELDS:
            limpio[campo] = parse_datetime(valor, ETIQUETAS[campo])
        elif campo in NUMBER_FIELDS:
            limpio[campo] = parse_number(valor, ETIQUETAS[campo])
        elif campo == "severidad":
            limpio[campo] = parse_severidad(valor)
        elif campo == "entidad":
            limpio[campo] = parse_entidad(valor)
        elif campo == "estado":
            estado = (str(valor or "").strip().upper()) or None
            if estado not in ESTADOS:
                raise ValidacionError("Estado inválido (Sin atender, En atención o Cerrado)")
            limpio[campo] = estado

    # La fecha de apertura (con hora) manda sobre la fecha de ingreso; si solo cambia la
    # fecha de ingreso, una hora de apertura de otro día ya no aplica y se quita.
    if limpio.get("fecha_apertura"):
        limpio["fecha_ingreso"] = limpio["fecha_apertura"].date()
    elif "fecha_ingreso" in limpio and "fecha_apertura" not in limpio and actual and actual.get("fecha_apertura"):
        apertura = parse_datetime(actual["fecha_apertura"], "Fecha apertura")
        if apertura and apertura.date() != parse_date(limpio["fecha_ingreso"], "Fecha de ingreso"):
            limpio["fecha_apertura"] = None

    if actual is None and not limpio.get("entidad"):
        limpio["entidad"] = ENTIDAD_DEFECTO
    final = {**(actual or {}), **limpio}
    if not final.get("numero_requerimiento"):
        raise ValidacionError("El número de requerimiento es obligatorio")
    ingreso = parse_date(final.get("fecha_ingreso"), "Fecha de ingreso")
    if not ingreso:
        raise ValidacionError("La fecha de ingreso es obligatoria")
    if ingreso > today:
        raise ValidacionError("La fecha de ingreso no puede ser futura")

    fin = parse_date(final.get("fecha_finalizacion"), "Fecha de finalización")
    estado_pedido = limpio.get("estado")
    estado_actual = (actual or {}).get("estado")
    if estado_pedido == "CERRADO":
        fin = fin or today
    elif estado_pedido:
        # Sin atender / En atención: un caso abierto no lleva fecha de finalización (reabrir la borra).
        if limpio.get("fecha_finalizacion"):
            raise ValidacionError("Un caso abierto no lleva fecha de finalización; elija el estado Cerrado")
        fin = None
    elif "fecha_finalizacion" in limpio and fin is None and estado_actual == "CERRADO":
        raise ValidacionError("Para quitar la fecha de finalización cambie el estado a Sin atender o En atención")

    if fin:
        if fin < ingreso:
            raise ValidacionError("La fecha de finalización no puede ser anterior a la de ingreso")
        if fin > today:
            raise ValidacionError("La fecha de finalización no puede ser futura")
        estado = "CERRADO"
    elif estado_pedido:
        estado = estado_pedido
    else:
        estado = estado_actual if estado_actual in ("SIN_ATENDER", "EN_ATENCION") else "SIN_ATENDER"

    limpio["fecha_ingreso"] = ingreso
    limpio["fecha_finalizacion"] = fin
    limpio["estado"] = estado
    return limpio


def existe_requerimiento(db: Session, numero: str, entidad: str, excluir_id: Optional[int] = None) -> bool:
    """El número de requerimiento no se repite dentro de una misma entidad."""
    sql = (f"SELECT 1 FROM {TABLE} WHERE entidad = :entidad"
           " AND LOWER(TRIM(numero_requerimiento)) = LOWER(TRIM(:n))")
    params: Dict[str, Any] = {"n": numero, "entidad": entidad}
    if excluir_id is not None:
        sql += " AND id <> :id"
        params["id"] = excluir_id
    return db.execute(text(sql), params).first() is not None


# ---------------------------------------------------------------------------
# Historial
# ---------------------------------------------------------------------------
def texto_historial(campo: str, valor: Any) -> Optional[str]:
    if valor is None or valor == "":
        return None
    if campo == "estado":
        return ESTADO_LABELS.get(valor, valor)
    if campo == "severidad":
        return SEVERIDADES.get(valor, valor)
    if campo == "entidad":
        return ENTIDADES.get(valor, valor)
    if campo in DATETIME_FIELDS:
        try:
            momento = parse_datetime(valor, campo)
        except ValidacionError:
            return str(valor)
        return momento.strftime("%Y-%m-%d %H:%M") if momento else None
    if campo in NUMBER_FIELDS:
        try:
            return f"{float(valor):g}"
        except (TypeError, ValueError):
            return str(valor)
    return str(serialize(valor))


def log_events(db: Session, events: Iterable[dict]) -> None:
    """Inserta eventos en el historial (en la transacción abierta; no hace commit)."""
    batch = [{
        "usuario": e.get("usuario"),
        "operacion": e["operacion"],
        "caso_id": e.get("caso_id"),
        "numero_requerimiento": (e.get("numero_requerimiento") or "")[:100] or None,
        "campo": e.get("campo"),
        "valor_anterior": e.get("valor_anterior"),
        "valor_nuevo": e.get("valor_nuevo"),
    } for e in events]
    if batch:
        db.execute(insert(_history), batch)


def copia_json(caso: dict, evidencias: List[dict]) -> str:
    data = {k: serialize(v) for k, v in caso.items()}
    data["evidencias"] = [e.get("nombre_archivo") for e in evidencias]
    return json.dumps(data, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
def dashboard(db: Session, entidad: Optional[str] = None) -> dict:
    """entidad = CHECK_POINT, EBTEL o None (todas)."""
    f = "c.entidad = :entidad" if entidad in ENTIDADES else "TRUE"
    p = {"entidad": entidad} if entidad in ENTIDADES else {}
    kpis = rows(db, f"""
        SELECT COUNT(*) AS total,
               COUNT(*) FILTER (WHERE c.estado <> 'CERRADO') AS abiertos,
               COUNT(*) FILTER (WHERE c.estado = 'SIN_ATENDER') AS sin_atender,
               COUNT(*) FILTER (WHERE c.estado = 'EN_ATENCION') AS en_atencion,
               COUNT(*) FILTER (WHERE c.estado = 'CERRADO') AS cerrados,
               ROUND(AVG({SLA_SQL}) FILTER (WHERE c.estado = 'CERRADO'), 1) AS promedio_atencion,
               ROUND(AVG({SLA_SQL}) FILTER (WHERE c.estado <> 'CERRADO'), 1) AS promedio_abiertos,
               MAX({SLA_SQL}) FILTER (WHERE c.estado <> 'CERRADO') AS max_abierto,
               COUNT(*) FILTER (WHERE NOT EXISTS (SELECT 1 FROM {EVIDENCE_TABLE} e WHERE e.caso_id = c.id))
                   AS sin_evidencia
          FROM {TABLE} c WHERE {f}
    """, p)[0]

    por_mes = rows(db, f"""
        WITH meses AS (
            SELECT to_char(m, 'YYYY-MM') AS mes
              FROM generate_series(date_trunc('month', {HOY}::timestamp) - interval '11 months',
                                   date_trunc('month', {HOY}::timestamp), interval '1 month') AS m
        )
        SELECT meses.mes,
               (SELECT COUNT(*) FROM {TABLE} c WHERE {f} AND to_char(c.fecha_ingreso, 'YYYY-MM') = meses.mes) AS ingresados,
               (SELECT COUNT(*) FROM {TABLE} c WHERE {f} AND to_char(c.fecha_finalizacion, 'YYYY-MM') = meses.mes) AS cerrados,
               (SELECT ROUND(AVG(c.fecha_finalizacion - c.fecha_ingreso), 1) FROM {TABLE} c
                 WHERE {f} AND to_char(c.fecha_finalizacion, 'YYYY-MM') = meses.mes) AS promedio_atencion
          FROM meses ORDER BY meses.mes
    """, p)

    antiguedad = rows(db, f"""
        SELECT rango, orden, COUNT(*) AS casos FROM (
            SELECT CASE WHEN d <= 7 THEN '0-7 días' WHEN d <= 15 THEN '8-15 días'
                        WHEN d <= 30 THEN '16-30 días' WHEN d <= 60 THEN '31-60 días' ELSE 'Más de 60 días' END AS rango,
                   CASE WHEN d <= 7 THEN 1 WHEN d <= 15 THEN 2 WHEN d <= 30 THEN 3 WHEN d <= 60 THEN 4 ELSE 5 END AS orden
              FROM (SELECT {SLA_SQL} AS d FROM {TABLE} c WHERE {f} AND c.estado <> 'CERRADO') x
        ) y GROUP BY rango, orden ORDER BY orden
    """, p)
    rangos = ["0-7 días", "8-15 días", "16-30 días", "31-60 días", "Más de 60 días"]
    conteo = {r["rango"]: r["casos"] for r in antiguedad}
    antiguedad = [{"rango": r, "casos": int(conteo.get(r, 0))} for r in rangos]

    por_solicitante = rows(db, f"""
        SELECT COALESCE(NULLIF(TRIM(c.solicitante), ''), 'Sin solicitante') AS solicitante,
               COUNT(*) FILTER (WHERE c.estado <> 'CERRADO') AS abiertos,
               COUNT(*) FILTER (WHERE c.estado = 'CERRADO') AS cerrados,
               COUNT(*) AS total
          FROM {TABLE} c WHERE {f} GROUP BY 1 ORDER BY total DESC, 1 LIMIT 8
    """, p)

    mas_antiguos = rows(db, SELECT_CASOS + f"""
         WHERE {f} AND c.estado <> 'CERRADO' ORDER BY {SLA_SQL} DESC, c.id LIMIT 5
    """, p)

    # Con todas las entidades, el reparto por entidad (para el reporte segmentado).
    por_entidad = rows(db, f"""
        SELECT c.entidad, COUNT(*) AS total,
               COUNT(*) FILTER (WHERE c.estado = 'SIN_ATENDER') AS sin_atender,
               COUNT(*) FILTER (WHERE c.estado = 'EN_ATENCION') AS en_atencion,
               COUNT(*) FILTER (WHERE c.estado = 'CERRADO') AS cerrados,
               ROUND(AVG({SLA_SQL}) FILTER (WHERE c.estado = 'CERRADO'), 1) AS promedio_atencion,
               MAX({SLA_SQL}) FILTER (WHERE c.estado <> 'CERRADO') AS max_abierto
          FROM {TABLE} c WHERE {f} GROUP BY c.entidad
    """, p)
    por_entidad_map = {r["entidad"]: r for r in por_entidad}
    por_entidad = [{"entidad": e, "label": ENTIDADES[e],
                    **{k: (por_entidad_map.get(e, {}).get(k) or (0 if k not in ("promedio_atencion", "max_abierto") else None))
                       for k in ("total", "sin_atender", "en_atencion", "cerrados", "promedio_atencion", "max_abierto")}}
                   for e in ENTIDADES if not p or e == entidad]

    return {
        "kpis": {k: (v if v is not None else (0 if k not in ("promedio_atencion", "promedio_abiertos", "max_abierto") else None))
                 for k, v in kpis.items()},
        "por_estado": [
            {"estado": e, "label": ESTADO_LABELS[e], "casos": int(kpis[k] or 0)}
            for e, k in (("SIN_ATENDER", "sin_atender"), ("EN_ATENCION", "en_atencion"), ("CERRADO", "cerrados"))
        ],
        "por_mes": por_mes,
        "antiguedad_abiertos": antiguedad,
        "por_solicitante": por_solicitante,
        "mas_antiguos": mas_antiguos,
        "por_entidad": por_entidad,
        "entidad": entidad if entidad in ENTIDADES else None,
    }
