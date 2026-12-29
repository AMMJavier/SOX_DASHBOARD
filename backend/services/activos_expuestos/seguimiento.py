"""Etiqueta los equipos de un CVE que vienen de la observación del seguimiento (Excel).

La correlación automática no los compara. Aquí, solo al mostrarlos (no se guarda nada):
- Si es un equipo que ya salió por el inventario (misma IP o mismo nombre), se une a esa fila y se anota.
- Si no, se compara con la misma regla: primero con la versión del inventario y, si no está, con la de la observación.
- A los que quedan por confirmar se les aplica la evidencia que registró el analista (evidencias.py).
"""
import re
from typing import Dict, List, Optional

from . import cve_autocompletar as auto
from . import evidencias
from .cves import ACTIVOS_TABLE
from .repository import TABLE as INVENTARIO_TABLE
from .repository import equipo_key, rows

_IP = re.compile(r"\d+(?:\.\d+){3}")
_ORDEN = (auto.EN_RANGO, auto.POR_VALIDAR, auto.NO_AFECTADO)


def _producto(texto: Optional[str]):
    """Como la correlación automática, pero «CPython» es el mismo Python del inventario."""
    return auto.producto_correlacionable(re.sub(r"\bCPython\b", "Python", texto or "", flags=re.IGNORECASE))


def _ips(v: Optional[str]) -> set:
    return set(_IP.findall(v or ""))


def _mismo(a: dict, equipo: str, ip: Optional[str]) -> int:
    """0: no es el mismo. Una IP igual vale más que el nombre; con IPs distintas, el nombre solo no basta."""
    suyas, otras = _ips(a["ip"]), _ips(ip)
    nombre = equipo_key(a["equipo"]) == equipo_key(equipo)
    if suyas & otras:
        return 3 if nombre else 2
    return 1 if nombre and not (suyas and otras) else 0


def _del_inventario(db, producto: str, conocido: bool, manuales: List[dict]) -> List[dict]:
    condicion, params = auto.filtro_inventario(producto, conocido)
    return [dict(f) for f in rows(db, f"""
        SELECT equipo, ip_principal, aplicacion, version FROM {INVENTARIO_TABLE}
        WHERE {condicion} AND version IS NOT NULL
          AND (LOWER(TRIM(equipo)) = ANY(:equipos) OR string_to_array(REPLACE(ip_principal, ' ', ''), ';') && CAST(:ips AS text[]))""",
        {**params, "equipos": sorted({equipo_key(a["equipo"]) for a in manuales}),
         "ips": sorted({ip for a in manuales for ip in _ips(a["ip"])})})]


def _comparar(cve: dict, a: dict, producto: Optional[str], inventario: List[dict]) -> dict:
    """confianza, justificacion (y versión, si la dio el inventario) de un equipo del seguimiento."""
    if not producto:
        return {"confianza": auto.POR_VALIDAR,
                "justificacion": "Falta confirmar: el CVE no tiene un producto que se pueda comparar automáticamente."}
    trama = cve.get("trama_version_afectada")

    def evaluar(filas):
        r = auto.activos_desde_inventario(filas, producto, auto.rangos_desde_trama(trama),
                                          auto.plataformas_desde_trama(trama), trama)
        return r[0] if r else None

    grado = max((_mismo(a, f["equipo"], f["ip_principal"]) for f in inventario), default=0)
    if grado:
        suyas = [{**f, "equipo": a["equipo"]} for f in inventario if _mismo(a, f["equipo"], f["ip_principal"]) == grado]
        r = evaluar(suyas)
        if r:
            return {k: r[k] for k in ("confianza", "justificacion", "version_detectada")}
    detectado = a.get("producto_detectado") or ""
    clave = auto.clave_producto(producto)
    es_el_producto = (_producto(detectado)[0] == producto
                      or re.search(rf"(?<![A-Za-z]){re.escape(clave)}(?![A-Za-z])", detectado, re.IGNORECASE))
    versiones = [v for v in re.split(r"\s*/\s*", a.get("version_detectada") or "") if v]
    exactas = [v for v in versiones if v.count(".") >= 2]  # «3.9» es una rama: no dice si ya tiene la corrección
    r = evaluar([{"equipo": a["equipo"], "ip_principal": a["ip"], "aplicacion": clave, "version": v}
                 for v in exactas]) if es_el_producto and exactas else None
    if r:
        return {"confianza": r["confianza"],
                "justificacion": f"{r['justificacion']} Versión tomada de la observación del seguimiento."}
    if es_el_producto and versiones:
        return {"confianza": auto.POR_VALIDAR,
                "justificacion": f"Falta confirmar: el seguimiento solo indica «{detectado}», sin la versión exacta."}
    return {"confianza": auto.POR_VALIDAR,
            "justificacion": f"Falta confirmar: el seguimiento lo relaciona con el CVE, pero no indica su versión de {producto}."}


def etiquetar(db, cves: List[dict]) -> Dict[int, List[dict]]:
    """Activos de cada CVE con los del seguimiento ya comparados y sin repetidos: {cve_id: [activos]}."""
    activos: Dict[int, List[dict]] = {c["id"]: [] for c in cves}
    if not cves:
        return activos
    for a in rows(db, f"""
            SELECT id, cve_id, equipo, ip, producto_detectado, version_detectada, aplicabilidad,
                   confianza, justificacion, fuente_deteccion, fecha_comprobacion
            FROM {ACTIVOS_TABLE} WHERE cve_id = ANY(:ids) ORDER BY id""", {"ids": list(activos)}):
        activos[a["cve_id"]].append(dict(a))

    es_auto = lambda a: a["fuente_deteccion"] == auto.FUENTE_AUTOMATICA
    # Un CVE marcado como «No aplica» no se compara, igual que en la correlación automática.
    comparables = [c for c in cves if (c.get("aplicabilidad") or "PENDIENTE") != "NO_APLICA"
                   and any(not es_auto(a) for a in activos[c["id"]])]
    productos = {c["id"]: _producto(c.get("producto_validado")) for c in comparables}
    inventario = {}
    for p in {p for p in productos.values() if p[0]}:
        manuales = [a for c in comparables if productos[c["id"]] == p for a in activos[c["id"]] if not es_auto(a)]
        inventario[p] = _del_inventario(db, *p, manuales)

    for c in comparables:
        p = productos[c["id"]]
        automaticos = [a for a in activos[c["id"]] if es_auto(a)]
        quedan = []
        for a in (x for x in activos[c["id"]] if not es_auto(x)):
            nuevo = _comparar(c, a, p[0], inventario.get(p, []))
            parecidos = [(x, _mismo(a, x["equipo"], x["ip"])) for x in automaticos]
            igual, grado = max(parecidos, key=lambda x: x[1], default=(None, 0))
            # Se une solo si no se pierde nada: sin revisión propia y con el mismo resultado (o sin versión que comparar).
            if grado and (a["aplicabilidad"] or "PENDIENTE") == "PENDIENTE" and (
                    nuevo["confianza"] == igual["confianza"] or not a["version_detectada"]):
                nota = a["equipo"] + (f" ({a['producto_detectado']})" if a["producto_detectado"] else "")
                if nota not in igual.setdefault("seguimiento", []):
                    igual["seguimiento"].append(nota)
                continue
            quedan.append({**a, **nuevo})
        activos[c["id"]] = automaticos + quedan
    evidencias.aplicar(db, activos)
    for lista in activos.values():
        for a in lista:
            a.pop("cve_id")
        lista.sort(key=lambda a: (_ORDEN.index(a["confianza"]) if a["confianza"] in _ORDEN else 1,
                                  a["producto_detectado"] or "", a["equipo"].lower()))
    return activos
