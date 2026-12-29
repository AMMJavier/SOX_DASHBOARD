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


def _comparable(paquete: str, v: str, producto: str) -> str:
    """Versión para comparar con los avisos. Java 8 y anteriores se escribe de varias formas para lo mismo:
    1.8.0_221, 1.8.0.221-3.el7 y 8.0.2210.11 (instalador de Windows) son 8u221 -> «8.0.221»."""
    if clave_producto(producto) not in ("java", "openjdk"):
        return v
    paquete = (paquete or "").strip()
    m = re.match(r"1\.(\d+)\.\d+(?:[._](\d+))?", paquete)
    if m:
        return f"{m.group(1)}.0.{int(m.group(2) or 0)}"
    m = re.match(r"([5-8])u(\d+)", paquete) or re.match(r"([5-8])\.0\.(\d+)0\.\d+$", paquete)
    return f"{m.group(1)}.0.{int(m.group(2))}" if m else v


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


# Textos que arma versiones_observadas (el actual y el anterior); si alguien los editó, no coinciden.
_OBSERVADAS = re.compile(
    r"[^\n]+ observadas en el inventario \(\d+ equipo\(s\)\)"
    r"(?:; (?:dentro del rango afectado: [\w./ …]+|ninguna dentro del rango afectado"
    r"(?: \(ramas distintas o sin soporte: validar aplicabilidad\))?))?"
    r"(?:; más antiguas, (?:se consideran afectadas|por confirmar): [\w./ …]+"
    r"|; todas más antiguas que las afectadas, (?:se consideran afectadas|por confirmar))?"
    r"|[^\n]+: no se encontró en el inventario de activos expuestos")


def es_texto_observadas(texto: Optional[str]) -> bool:
    """True si «Versiones en nuestros equipos» lo llenó la plataforma y nadie lo cambió."""
    return bool(_OBSERVADAS.fullmatch((texto or "").strip()))


def versiones_observadas(filas: List[dict], producto: str, rangos: List[dict]) -> str:
    """Texto tipo «PHP 5.4.16 / 4.3.9 observadas en el inventario (3 equipos)»."""
    equipos: set = set()
    versiones: Dict[str, set] = {}
    for f, v in versiones_del_producto(filas, producto):
        versiones.setdefault(v, set()).add(_comparable(f.get("version") or "", v, producto))
        equipos.add((f.get("equipo") or "").strip().lower())
    if not versiones:
        return f"{producto}: no se encontró en el inventario de activos expuestos"
    lista = sorted(versiones, key=version_tupla, reverse=True)
    texto = f"{producto} {' / '.join(lista[:8])}{' …' if len(lista) > 8 else ''} observadas en el inventario ({len(equipos)} equipo(s))"
    if rangos:
        dentro = [v for v in lista if any(_rango_afectado(c, rangos) for c in versiones[v])]
        antiguas = [v for v in lista if v not in dentro and any(_mas_antigua(c, rangos) for c in versiones[v])]
        corta = lambda vs: " / ".join(vs[:8]) + (" …" if len(vs) > 8 else "")
        if len(antiguas) == len(lista):
            return texto + "; todas más antiguas que las afectadas, por confirmar"
        texto += f"; dentro del rango afectado: {corta(dentro)}" if dentro else "; ninguna dentro del rango afectado"
        if antiguas:
            texto += f"; más antiguas, por confirmar: {corta(antiguas)}"
    return texto


# ---------------------------------------------------------------------------
# Correlación automática de un CVE nuevo con los equipos del inventario
# ---------------------------------------------------------------------------
FUENTE_AUTOMATICA = "Inventario (automático)"
EN_RANGO, POR_VALIDAR, NO_AFECTADO = "EN_RANGO", "POR_VALIDAR", "NO_AFECTADO"


# Versión en la trama: «8.2.35», «8.2.*», «3.15.0rc2», «2.0-beta9», «1.9.17p2». Se compara la parte numérica.
_V_TRAMA = r"(\d+(?:\.\d+)+(?:\.\*)?)(?:-?[A-Za-z]\w*)?"
_ENTRE = re.compile(rf"(?<![\w.]){_V_TRAMA}\s*(?:–|—|-|to|through|hasta)\s*(antes de\s+)?{_V_TRAMA}", re.IGNORECASE)
_MENOR = re.compile(rf"(?<![\w.]){_V_TRAMA}\s*<\s*{_V_TRAMA}")
_ANTERIORES = re.compile(rf"(?:anteriores a|(?<![–—-])(?<![–—-]\s)antes de|before|prior to|<)\s*{_V_TRAMA}", re.IGNORECASE)
_EN_ADELANTE = re.compile(rf"(?<![\w.]){_V_TRAMA} y posteriores$", re.IGNORECASE)
_PUNTUAL = re.compile(rf"^(?:(.*)\s)?{_V_TRAMA}$")
_COMPARATIVO = re.compile(r"desde|posterior|anterior|hasta|menor|mayor|igual|inferior|superior|antes", re.IGNORECASE)


def rangos_desde_trama(texto: Optional[str]) -> List[dict]:
    """Lee la trama guardada en el CVE («PHP 8.2.0–8.2.34; 8.3.*–antes de 8.3.36; anteriores a 2.0»).
    Se usa el texto guardado (y no lo que mandó el navegador) para decidir qué equipos están en rango.
    Lo que no se entiende se deja fuera: es mejor «Por confirmar» que un resultado equivocado."""
    rangos = []
    for parte in re.split(r"[;\n]", texto or ""):
        parte = parte.strip()
        # Paquetes de una distribución («anteriores a 11.10.0-12.el10_2 (Red Hat Enterprise Linux 10)»,
        # «RHEL 8: afectado, sin corrección publicada»): dependen del sistema operativo de cada equipo
        # (plataformas_desde_trama), no se comparan aquí.
        if re.search(r"\(.*\)\s*$|sin corrección publicada|:\s*no afectado\s*$|\.el\d", parte, re.IGNORECASE):
            continue
        m = _ENTRE.search(parte)
        if m:
            rangos.append({"desde": _inicio(m.group(1)), "hasta": m.group(3), "hasta_incluye": not m.group(2)})
            continue
        m = _MENOR.search(parte)
        if m:
            rangos.append({"desde": _inicio(m.group(1)), "hasta": m.group(2), "hasta_incluye": False})
            continue
        m = _ANTERIORES.search(parte)
        if m:
            rangos.append({"desde": None, "hasta": m.group(1), "hasta_incluye": False})
            continue
        m = _EN_ADELANTE.search(parte)
        if m:
            rangos.append({"desde": _inicio(m.group(1)), "hasta": None, "hasta_incluye": False})
            continue
        m = re.match(r"(?:.*\s)?((\d+)u(\d+)[\w-]*)$", parte)  # Java: «8u511b33-perf»
        if m:
            v = f"{m.group(2)}.0.{int(m.group(3))}"
            rangos.append({"desde": v, "hasta": v, "hasta_incluye": True, "nombre": m.group(1)})
            continue
        m = _PUNTUAL.match(parte)
        if m and not _COMPARATIVO.search(m.group(1) or ""):
            rangos.append({"desde": _inicio(m.group(2)), "hasta": m.group(2), "hasta_incluye": True})
    return rangos


def _inicio(v: str) -> str:
    """«8.2.*» como comienzo de un rango es 8.2.0."""
    return re.sub(r"\.\*$", ".0", v)


def _rango_afectado(v: str, rangos: List[dict]) -> Optional[dict]:
    """El rango donde cae la versión, o None. «1.9.5 y posteriores» no cuenta si la versión ya tiene la
    corrección que el mismo aviso publica para su rama."""
    cerrado = next((r for r in rangos if r.get("hasta") and _en_rango(v, r)), None)
    if cerrado:
        return cerrado
    abierto = next((r for r in rangos if not r.get("hasta") and _en_rango(v, r)), None)
    return abierto if abierto and not _superados(v, rangos) else None


def _superados(v: str, rangos: List[dict]) -> List[dict]:
    """Rangos que la versión ya dejó atrás: los de su misma rama o, si no hay, todos (los de su misma
    versión mayor cuando el aviso tiene un «X y posteriores»). Vacío si no se puede asegurar."""
    t = version_tupla(v)
    cerrados = [r for r in rangos if r.get("hasta")]
    rama = [r for r in cerrados if _rama(r["hasta"]) == _rama(v) and r["hasta"].count(".") >= 2]
    if not rama and len(cerrados) != len(rangos):
        cerrados = [r for r in cerrados if version_tupla(r["hasta"])[0] == t[0]]
    grupo = rama or cerrados
    return grupo if grupo and all(t >= version_tupla(r["hasta"]) and not _en_rango(v, r) for r in grupo) else []


def _mas_antigua(v: str, rangos: List[dict]) -> Optional[str]:
    """La versión afectada más cercana cuando la instalada es más antigua que ella, o None.

    Criterio de la empresa: una versión inferior a las vulnerables queda por confirmar, porque el aviso no la nombra
    (los fabricantes no suelen evaluar las ramas sin soporte); la resuelve el analista con evidencia. Vale también
    entre dos ramas (Java 19 con 21 afectada). No aplica si su rama ya tiene la corrección o si ya pasó todo lo afectado de su versión mayor."""
    t = version_tupla(v)
    if not t or not rangos or _rango_afectado(v, rangos) or _superados(v, rangos):
        return None
    inicio = lambda r: version_tupla(r.get("desde") or r["hasta"])
    mismos = [r for r in rangos if inicio(r)[0] == t[0]]
    mayores = sorted((r for r in mismos or rangos if t < inicio(r)), key=inicio)
    return (mayores[0].get("nombre") or mayores[0].get("desde") or mayores[0]["hasta"]) if mayores else None


def _texto_rango(r: dict) -> str:
    if r.get("nombre"):
        return r["nombre"]
    if r.get("desde") and r["desde"] == r.get("hasta"):
        return r["hasta"]
    if r.get("desde") and r.get("hasta"):
        return f"{r['desde']}–{'' if r.get('hasta_incluye') else 'antes de '}{r['hasta']}"
    return f"anteriores a {r['hasta']}" if r.get("hasta") else f"{r.get('desde')} y posteriores"


# Resultado por plataforma de los avisos de Red Hat (el paquete del inventario trae el sistema: «3.9.0-14.el7_5.8»).
_EL_INSTALADO = re.compile(r"\.el(\d+)", re.IGNORECASE)
_EL_PLATAFORMA = re.compile(r"Enterprise Linux(?:\s+[A-Za-z]+)*\s+(\d+)", re.IGNORECASE)


def plataformas_desde_trama(texto: Optional[str]) -> List[dict]:
    """[{nombre, mayor, afectado, corregida}] de las líneas por sistema operativo de la trama guardada."""
    salida = []
    for parte in re.split(r"[;\n]", texto or ""):
        parte = parte.strip()
        m = re.match(r"(?:.*?\s)?anteriores a (\S+) \((.+)\)$", parte, re.IGNORECASE)
        if m:
            nombre, afectado, corregida = m.group(2), True, m.group(1)
        else:
            m = re.match(r"(.+?):\s*(afectado, sin corrección publicada|no afectado)$", parte, re.IGNORECASE)
            if not m:
                continue
            nombre, afectado, corregida = m.group(1), m.group(2).lower() != "no afectado", None
        mayor = _EL_PLATAFORMA.search(nombre)
        if mayor:
            salida.append({"nombre": nombre, "mayor": mayor.group(1), "afectado": afectado, "corregida": corregida})
    return salida


def comparar_rpm(a: str, b: str) -> int:
    """-1, 0 o 1 según el orden de versiones de rpm (12.9.el9_8 < 12.12.el9_8; 1.0~rc1 < 1.0)."""
    def trozos(v):
        return re.findall(r"\d+|[A-Za-z]+|~", re.sub(r"^\d+:", "", v.strip()))

    # version y release se comparan por separado, como hace rpm
    for pa, pb in zip(a.split("-", 1) + [""], b.split("-", 1) + [""]):
        ta, tb = trozos(pa), trozos(pb)
        for x, y in zip(ta, tb):
            if x == y:
                continue
            if x == "~" or y == "~":
                return -1 if x == "~" else 1
            if x.isdigit() and y.isdigit():
                if int(x) != int(y):
                    return -1 if int(x) < int(y) else 1
            elif x.isdigit() or y.isdigit():
                return 1 if x.isdigit() else -1
            else:
                return -1 if x < y else 1
        if len(ta) != len(tb):
            resto = (ta if len(ta) > len(tb) else tb)[min(len(ta), len(tb))]
            mayor = 1 if len(ta) > len(tb) else -1
            return -mayor if resto == "~" else mayor
    return 0


def _segun_plataforma(paquete: str, producto: str, plataformas: List[dict]) -> Optional[Tuple[str, str]]:
    """(confianza, motivo) comparando el paquete instalado con lo que publica el fabricante para su sistema.
    None si el paquete no indica el sistema operativo."""
    m = _EL_INSTALADO.search(paquete)
    if not m or not plataformas:
        return None
    el = m.group(1)
    relacion = f"Este equipo se relaciona con el CVE porque tiene {producto}"
    afectado = f"Este equipo está afectado: tiene {producto} {paquete} en Red Hat {el}"
    no_vulnerable = f"{relacion}, pero está con una versión no vulnerable ({paquete})."
    duda = f"{relacion} versión {paquete}, pero falta confirmar si es vulnerable:"
    suyas = [p for p in plataformas if p["mayor"] == el]
    if not suyas:
        # Mismo criterio que _mas_antigua: un sistema que el aviso no menciona y es más antiguo que los afectados.
        nuevos = sorted({int(p["mayor"]) for p in plataformas if p["afectado"] and int(p["mayor"]) > int(el)})
        if nuevos:
            lista = " y ".join(filter(None, [", ".join(map(str, nuevos[:-1])), str(nuevos[-1])]))
            return POR_VALIDAR, (f"{duda} Red Hat {el} es un sistema más antiguo que los publicados como afectados "
                                 f"(Red Hat {lista}) y el fabricante no indica nada sobre él.")
        return POR_VALIDAR, f"{duda} el fabricante no indica nada sobre Red Hat {el}."
    if not any(p["afectado"] for p in suyas):
        return NO_AFECTADO, f"{no_vulnerable} Según el fabricante, Red Hat {el} no está afectado."
    if not all(p["afectado"] for p in suyas):
        return POR_VALIDAR, f"{duda} el resultado cambia según la edición de Red Hat {el}."
    fijas = [p["corregida"] for p in suyas if p["corregida"]]
    if not fijas:
        return EN_RANGO, f"{afectado}, que es vulnerable y aún no tiene corrección publicada."
    anteriores = [f for f in fijas if comparar_rpm(paquete, f) < 0]
    if len(anteriores) == len(fijas):
        return EN_RANGO, f"{afectado}, anterior a la versión corregida {' / '.join(fijas)}."
    if not anteriores and len(fijas) == len(suyas):
        return NO_AFECTADO, f"{no_vulnerable} Es igual o posterior a la versión corregida {' / '.join(fijas)}."
    return POR_VALIDAR, f"{duda} la versión corregida depende de la edición de Red Hat {el} ({' / '.join(fijas)})."


def _ya_corregida(v: str, rangos: List[dict], trama: Optional[str]) -> Optional[str]:
    """Rangos que la versión ya superó, como texto. None si no se puede asegurar (rama más antigua o alguna
    línea de la trama que no se pudo leer como versiones)."""
    partes = [p for p in re.split(r"[;\n]", trama or "") if p.strip()]
    if not rangos or len(partes) != len(rangos) or _rango_afectado(v, rangos):
        return None
    return "; ".join(_texto_rango(r) for r in _superados(v, rangos)[-4:]) or None


def activos_desde_inventario(filas: List[dict], producto: str, rangos: List[dict],
                             plataformas: Optional[List[dict]] = None, trama: Optional[str] = None) -> List[dict]:
    """Un activo por equipo que tiene el producto, con su IP y versión(es).

    confianza: EN_RANGO (afectado: dentro del rango), NO_AFECTADO (el fabricante lo descarta para su sistema o ya tiene la
    corrección) o POR_VALIDAR (la información publicada no alcanza para decidir, o la versión es más antigua que las afectadas). Si el equipo tiene varios
    paquetes, manda el peor resultado. La justificación dice siempre por qué."""
    por_equipo: Dict[str, dict] = {}
    for f, v in versiones_del_producto(filas, producto):
        clave = (f.get("equipo") or "").strip().lower()
        if not clave:
            continue
        e = por_equipo.setdefault(clave, {"equipo": (f.get("equipo") or "").strip(), "ip": None, "versiones": set(), "paquetes": {}})
        e["versiones"].add(v)
        paquete = (f.get("version") or "").strip()
        e["paquetes"][paquete] = (v, e["paquetes"].get(paquete, (v, 0))[1] + 1)
        e["ip"] = e["ip"] or (f.get("ip_principal") or "").strip() or None
    activos = []
    for e in sorted(por_equipo.values(), key=lambda x: x["equipo"].lower()):
        versiones = sorted(e["versiones"], key=version_tupla, reverse=True)
        resultados = []
        # Con la misma versión, primero el paquete más repetido (el principal, no una librería suelta).
        for paquete, (v, _) in sorted(e["paquetes"].items(), key=lambda x: (version_tupla(x[1][0]), x[1][1], x[0]), reverse=True):
            r = _segun_plataforma(paquete, producto, plataformas or [])
            if r is None:
                relacion = f"Este equipo se relaciona con el CVE porque tiene {producto}"
                comparable = _comparable(paquete, v, producto)
                rango = _rango_afectado(comparable, rangos)
                superado = _ya_corregida(comparable, rangos, trama)
                antigua = _mas_antigua(comparable, rangos)
                if re.fullmatch(r"1\.\d+\.\d+_\d+", paquete):  # en el mensaje, «1.8.0_221» completo
                    v = paquete
                if rango:
                    r = EN_RANGO, f"Este equipo está afectado: tiene {producto} {v}, dentro de las versiones afectadas ({_texto_rango(rango)})."
                elif superado:
                    r = NO_AFECTADO, f"{relacion}, pero está con una versión no vulnerable ({v}), posterior a las afectadas ({superado})."
                elif antigua:
                    r = POR_VALIDAR, (f"{relacion} {v}, pero falta confirmar si es vulnerable: es una versión más antigua que "
                                      f"la {antigua}, publicada como afectada, y el aviso no dice nada sobre ella.")
                elif rangos:
                    r = POR_VALIDAR, (f"{relacion} versión {v}, pero falta confirmar si es vulnerable: esa versión no aparece "
                                      "en los rangos publicados.")
                elif (trama or "").strip():
                    r = POR_VALIDAR, (f"{relacion} versión {v}, pero falta confirmar si es vulnerable: las versiones afectadas "
                                      "publicadas no se pueden comparar automáticamente con esta.")
                else:
                    r = POR_VALIDAR, f"{relacion} versión {v}, pero falta confirmar si es vulnerable: el CVE no indica versiones afectadas."
            resultados.append(r)
        confianza, justificacion = min(resultados, key=lambda r: (EN_RANGO, POR_VALIDAR, NO_AFECTADO).index(r[0]))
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
        # Una sola versión publicada («17.0.21.0.3»): «17.0.21» es la misma, escrita más corta.
        if r["desde"] == r.get("hasta") and len(t) >= 3 and d[:len(t)] == t:
            return True
        if t < d or (r.get("desde_excluye") and t == d):
            return False
    if r.get("hasta"):
        h = version_tupla(r["hasta"])
        if r["hasta"].endswith(".*"):  # toda la rama
            return t[:len(h)] <= h
        if t > h or (not r.get("hasta_incluye") and t == h):
            return False
    return bool(r.get("desde") or r.get("hasta"))
