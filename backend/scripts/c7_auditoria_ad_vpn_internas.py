"""Control 7 - AUDITORÍA INTERACTIVA: conexión al Directorio Activo y extracción de las VPN internas.

Muestra en pantalla CADA paso del proceso, tal como lo hace la plataforma:
  1. Parámetros de conexión (servidor, puerto, base de búsqueda, modo de cifrado).
  2. Autenticación: pide usuario y contraseña de red (la contraseña no se ve al escribirla,
     no se guarda en ningún archivo y solo vive en memoria mientras corre el script).
  3. Resolución DNS y conexión TCP al controlador de dominio.
  4. Cifrado STARTTLS: versión TLS, algoritmo y huella SHA-256 del certificado del servidor.
  5. Autenticación (bind) e identidad confirmada por el servidor (whoami).
  6. Ubicación de los grupos de VPN (RDP y APLICACIONES) y extracción paginada de sus miembros
     directos (memberOf), página por página.
  7. Gerente responsable de cada cuenta (primer cargo "Gerente" en la cadena de jefes de AD;
     los cargos "Director..." los valida el aprobador de directores).
  8. Resumen y archivos de evidencia con la fecha de ejecución en el nombre:
       auditoria_vpn_internas_AAAAMMDD_HHMMSS.csv   (una fila por cuenta y grupo)
       auditoria_vpn_internas_AAAAMMDD_HHMMSS.txt   (todo lo mostrado en pantalla)

Solo LECTURA: no modifica AD ni Oracle. Usa los mismos grupos, filtros y reglas que la
plataforma (services/sox/control_7/ldap_vpn.py).

Uso (en backend, con el entorno virtual de la API activado):
  python3 scripts/c7_auditoria_ad_vpn_internas.py
  python3 scripts/c7_auditoria_ad_vpn_internas.py --carpeta /tmp
"""
import argparse
import csv
import getpass
import hashlib
import os
import socket
import ssl
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

try:
    from dotenv import load_dotenv
    load_dotenv(BACKEND / ".env")
except ImportError:
    pass

from ldap3 import NONE, SIMPLE, SUBTREE, Connection, Server, Tls  # noqa: E402
from ldap3.utils.conv import escape_filter_chars  # noqa: E402

from services.sox.control_7 import ldap_vpn  # noqa: E402

INICIO = datetime.now()
SELLO = INICIO.strftime("%Y%m%d_%H%M%S")
_bitacora = []


def linea(texto=""):
    texto = str(texto)
    print(texto, flush=True)
    _bitacora.append(texto)


def paso(numero, texto):
    linea()
    linea("=" * 80)
    linea(f"PASO {numero}. {texto}   [{datetime.now():%H:%M:%S}]")
    linea("=" * 80)


def dato(etiqueta, valor):
    linea(f"  {etiqueta:<34}: {valor}")


def preguntar(texto, defecto=""):
    respuesta = input(f"  {texto}" + (f" [{defecto}]" if defecto else "") + ": ").strip()
    valor = respuesta or defecto
    _bitacora.append(f"  {texto}: {valor}")
    return valor


def main():
    parser = argparse.ArgumentParser(description="Auditoría interactiva de la extracción de VPN internas desde AD")
    parser.add_argument("--carpeta", default=".", help="Carpeta donde se guardan el CSV y el TXT de evidencia")
    args = parser.parse_args()
    carpeta = Path(args.carpeta)
    carpeta.mkdir(parents=True, exist_ok=True)
    nombre = f"auditoria_vpn_internas_{SELLO}"

    linea("#" * 80)
    linea("#  AUDITORÍA SOX - CONTROL 7: EXTRACCIÓN DE VPN INTERNAS DESDE EL DIRECTORIO ACTIVO")
    linea(f"#  Fecha de ejecución : {INICIO:%Y-%m-%d %H:%M:%S}")
    linea(f"#  Equipo             : {socket.gethostname()}")
    linea(f"#  Usuario del sistema: {getpass.getuser()}")
    linea("#" * 80)

    # ------------------------------------------------------------------ 1
    paso(1, "PARÁMETROS DE CONEXIÓN AL DIRECTORIO ACTIVO")
    servidor_env = (ldap_vpn._env("SERVER") or os.getenv("LDAP_SERVER") or "").strip()
    servidor = preguntar("Servidor LDAP (ldap://host:389)", servidor_env)
    base = preguntar("Base de búsqueda (DN)", (os.getenv("LDAP_BASE_DN") or "").strip())
    url = urlparse(servidor if "://" in servidor else "ldap://" + servidor)
    if url.scheme not in ("ldap", "ldaps") or not url.hostname or not base:
        sys.exit("Servidor o base de búsqueda no válidos.")
    puerto = url.port or (636 if url.scheme == "ldaps" else 389)
    modo = ldap_vpn._env("MODE", "starttls_verified").strip().lower()
    ca_path = (ldap_vpn._env("CA_CERT") or os.getenv("LDAP_CA_CERT") or "").strip()
    verificar = modo != "starttls_unverified"
    dato("Servidor", url.hostname)
    dato("Puerto", puerto)
    dato("Protocolo", "LDAPS (TLS directo)" if url.scheme == "ldaps" else "LDAP + STARTTLS")
    dato("Base de búsqueda", base)
    dato("Verificación del certificado", f"sí (CA: {ca_path or 'almacén del sistema'})" if verificar
         else "no (modo starttls_unverified del .env)")
    dato("Grupos de VPN a revisar", ", ".join(f"{k}={v}" for k, v in ldap_vpn.LDAP_GROUPS.items()))

    # ------------------------------------------------------------------ 2
    paso(2, "AUTENTICACIÓN")
    linea("  Ingrese su usuario de red. La contraseña NO se muestra ni se guarda.")
    sugerido = (os.getenv("LDAP_SERVICE_USER") or "").strip()
    usuario = preguntar("Usuario (usuario@dominio o DOMINIO\\usuario)", sugerido)
    if "@" not in usuario and "\\" not in usuario and "=" not in usuario and "@" in sugerido:
        usuario = usuario + "@" + sugerido.split("@", 1)[1]
        dato("Usuario completado como", usuario)
    clave = getpass.getpass("  Contraseña: ")
    _bitacora.append("  Contraseña: ******** (no se registra)")
    if not usuario or not clave:
        sys.exit("Usuario y contraseña son obligatorios.")

    # ------------------------------------------------------------------ 3
    paso(3, "RESOLUCIÓN DNS Y CONEXIÓN TCP")
    t0 = time.monotonic()
    ips = sorted({i[4][0] for i in socket.getaddrinfo(url.hostname, puerto, proto=socket.IPPROTO_TCP)})
    dato("Direcciones IP resueltas", ", ".join(ips))
    if verificar:
        tls = Tls(validate=ssl.CERT_REQUIRED, ca_certs_file=ca_path or None)
    else:
        tls = Tls(validate=ssl.CERT_NONE)
    server = Server(url.hostname, port=puerto, use_ssl=(url.scheme == "ldaps"), tls=tls, get_info=NONE,
                    connect_timeout=ldap_vpn._integer("CONNECT_TIMEOUT", 8, 2, 60))
    conn = Connection(server, user=usuario, password=clave, authentication=SIMPLE,
                      receive_timeout=ldap_vpn._integer("READ_TIMEOUT", 30, 5, 120),
                      auto_referrals=False, raise_exceptions=True)
    del clave
    conn.open()
    dato("Conexión TCP", f"establecida con {conn.socket.getpeername()[0]}:{puerto} "
                         f"({(time.monotonic() - t0) * 1000:.0f} ms)")

    try:
        # -------------------------------------------------------------- 4
        paso(4, "CIFRADO DE LA CONEXIÓN")
        if url.scheme != "ldaps":
            if not conn.start_tls():
                sys.exit("El servidor no aceptó STARTTLS: se cancela para no enviar credenciales sin cifrar.")
            dato("STARTTLS", "negociado correctamente")
        tls_socket = conn.socket
        dato("Versión TLS", tls_socket.version())
        dato("Algoritmo de cifrado", tls_socket.cipher()[0])
        certificado = tls_socket.getpeercert(binary_form=True)
        if certificado:
            dato("Huella SHA-256 del certificado", hashlib.sha256(certificado).hexdigest().upper())
        detalle = tls_socket.getpeercert() or {}
        if detalle:
            sujeto = ", ".join("=".join(x) for rdn in detalle.get("subject", ()) for x in rdn)
            dato("Certificado emitido para", sujeto)
            dato("Válido hasta", detalle.get("notAfter", ""))

        # -------------------------------------------------------------- 5
        paso(5, "AUTENTICACIÓN EN EL DIRECTORIO (BIND)")
        conn.bind()
        dato("Resultado", "autenticación correcta")
        dato("Identidad confirmada por AD", conn.extend.standard.who_am_i() or usuario)

        # -------------------------------------------------------------- 6
        page_size = ldap_vpn._integer("PAGE_SIZE", 200, 20, 1000)
        max_users = ldap_vpn._integer("MAX_USERS_PER_GROUP", 5000, 100, 20000)
        aprobador = ldap_vpn._approver(conn, base)
        filas, personas, encontrados = [], {}, {}
        for tipo, grupo in ldap_vpn.LDAP_GROUPS.items():
            paso(6, f"EXTRACCIÓN DEL GRUPO DE VPN {tipo}")
            filtro_grupo = "(&(objectCategory=group)(cn=" + escape_filter_chars(grupo) + "))"
            dato("Grupo", grupo)
            dato("Filtro para ubicar el grupo", filtro_grupo)
            dn = ldap_vpn._group_dn(conn, base, grupo)
            dato("DN del grupo", dn)
            filtro = "(&(objectCategory=person)(objectClass=user)(memberOf=" + escape_filter_chars(dn) + "))"
            dato("Filtro de miembros directos", filtro)
            dato("Atributos leídos", "sAMAccountName, displayName, userAccountControl, manager, title")
            dato("Tamaño de página", page_size)
            cuentas, cookie, pagina = {}, None, 0
            while True:
                conn.search(base, filtro, search_scope=SUBTREE, paged_size=page_size, paged_cookie=cookie,
                            attributes=["sAMAccountName", "displayName", "userAccountControl", "manager", "title"])
                pagina += 1
                for entrada in conn.response or []:
                    if entrada.get("type") != "searchResEntry":
                        continue
                    attrs = entrada.get("attributes") or {}
                    cuenta = str(ldap_vpn._first(attrs.get("sAMAccountName")) or "").strip().lower()
                    if not cuenta:
                        continue
                    flags = ldap_vpn._first(attrs.get("userAccountControl"))
                    try:
                        activa = None if flags is None else not bool(int(flags) & 2)
                    except (TypeError, ValueError):
                        activa = None
                    cuentas[cuenta] = {"usuario": cuenta,
                                       "nombre": str(ldap_vpn._first(attrs.get("displayName")) or "").strip(),
                                       "activo": activa,
                                       "cargo": str(ldap_vpn._first(attrs.get("title")) or "").strip(),
                                       "manager_dn": str(ldap_vpn._first(attrs.get("manager")) or "").strip() or None}
                linea(f"    Página {pagina:>3}: {len(conn.response or []):>4} registros | acumulado {len(cuentas)}")
                cookie = (conn.result.get("controls", {}).get("1.2.840.113556.1.4.319", {})
                          .get("value", {}).get("cookie"))
                if not cookie:
                    break
                if len(cuentas) > max_users:
                    sys.exit("El grupo supera el máximo configurado de cuentas.")
            activas = sum(1 for c in cuentas.values() if c["activo"])
            dato("Cuentas en el grupo", f"{len(cuentas)} (activas {activas}, deshabilitadas {len(cuentas) - activas})")

            linea("  Resolviendo el gerente de cada cuenta (cadena de jefes de AD)...")
            for info in cuentas.values():
                director = bool(aprobador) and ldap_vpn.is_director(info["cargo"])
                if director:
                    gerente, regla = aprobador, "aprobador de directores"
                elif info["manager_dn"]:
                    gerente = ldap_vpn._find_manager(conn, info["manager_dn"], personas, encontrados)
                    regla = "primer 'Gerente' en la cadena de jefes" if gerente else "sin gerente en la cadena de AD"
                else:
                    gerente, regla = None, "sin jefe registrado en AD"
                filas.append({
                    "fecha_ejecucion": INICIO.strftime("%Y-%m-%d %H:%M:%S"),
                    "tipo_acceso": tipo, "grupo_ldap": grupo, "usuario": info["usuario"],
                    "nombre": info["nombre"],
                    "cuenta_activa": "SI" if info["activo"] else ("NO" if info["activo"] is False else ""),
                    "cargo": info["cargo"],
                    "gerente_usuario": (gerente or {}).get("usuario", ""),
                    "gerente_nombre": (gerente or {}).get("nombre", ""),
                    "gerente_correo": (gerente or {}).get("correo") or "",
                    "regla_gerente": regla,
                })
            dato("Cuentas sin gerente", sum(1 for f in filas if f["tipo_acceso"] == tipo and not f["gerente_usuario"]))
    finally:
        conn.unbind()
        linea()
        linea(f"  Conexión cerrada [{datetime.now():%H:%M:%S}]")

    # ------------------------------------------------------------------ 7
    paso(7, "RESUMEN")
    for tipo in ldap_vpn.LDAP_GROUPS:
        dato(f"Membresías {tipo}", sum(1 for f in filas if f["tipo_acceso"] == tipo))
    dato("Total membresías", len(filas))
    dato("Cuentas únicas", len({f["usuario"] for f in filas}))
    dato("Gerentes distintos", len({f["gerente_usuario"] for f in filas if f["gerente_usuario"]}))
    dato("Duración", f"{(datetime.now() - INICIO).total_seconds():.0f} s")
    linea("  Nota: son membresías directas en AD (memberOf); no son sesiones VPN conectadas.")

    # ------------------------------------------------------------------ 8
    paso(8, "ARCHIVOS DE EVIDENCIA")
    ruta_csv = (carpeta / f"{nombre}.csv").resolve()
    ruta_txt = (carpeta / f"{nombre}.txt").resolve()
    with ruta_csv.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(filas[0].keys()) if filas else ["fecha_ejecucion"],
                                delimiter=";")
        writer.writeheader()
        writer.writerows(filas)
    dato("CSV (detalle por cuenta)", ruta_csv)
    dato("TXT (bitácora del proceso)", ruta_txt)
    ruta_txt.write_text("\n".join(_bitacora) + "\n", encoding="utf-8")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nCancelado por el usuario.")
    except ldap_vpn.LDAPAccessError as exc:
        sys.exit(f"ERROR LDAP: {exc}")
    except Exception as exc:  # muestra el tipo de error sin exponer credenciales
        sys.exit(f"ERROR: {type(exc).__name__}: {exc}")
