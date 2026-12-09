"""Control 7 - AUDITORÍA: muestra paso a paso cómo se extraen de LDAP (AD) las VPN internas (SASE).

Solo LECTURA: no escribe en Oracle ni en AD. Usa EXACTAMENTE las mismas funciones que la
plataforma (services/sox/control_7/ldap_vpn.py), de modo que lo que ve auditoría es lo mismo
que se carga en SOX_C7_VPN_INTERNAS.

Pasos que imprime:
  1. Conexión: servidor, base, modo TLS y cuenta de servicio (la contraseña NUNCA se muestra).
  2. Por cada grupo de VPN (RDP y APLICACIONES): filtro LDAP usado, DN del grupo encontrado
     y cantidad de miembros DIRECTOS (memberOf), con búsqueda paginada.
  3. Gerente responsable de cada cuenta: primer jefe en la cadena "manager" de AD cuyo cargo
     empieza con "Gerente" (las cuentas con cargo "Director..." las valida el aprobador de directores).
  4. Exporta el resultado a CSV para la evidencia.

Uso (en backend, con el entorno virtual de la API activado):
  python3 scripts/c7_auditoria_ldap_vpn_internas.py
  python3 scripts/c7_auditoria_ldap_vpn_internas.py --csv /tmp/vpn_internas_ldap.csv
  python3 scripts/c7_auditoria_ldap_vpn_internas.py --sin-gerentes     (solo membresías, más rápido)
"""
import argparse
import csv
import os
import sys
from datetime import datetime
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

try:
    from dotenv import load_dotenv
    load_dotenv(BACKEND / ".env")
except ImportError:
    pass

from ldap3.utils.conv import escape_filter_chars  # noqa: E402

from services.sox.control_7 import ldap_vpn  # noqa: E402


def linea(texto=""):
    print(texto, flush=True)


def titulo(texto):
    linea()
    linea("=" * 78)
    linea(texto)
    linea("=" * 78)


def main():
    parser = argparse.ArgumentParser(description="Auditoría de la extracción LDAP de VPN internas (Control 7)")
    parser.add_argument("--csv", default=None, help="Ruta del CSV de evidencia (por defecto en la carpeta actual)")
    parser.add_argument("--sin-gerentes", action="store_true", help="No resolver el gerente de cada cuenta")
    args = parser.parse_args()

    ahora = datetime.now()
    salida = Path(args.csv or f"auditoria_vpn_internas_ldap_{ahora:%Y%m%d_%H%M%S}.csv")

    titulo("1. CONEXIÓN LDAP (cuenta de servicio de solo lectura)")
    servidor = (ldap_vpn._env("SERVER") or os.getenv("LDAP_SERVER") or "").strip()
    base = (os.getenv("LDAP_BASE_DN") or "").strip()
    linea(f"Fecha/hora de la consulta : {ahora:%Y-%m-%d %H:%M:%S}")
    linea(f"Servidor                  : {servidor}")
    linea(f"Base de búsqueda (DN)     : {base}")
    linea(f"Modo de cifrado           : {ldap_vpn._env('MODE', 'starttls_verified')}")
    linea(f"Cuenta de servicio        : {(os.getenv('LDAP_SERVICE_USER') or '').strip()}")
    linea("Contraseña                : ******** (no se muestra)")

    page_size = ldap_vpn._integer("PAGE_SIZE", 200, 20, 1000)
    max_users = ldap_vpn._integer("MAX_USERS_PER_GROUP", 5000, 100, 20000)
    conn, base = ldap_vpn._open_connection("Auditoría Control 7 (VPN internas)")
    linea("Resultado                 : conexión cifrada y autenticación correctas")

    filas, personas, encontrados = [], {}, {}
    try:
        aprobador = None if args.sin_gerentes else ldap_vpn._approver(conn, base)
        for tipo, grupo in ldap_vpn.LDAP_GROUPS.items():
            titulo(f"2. GRUPO DE VPN {tipo}: {grupo}")
            filtro_grupo = "(&(objectCategory=group)(cn=" + escape_filter_chars(grupo) + "))"
            linea(f"Filtro para ubicar el grupo : {filtro_grupo}")
            dn = ldap_vpn._group_dn(conn, base, grupo)
            linea(f"DN del grupo encontrado     : {dn}")
            filtro_miembros = ("(&(objectCategory=person)(objectClass=user)(memberOf="
                               + escape_filter_chars(dn) + "))")
            linea(f"Filtro de miembros directos : {filtro_miembros}")
            linea(f"Búsqueda paginada           : {page_size} por página (máximo {max_users} cuentas)")
            usuarios = ldap_vpn._direct_users(conn, base, dn, page_size, max_users,
                                              with_manager=not args.sin_gerentes)
            activas = sum(1 for u in usuarios.values() if u["activo"])
            linea(f"Cuentas en el grupo         : {len(usuarios)} (activas: {activas}, "
                  f"deshabilitadas: {len(usuarios) - activas})")

            for info in usuarios.values():
                gerente, director = None, False
                if not args.sin_gerentes:
                    manager_dn = info.pop("manager_dn", None)
                    director = bool(aprobador) and ldap_vpn.is_director(info.get("cargo"))
                    if director:
                        gerente = aprobador
                    elif manager_dn:
                        gerente = ldap_vpn._find_manager(conn, manager_dn, personas, encontrados)
                filas.append({
                    "tipo_acceso": tipo,
                    "grupo_ldap": grupo,
                    "usuario": info["usuario"],
                    "nombre": info["nombre"] or "",
                    "cuenta_activa": "SI" if info["activo"] else ("NO" if info["activo"] is False else ""),
                    "cargo": info.get("cargo", ""),
                    "gerente_usuario": (gerente or {}).get("usuario", ""),
                    "gerente_nombre": (gerente or {}).get("nombre", ""),
                    "gerente_correo": (gerente or {}).get("correo", "") or "",
                    "regla_gerente": ("" if args.sin_gerentes else
                                      "aprobador de directores" if director else
                                      "primer 'Gerente' en la cadena de jefes" if gerente else
                                      "sin gerente en la cadena de AD"),
                })
    finally:
        conn.unbind()

    if not args.sin_gerentes:
        titulo("3. GERENTE RESPONSABLE DE CADA CUENTA")
        linea("Regla: se sube por el atributo 'manager' de AD hasta el primer cargo que empieza con")
        linea(f"'Gerente' (máximo {ldap_vpn.MAX_MANAGER_LEVELS} niveles). Cargos 'Director...' -> aprobador "
              f"de directores ({ldap_vpn.director_approver()}).")
        sin_gerente = sum(1 for f in filas if not f["gerente_usuario"])
        linea(f"Gerentes distintos  : {len({f['gerente_usuario'] for f in filas if f['gerente_usuario']})}")
        linea(f"Cuentas sin gerente : {sin_gerente}")

    titulo("4. RESUMEN Y EVIDENCIA")
    for tipo in ldap_vpn.LDAP_GROUPS:
        linea(f"Membresías {tipo:<13}: {sum(1 for f in filas if f['tipo_acceso'] == tipo)}")
    linea(f"Total membresías        : {len(filas)}")
    linea(f"Cuentas únicas          : {len({f['usuario'] for f in filas})}")
    linea("Nota: son membresías directas en AD (memberOf); no son sesiones VPN conectadas.")

    with salida.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(filas[0].keys()) if filas else ["tipo_acceso"],
                                delimiter=";")
        writer.writeheader()
        writer.writerows(filas)
    linea(f"CSV de evidencia        : {salida.resolve()}")


if __name__ == "__main__":
    try:
        main()
    except ldap_vpn.LDAPAccessError as exc:
        sys.exit(f"ERROR LDAP: {exc}")
