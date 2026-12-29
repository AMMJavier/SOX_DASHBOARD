from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from database.assets_database import get_assets_db
from services.activos_expuestos import evidencias
from services.activos_expuestos.cve_autocompletar import FUENTE_AUTOMATICA
from services.activos_expuestos.cves import ACTIVOS_TABLE as CVE_ACTIVOS_TABLE
from services.activos_expuestos.cves import TABLE as CVE_TABLE
from services.activos_expuestos.repository import (
    DOMINIO_SQL, HISTORY_TABLE, TABLE, WAF_SQL, build_filters, distinct_domains, dominios_waf,
    resumen as resumen_inventario, rows,
)

from .common import db_error

router = APIRouter()


@router.get("/dashboard")
def resumen(db: Session = Depends(get_assets_db)):
    """Etiquetas de la vista Resumen. Un activo expuesto = un equipo distinto.

    vigentes, no_vigentes y apagados van en null: la tabla todavía no trae esos datos."""
    try:
        totals = rows(
            db,
            f"""
            WITH equipos AS (
                SELECT LOWER(TRIM(equipo)) AS equipo, BOOL_OR({WAF_SQL}) AS con_waf
                FROM {TABLE}
                GROUP BY LOWER(TRIM(equipo))
            )
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN con_waf THEN 1 ELSE 0 END) AS con_waf,
                   SUM(CASE WHEN con_waf THEN 0 ELSE 1 END) AS sin_waf,
                   (SELECT COUNT(*) FROM {TABLE}) AS aplicaciones
            FROM equipos
            """,
        )[0]
        dominios = distinct_domains(db)
    except SQLAlchemyError as exc:
        raise db_error(exc)

    return {
        "kpis": {
            "total": int(totals["total"] or 0),
            "dominios": len(dominios),
            "aplicaciones": int(totals["aplicaciones"] or 0),
            "con_waf": int(totals["con_waf"] or 0),
            "sin_waf": int(totals["sin_waf"] or 0),
            "vigentes": None,
            "no_vigentes": None,
            "apagados": None,
        },
    }


def _top(items: list, key: str, limit: int) -> list:
    """Los primeros `limit` y el resto sumado en "Otros" (nunca se generan más categorías)."""
    top = [{"nombre": r[key], "total": int(r["total"])} for r in items[:limit]]
    resto = sum(int(r["total"]) for r in items[limit:])
    if resto:
        top.append({"nombre": "Otros", "total": resto, "otros": True})
    return top


@router.get("/dashboard/graficos")
def graficos(db: Session = Depends(get_assets_db)):
    """Datos de los gráficos de la vista Resumen. Las tablas de CVEs son opcionales:
    si todavía no se creó el esquema, la sección cves va en null."""
    try:
        inv = resumen_inventario(db)
        por_dominio = dominios_waf(rows(db, f"SELECT DISTINCT dominio, ip_waf, ip_publica FROM {TABLE} WHERE {DOMINIO_SQL}"))
        por_equipo = rows(db, f"""
            SELECT MIN(TRIM(equipo)) AS equipo, COUNT(*) AS aplicaciones,
                   BOOL_OR({WAF_SQL}) AS con_waf, BOOL_OR({DOMINIO_SQL}) AS con_dominio
            FROM {TABLE} GROUP BY LOWER(TRIM(equipo))
            ORDER BY COUNT(*) DESC, MIN(TRIM(equipo))""")
        tipos = rows(db, f"""
            SELECT COALESCE(NULLIF(TRIM(tipo), ''), 'Sin tipo') AS tipo, COUNT(*) AS total FROM {TABLE}
            GROUP BY 1 ORDER BY COUNT(*) DESC, 1""")
        fabricantes = rows(db, f"""
            SELECT COALESCE(NULLIF(TRIM(fabricante), ''), 'Sin fabricante') AS fabricante, COUNT(*) AS total
            FROM {TABLE} GROUP BY 1 ORDER BY COUNT(*) DESC, 1""")
        actividad = rows(db, f"""
            SELECT TO_CHAR(DATE_TRUNC('month', fecha), 'YYYY-MM') AS mes, operacion, COUNT(*) AS total
            FROM {HISTORY_TABLE} WHERE fecha >= DATE_TRUNC('month', NOW()) - INTERVAL '11 months'
            GROUP BY 1, 2 ORDER BY 1""")
        hay_cves = rows(db, "SELECT to_regclass(CAST(:t AS text)) IS NOT NULL AS ok", {"t": f"public.{CVE_TABLE}"})[0]["ok"]
        cves = None
        if hay_cves:
            # Un equipo que la evidencia dejó como «No afectado» no cuenta (manda la más reciente).
            descartado = f"""
                      AND NOT (a.confianza <> 'EN_RANGO' AND COALESCE((
                          SELECT e.resultado FROM {evidencias.TABLE} e
                          WHERE e.cve_id = a.cve_id AND (e.equipo IS NULL OR LOWER(TRIM(e.equipo)) = LOWER(TRIM(a.equipo)))
                            AND (COALESCE(TRIM(e.version), '') = COALESCE(TRIM(a.version_detectada), '')
                                 OR (e.equipo IS NOT NULL AND a.fuente_deteccion IS DISTINCT FROM '{FUENTE_AUTOMATICA}'))
                          ORDER BY e.id DESC LIMIT 1), '') = 'NO_AFECTADO')""" if evidencias.hay_tabla(db) else ""
            cves = {
                "por_estado": {r["estado"]: int(r["total"]) for r in rows(
                    db, f"SELECT estado, COUNT(*) AS total FROM {CVE_TABLE} GROUP BY estado")},
                "por_criticidad": [{"nombre": r["criticidad"], "total": int(r["total"])} for r in rows(db, f"""
                    SELECT criticidad, total FROM (
                        SELECT COALESCE(NULLIF(TRIM(criticidad), ''), 'Sin dato') AS criticidad, COUNT(*) AS total
                        FROM {CVE_TABLE} GROUP BY 1
                    ) s
                    ORDER BY CASE LOWER(criticidad)
                        WHEN 'crítica' THEN 0 WHEN 'critica' THEN 0 WHEN 'alta' THEN 1
                        WHEN 'media' THEN 2 WHEN 'baja' THEN 3 ELSE 4 END, criticidad""")],
                "equipos_afectados": [{"nombre": r["equipo"], "total": int(r["total"]),
                                       "en_riesgo": int(r["en_riesgo"])} for r in rows(db, f"""
                    SELECT MIN(TRIM(a.equipo)) AS equipo, COUNT(DISTINCT c.id) AS total,
                           COUNT(DISTINCT c.id) FILTER (WHERE c.estado = 'PENDIENTE') AS en_riesgo
                    FROM {CVE_ACTIVOS_TABLE} a JOIN {CVE_TABLE} c ON c.id = a.cve_id
                    WHERE a.equipo IS NOT NULL AND TRIM(a.equipo) <> '' AND a.confianza <> 'NO_AFECTADO' {descartado}
                    GROUP BY LOWER(TRIM(a.equipo))
                    ORDER BY COUNT(DISTINCT c.id) DESC, MIN(TRIM(a.equipo)) LIMIT 10""")],
            }
    except SQLAlchemyError as exc:
        raise db_error(exc)

    meses = {}
    for r in actividad:
        meses.setdefault(r["mes"], {"mes": r["mes"]})[r["operacion"]] = int(r["total"])

    return {
        # Sin WAF primero: son los que hay que pedir a los dueños que protejan.
        "dominios_waf": [{"dominio": d, "con_waf": w} for d, w in sorted(por_dominio.items(), key=lambda x: (x[1], x[0]))],
        "cobertura_waf": [
            {"nombre": "Equipos", "con_waf": inv["equipos"]["con_waf"], "sin_waf": inv["equipos"]["sin_waf"]},
            {"nombre": "Dominios", "con_waf": inv["dominios"]["con_waf"], "sin_waf": inv["dominios"]["sin_waf"]},
            {"nombre": "Aplicaciones", "con_waf": inv["aplicaciones"]["con_waf"], "sin_waf": inv["aplicaciones"]["sin_waf"]},
        ],
        "aplicaciones_por_equipo": [
            {"nombre": r["equipo"], "total": int(r["aplicaciones"]), "con_waf": bool(r["con_waf"]),
             "con_dominio": bool(r["con_dominio"])}
            for r in por_equipo
        ],
        "tipos": _top(tipos, "tipo", 7),
        "fabricantes": _top(fabricantes, "fabricante", 10),
        "actividad": list(meses.values()),
        "cves": cves,
    }


@router.get("/dashboard/servidores")
def servidores_y_dominios(
    q: Optional[str] = Query(default=None, max_length=200),
    equipo: Optional[str] = Query(default=None, max_length=200),
    db: Session = Depends(get_assets_db),
):
    """Segunda vista: un renglón por equipo con sus dominios, IPs y número de aplicaciones."""
    where, params = build_filters(q=q, equipo=equipo)
    try:
        items = rows(
            db,
            f"""
            SELECT MIN(equipo) AS equipo,
                   STRING_AGG(DISTINCT dominio, ', ') AS dominio,
                   STRING_AGG(DISTINCT ip_waf, ', ') AS ip_waf,
                   STRING_AGG(DISTINCT ip_publica, ', ') AS ip_publica,
                   STRING_AGG(DISTINCT ip_principal, ', ') AS ip_principal,
                   COUNT(*) AS aplicaciones,
                   BOOL_OR({WAF_SQL}) AS con_waf,
                   STRING_AGG(DISTINCT comentario, ' | ') AS comentario
            FROM {TABLE}
            WHERE 1 = 1 {where}
            GROUP BY LOWER(TRIM(equipo))
            ORDER BY MIN(equipo)
            """,
            params,
        )
        dominios = distinct_domains(db, where, params)
        equipos = [r["equipo"] for r in rows(db, f"SELECT DISTINCT TRIM(equipo) AS equipo FROM {TABLE} ORDER BY 1")]
    except SQLAlchemyError as exc:
        raise db_error(exc)

    return {
        "totales": {"servidores": len(items), "dominios": len(dominios)},
        "opciones": {"equipo": equipos},
        "items": items,
    }
