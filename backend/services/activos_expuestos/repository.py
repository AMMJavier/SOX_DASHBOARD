"""Consultas del módulo Activos expuestos sobre public.aplicaciones_expuestas_activos.

La tabla la llena el equipo con la correlación ya hecha (una fila por aplicación
instalada en cada equipo). Cada alta, edición, eliminación o carga queda en
public.aplicaciones_expuestas_historial.
"""
import re
from typing import Iterable, List, Optional

from sqlalchemy import column, insert, table, text
from sqlalchemy.orm import Session

TABLE = "aplicaciones_expuestas_activos"
HISTORY_TABLE = "aplicaciones_expuestas_historial"

# Columnas editables con su largo máximo (None = TEXT), en el orden del Excel.
FIELD_LIMITS = {
    "equipo": 200,
    "dominio": None,
    "ip_waf": 100,
    "ip_publica": 100,
    "ip_principal": 100,
    "aplicacion": 500,
    "version": 200,
    "fabricante": 300,
    "tipo": 100,
    "ruta": 1000,
    "comentario": 1000,
}

# Una fila tiene WAF cuando ip_waf trae al menos un valor real. Un equipo con varias
# publicaciones guarda "IP | N/A | ..." (una por dominio): se quitan las partes N/A y se
# mira si queda algo, así "N/A | N/A" cuenta como sin WAF.
_NO_WAF = ("", "N/A", "NA", "-", "--", "---", "NO", "SIN WAF")
WAF_SQL = (
    "(TRIM(regexp_replace(UPPER(COALESCE(ip_waf, '')), "
    r"'\s*(N/A|NA|-+|NO|SIN WAF)?\s*(\||$)', '', 'g')) <> '')"
)
# Una fila tiene dominio cuando no está vacío ni es un marcador como "(sin dominio)".
DOMINIO_SQL = (
    "(dominio IS NOT NULL AND TRIM(dominio) <> '' "
    "AND UPPER(TRIM(dominio)) NOT IN ('(SIN DOMINIO)', 'SIN DOMINIO', 'N/A', 'NA', '-', '--', '---'))"
)
COMENTARIO_SQL = "(comentario IS NOT NULL AND TRIM(comentario) <> '')"
# Equipo dado de baja: lo dice el comentario de todas sus filas (no el de una sola aplicación).
ES_BAJA_SQL = "BOOL_AND(COALESCE(comentario, '') ~* 'dad[oa]s? de baja')"
BAJA_SQL = f"(LOWER(TRIM(equipo)) IN (SELECT LOWER(TRIM(equipo)) FROM {TABLE} GROUP BY 1 HAVING {ES_BAJA_SQL}))"

COLUMNS = "id, " + ", ".join(FIELD_LIMITS)

SEARCH_FIELDS = (
    "equipo", "dominio", "ip_waf", "ip_publica", "ip_principal",
    "aplicacion", "version", "fabricante", "tipo", "comentario",
)

_history = table(
    HISTORY_TABLE,
    *[column(c) for c in ("usuario", "operacion", "origen", "fila_id", "equipo", "campo", "valor_anterior", "valor_nuevo")],
)


def rows(db: Session, sql: str, params: Optional[dict] = None) -> List[dict]:
    return [dict(r) for r in db.execute(text(sql), params or {}).mappings()]


def clean_value(field: str, value) -> Optional[str]:
    """Texto recortado al largo de la columna; vacío = NULL."""
    if value is None:
        return None
    result = str(value).replace("\r\n", "\n").replace("\r", "\n").strip()
    if not result:
        return None
    limit = FIELD_LIMITS[field]
    return result[:limit] if limit else result


def equipo_key(value: Optional[str]) -> str:
    """Clave para comparar equipos: sin espacios extremos y sin mayúsculas."""
    return (value or "").strip().lower()


def split_domains(value: Optional[str]) -> List[str]:
    tokens = re.split(r"[\s,;]+", value or "")
    return [t.lower().rstrip(".") for t in tokens if "." in t]


def es_waf(value: Optional[str]) -> bool:
    return (value or "").strip().upper() not in _NO_WAF


def _parte(partes: List[str], i: int) -> str:
    """Valor de la posición i; si la columna trae un solo valor, vale para todas."""
    if i < len(partes):
        return partes[i].strip()
    return partes[0].strip() if len(partes) == 1 else ""


def publicaciones(dominio: Optional[str], ip_waf: Optional[str], ip_publica: Optional[str]) -> List[dict]:
    """Separa las publicaciones de un equipo. Cada "|" es una publicación (dominio y sus
    alias con ";") con su IP WAF y su IP pública en la misma posición."""
    doms = (dominio or "").split("|")
    wafs = (ip_waf or "").split("|")
    pubs = (ip_publica or "").split("|")
    result = []
    for i, d in enumerate(doms):
        waf = _parte(wafs, i)
        result.append({
            "dominios": split_domains(d),
            "texto": d.strip() or None,
            "ip_waf": waf or None,
            "ip_publica": _parte(pubs, i) or None,
            "con_waf": es_waf(waf),
        })
    return result


def dominios_waf(filas: Iterable[dict]) -> dict:
    """{dominio: tiene WAF}. Un dominio tiene WAF si alguna publicación suya lo tiene."""
    result = {}
    for f in filas:
        for p in publicaciones(f.get("dominio"), f.get("ip_waf"), f.get("ip_publica")):
            for d in p["dominios"]:
                result[d] = result.get(d, False) or p["con_waf"]
    return result


def distinct_domains(db: Session, where: str = "", params: Optional[dict] = None) -> set:
    found = rows(db, f"SELECT DISTINCT dominio FROM {TABLE} WHERE dominio IS NOT NULL {where}", params)
    return {d for r in found for d in split_domains(r["dominio"])}


def _con_sin(clauses: list, value: Optional[str], condition: str) -> None:
    if value == "con":
        clauses.append(condition)
    elif value == "sin":
        clauses.append(f"NOT {condition}")


def build_filters(
    q: Optional[str] = None,
    equipo: Optional[str] = None,
    tipo: Optional[str] = None,
    waf: Optional[str] = None,
    dominio: Optional[str] = None,
    comentario: Optional[str] = None,
    aplicacion: Optional[str] = None,
    version: Optional[str] = None,
) -> tuple:
    """Devuelve (condiciones SQL que empiezan con AND, parámetros)."""
    clauses, params = [], {}
    if q and q.strip():
        params["q"] = f"%{q.strip().lower()}%"
        clauses.append("(" + " OR ".join(f"LOWER(COALESCE({f}, '')) LIKE :q" for f in SEARCH_FIELDS) + ")")
    if equipo:
        params["equipo"] = equipo_key(equipo)
        clauses.append("LOWER(TRIM(equipo)) = :equipo")
    if tipo:
        params["tipo"] = tipo.strip().lower()
        clauses.append("LOWER(TRIM(COALESCE(tipo, ''))) = :tipo")
    # Filtros exactos (desplegables de la vista de aplicaciones de un equipo).
    for campo, valor in (("aplicacion", aplicacion), ("version", version)):
        if valor and valor.strip():
            params[campo] = valor.strip().lower()
            clauses.append(f"LOWER(TRIM(COALESCE({campo}, ''))) = :{campo}")
    _con_sin(clauses, waf, WAF_SQL)
    _con_sin(clauses, dominio, DOMINIO_SQL)
    if comentario == "baja":
        clauses.append(BAJA_SQL)
    else:
        _con_sin(clauses, comentario, COMENTARIO_SQL)
    return "".join(f" AND {c}" for c in clauses), params


def resumen(db: Session, where: str = "", params: Optional[dict] = None) -> dict:
    """Tarjetas informativas del inventario (siguen la búsqueda y el equipo elegidos)."""
    params = params or {}
    equipos = rows(db, f"""
        SELECT COUNT(*) AS total,
               COUNT(*) FILTER (WHERE w) AS con_waf,
               COUNT(*) FILTER (WHERE NOT w) AS sin_waf,
               COUNT(*) FILTER (WHERE d) AS con_dominio,
               COUNT(*) FILTER (WHERE NOT d) AS sin_dominio,
               COUNT(*) FILTER (WHERE b) AS dados_de_baja
        FROM (
            SELECT LOWER(TRIM(equipo)) AS e, BOOL_OR({WAF_SQL}) AS w, BOOL_OR({DOMINIO_SQL}) AS d,
                   BOOL_OR({BAJA_SQL}) AS b
            FROM {TABLE} WHERE 1 = 1 {where} GROUP BY 1
        ) s""", params)[0]
    filas = rows(db, f"""
        SELECT COUNT(*) AS total,
               COUNT(*) FILTER (WHERE {WAF_SQL}) AS con_waf,
               COUNT(*) FILTER (WHERE NOT {WAF_SQL}) AS sin_waf,
               COUNT(*) FILTER (WHERE {COMENTARIO_SQL}) AS con_comentario,
               COUNT(*) FILTER (WHERE NOT {COMENTARIO_SQL}) AS sin_comentario
        FROM {TABLE} WHERE 1 = 1 {where}""", params)[0]

    # WAF por dominio: cada dominio con la IP WAF de su misma posición.
    dominios = dominios_waf(rows(db, f"""
        SELECT DISTINCT dominio, ip_waf, ip_publica FROM {TABLE}
        WHERE {DOMINIO_SQL} {where}""", params))
    con_waf_dom = sum(1 for w in dominios.values() if w)

    tipos = rows(db, f"""
        SELECT TRIM(tipo) AS tipo, COUNT(*) AS total FROM {TABLE}
        WHERE tipo IS NOT NULL AND TRIM(tipo) <> '' {where}
        GROUP BY TRIM(tipo) ORDER BY COUNT(*) DESC, TRIM(tipo)""", params)

    as_int = lambda d: {k: int(v or 0) for k, v in d.items()}  # noqa: E731
    return {
        "equipos": as_int(equipos),
        "aplicaciones": as_int(filas),
        "dominios": {"total": len(dominios), "con_waf": con_waf_dom, "sin_waf": len(dominios) - con_waf_dom},
        "tipos": {"total": len(tipos), "top": [{"tipo": t["tipo"], "total": int(t["total"])} for t in tipos[:4]]},
    }


def log_events(db: Session, events: Iterable[dict]) -> int:
    """Inserta eventos en el historial (en la transacción abierta; no hace commit)."""
    batch = []
    for e in events:
        batch.append({
            "usuario": e.get("usuario"),
            "operacion": e["operacion"],
            "origen": (e.get("origen") or None) and str(e["origen"])[:300],
            "fila_id": e.get("fila_id"),
            "equipo": str(e["equipo"])[:200],
            "campo": e.get("campo"),
            "valor_anterior": e.get("valor_anterior"),
            "valor_nuevo": e.get("valor_nuevo"),
        })
    for i in range(0, len(batch), 2000):
        db.execute(insert(_history), batch[i:i + 2000])
    return len(batch)
