"""Pone al día un CVE ya registrado: vuelve a leer su aviso en GCVE y compara otra vez los equipos.

Sirve para los CVEs cargados antes de que se guardara qué sistemas no están afectados, y para cuando
el fabricante publica una corrección nueva. Solo se reemplazan las versiones afectadas y corregidas si
eran las que llenó la plataforma por sistema operativo; un texto escrito a mano o del Excel no se toca.
"""
import json
import re
from typing import Dict, List, Optional

from sqlalchemy import text

from . import cve_autocompletar as auto
from . import cve_gcve as gcve
from .correlacion import correlacionar
from .cves import AUDIT_TABLE, TABLE


def _por_sistema(trama: Optional[str]) -> bool:
    """True si todas las líneas de la trama son por sistema operativo (formato que arma la plataforma)."""
    partes = [p for p in re.split(r"[;\n]", trama or "") if p.strip()]
    return bool(partes) and len(auto.plataformas_desde_trama(trama)) == len(partes)


def _versiones_gcve(registro: dict, producto: str) -> Optional[Dict[str, str]]:
    afectados = (registro.get("containers", {}).get("cna", {}) or {}).get("affected") or []
    entradas = [a for a in afectados
                if str(a.get("packageName") or a.get("product") or "").split("/")[-1].strip().lower() == producto.strip().lower()]
    trama, corregida = gcve.texto_rangos(producto, gcve.rangos(entradas), gcve.sin_correccion(entradas), gcve.no_afectados(entradas))
    return {"trama_version_afectada": trama, "version_corregida": corregida or None} if _por_sistema(trama) else None


def actualizar(db, cve: dict, usuario: str, consultar=None) -> Dict:
    """No hace commit. Devuelve {campos, aviso, correlacion}."""
    cambios, aviso = {}, None
    if cve.get("cve_codigo") and cve.get("producto_validado") and _por_sistema(cve.get("trama_version_afectada")):
        try:
            registro = (consultar or gcve.consultar)(cve["cve_codigo"])
            nuevas = _versiones_gcve(registro, cve["producto_validado"]) if registro else None
            if nuevas:
                cambios = {k: v for k, v in nuevas.items() if v != cve.get(k)}
        except gcve.GcveError as exc:
            aviso = f"No se pudo leer GCVE; se comparó con las versiones ya guardadas. {exc}"
    if cambios:
        campos: List[str] = list(cambios)
        db.execute(text(f"UPDATE {TABLE} SET {', '.join(f'{k} = :{k}' for k in campos)}, actualizado_en = NOW() WHERE id = :id"),
                   {**cambios, "id": cve["id"]})
        db.execute(text(f"INSERT INTO {AUDIT_TABLE} (cve_id, usuario, evento, anterior, nuevo, comentario) "
                        "VALUES (:id, :u, 'EDICION', CAST(:a AS JSONB), CAST(:n AS JSONB), 'Versiones actualizadas desde GCVE')"),
                   {"id": cve["id"], "u": usuario, "a": json.dumps({k: cve.get(k) for k in campos}, ensure_ascii=False),
                    "n": json.dumps(cambios, ensure_ascii=False)})
    return {"campos": list(cambios), "aviso": aviso,
            "correlacion": correlacionar(db, usuario, "Nueva comparación con el inventario", cve_ids=[cve["id"]])}
