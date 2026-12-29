"""Correlación automática CVE ↔ equipos del inventario de activos expuestos.

Se ejecuta cada vez que entra o cambia algo:
- CVEs: alta manual, edición de producto o trama, importación del Excel.
- Inventario: carga por Excel, alta, edición o eliminación de una aplicación, edición del equipo.

Para cada CVE con producto (uno de la lista o, si no, su nombre tal cual) se buscan los equipos que lo tienen y se guardan como
activos con fuente «Inventario (automático)»: EN_RANGO si está afectado, NO_AFECTADO si el fabricante
lo descarta para el sistema del equipo (o ya tiene la corrección), POR_VALIDAR si no se puede asegurar (o si su versión es más antigua que las afectadas). La aplicabilidad de cada activo queda PENDIENTE (la confirma
el analista). Nunca se tocan los activos que vinieron del Excel de seguimiento ni los ya revisados.
"""
import json
import re
from typing import Dict, Iterable, List, Optional

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from . import cve_autocompletar as auto
from .cves import ACTIVOS_TABLE, AUDIT_TABLE, TABLE as CVES_TABLE
from .repository import TABLE as INVENTARIO_TABLE
from .repository import equipo_key, rows

FUENTE = auto.FUENTE_AUTOMATICA


def _cves(db, cve_ids: Optional[List[int]]) -> List[dict]:
    filtro = "AND id = ANY(:ids)" if cve_ids is not None else ""
    return rows(db, f"""
        SELECT id, id_origen, cve_codigo, nombre_alerta, producto_validado, trama_version_afectada, versiones_afectadas FROM {CVES_TABLE}
        WHERE COALESCE(aplicabilidad, 'PENDIENTE') <> 'NO_APLICA' {filtro}""",
        {"ids": list(cve_ids)} if cve_ids is not None else {})


def _otro_servidor(ip_seguimiento: Optional[str], ip_inventario: Optional[str]) -> bool:
    """El mismo nombre con otra IP (o con un comentario como «OCI - confirmar con GAS») no es el equipo del seguimiento."""
    una, otra = (ip_seguimiento or "").strip(), (ip_inventario or "").strip()
    return bool(una and otra) and una not in re.split(r"[;,\s]+", otra)


def correlacionar(db, usuario: str, motivo: str, cve_ids: Optional[Iterable[int]] = None,
                  equipos: Optional[Iterable[str]] = None) -> Dict:
    """Agrega, actualiza o retira los activos automáticos. No hace commit (va en la misma transacción).

    cve_ids: solo esos CVEs (None = todos). equipos: solo esos equipos (None = todos).
    Devuelve totales y el detalle por CVE."""
    ids = None if cve_ids is None else sorted({int(i) for i in cve_ids})
    claves = None if equipos is None else {equipo_key(e) for e in equipos if equipo_key(e)}
    resumen = {"cves": 0, "nuevos": 0, "actualizados": 0, "retirados": 0, "en_rango": 0, "por_validar": 0,
               "no_afectados": 0, "detalle": [], "sin_producto": []}
    if (ids is not None and not ids) or (claves is not None and not claves):
        return resumen
    cves = _cves(db, ids)
    if not cves:
        return resumen

    # Activos ya vinculados a estos CVEs (para no duplicar ni pisar los del Excel o los revisados).
    existentes: Dict[int, Dict[str, dict]] = {}
    for a in rows(db, f"""
            SELECT id, cve_id, equipo, ip, producto_detectado, version_detectada, confianza, justificacion,
                   aplicabilidad, fuente_deteccion
            FROM {ACTIVOS_TABLE} WHERE cve_id = ANY(:ids)""", {"ids": [c["id"] for c in cves]}):
        existentes.setdefault(a["cve_id"], {})[equipo_key(a["equipo"]) + "|" + (a["fuente_deteccion"] or "")] = dict(a)

    inventario: Dict[str, List[dict]] = {}  # un solo recorrido del inventario por producto
    for c in cves:
        producto, conocido = auto.producto_correlacionable(c.get("producto_validado"))
        if not producto:
            resumen["sin_producto"].append({"cve_id": c["id"], "id_origen": c.get("id_origen"),
                                            "cve": c.get("cve_codigo") or c.get("nombre_alerta"),
                                            "producto_validado": c.get("producto_validado")})
            continue
        if producto not in inventario:
            # Producto de la lista: por su patrón; otro (libvirt...): por su nombre, como «Buscar en GCVE».
            condicion, params = auto.filtro_inventario(producto, conocido)
            inventario[producto] = rows(db, f"""
                SELECT equipo, ip_principal, aplicacion, version FROM {INVENTARIO_TABLE}
                WHERE {condicion} AND version IS NOT NULL LIMIT 5000""", params)
        calculados = auto.activos_desde_inventario(inventario[producto], producto,
                                                   auto.rangos_desde_trama(c.get("trama_version_afectada")),
                                                   auto.plataformas_desde_trama(c.get("trama_version_afectada")),
                                                   c.get("trama_version_afectada"))
        # «Versiones en nuestros equipos»: se pone al día si lo llenó la plataforma (no si lo escribió alguien).
        if auto.es_texto_observadas(c.get("versiones_afectadas")):
            observadas = auto.versiones_observadas(inventario[producto], producto,
                                                   auto.rangos_desde_trama(c.get("trama_version_afectada")))
            if observadas != c["versiones_afectadas"]:
                db.execute(text(f"UPDATE {CVES_TABLE} SET versiones_afectadas = :v WHERE id = :id"),
                           {"v": observadas, "id": c["id"]})
        if claves is not None:
            calculados = [a for a in calculados if equipo_key(a["equipo"]) in claves]
        ya = existentes.get(c["id"], {})
        manuales = {k.split("|", 1)[0]: a.get("ip") for k, a in ya.items() if a["fuente_deteccion"] != FUENTE}
        automaticos = {k.split("|", 1)[0]: a for k, a in ya.items() if a["fuente_deteccion"] == FUENTE}

        nuevos, actualizados, retirados = [], [], []
        vistos = set()
        for a in calculados:
            k = equipo_key(a["equipo"])
            vistos.add(k)
            if k in manuales and not _otro_servidor(manuales[k], a["ip"]):
                continue  # ya lo trae el Excel de seguimiento
            previo = automaticos.get(k)
            if previo is None:
                db.execute(text(f"""
                    INSERT INTO {ACTIVOS_TABLE} (cve_id, equipo, ip, producto_detectado, version_detectada,
                                                 aplicabilidad, confianza, justificacion, fuente_deteccion)
                    VALUES (:cve_id, :equipo, :ip, :producto_detectado, :version_detectada,
                            'PENDIENTE', :confianza, :justificacion, :fuente)
                    ON CONFLICT (cve_id, equipo, producto_detectado) DO NOTHING"""),
                    {**a, "cve_id": c["id"], "fuente": FUENTE})
                nuevos.append(a)
            elif (previo["producto_detectado"], previo["version_detectada"], previo["confianza"], previo["justificacion"]) != (
                    a["producto_detectado"], a["version_detectada"], a["confianza"], a["justificacion"]) and previo["aplicabilidad"] == "PENDIENTE":
                db.execute(text(f"""
                    UPDATE {ACTIVOS_TABLE} SET ip = :ip, producto_detectado = :producto_detectado, version_detectada = :version_detectada, confianza = :confianza,
                           justificacion = :justificacion, fecha_comprobacion = NOW() WHERE id = :id"""),
                    {**a, "id": previo["id"]})
                actualizados.append(a)
        # El equipo ya no tiene el producto (se cambió la versión, se borró la aplicación o se renombró):
        # se retira el activo automático, salvo que el analista ya lo haya revisado.
        for k, previo in automaticos.items():
            if k in vistos or (claves is not None and k not in claves) or previo["aplicabilidad"] != "PENDIENTE":
                continue
            db.execute(text(f"DELETE FROM {ACTIVOS_TABLE} WHERE id = :id"), {"id": previo["id"]})
            retirados.append(previo["equipo"])

        if nuevos or actualizados or retirados:
            cambio = {"producto": producto,
                      "nuevos": [a["equipo"] for a in nuevos], "actualizados": [a["equipo"] for a in actualizados],
                      "retirados": retirados}
            db.execute(text(
                f"INSERT INTO {AUDIT_TABLE} (cve_id, usuario, evento, anterior, nuevo, comentario) "
                "VALUES (:cve_id, :usuario, 'CORRELACION_AUTOMATICA', NULL, CAST(:nuevo AS JSONB), :comentario)"),
                {"cve_id": c["id"], "usuario": usuario, "nuevo": json.dumps(cambio, ensure_ascii=False),
                 "comentario": f"{motivo}: {len(nuevos)} equipo(s) agregado(s), {len(actualizados)} actualizado(s), "
                               f"{len(retirados)} retirado(s)"[:1000]})
            resumen["cves"] += 1
        resumen["nuevos"] += len(nuevos)
        resumen["actualizados"] += len(actualizados)
        resumen["retirados"] += len(retirados)
        resumen["en_rango"] += sum(1 for a in nuevos if a["confianza"] == auto.EN_RANGO)
        resumen["por_validar"] += sum(1 for a in nuevos if a["confianza"] == auto.POR_VALIDAR)
        resumen["no_afectados"] += sum(1 for a in nuevos if a["confianza"] == auto.NO_AFECTADO)
        resumen["detalle"].append({"cve_id": c["id"], "id_origen": c.get("id_origen"),
                                   "cve": c.get("cve_codigo") or c.get("nombre_alerta"),
                                   "producto": producto, "equipos": len(calculados),
                                   "nuevos": len(nuevos), "actualizados": len(actualizados), "retirados": len(retirados),
                                   "en_rango": sum(1 for a in calculados if a["confianza"] == auto.EN_RANGO)})
    return resumen


def correlacionar_seguro(db, usuario: str, motivo: str, **kwargs) -> Dict:
    """Igual que correlacionar, pero si falla (por ejemplo, faltan las tablas de CVEs) no tumba la
    operación del inventario: se deshace solo la correlación (savepoint) y se informa el error."""
    nested = db.begin_nested() if hasattr(db, "begin_nested") else None
    try:
        r = correlacionar(db, usuario, motivo, **kwargs)
        if nested is not None:
            nested.commit()
        return r
    except SQLAlchemyError as exc:
        if nested is not None:
            nested.rollback()
        print(f"[activos-expuestos/correlacion] no se pudo correlacionar: {exc.__class__.__name__}: {exc}")
        return {"error": "No se pudo correlacionar con los CVEs (revise que las tablas de CVEs existan)."}
