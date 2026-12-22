"""Autocompletar un CVE nuevo a partir de la URL de su fuente (aviso del fabricante, boletín...).

Fuentes, en orden de confianza:
1. NVD (API oficial, desde el backend): si el código CVE se escribió en el formulario o aparece en la
   página, sus configuraciones CPE dan el producto, los rangos afectados y la versión corregida.
2. La página de la URL: se buscan códigos CVE, el producto y rangos de versión en el texto.
3. El inventario de activos expuestos: las versiones del producto que tienen nuestros equipos
   (lo que el Excel de seguimiento llama «versiones afectadas / observadas»).

Todo es una sugerencia: el usuario revisa los campos antes de guardar.

Seguridad: la URL la descarga el servidor, así que solo se permiten http/https hacia direcciones
públicas (nada de localhost, redes internas ni metadatos de la nube), con redirecciones revisadas
una por una, tiempo límite y tamaño máximo. El texto de la página nunca se ejecuta ni se muestra como HTML.
"""
import html
import ipaddress
import os
import re
import socket
from typing import Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

import requests

NVD_URL = "https://services.nvd.nist.gov/rest/json/cves/2.0"
_TIMEOUT = (5, 15)
_MAX_BYTES = 3 * 1024 * 1024
_MAX_REDIRECCIONES = 4
_USER_AGENT = "SOX-Dashboard/1.0 (activos expuestos)"

CVE_TEXTO_RE = re.compile(r"\bCVE-\d{4}-\d{4,7}\b", re.IGNORECASE)
_VERSION = r"\d+(?:\.\d+){1,3}"
# Productos que se reconocen en el texto y cómo se buscan en el inventario.
PRODUCTOS = {
    "php": "PHP", "python": "Python", "openssl": "OpenSSL", "openssh": "OpenSSH", "nginx": "nginx",
    "httpd": "Apache HTTP Server", "tomcat": "Apache Tomcat", "weblogic": "Oracle WebLogic",
    "brotli": "Brotli", "node.js": "Node.js", "nodejs": "Node.js", "java": "Java", "openjdk": "OpenJDK",
    "curl": "curl", "sudo": "sudo", "glibc": "glibc", "bash": "bash", "jquery": "jQuery",
    "log4j": "Apache Log4j", "struts": "Apache Struts", "iis": "Microsoft IIS", "exchange": "Microsoft Exchange",
    "sharepoint": "Microsoft SharePoint", "mysql": "MySQL", "postgresql": "PostgreSQL", "redis": "Redis",
    "kernel": "Linux kernel", "samba": "Samba", "bind": "BIND",
    # Nombre completo, para reconocer «Apache HTTP Server» escrito en el campo Producto del CVE.
    "apache http server": "Apache HTTP Server",
}


class AutocompletarError(Exception):
    """Mensaje para el usuario (la URL no se pudo usar)."""


# ---------------------------------------------------------------------------
# Descarga segura
# ---------------------------------------------------------------------------
def _host_publico(host: str) -> None:
    try:
        direcciones = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except socket.gaierror:
        raise AutocompletarError(f"No se encontró el sitio «{host}» desde el servidor")
    for d in direcciones:
        ip = ipaddress.ip_address(d.split("%")[0])
        if not ip.is_global:
            raise AutocompletarError("Solo se pueden consultar sitios públicos de internet")


def _validar_url(url: str) -> str:
    url = (url or "").strip()
    partes = urlparse(url)
    if partes.scheme not in ("http", "https") or not partes.hostname:
        raise AutocompletarError("La URL debe empezar con http:// o https://")
    if partes.username or partes.password:
        raise AutocompletarError("La URL no puede llevar usuario ni contraseña")
    if partes.port not in (None, 80, 443):
        raise AutocompletarError("Solo se permiten los puertos web normales (80 y 443)")
    _host_publico(partes.hostname)
    return url


def descargar(url: str) -> Tuple[str, str]:
    """Devuelve (url final, texto). Revisa cada redirección antes de seguirla."""
    actual = _validar_url(url)
    sesion = requests.Session()
    sesion.headers.update({"User-Agent": _USER_AGENT, "Accept": "text/html,application/json,text/plain"})
    try:
        for _ in range(_MAX_REDIRECCIONES + 1):
            resp = sesion.get(actual, timeout=_TIMEOUT, allow_redirects=False, stream=True)
            if resp.is_redirect:
                destino = resp.headers.get("Location")
                resp.close()
                if not destino:
                    break
                actual = _validar_url(urljoin(actual, destino))
                continue
            if resp.status_code >= 400:
                raise AutocompletarError(f"El sitio respondió con error {resp.status_code}")
            tipo = resp.headers.get("Content-Type", "").lower()
            if tipo and not any(t in tipo for t in ("text/", "json", "xml")):
                raise AutocompletarError("La URL no es una página de texto (por ejemplo, es un PDF o una imagen)")
            datos = b""
            for trozo in resp.iter_content(64 * 1024):
                datos += trozo
                if len(datos) > _MAX_BYTES:
                    break
            resp.close()
            codificacion = resp.encoding or "utf-8"
            return actual, datos.decode(codificacion, errors="replace")
        raise AutocompletarError("La URL redirige demasiadas veces")
    except requests.RequestException as exc:
        raise AutocompletarError(f"No se pudo abrir la URL desde el servidor ({exc.__class__.__name__})")


def texto_plano(contenido: str) -> Tuple[str, str]:
    """(título, texto) de un HTML, sin scripts ni etiquetas."""
    titulo = ""
    m = re.search(r"<title[^>]*>(.*?)</title>", contenido, re.IGNORECASE | re.DOTALL)
    if m:
        titulo = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", m.group(1))).split())
    sin_codigo = re.sub(r"<(script|style|noscript)\b.*?</\1>", " ", contenido, flags=re.IGNORECASE | re.DOTALL)
    texto = html.unescape(re.sub(r"<[^>]+>", " ", sin_codigo))
    return titulo[:300], " ".join(texto.split())


# ---------------------------------------------------------------------------
# Versiones
# ---------------------------------------------------------------------------
def version_tupla(v: str) -> Tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:4])


def _rama(v: str) -> str:
    return ".".join(v.split(".")[:2])


def _ordenar(versiones) -> List[str]:
    return sorted(set(versiones), key=version_tupla)


# ---------------------------------------------------------------------------
# NVD
# ---------------------------------------------------------------------------
def consultar_nvd(cve: str) -> Optional[dict]:
    """Registro del CVE en NVD, o None si no existe. La API key (opcional) va en NVD_API_KEY."""
    headers = {"User-Agent": _USER_AGENT}
    if os.getenv("NVD_API_KEY"):
        headers["apiKey"] = os.environ["NVD_API_KEY"]
    try:
        resp = requests.get(NVD_URL, params={"cveId": cve.upper()}, headers=headers, timeout=_TIMEOUT)
    except requests.RequestException as exc:
        raise AutocompletarError(f"No se pudo consultar NVD desde el servidor ({exc.__class__.__name__})")
    if resp.status_code == 404:
        return None
    if resp.status_code >= 400:
        raise AutocompletarError(f"NVD respondió con error {resp.status_code}")
    vulns = resp.json().get("vulnerabilities") or []
    return vulns[0].get("cve") if vulns else None


def _nombre_producto(vendor: str, product: str) -> str:
    clave = product.lower()
    if clave in PRODUCTOS:
        return PRODUCTOS[clave]
    nombre = product.replace("_", " ")
    return nombre if vendor.lower() in nombre.lower() else nombre.title()


def datos_nvd(cve: dict) -> dict:
    """Producto, rangos afectados, versiones corregidas, CVSS y severidad de un registro NVD."""
    rangos: Dict[str, List[dict]] = {}
    for conf in cve.get("configurations") or []:
        for nodo in conf.get("nodes") or []:
            for m in nodo.get("cpeMatch") or []:
                if not m.get("vulnerable"):
                    continue
                partes = (m.get("criteria") or "").split(":")
                if len(partes) < 6 or partes[2] not in ("a", "o"):
                    continue
                producto = _nombre_producto(partes[3], partes[4])
                exacta = partes[5] if partes[5] not in ("*", "-", "") else None
                rangos.setdefault(producto, []).append({
                    "desde": m.get("versionStartIncluding") or m.get("versionStartExcluding"),
                    "desde_excluye": bool(m.get("versionStartExcluding")),
                    "hasta": m.get("versionEndExcluding") or m.get("versionEndIncluding") or exacta,
                    "hasta_incluye": not m.get("versionEndExcluding"),
                })
    metricas = cve.get("metrics") or {}
    cvss = severidad = None
    for clave in ("cvssMetricV40", "cvssMetricV31", "cvssMetricV30", "cvssMetricV2"):
        if metricas.get(clave):
            datos = metricas[clave][0].get("cvssData") or {}
            cvss = datos.get("baseScore")
            severidad = datos.get("baseSeverity") or metricas[clave][0].get("baseSeverity")
            break
    descripcion = next((d.get("value") for d in cve.get("descriptions") or [] if d.get("lang") == "en"), None)
    return {"rangos": rangos, "cvss": cvss, "severidad": severidad, "descripcion": descripcion}


def _texto_rangos(producto: str, rangos: List[dict]) -> Tuple[str, str]:
    """(trama de versión afectada, versión corregida) con el formato del Excel de seguimiento."""
    trama, corregidas = [], []
    for r in sorted(rangos, key=lambda x: version_tupla(x["hasta"] or x["desde"] or "0")):
        desde, hasta = r["desde"], r["hasta"]
        if not hasta and not desde:
            continue
        if not r["hasta_incluye"] and hasta:
            corregidas.append(hasta)
            trama.append(f"{desde}–antes de {hasta}" if desde else f"anteriores a {hasta}")
        elif desde and hasta and desde != hasta:
            trama.append(f"{desde}–{hasta}")
        else:
            trama.append(hasta or f"desde {desde}")
    unicos = list(dict.fromkeys(trama))
    trama_txt = f"{producto} " + "; ".join(unicos) if unicos else ""
    corr = _ordenar(corregidas)
    corregida_txt = f"{producto} " + " / ".join(corr) + " o posterior" if corr else ""
    return trama_txt, corregida_txt


# ---------------------------------------------------------------------------
# Texto de la página (cuando NVD no tiene el CVE o no hay salida a NVD)
# ---------------------------------------------------------------------------
def producto_en_texto(titulo: str, texto: str) -> Optional[str]:
    conteo = {}
    muestra = f"{titulo} {titulo} {texto[:20000]}".lower()
    for clave, nombre in PRODUCTOS.items():
        n = len(re.findall(rf"(?<![\w.-]){re.escape(clave)}(?![\w-])", muestra))
        if n:
            conteo[nombre] = conteo.get(nombre, 0) + n
    return max(conteo, key=conteo.get) if conteo else None


_RANGO_RE = re.compile(rf"\b({_VERSION})\s*(?:–|—|-|to|through|hasta)\s*({_VERSION})\b", re.IGNORECASE)
_ANTES_RE = re.compile(rf"\b(?:before|prior to|earlier than|antes de|anteriores a)\s+(?:version\s+)?({_VERSION})", re.IGNORECASE)
_CORREGIDA_RE = re.compile(
    rf"\b(?:(?:first\s+)?fixed(?:\s+in)?(?:\s+(?:version|release))?|patched\s+in|upgrade\s+to|update\s+to|updated\s+to|"
    rf"(?:versi[oó]n\s+)?corregida(?:\s+en)?|actualizar\s+a)\s*:?\s*(?:version\s+|versi[oó]n\s+)?(?:[A-Za-z.]+\s+)?({_VERSION})",
    re.IGNORECASE)


def rangos_en_texto(texto: str, producto: Optional[str] = None) -> Tuple[List[str], List[str]]:
    """(rangos afectados, versiones corregidas) que se leen en frases típicas de los avisos.
    Si se conoce el producto, se prefieren las versiones que tienen su nombre cerca (así no se
    mezclan versiones de otros productos que menciona el mismo aviso)."""
    clave = None
    if producto:
        clave = next((k for k, v in PRODUCTOS.items() if v == producto), producto.split()[-1]).lower()

    def cerca(m) -> bool:
        return not clave or clave in texto[max(0, m.start() - 80):m.start()].lower()

    def elegir(matches):
        con_producto = [m for m in matches if cerca(m)]
        return con_producto or matches

    rangos, corregidas = [], []
    tramos = [m for m in _RANGO_RE.finditer(texto)
              if version_tupla(m.group(1)) < version_tupla(m.group(2))
              and m.group(1).split(".")[0] == m.group(2).split(".")[0]
              and (m.group(1).count(".") >= 2 or m.group(2).count(".") >= 2)]  # «8.2–8.5» son ramas, no versiones
    for m in elegir(tramos):
        rangos.append(f"{m.group(1)}–{m.group(2)}")
    for m in elegir(list(_ANTES_RE.finditer(texto))):
        rangos.append(f"anteriores a {m.group(1)}")
        corregidas.append(m.group(1))
    for m in elegir(list(_CORREGIDA_RE.finditer(texto))):
        corregidas.append(m.group(1))
    return list(dict.fromkeys(rangos))[:12], _ordenar(corregidas)[:12]


# ---------------------------------------------------------------------------
# Inventario: versiones observadas del producto
# ---------------------------------------------------------------------------
def clave_producto(producto: str) -> str:
    return next((k for k, v in PRODUCTOS.items() if v == producto), producto.split()[-1]).lower()


def patron_inventario(clave: str) -> str:
    """El producto y sus paquetes («php», «php-cli», «Python 3.11 (64-bit)»), no programas que solo lo
    nombran («PHP Manager for IIS»). Expresión para Postgres (~*)."""
    return rf"^{re.escape(clave)}[0-9]*([-_.][a-z0-9.+]+)*([[:space:]]+[0-9].*)?$"


# Textos de «Producto» que no son un nombre de producto (marcadores o listas de varios productos).
_NO_ES_NOMBRE = re.compile(r"revisar|pendiente|identificar|no identificad|varios|[,;\n()]", re.IGNORECASE)


def producto_correlacionable(texto: Optional[str]) -> Tuple[Optional[str], bool]:
    """(producto, conocido). Un producto de la lista se reconoce aunque esté dentro de un texto más largo;
    uno que no está en la lista (libvirt, Apigee...) se usa tal cual si parece un nombre.
    Así la correlación al guardar encuentra los mismos equipos que mostró «Buscar en GCVE»."""
    conocido = producto_en_texto(texto or "", "")
    if conocido:
        return conocido, True
    nombre = re.sub(r"\s+", " ", texto or "").strip()
    if 3 <= len(nombre) <= 60 and not _NO_ES_NOMBRE.search(nombre):
        return nombre, False
    return None, False


def filtro_inventario(producto: str, conocido: bool) -> Tuple[str, dict]:
    """Condición SQL sobre la columna aplicacion del inventario y sus parámetros."""
    if conocido:
        return "aplicacion ~* :patron", {"patron": patron_inventario(clave_producto(producto))}
    esc = producto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return "aplicacion ILIKE :nombre", {"nombre": f"%{esc}%"}


def versiones_del_producto(filas: List[dict], producto: str) -> List[Tuple[dict, str]]:
    """(fila del inventario, versión) del producto, sin librerías que solo comparten el nombre.

    Los paquetes con el nombre del producto pueden ser librerías con su propia versión
    (python-babel 2.9, php-pear 1.9): si el inventario tiene el paquete principal («php», «python3»,
    «OpenSSL 3.4.1»), solo se cuentan las versiones de sus mismas ramas (mayor.menor)."""
    clave = clave_producto(producto)
    # Paquete principal: el nombre solo o con sufijos del núcleo (php-cli, python3-libs, openssh-server).
    base = re.compile(rf"^{re.escape(clave)}[0-9]*(?:[-_](?:cli|common|libs|fpm|server|clients|core|runtime|"
                      rf"interpreter|base|headless))?(\s+[0-9].*)?$", re.IGNORECASE)
    leidas = []
    for f in filas:
        m = re.search(_VERSION, f.get("version") or "")
        if m:
            leidas.append((f, m.group(0)))
    ramas = {_rama(v) for f, v in leidas if base.match((f.get("aplicacion") or "").strip())}
    return [(f, v) for f, v in leidas if not ramas or _rama(v) in ramas]


def versiones_observadas(filas: List[dict], producto: str, rangos: List[dict]) -> str:
    """Texto tipo «PHP 5.4.16 / 4.3.9 observadas en el inventario (3 equipos)»."""
    equipos, versiones = set(), set()
    for f, v in versiones_del_producto(filas, producto):
        versiones.add(v)
        equipos.add((f.get("equipo") or "").strip().lower())
    if not versiones:
        return f"{producto}: no se encontró en el inventario de activos expuestos"
    lista = sorted(versiones, key=version_tupla, reverse=True)
    texto = f"{producto} {' / '.join(lista[:8])}{' …' if len(lista) > 8 else ''} observadas en el inventario ({len(equipos)} equipo(s))"
    if rangos:
        dentro = [v for v in lista if any(_en_rango(v, r) for r in rangos)]
        texto += (f"; dentro del rango afectado: {' / '.join(dentro)}" if dentro
                  else "; ninguna dentro del rango afectado (ramas distintas o sin soporte: validar aplicabilidad)")
    return texto


# ---------------------------------------------------------------------------
# Correlación automática de un CVE nuevo con los equipos del inventario
# ---------------------------------------------------------------------------
FUENTE_AUTOMATICA = "Inventario (automático)"
EN_RANGO, POR_VALIDAR = "EN_RANGO", "POR_VALIDAR"


def rangos_desde_trama(texto: Optional[str]) -> List[dict]:
    """Lee la trama guardada en el CVE («PHP 8.2.0–8.2.34; 8.3.0–antes de 8.3.36; anteriores a 2.0»).
    Se usa el texto guardado (y no lo que mandó el navegador) para decidir qué equipos están en rango."""
    rangos = []
    for parte in re.split(r"[;\n]", texto or ""):
        # Paquetes de una distribución («anteriores a 11.10.0-12.el10_2 (Red Hat Enterprise Linux 10)»,
        # «RHEL 8: afectado, sin corrección publicada»): dependen del sistema operativo de cada equipo,
        # no se comparan con la versión del inventario.
        if re.search(r"\(.*\)\s*$|sin corrección publicada|\.el\d", parte, re.IGNORECASE):
            continue
        m = re.search(rf"({_VERSION})\s*(?:–|—|-|to|hasta)\s*antes de\s*({_VERSION})", parte, re.IGNORECASE)
        if m:
            rangos.append({"desde": m.group(1), "hasta": m.group(2), "hasta_incluye": False})
            continue
        m = re.search(rf"({_VERSION})\s*(?:–|—|-|to|through|hasta)\s*({_VERSION})", parte, re.IGNORECASE)
        if m:
            rangos.append({"desde": m.group(1), "hasta": m.group(2), "hasta_incluye": True})
            continue
        m = re.search(rf"(?:anteriores a|antes de|before|prior to|<)\s*({_VERSION})", parte, re.IGNORECASE)
        if m:
            rangos.append({"desde": None, "hasta": m.group(1), "hasta_incluye": False})
    return rangos


def _texto_rango(r: dict) -> str:
    if r.get("desde") and r.get("hasta"):
        return f"{r['desde']}–{'' if r.get('hasta_incluye') else 'antes de '}{r['hasta']}"
    return f"anteriores a {r['hasta']}" if r.get("hasta") else f"desde {r.get('desde')}"


def activos_desde_inventario(filas: List[dict], producto: str, rangos: List[dict]) -> List[dict]:
    """Un activo por equipo que tiene el producto, con su IP y versión(es).

    confianza EN_RANGO: alguna versión cae en la trama afectada. POR_VALIDAR: tiene el producto pero
    su versión está fuera del rango, en una rama sin soporte o no hay trama con qué comparar."""
    por_equipo: Dict[str, dict] = {}
    for f, v in versiones_del_producto(filas, producto):
        clave = (f.get("equipo") or "").strip().lower()
        if not clave:
            continue
        e = por_equipo.setdefault(clave, {"equipo": (f.get("equipo") or "").strip(), "ip": None, "versiones": set()})
        e["versiones"].add(v)
        e["ip"] = e["ip"] or (f.get("ip_principal") or "").strip() or None
    activos = []
    for e in sorted(por_equipo.values(), key=lambda x: x["equipo"].lower()):
        versiones = sorted(e["versiones"], key=version_tupla, reverse=True)
        dentro = [(v, r) for v in versiones for r in rangos if _en_rango(v, r)]
        if dentro:
            v, r = dentro[0]
            confianza = EN_RANGO
            justificacion = f"{producto} {v} está dentro del rango afectado ({_texto_rango(r)})."
        else:
            confianza = POR_VALIDAR
            justificacion = (f"Tiene {producto} {' / '.join(versiones)}, fuera del rango afectado o en una rama sin soporte: validar aplicabilidad."
                             if rangos else f"Tiene {producto} {' / '.join(versiones)}; el CVE no tiene trama de versión para comparar: validar aplicabilidad.")
        activos.append({
            "equipo": e["equipo"][:200],
            "ip": (e["ip"] or None) and e["ip"][:100],
            "producto_detectado": producto,
            "version_detectada": " / ".join(versiones),
            "confianza": confianza,
            "justificacion": justificacion,
        })
    return activos


def _en_rango(v: str, r: dict) -> bool:
    t = version_tupla(v)
    if r.get("desde"):
        d = version_tupla(r["desde"])
        if t < d or (r.get("desde_excluye") and t == d):
            return False
    if r.get("hasta"):
        h = version_tupla(r["hasta"])
        if t > h or (not r.get("hasta_incluye") and t == h):
            return False
    return bool(r.get("desde") or r.get("hasta"))
