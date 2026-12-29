"""Un CVE = un registro. Reglas para actualizar el que ya existe en vez de crear otro.

El CVE se reconoce por su número (CVE-AAAA-NNNN), no por el ID de la plataforma ni por el producto.
- SE_ACTUALIZAN: datos de la gestión. Si el archivo trae otro valor, reemplaza al de la plataforma.
- SE_COMPLETAN: datos técnicos (versiones, producto, CVSS...). Solo se llenan si faltan, para que un
  Excel antiguo no pise lo que se trajo de GCVE.
- Una celda vacía del archivo nunca borra un dato. El motivo del cambio de estado es opcional.
"""
import json
import re
import unicodedata
from typing import Dict, List, Optional

from sqlalchemy import text

from .correlacion import correlacionar
from .cve_autocompletar import FUENTE_AUTOMATICA
from . import evidencias
from .cves import ACTIVOS_TABLE, ARCHIVO_TABLE, AUDIT_TABLE, FUENTES_TABLE, TABLE
from .repository import rows

SE_ACTUALIZAN = ("criticidad", "exposicion", "responsable_tecnico", "duenio_aplicacion", "dependencia",
                 "accion_preventiva", "remediacion_definitiva", "proximo_paso", "observacion")
SE_COMPLETAN = ("producto_componente", "producto_validado", "servicio_afectado", "cvss", "fecha_deteccion",
                "trama_version_afectada", "versiones_afectadas", "version_corregida", "impacto",
                "observacion_correlacion", "evidencia_referencia")
# Si cambian, hay que volver a comparar los equipos.
RECORRELACIONAN = {"producto_validado", "trama_version_afectada", "versiones_afectadas"}
_TECNICOS = ("producto_validado", "trama_version_afectada", "versiones_afectadas", "version_corregida",
             "impacto", "cvss", "criticidad")
_ORDEN_ESTADO = {"PENDIENTE": 0, "EN_VALIDACION": 1, "MITIGADO_TEMPORAL": 2, "MITIGADO": 3}
# Textos que se escriben cuando el dato todavía no se conoce: cuentan como vacío.
_SIN_DATO = re.compile(r"(pendiente|n/?[ad]|no aplica|no identificadas?|no disponible|sin (datos?|informacion)|por definir|"
                       r"-+|—|revisar producto|pendiente de identificar.*|no asignar.*)\.?", re.DOTALL)


def _plano(v) -> str:
    t = unicodedata.normalize("NFKD", " ".join(str(v if v is not None else "").split())).lower()
    return "".join(c for c in t if not unicodedata.combining(c))


def vacio(v) -> bool:
    t = _plano(v)
    return not t or bool(_SIN_DATO.fullmatch(t))


def _iguales(campo: str, a, b) -> bool:
    if campo == "criticidad":
        return _plano(a) == _plano(b)
    if campo == "cvss":
        return a is not None and b is not None and float(a) == float(b)
    return " ".join(str(a if a is not None else "").split()) == " ".join(str(b if b is not None else "").split())


def codigo(v: Optional[str]) -> Optional[str]:
    return (v or "").strip().upper() or None


# ---------------------------------------------------------------------------
# Archivo
# ---------------------------------------------------------------------------
def unir_repetidos(registros: List[dict]) -> tuple:
    """(registros con un solo renglón por número de CVE, avisos). De las filas repetidas manda el último
    valor escrito; lo que falte en la última se toma de las anteriores. Se conserva el primer ID."""
    salida, por_codigo, avisos, veces = [], {}, [], {}
    for r in registros:
        c = codigo(r.get("cve_codigo"))
        previo = por_codigo.get(c) if c else None
        if previo is None:
            r = dict(r)
            salida.append(r)
            if c:
                por_codigo[c], veces[c] = r, [r.get("id_origen") or "sin ID"]
            continue
        veces[c].append(r.get("id_origen") or "sin ID")
        for k, v in r.items():
            if k == "id_origen":
                previo[k] = previo.get(k) or v
            elif k in ("_activos", "_fuentes"):
                clave = (lambda x: (x["equipo"].lower(), x["producto_detectado"])) if k == "_activos" else (lambda x: x["url"])
                ya = {clave(x) for x in previo.get(k) or []}
                previo[k] = (previo.get(k) or []) + [x for x in v or [] if clave(x) not in ya]
            elif k in ("estado", "estado_reportado", "estado_archivo"):
                if r.get("estado_archivo") or not previo.get("estado_archivo"):
                    previo[k] = v
            elif not vacio(v) or vacio(previo.get(k)):
                previo[k] = v
    for c, ids in veces.items():
        if len(ids) > 1:
            avisos.append(f"{c} viene en {len(ids)} filas del archivo ({', '.join(ids)}): se juntan en un solo registro")
    return salida, avisos


def cambios_de(actual: dict, nuevo: dict) -> tuple:
    """({campo: valor nuevo}, aviso o None) para dejar el registro existente como dice el archivo."""
    cambios = {}
    for k in SE_ACTUALIZAN:
        if not vacio(nuevo.get(k)) and not _iguales(k, actual.get(k), nuevo[k]):
            cambios[k] = nuevo[k]
    for k in SE_COMPLETAN:
        if not vacio(nuevo.get(k)) and vacio(actual.get(k)):
            cambios[k] = nuevo[k]
    # Lo revisado por el analista no se cambia; solo se completa lo que sigue pendiente.
    for k in ("aplicabilidad", "correlacion_estado"):
        if (actual.get(k) or "PENDIENTE") == "PENDIENTE" and (nuevo.get(k) or "PENDIENTE") not in ("PENDIENTE", "SIN_DATOS"):
            cambios[k] = nuevo[k]
    aviso, estado = None, nuevo.get("estado_archivo")
    if estado and estado != actual["estado"]:
        if actual.get("manual") and _ORDEN_ESTADO[estado] < _ORDEN_ESTADO[actual["estado"]]:
            aviso = ("su estado se cambió a mano en la plataforma y el archivo trae uno anterior "
                     f"(«{nuevo.get('estado_reportado')}»); se mantiene el de la plataforma")
        else:
            cambios["estado"] = estado
            cambios["estado_reportado"] = nuevo.get("estado_reportado")
            if not vacio(nuevo.get("evidencia_referencia")):  # la que respalda el estado nuevo
                cambios["evidencia_referencia"] = nuevo["evidencia_referencia"]
    return cambios, aviso


# ---------------------------------------------------------------------------
# Plataforma
# ---------------------------------------------------------------------------
def registrados(db, cve: str) -> List[dict]:
    """Registros con ese número de CVE, del más antiguo al más nuevo."""
    return [dict(r) for r in rows(db, f"SELECT * FROM {TABLE} WHERE UPPER(TRIM(cve_codigo)) = :c ORDER BY id", {"c": codigo(cve)})]


def _json(v) -> str:
    return json.dumps(v, ensure_ascii=False, default=str)


def guardar_cambios(db, cve_id: int, actual: dict, cambios: dict, usuario: str, evento: str, comentario: Optional[str]) -> None:
    """Actualiza el registro y deja el antes y el después en su historial. No hace commit."""
    db.execute(text(f"INSERT INTO {AUDIT_TABLE} (cve_id, usuario, evento, anterior, nuevo, comentario) "
                    "VALUES (:cve_id, :usuario, :evento, CAST(:anterior AS JSONB), CAST(:nuevo AS JSONB), :comentario)"),
               {"cve_id": cve_id, "usuario": usuario, "evento": evento, "anterior": _json({k: actual.get(k) for k in cambios}),
                "nuevo": _json(cambios), "comentario": comentario})
    db.execute(text(f"UPDATE {TABLE} SET {', '.join(f'{k} = :{k}' for k in cambios)}, actualizado_en = NOW() WHERE id = :id"),
               {**cambios, "id": cve_id})


def archivar_y_borrar(db, fila: dict, usuario: str, comentario: str) -> int:
    """Guarda el historial y la fila completa en el archivo de eliminados y borra el CVE. Devuelve sus equipos.
    No hace commit."""
    cve_id = fila["id"]
    activos = rows(db, f"""
        SELECT equipo, ip, producto_detectado, version_detectada, aplicabilidad, confianza, fuente_deteccion
        FROM {ACTIVOS_TABLE} WHERE cve_id = :id ORDER BY equipo""", {"id": cve_id})
    fuentes = rows(db, f"SELECT url, proveedor FROM {FUENTES_TABLE} WHERE cve_id = :id ORDER BY id", {"id": cve_id})
    ident = {"id": cve_id, "id_origen": fila.get("id_origen"), "cve_codigo": fila.get("cve_codigo"),
             "nombre_alerta": fila.get("nombre_alerta")}
    # 1) Su historial pasa al archivo (la tabla de auditoría se borra en cascada con el CVE).
    db.execute(text(f"""
        INSERT INTO {ARCHIVO_TABLE} (auditoria_id, cve_id, id_origen, cve_codigo, nombre_alerta, usuario,
                                     evento, anterior, nuevo, comentario, fecha)
        SELECT a.id, a.cve_id, :id_origen, :cve_codigo, :nombre_alerta, a.usuario, a.evento, a.anterior,
               a.nuevo, a.comentario, a.fecha
        FROM {AUDIT_TABLE} a WHERE a.cve_id = :id"""), ident)
    # 2) La eliminación, con la fila completa, sus equipos y sus fuentes.
    anterior = {k: v for k, v in fila.items() if k != "id"}
    anterior["equipos_relacionados"] = [dict(a) for a in activos]
    anterior["fuentes"] = [dict(f) for f in fuentes]
    suyas = evidencias.de_cves(db, [cve_id])
    if suyas:
        anterior["evidencias"] = suyas
    db.execute(text(f"""
        INSERT INTO {ARCHIVO_TABLE} (auditoria_id, cve_id, id_origen, cve_codigo, nombre_alerta, usuario,
                                     evento, anterior, nuevo, comentario, fecha)
        VALUES (NULL, :id, :id_origen, :cve_codigo, :nombre_alerta, :usuario, 'ELIMINACION',
                CAST(:anterior AS JSONB), NULL, :comentario, NOW())"""),
        {**ident, "usuario": usuario, "anterior": _json(anterior), "comentario": comentario})
    # 3) El CVE (sus equipos, fuentes y auditoría se van en cascada).
    db.execute(text(f"DELETE FROM {TABLE} WHERE id = :id"), {"id": cve_id})
    return len(activos)


def codigos_duplicados(db) -> List[str]:
    return [r["c"] for r in rows(db, f"""
        SELECT UPPER(TRIM(cve_codigo)) AS c FROM {TABLE} WHERE NULLIF(TRIM(cve_codigo), '') IS NOT NULL
        GROUP BY 1 HAVING COUNT(*) > 1 ORDER BY 1""")]


def unir_registrados(db, cve: str, usuario: str) -> Optional[Dict]:
    """Junta los registros repetidos de un CVE en el más antiguo. No hace commit.

    - Gestión (responsable, acciones, estado...): la del más antiguo; lo que le falte, de los demás.
      Una fila marcada «REVISAR PRODUCTO» se usa al final, porque traía datos de otro producto.
    - Datos técnicos: los del registro que se trajo de GCVE, si hay uno.
    - Estado: el último que alguien cambió a mano; si nadie lo cambió, el del registro principal.
    - Equipos, fuentes y evidencias de todos se conservan. Los repetidos quedan en el historial de eliminados."""
    filas = registrados(db, cve)
    if len(filas) < 2:
        return None
    queda, resto = filas[0], filas[1:]
    ids = [f["id"] for f in filas]
    gestion = sorted(filas, key=lambda f: ("REVISAR PRODUCTO" in (f.get("revision") or "").upper(), f["id"]))
    de_gcve = {r["cve_id"] for r in rows(db, f"SELECT cve_id FROM {FUENTES_TABLE} WHERE cve_id = ANY(:ids) AND url ILIKE '%gcve.eu/%'", {"ids": ids})}
    tecnica = sorted((f for f in filas if f["id"] in de_gcve), key=lambda f: -f["id"]) + gestion
    primero = lambda lista, k: next((f[k] for f in lista if not vacio(f.get(k))), queda.get(k))

    final = {k: primero(tecnica if k in _TECNICOS else gestion, k)
             for k in dict.fromkeys(SE_ACTUALIZAN + SE_COMPLETAN + ("revision",)) if k in queda}
    final["nombre_alerta"] = next((f["nombre_alerta"] for f in gestion if not vacio(f.get("nombre_alerta"))
                                   and codigo(f["nombre_alerta"]) != codigo(cve)), queda["nombre_alerta"])
    for k in ("aplicabilidad", "correlacion_estado"):
        final[k] = next((f[k] for f in gestion if f.get(k) not in (None, "PENDIENTE", "INCONSISTENTE")), gestion[0][k])
    manual = rows(db, f"SELECT cve_id FROM {AUDIT_TABLE} WHERE cve_id = ANY(:ids) AND evento = 'ESTADO_MANUAL' ORDER BY fecha DESC, id DESC LIMIT 1", {"ids": ids})
    del_estado = next(f for f in filas if f["id"] == manual[0]["cve_id"]) if manual else gestion[0]
    for k in ("estado", "estado_reportado", "verificado_por", "verificado_en"):
        final[k] = del_estado.get(k)
    if manual and del_estado.get("evidencia_referencia"):
        final["evidencia_referencia"] = del_estado["evidencia_referencia"]
    cambios = {k: v for k, v in final.items() if not (_iguales(k, queda.get(k), v) if v is not None else queda.get(k) is None)}

    nombres = ", ".join(f["id_origen"] for f in resto)
    for f in resto:
        # Se archiva completo antes de mover sus equipos y fuentes al registro que queda.
        hijos = {t: [dict(r) for r in rows(db, f"SELECT * FROM {t} WHERE cve_id = :id ORDER BY id", {"id": f["id"]})]
                 for t in (ACTIVOS_TABLE, FUENTES_TABLE)}
        evidencias.mover(db, f["id"], queda["id"])
        archivar_y_borrar(db, f, usuario, f"Repetido: {cve} se unió con {queda['id_origen']}")
        for a in hijos[ACTIVOS_TABLE]:
            if a["fuente_deteccion"] == FUENTE_AUTOMATICA and a["aplicabilidad"] == "PENDIENTE":
                continue  # se vuelve a calcular abajo
            db.execute(text(f"""
                INSERT INTO {ACTIVOS_TABLE} (cve_id, equipo, ip, producto_detectado, version_detectada, aplicabilidad,
                                             confianza, justificacion, fuente_deteccion, fecha_comprobacion)
                VALUES (:cve_id, :equipo, :ip, :producto_detectado, :version_detectada, :aplicabilidad,
                        :confianza, :justificacion, :fuente_deteccion, :fecha_comprobacion) ON CONFLICT DO NOTHING"""),
                {**{k: v for k, v in a.items() if k != "id"}, "cve_id": queda["id"]})
        for x in hijos[FUENTES_TABLE]:
            db.execute(text(f"""
                INSERT INTO {FUENTES_TABLE} (cve_id, url, proveedor, fecha_consulta, datos_json, version_rango_normalizada)
                VALUES (:cve_id, :url, :proveedor, :fecha_consulta, CAST(:datos AS JSONB), :rango) ON CONFLICT DO NOTHING"""),
                {"cve_id": queda["id"], "url": x["url"], "proveedor": x["proveedor"], "fecha_consulta": x["fecha_consulta"],
                 "datos": None if x["datos_json"] is None else _json(x["datos_json"]), "rango": x["version_rango_normalizada"]})
    # Un equipo que ya viene del seguimiento no se repite como automático.
    db.execute(text(f"""
        DELETE FROM {ACTIVOS_TABLE} a WHERE a.cve_id = :id AND a.fuente_deteccion = :auto AND a.aplicabilidad = 'PENDIENTE'
        AND EXISTS (SELECT 1 FROM {ACTIVOS_TABLE} m WHERE m.cve_id = a.cve_id AND m.fuente_deteccion IS DISTINCT FROM :auto
                    AND LOWER(TRIM(m.equipo)) = LOWER(TRIM(a.equipo)))"""), {"id": queda["id"], "auto": FUENTE_AUTOMATICA})
    comentario = f"Se unió con {nombres}: era el mismo CVE repetido"
    if cambios:
        guardar_cambios(db, queda["id"], queda, cambios, usuario, "EDICION", comentario)
    correlacionar(db, usuario, "Unión de CVE repetido", cve_ids=[queda["id"]])
    return {"cve": cve, "queda": queda["id_origen"], "unidos": [f["id_origen"] for f in resto], "cambios": cambios,
            "estado": final["estado"]}
