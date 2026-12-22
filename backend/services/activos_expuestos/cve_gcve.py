"""Lectura de CVEs nuevos desde GCVE / Vulnerability-Lookup (https://db.gcve.eu, de CIRCL).

Se usa la API pública (sin usuario ni clave), no la pantalla:
    GET /api/vulnerability/?source=cvelistv5&since=AAAA-MM-DD&date_sort=published&sort_order=asc
        &per_page=100&page=N
Cada registro viene en el formato oficial CVE 5.x (cveMetadata + containers.cna/adp).

Aquí solo se descarga y se interpreta; qué se guarda lo decide la ruta del RPA.
"""
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, Iterable, List, Optional, Tuple

import requests

from . import cve_autocompletar as auto

BASE = os.getenv("AE_GCVE_URL", "https://db.gcve.eu").rstrip("/")
FUENTE = "GCVE (Vulnerability-Lookup)"
_TIMEOUT = (5, 30)
_POR_PAGINA = 100
_MAX_PAGINAS = 120  # ~12.000 CVEs: tope de seguridad si el RPA estuvo apagado varios días
_HEADERS = {"Accept": "application/json", "User-Agent": "activos-expuestos-cve-rpa/1.0"}


class GcveError(Exception):
    """No se pudo leer GCVE (sin salida a internet, sitio caído, respuesta inesperada)."""


# ---------------------------------------------------------------------------
# Nombres de producto con que los fabricantes publican el CVE (campo affected.product),
# por producto de la plataforma. Se compara el nombre COMPLETO (no «contiene»), para que
# «php-generator» o «python-multipart» no se tomen como PHP o Python.
# vendor: si se indica, el fabricante también debe coincidir (nombres ambiguos).
# ---------------------------------------------------------------------------
ALIAS: Dict[str, List[Tuple[str, Optional[str]]]] = {
    "PHP": [("php", None)],
    "Python": [("python", None), ("cpython", None)],
    "OpenSSL": [("openssl", None)],
    "OpenSSH": [("openssh", None), ("openssh portable", None)],
    "nginx": [("nginx", None), ("nginx open source", None), ("nginx plus", None)],
    "Apache HTTP Server": [("apache http server", None), ("http server", "apache"), ("httpd", None)],
    "Apache Tomcat": [("apache tomcat", None), ("tomcat", "apache")],
    "Oracle WebLogic": [("weblogic server", None), ("oracle weblogic server", None)],
    "Brotli": [("brotli", None)],
    "Node.js": [("node.js", None), ("nodejs", None), ("node", "nodejs")],
    "Java": [("java se", None), ("oracle java se", None), ("jdk", "oracle"), ("jre", "oracle"),
             ("java se jdk and jre", None)],
    "OpenJDK": [("openjdk", None)],
    "curl": [("curl", None), ("libcurl", None)],
    "sudo": [("sudo", None)],
    "glibc": [("glibc", None), ("gnu c library", None)],
    "bash": [("bash", None)],
    "jQuery": [("jquery", None)],
    "Apache Log4j": [("apache log4j", None), ("log4j", None), ("log4j2", None), ("apache log4j2", None),
                     ("apache log4j core", None), ("log4j core", None), ("apache log4j 1.x", None)],
    "Apache Struts": [("apache struts", None), ("struts", "apache")],
    "Microsoft IIS": [("internet information services", None)],
    "Microsoft Exchange": [("microsoft exchange server", None), ("exchange server", "microsoft")],
    "Microsoft SharePoint": [("microsoft sharepoint server", None), ("sharepoint server", "microsoft"),
                             ("microsoft sharepoint", None)],
    "MySQL": [("mysql", None), ("mysql server", None)],
    "PostgreSQL": [("postgresql", None)],
    "Redis": [("redis", None)],
    "Linux kernel": [("linux kernel", None), ("linux", "linux"), ("kernel", "linux")],
    "Samba": [("samba", None)],
    "BIND": [("bind", "isc"), ("bind 9", None), ("bind9", None)],
}


def normalizar(texto: Optional[str]) -> str:
    """«NGINX_Open-Source » -> «nginx open source»."""
    return " ".join(re.sub(r"[_\-]+", " ", (texto or "").lower()).split())


def _vendor_ok(vendor: str, esperado: Optional[str]) -> bool:
    return esperado is None or esperado in normalizar(vendor).split() or normalizar(vendor).startswith(esperado)


def productos_de(registro: dict, vigilados: Dict[str, List[str]]) -> Dict[str, List[dict]]:
    """{producto de la plataforma: [entradas affected que le corresponden]} para un CVE.

    vigilados: producto -> nombres extra en GCVE agregados por el usuario (además de ALIAS)."""
    encontrados: Dict[str, List[dict]] = {}
    for a in (registro.get("containers", {}).get("cna", {}).get("affected") or []):
        nombre, vendor = normalizar(a.get("product")), a.get("vendor") or ""
        if not nombre:
            continue
        for producto, extra in vigilados.items():
            alias = ALIAS.get(producto, []) + [(normalizar(x), None) for x in extra if normalizar(x)]
            if any(nombre == n and _vendor_ok(vendor, v) for n, v in alias):
                encontrados.setdefault(producto, []).append(a)
    return encontrados


# ---------------------------------------------------------------------------
# Rangos de versión (affected.versions de CVE 5.x)
# ---------------------------------------------------------------------------
_NUM = re.compile(r"\d+(?:\.\d+)*")


# Algunos fabricantes escriben «Version 1.1.5», «v2.3» o «ver. 4.0» en vez de solo el número.
_PREFIJO = re.compile(r"^\s*(?:versions?|ver\.?|v)\s*(?=\d)", re.IGNORECASE)


_EPOCH = re.compile(r"^\s*\d+:(?=\d)")  # rpm: «0:11.10.0-12.12.el10_2»


def _limpia(v) -> str:
    return _EPOCH.sub("", _PREFIJO.sub("", str(v or ""))).strip()


_INTERVALO = re.compile(r"^(\d+(?:\.\d+)+)\s*-\s*(\d+(?:\.\d+)+)$")


def _es_version(v: Optional[str]) -> bool:
    v = _limpia(v)
    return bool(v) and v not in ("*", "0", "n/a", "-") and bool(_NUM.match(v)) and not re.fullmatch(r"[0-9a-f]{12,}", v)


def _fin(v: dict) -> Tuple[Optional[str], bool]:
    """(hasta, incluye) según lessThan / lessThanOrEqual; (None, False) si no hay un fin con versión."""
    if _es_version(v.get("lessThan")):
        hasta = _limpia(v["lessThan"])
        return hasta, hasta.endswith(".*")  # «lessThan 8.3.*» es toda la rama 8.3
    if _es_version(v.get("lessThanOrEqual")):
        return _limpia(v["lessThanOrEqual"]), True
    return None, False


def _rangos_con_cambios(desde: str, v: dict) -> List[dict]:
    """Versión con «changes» (formato CVE 5): desde «version» está afectada y en cada cambio pasa a
    afectada o no afectada. Ej. Log4Shell: 2.0-beta9 afectada, 2.3.1 no, 2.4 sí, 2.12.2 no, 2.13.0 sí, 2.15.0 no."""
    salida, inicio = [], desde
    for ch in v.get("changes") or []:
        at, st = _limpia(ch.get("at")), (ch.get("status") or "").lower()
        if not _es_version(at):
            continue
        if st == "unaffected" and inicio:
            salida.append({"desde": inicio, "desde_excluye": False, "hasta": at, "hasta_incluye": False})
            inicio = None
        elif st == "affected" and not inicio:
            inicio = at
    if inicio:
        hasta, incluye = _fin(v)
        salida.append({"desde": inicio, "desde_excluye": False, "hasta": hasta, "hasta_incluye": incluye})
    return salida


def rangos(entradas: Iterable[dict]) -> List[dict]:
    """Rangos afectados con el formato de cve_autocompletar ({desde, desde_excluye, hasta, hasta_incluye})."""
    salida = []
    for a in entradas:
        por_defecto_afectado = (a.get("defaultStatus") or "").lower() == "affected"
        for v in a.get("versions") or []:
            estado = (v.get("status") or "").lower()
            # Formato de Red Hat y otras distribuciones: todo está afectado salvo desde la versión
            # corregida del paquete («unaffected» 0:11.10.0-12.12.el10_2, lessThan «*»).
            if (estado == "unaffected" and por_defecto_afectado and _es_version(v.get("version"))
                    and not _es_version(v.get("lessThan")) and not _es_version(v.get("lessThanOrEqual"))):
                salida.append({"desde": None, "desde_excluye": False, "hasta": _limpia(v["version"]), "hasta_incluye": False,
                               "plataforma": (a.get("product") or "").strip() or None})
                continue
            if estado != "affected":
                continue
            desde = _limpia(v.get("version")) if _es_version(v.get("version")) else None
            if desde and v.get("changes"):
                salida.extend(_rangos_con_cambios(desde, v))
                continue
            hasta, incluye = _fin(v)
            intervalo = _INTERVALO.match(desde or "")
            if intervalo and not hasta:  # Oracle: «8.4.0-8.4.13» en un solo campo
                salida.append({"desde": intervalo.group(1), "desde_excluye": False, "hasta": intervalo.group(2), "hasta_incluye": True})
            elif hasta:
                salida.append({"desde": auto._inicio(desde) if desde else None, "desde_excluye": False, "hasta": hasta, "hasta_incluye": incluye})
            elif desde and not v.get("lessThan") and not v.get("lessThanOrEqual"):
                salida.append({"desde": desde, "desde_excluye": False, "hasta": desde, "hasta_incluye": True})  # versión puntual
            elif desde:
                salida.append({"desde": desde, "desde_excluye": False, "hasta": None, "hasta_incluye": False})  # desde X sin fin
    unicos = []
    for r in salida:
        if r not in unicos:
            unicos.append(r)
    return unicos


def sin_correccion(entradas: Iterable[dict]) -> List[str]:
    """Plataformas marcadas como afectadas sin versión corregida publicada (p. ej. «Red Hat Enterprise Linux 8»)."""
    return [a["product"].strip() for a in entradas
            if (a.get("defaultStatus") or "").lower() == "affected" and not a.get("versions") and (a.get("product") or "").strip()]


def no_afectados(entradas: Iterable[dict]) -> List[str]:
    """Plataformas que el fabricante declara no afectadas (p. ej. «Red Hat Enterprise Linux 7»)."""
    return [a["product"].strip() for a in entradas
            if (a.get("defaultStatus") or "").lower() == "unaffected" and not a.get("versions") and (a.get("product") or "").strip()]


def cwes(registro: dict) -> List[str]:
    return [d["cweId"] for p in registro.get("containers", {}).get("cna", {}).get("problemTypes") or []
            for d in p.get("descriptions") or [] if d.get("cweId")]


def texto_rangos(producto: str, rs: List[dict], pendientes: Optional[List[str]] = None,
                 excluidos: Optional[List[str]] = None) -> Tuple[str, str]:
    """(versiones afectadas según el fabricante, versión corregida), un ítem por línea. «desde X» sin fin
    se muestra como «X y posteriores». Los paquetes de una distribución llevan la plataforma entre paréntesis."""
    con_fin = [r for r in rs if r["hasta"] and not r.get("plataforma")]
    trama, corregida = auto._texto_rangos(producto, con_fin)
    partes = trama.split("; ") if trama else []
    abiertos = [f"{r['desde']} y posteriores" for r in rs if not r["hasta"] and r["desde"]]
    distro = [r for r in rs if r.get("plataforma")]
    partes += abiertos
    partes += [f"anteriores a {r['hasta']} ({r['plataforma']})" for r in distro]
    if partes and not trama:
        partes[0] = f"{producto} {partes[0]}"
    partes += [f"{p}: afectado, sin corrección publicada" for p in (pendientes or [])]
    if distro or pendientes:  # solo tiene sentido junto a otras plataformas del mismo paquete
        partes += [f"{p}: no afectado" for p in (excluidos or [])]
    if distro:
        fijas = [f"{producto} {r['hasta']} o posterior ({r['plataforma']})" for r in distro]
        corregida = "\n".join(([corregida] if corregida else []) + fijas)
    return "\n".join(partes), corregida


# ---------------------------------------------------------------------------
# Severidad
# ---------------------------------------------------------------------------
_SEVERIDAD = {"CRITICAL": "Crítica", "HIGH": "Alta", "MEDIUM": "Media", "LOW": "Baja"}
_PREFERENCIA = ("cvssV4_0", "cvssV3_1", "cvssV3_0", "cvssV2_0")


def _por_puntaje(score: float) -> Optional[str]:
    if score >= 9:
        return "Crítica"
    if score >= 7:
        return "Alta"
    if score >= 4:
        return "Media"
    return "Baja" if score > 0 else None


def vector_cvss(registro: dict) -> str:
    """Vector CVSS (fabricante primero, luego CISA), para deducir el impacto."""
    cont = registro.get("containers", {})
    for c in [cont.get("cna", {})] + list(cont.get("adp") or []):
        for clave in _PREFERENCIA:
            for m in c.get("metrics") or []:
                if isinstance(m.get(clave), dict) and m[clave].get("vectorString"):
                    return m[clave]["vectorString"]
    return ""


def severidad(registro: dict) -> Tuple[Optional[float], Optional[str], Optional[str]]:
    """(CVSS, criticidad, versión de CVSS). Primero lo que publica el fabricante (CNA), luego CISA (ADP)."""
    contenedores = [registro.get("containers", {}).get("cna", {})] + list(registro.get("containers", {}).get("adp") or [])
    for cont in contenedores:
        metricas = cont.get("metrics") or []
        for clave in _PREFERENCIA:
            for m in metricas:
                datos = m.get(clave)
                if isinstance(datos, dict) and datos.get("baseScore") is not None:
                    try:
                        score = round(float(datos["baseScore"]), 1)
                    except (TypeError, ValueError):
                        continue
                    sev = _SEVERIDAD.get(str(datos.get("baseSeverity") or "").upper()) or _por_puntaje(score)
                    return score, sev, clave.replace("cvssV", "CVSS ").replace("_", ".")
    return None, None, None


# ---------------------------------------------------------------------------
# Datos del CVE para la plataforma
# ---------------------------------------------------------------------------
def codigo(registro: dict) -> str:
    return (registro.get("cveMetadata", {}).get("cveId") or "").strip().upper()


def publicado(registro: dict) -> Optional[datetime]:
    texto = registro.get("cveMetadata", {}).get("datePublished")
    if not texto:
        return None
    # Python 3.9 solo acepta 3 o 6 decimales en los segundos: se normaliza a 6.
    t = texto.strip().replace("Z", "+00:00")
    t = re.sub(r"\.(\d+)", lambda m: "." + (m.group(1) + "000000")[:6], t, count=1)
    try:
        d = datetime.fromisoformat(t)
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def titulo_y_descripcion(registro: dict) -> Tuple[str, str]:
    cna = registro.get("containers", {}).get("cna", {})
    descs = cna.get("descriptions") or []
    desc = next((d.get("value") for d in descs if (d.get("lang") or "").lower().startswith("en")), None) \
        or (descs[0].get("value") if descs else "") or ""
    titulo = (cna.get("title") or "").strip() or desc.split(". ")[0][:200]
    return titulo[:500], desc.strip()[:4000]


def referencias(registro: dict) -> List[str]:
    urls = []
    for r in registro.get("containers", {}).get("cna", {}).get("references") or []:
        u = (r.get("url") or "").strip()
        if u.lower().startswith(("http://", "https://")) and len(u) <= 1000 and u not in urls:
            urls.append(u)
    return urls[:10]


def url_gcve(cve: str) -> str:
    return f"{BASE}/vuln/{cve}"


# ---------------------------------------------------------------------------
# Descarga
# ---------------------------------------------------------------------------
def consultar(cve: str, sesion=None) -> Optional[dict]:
    """Registro CVE 5.x de un código (el mismo JSON que muestra https://db.gcve.eu/vuln/<código>).
    None si GCVE no lo tiene publicado."""
    http = sesion or requests
    try:
        r = http.get(f"{BASE}/api/vulnerability/{cve}", headers=_HEADERS, timeout=_TIMEOUT)
    except requests.RequestException as exc:
        raise GcveError(f"No se pudo conectar con {BASE} desde el servidor ({exc.__class__.__name__}).")
    if r.status_code == 404:
        return None
    if r.status_code != 200:
        raise GcveError(f"{BASE} respondió HTTP {r.status_code}.")
    try:
        reg = r.json()
    except ValueError:
        raise GcveError(f"{BASE} devolvió una respuesta que no es JSON.")
    # Un código que no existe devuelve {}.
    if not isinstance(reg, dict) or codigo(reg) != cve.upper():
        return None
    return reg


def publicados_desde(desde: datetime, hasta: datetime, sesion=None) -> Tuple[List[dict], datetime]:
    """CVEs (fuente cvelistv5) publicados entre desde y hasta, en orden de publicación.

    Devuelve (registros, hasta_leido). hasta_leido = hasta, salvo que se llegue al tope de páginas:
    entonces es la fecha del último CVE leído y la siguiente ejecución continúa desde ahí.
    La API filtra por día (since=AAAA-MM-DD); el corte exacto por hora se hace aquí."""
    http = sesion or requests
    since = (desde - timedelta(days=1)).date().isoformat()  # un día de margen por zonas horarias
    salida, vistos = [], set()
    for pagina in range(1, _MAX_PAGINAS + 1):
        try:
            r = http.get(f"{BASE}/api/vulnerability/", headers=_HEADERS, timeout=_TIMEOUT, params={
                "source": "cvelistv5", "since": since, "date_sort": "published", "sort_order": "asc",
                "per_page": _POR_PAGINA, "page": pagina})
        except requests.RequestException as exc:
            raise GcveError(f"No se pudo conectar con {BASE} desde el servidor ({exc.__class__.__name__}).")
        if r.status_code != 200:
            raise GcveError(f"{BASE} respondió HTTP {r.status_code} (página {pagina}).")
        try:
            lote = r.json()
        except ValueError:
            raise GcveError(f"{BASE} devolvió una respuesta que no es JSON (página {pagina}).")
        if not isinstance(lote, list):
            raise GcveError(f"{BASE} devolvió un formato inesperado (página {pagina}).")
        for reg in lote:
            cve, fecha = codigo(reg), publicado(reg)
            if not cve or cve in vistos or fecha is None:
                continue
            vistos.add(cve)
            if desde <= fecha <= hasta:
                salida.append(reg)
        if len(lote) < _POR_PAGINA:
            return salida, hasta
        ultima = publicado(lote[-1])
        if ultima and ultima > hasta:
            return salida, hasta
    # Tope alcanzado: se entrega lo leído; la próxima ejecución sigue desde el último CVE leído.
    leido = max((publicado(r) for r in salida), default=desde)
    return salida, leido
