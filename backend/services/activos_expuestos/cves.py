"""CVEs de Activos expuestos: semáforo (estado) y lectura del Excel de seguimiento.

Semáforo de 4 estados (decisión del equipo, 10-12-2026):
- MITIGADO (verde) y MITIGADO_TEMPORAL (amarillo): se conserva el estado que trae el
  registro original (hoja «Fuente original» del Excel).
- PENDIENTE (rojo): requiere atención y no tiene mitigación aplicada.
- EN_VALIDACION (naranja): todavía se verifica la aplicabilidad o el tratamiento.
Desde la web el estado solo cambia por /cves/{id}/estado, con motivo (y evidencia si se
marca como mitigado); cada cambio queda en la auditoría.
- Un número de CVE es un solo registro: si ya existe se actualiza (cve_sincronizar.py), no se crea otro.
- Si no hay dato verificado se deja vacío / «por validar»; nunca se inventan versiones.
"""
import csv
import io
import re
from datetime import date, timedelta
from typing import Dict, List, Optional

from services.activos_expuestos.archivo_reader import DELIMITERS, ArchivoError, _decode, normalize_header, xlsx_sheets

TABLE = "expuestos_cves"
ACTIVOS_TABLE = "expuestos_cve_activos"
FUENTES_TABLE = "expuestos_cve_fuentes"
AUDIT_TABLE = "expuestos_cve_auditoria"
# Historial de los CVEs eliminados (activos_expuestos_cves_eliminacion.sql).
ARCHIVO_TABLE = "expuestos_cve_auditoria_archivo"

# Eventos que se muestran como historial de cambios: solo cambios sobre un CVE que ya existía.
# El alta (CREACION, IMPORTACION), la correlación automática y la migración de estados se siguen
# guardando en la auditoría, pero no son cambios: el CVE recién cargado no tenía un «antes».
EVENTOS_HISTORIAL = ("EDICION", "ESTADO_MANUAL", "CORRELACION", "SINCRONIZACION", "EVIDENCIA", "ELIMINACION")
EVENTOS_REGISTRO = ("CREACION", "IMPORTACION")

# Orden de urgencia: rojo, naranja, amarillo, verde.
ESTADOS = ("PENDIENTE", "EN_VALIDACION", "MITIGADO_TEMPORAL", "MITIGADO")
# Marcar como mitigado desde la web exige evidencia.
ESTADOS_CON_EVIDENCIA = ("MITIGADO_TEMPORAL", "MITIGADO")
APLICABILIDADES = ("PENDIENTE", "APLICABLE", "NO_APLICA")
CORRELACIONES = ("PENDIENTE", "CONFIRMADA", "POSIBLE", "SIN_DATOS", "INCONSISTENTE", "NO_APLICA")

# Campos de texto editables desde la web (el estado y las verificaciones van por endpoints propios).
EDITABLES = (
    "servicio_afectado", "producto_validado", "criticidad", "exposicion",
    "responsable_tecnico", "duenio_aplicacion", "trama_version_afectada",
    "versiones_afectadas", "version_corregida", "accion_preventiva",
    "remediacion_definitiva", "observacion", "proximo_paso", "impacto",
)

CVE_RE = re.compile(r"^CVE-\d{4}-\d{4,}$")


_SIN_TILDES = str.maketrans("áéíóúü", "aeiouu")
# Mismo orden y mismas palabras que backend/sql/postgres/activos_expuestos_cves_estados.sql
_RE_PENDIENTE = re.compile(r"\b(no|sin) mitig|pendiente|abierto|en riesgo|sin atender")
_RE_MITIGADO = re.compile(r"mitigad|remediad|corregid|cerrad|resuelt|parchad")
_RE_VALIDACION = re.compile(r"valid|revis|verific|analisis|evaluac|proceso")


def estado_desde_texto(texto: Optional[str]) -> Optional[str]:
    """Traduce el estado escrito en el seguimiento («Mitigado temporalmente», «Mitigado »...)."""
    t = " ".join(str(texto or "").lower().translate(_SIN_TILDES).split())
    if not t:
        return None
    if _RE_PENDIENTE.search(t):
        return "PENDIENTE"
    if "temporal" in t:
        return "MITIGADO_TEMPORAL"
    if _RE_MITIGADO.search(t):
        return "MITIGADO"
    if _RE_VALIDACION.search(t):
        return "EN_VALIDACION"
    return None


def estado_inicial(f: dict) -> str:
    """Estado al importar: el del registro original; si no trae uno reconocible, pendiente
    solo cuando ya se confirmó que aplica y no hay acción, y en validación en otro caso."""
    estado = estado_desde_texto(f.get("estado_reportado"))
    if estado:
        return estado
    if (f.get("aplicabilidad") == "APLICABLE" and f.get("correlacion_estado") == "CONFIRMADA"
            and not (f.get("accion_preventiva") or "").strip()):
        return "PENDIENTE"
    return "EN_VALIDACION"


# ---------------------------------------------------------------------------
# Lectura del Excel de seguimiento (hojas «CVEs Portal», «Correlación CVE», «Fuente original»)
# ---------------------------------------------------------------------------
_HOJAS = {
    "portal": {"cve", "servicio_afectado", "trama_de_version_afectada", "version_corregida"},
    "correlacion": {"id_origen", "revision", "producto_validado"},
    "fuente": {"id", "cve_alerta", "producto_o_componente"},
}
_HOST_IP = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*;\s*([0-9A-Fa-f.:]+)\s*$")
_VERSION = re.compile(r"\d+(?:\.\d+)+")


def _txt(value) -> Optional[str]:
    if value is None:
        return None
    text = str(value).replace("\r\n", "\n").replace("\r", "\n").strip()
    return text or None


def _header(rows: List[list], required: set) -> Optional[tuple]:
    for idx, row in enumerate(rows[:10]):
        names = {normalize_header(v): i for i, v in enumerate(row) if v is not None and str(v).strip()}
        if required <= set(names):
            return idx, names
    return None


def _data(rows: List[list], idx: int, names: Dict[str, int]) -> List[dict]:
    out = []
    for row in rows[idx + 1:]:
        record = {k: _txt(row[i]) if i < len(row) else None for k, i in names.items()}
        if any(record.values()):
            out.append(record)
    return out


def _cvss(value) -> Optional[float]:
    try:
        number = float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None
    return number if 0 <= number <= 10 else None


def _fecha(value) -> Optional[date]:
    text = _txt(value)
    if not text:
        return None
    if re.fullmatch(r"\d{4,5}(\.0+)?", text):  # número de serie de Excel
        return date(1899, 12, 30) + timedelta(days=int(float(text)))
    match = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2}).*", text)
    if match:
        return date(*map(int, match.groups()))
    match = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", text)
    if match:
        d, m, y = map(int, match.groups())
        return date(y, m, d)
    return None


def _aplicabilidad(value) -> str:
    text = normalize_header(value or "")
    if text.startswith("no_aplica"):
        return "NO_APLICA"
    if text.startswith("aplica"):
        return "APLICABLE"
    return "PENDIENTE"


def correlacion_desde_revision(revision: Optional[str], cve_codigo: Optional[str]) -> str:
    text = (revision or "").upper()
    if not cve_codigo or "SIN CVE" in text:
        return "SIN_DATOS"
    if "REVISAR" in text or "INCONSIST" in text:
        return "INCONSISTENTE"
    if "CONFIRM" in text:
        return "CONFIRMADA"
    if "VALIDAR" in text or "POSIBLE" in text:
        return "POSIBLE"
    return "PENDIENTE"


def activos_desde_observacion(texto: Optional[str]) -> List[dict]:
    """Líneas «equipo;ip» de la observación; la línea anterior sin IP es su contexto."""
    activos, contexto, vistos = [], "", set()
    for line in (texto or "").split("\n"):
        match = _HOST_IP.match(line)
        if not match:
            if line.strip():
                contexto = line.strip()
            continue
        producto = contexto.split("·")[0].strip()[:500]
        key = (match.group(1).lower(), producto)
        if key in vistos:
            continue
        vistos.add(key)
        versiones = _VERSION.findall(producto)
        activos.append({
            "equipo": match.group(1),
            "ip": match.group(2),
            "producto_detectado": producto,
            "version_detectada": " / ".join(versiones) or None,
            "justificacion": contexto or None,
        })
    return activos


# Una sola tabla: encabezado (sin tildes ni símbolos) -> campo.
_COLUMNAS = {
    "alerta": ("cve", "cve_alerta", "codigo_cve", "cve_codigo", "codigo", "numero_cve", "numero_de_cve"),
    "id_origen": ("id", "id_origen"),
    "nombre_alerta": ("nombre", "nombre_de_la_alerta", "nombre_alerta", "alerta"),
    "producto_componente": ("producto_o_componente", "componente"),
    "producto_validado": ("producto", "producto_validado"),
    "servicio_afectado": ("servicio_afectado", "activo_o_servicio_afectado"),
    "criticidad": ("criticidad", "severidad"),
    "cvss": ("cvss",),
    "exposicion": ("exposicion",),
    "responsable_tecnico": ("responsable_tecnico", "responsable"),
    "duenio_aplicacion": ("dueno_del_servicio_aplicacion", "dueno_del_servicio", "dueno_de_la_aplicacion", "dueno", "duenio_aplicacion"),
    "dependencia": ("dependencia_coordinacion", "dependencia"),
    "fecha_deteccion": ("fecha_deteccion", "fecha_de_deteccion"),
    "aplicabilidad": ("validacion_de_aplicabilidad", "aplicabilidad"),
    "impacto": ("impacto",),
    "trama_version_afectada": ("trama_de_version_afectada", "version_afectada"),
    "versiones_afectadas": ("versiones_en_nuestros_equipos",),
    "version_corregida": ("version_corregida",),
    "accion_preventiva": ("accion_preventiva",),
    "remediacion_definitiva": ("remediacion_definitiva",),
    "estado_reportado": ("estado",),
    "proximo_paso": ("proximo_paso_bloqueo", "proximo_paso"),
    "observacion": ("observacion", "observaciones"),
    "evidencia_referencia": ("evidencia_enlace", "evidencia"),
    "motivo": ("motivo", "motivo_del_cambio", "motivo_del_cambio_de_estado"),
}
_CAMPO_DE = {alias: campo for campo, nombres in _COLUMNAS.items() for alias in nombres}


def _mapa_tabla(row: list) -> Dict[str, int]:
    nombres = {}
    for i, v in enumerate(row):
        nombres.setdefault(normalize_header(v), i)
    mapa = {}
    for nombre, i in nombres.items():
        if nombre in _CAMPO_DE:
            mapa.setdefault(_CAMPO_DE[nombre], i)
    # «VERSIONES AFECTADAS» es la trama, salvo que el archivo traiga además la columna de la trama.
    if "versiones_afectadas" in nombres:
        mapa.setdefault("versiones_afectadas" if "trama_version_afectada" in mapa else "trama_version_afectada",
                        nombres["versiones_afectadas"])
    return mapa if "alerta" in mapa and len(mapa) > 1 else {}


def _filas_csv(content: bytes) -> List[list]:
    texto, _ = _decode(content)
    if not texto.strip():
        raise ArchivoError("El archivo CSV está vacío")
    opciones = [list(csv.reader(io.StringIO(texto, newline=""), delimiter=d)) for d in DELIMITERS]
    return max(opciones, key=lambda filas: max((len(_mapa_tabla(f)) for f in filas[:10]), default=0))


def _leer_tabla(hojas: List[tuple]) -> dict:
    mejor = None
    for nombre, filas in hojas:
        for idx, fila in enumerate(filas[:10]):
            mapa = _mapa_tabla(fila)
            if mapa and (mejor is None or len(mapa) > len(mejor[3])):
                mejor = (nombre, filas, idx, mapa)
    if mejor is None:
        raise ArchivoError("No se encontró una tabla con la columna CVE (o «CVE / alerta») y al menos un dato más, "
                           "por ejemplo Estado, Responsable técnico o Acción preventiva")
    nombre, filas, idx, mapa = mejor
    usadas = set(mapa.values())
    ignoradas = [str(v).strip() for i, v in enumerate(filas[idx]) if i not in usadas and str(v or "").strip()]
    advertencias = [f"Columnas que no se usan: {', '.join(ignoradas)}"] if ignoradas else []
    registros = []
    for n, f in enumerate(_data(filas, idx, mapa), start=1):
        alerta = f.pop("alerta", None) or f.get("nombre_alerta")
        if not alerta:
            advertencias.append(f"Fila {n}: sin CVE, se omite")
            continue
        codigo = alerta.strip().upper()
        codigo = codigo if CVE_RE.match(codigo) else None
        if not codigo:
            advertencias.append(f"Fila {n}: «{alerta}» no es un número de CVE; se trata como alerta sin CVE")
        estado = estado_desde_texto(f.get("estado_reportado"))
        if f.get("estado_reportado") and not estado:
            advertencias.append(f"{alerta}: no se reconoce el estado «{f['estado_reportado']}»; si el CVE ya existe se mantiene el suyo")
        registro = {**{c: f.get(c) for c in _COLUMNAS if c not in ("alerta", "aplicabilidad")}, "cve_codigo": codigo,
                    "nombre_alerta": f.get("nombre_alerta") or alerta,
                    "cvss": _cvss(f.get("cvss")), "fecha_deteccion": _fecha(f.get("fecha_deteccion")),
                    "aplicabilidad": _aplicabilidad(f.get("aplicabilidad")), "estado_archivo": estado,
                    "correlacion_estado": "PENDIENTE" if codigo else "SIN_DATOS", "revision": None, "observacion_correlacion": None,
                    **dict.fromkeys(("accion_preventiva_ejecutada", "mitigacion_verificada", "riesgo_neutralizado_verificado",
                                     "remediacion_verificada", "no_aplica_verificado"), False)}
        for campo, largo in (("criticidad", 30), ("exposicion", 40), ("id_origen", 80)):
            registro[campo] = registro[campo][:largo] if registro[campo] else None
        registro["estado"] = estado or "PENDIENTE"
        registro["_activos"] = activos_desde_observacion(registro["observacion"])
        registro["_fuentes"] = []
        registros.append(registro)
    return {"registros": registros, "resumen": {
        "hojas": {"tabla": nombre}, "filas": len(registros),
        "cves_distintos": len({r["cve_codigo"] for r in registros if r["cve_codigo"]}),
        "alertas_sin_cve": sum(1 for r in registros if not r["cve_codigo"]),
        "activos_relacionados": sum(len(r["_activos"]) for r in registros),
        "advertencias": advertencias}}


def leer_excel_cves(filename: str, content: bytes) -> dict:
    """Excel de seguimiento (3 hojas) o una sola tabla .xlsx/.csv con la columna CVE y lo que se quiera actualizar."""
    nombre = (filename or "").lower()
    if nombre.endswith((".csv", ".txt")):
        return _leer_tabla([("CSV", _filas_csv(content))])
    if not nombre.endswith(".xlsx"):
        raise ArchivoError("El seguimiento de CVEs se importa desde un .xlsx o .csv")
    libro = xlsx_sheets(content)
    hojas = {}
    for name, rows in libro:
        for key, required in _HOJAS.items():
            if key not in hojas:
                found = _header(rows, required)
                if found:
                    hojas[key] = (name, _data(rows, *found))
                    break
    if "portal" not in hojas or "correlacion" not in hojas:
        return _leer_tabla(libro)

    portal, correlacion = hojas["portal"][1], hojas["correlacion"][1]
    if len(portal) != len(correlacion):
        raise ArchivoError(
            f"«CVEs Portal» tiene {len(portal)} filas y «Correlación CVE» {len(correlacion)}: "
            "deben coincidir fila a fila")
    fuente = {r.get("id"): r for r in hojas.get("fuente", (None, []))[1] if r.get("id")}

    registros, advertencias, ids = [], [], set()
    for n, (p, c) in enumerate(zip(portal, correlacion), start=1):
        id_origen = c.get("id_origen")
        if id_origen and id_origen in ids:
            advertencias.append(f"Fila {n}: ID ORIGEN {id_origen} repetido en el archivo, se omite")
            continue
        if id_origen:
            ids.add(id_origen)
        # Sin ID: al importar se le asigna el siguiente ID automático (CVE-001, CVE-002...).
        etiqueta = id_origen or f"Fila {n}"
        f = fuente.get(id_origen, {}) if id_origen else {}
        alerta = p.get("cve") or f.get("cve_alerta")
        codigo = (alerta or "").strip().upper()
        codigo = codigo if CVE_RE.match(codigo) else None
        if f and (f.get("cve_alerta") or "").strip().upper() != (alerta or "").strip().upper():
            advertencias.append(f"{etiqueta}: el CVE de «Fuente original» ({f.get('cve_alerta')}) no coincide con «CVEs Portal» ({alerta})")
        if not codigo:
            advertencias.append(f"{etiqueta}: «{alerta}» no es un CVE; queda como alerta sin CVE (por validar)")
        servicio = p.get("servicio_afectado") or f.get("activo_o_servicio_afectado")
        url = c.get("fuente_publica")
        registro = {
            "id_origen": id_origen[:80] if id_origen else None,
            "cve_codigo": codigo,
            "nombre_alerta": alerta,
            "producto_componente": f.get("producto_o_componente"),
            "producto_validado": c.get("producto_validado"),
            "servicio_afectado": servicio,
            "criticidad": (f.get("criticidad") or None) and f["criticidad"][:30],
            "cvss": _cvss(f.get("cvss")),
            "exposicion": (f.get("exposicion") or None) and f["exposicion"][:40],
            "responsable_tecnico": f.get("responsable_tecnico"),
            "duenio_aplicacion": f.get("dueno_del_servicio_aplicacion"),
            "dependencia": f.get("dependencia_coordinacion"),
            "fecha_deteccion": _fecha(f.get("fecha_deteccion")),
            "aplicabilidad": _aplicabilidad(f.get("validacion_de_aplicabilidad")),
            "revision": (c.get("revision") or None) and c["revision"][:60],
            "correlacion_estado": correlacion_desde_revision(c.get("revision"), codigo),
            "observacion_correlacion": c.get("observacion_de_correlacion"),
            "trama_version_afectada": p.get("trama_de_version_afectada"),
            "versiones_afectadas": p.get("versiones_afectadas"),
            "version_corregida": p.get("version_corregida"),
            "accion_preventiva": p.get("accion_preventiva") or f.get("accion_preventiva"),
            "remediacion_definitiva": p.get("remediacion_definitiva") or f.get("remediacion_definitiva"),
            # El estado se conserva tal como viene en el registro original («Fuente original»).
            "estado_reportado": ((f.get("estado") or "").strip() or (p.get("estado") or "").strip() or None),
            "proximo_paso": f.get("proximo_paso_bloqueo"),
            "observacion": p.get("observacion") or f.get("observacion"),
            "evidencia_referencia": f.get("evidencia_enlace"),
            # Las verificaciones nunca vienen del Excel: se registran en el portal con evidencia.
            "accion_preventiva_ejecutada": False,
            "mitigacion_verificada": False,
            "riesgo_neutralizado_verificado": False,
            "remediacion_verificada": False,
            "no_aplica_verificado": False,
        }
        if f.get("estado") and p.get("estado") and estado_desde_texto(f["estado"]) != estado_desde_texto(p["estado"]):
            advertencias.append(f"{etiqueta}: el estado de «Fuente original» ({f['estado']}) no coincide con «CVEs Portal» "
                                f"({p['estado']}); se usa el de «Fuente original»")
        registro["estado"] = estado_inicial(registro)
        registro["estado_archivo"] = estado_desde_texto(registro["estado_reportado"])
        registro["_activos"] = activos_desde_observacion(registro["observacion"])
        registro["_fuentes"] = [{"url": url, "proveedor": c.get("producto_validado"),
                                 "fecha_consulta": _fecha(c.get("fecha_revision"))}] if url else []
        registros.append(registro)

    return {
        "registros": registros,
        "resumen": {
            "hojas": {k: v[0] for k, v in hojas.items()},
            "filas": len(registros),
            "cves_distintos": len({r["cve_codigo"] for r in registros if r["cve_codigo"]}),
            "alertas_sin_cve": sum(1 for r in registros if not r["cve_codigo"]),
            "activos_relacionados": sum(len(r["_activos"]) for r in registros),
            "advertencias": advertencias,
        },
    }
