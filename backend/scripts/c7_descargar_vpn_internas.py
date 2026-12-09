"""Control 7 - DESCARGA de las VPN internas de la campaña (tabla AUTOM.SOX_C7_VPN_INTERNAS) a CSV.

Solo LECTURA: no modifica Oracle ni AD. Descarga cada cuenta con su tipo de acceso, gerente,
decisión, observación y quién/cuándo la confirmó (la foto de la campaña, que incluye las cuentas
que ya se dieron de baja en AD).

Con --comparar-ldap agrega la columna EN_LDAP_HOY (SI / NO): consulta en ese momento los grupos
de VPN en AD (mismas funciones que la plataforma) y marca qué cuentas siguen en el grupo. Las que
dicen NO salieron del grupo después de cargarse en la campaña (p. ej. bajas ya ejecutadas).

Uso (en backend, con el entorno virtual de la API activado):
  python3 scripts/c7_descargar_vpn_internas.py                      (campaña activa)
  python3 scripts/c7_descargar_vpn_internas.py --comparar-ldap
  python3 scripts/c7_descargar_vpn_internas.py --campana 12 --csv /tmp/vpn_internas_c12.csv
"""
import argparse
import csv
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

from database.oracle_connection import OracleConnection  # noqa: E402

COLUMNAS = ["ID", "ID_CAMPANA", "USUARIO", "NOMBRE", "TIPO_ACCESO", "ACTIVO_AD", "GERENTE",
            "GERENTE_USUARIO", "GERENTE_CORREO", "GERENTE_MANUAL", "ESTADO", "OBSERVACION",
            "CONFIRMACION", "CONFIRMADO_POR", "FECHA_MODIFICACION", "FECHA_CARGA"]


def _texto(valor):
    if valor is None:
        return ""
    if hasattr(valor, "read"):  # CLOB
        valor = valor.read()
    if isinstance(valor, datetime):
        return valor.strftime("%Y-%m-%d %H:%M:%S")
    return str(valor)


def main():
    parser = argparse.ArgumentParser(description="Descarga a CSV las VPN internas de la campaña (Control 7)")
    parser.add_argument("--campana", type=int, default=None, help="ID de campaña (por defecto la ACTIVA)")
    parser.add_argument("--csv", default=None, help="Ruta del CSV (por defecto en la carpeta actual)")
    parser.add_argument("--comparar-ldap", action="store_true",
                        help="Agrega la columna EN_LDAP_HOY consultando los grupos de VPN en AD")
    args = parser.parse_args()

    oracle = OracleConnection()
    try:
        cursor = oracle.connect().cursor()
        campana = args.campana
        if campana is None:
            cursor.execute("SELECT MAX(ID_CAMPANA) FROM AUTOM.CAMPANAS_SOX WHERE ESTADO = 'ACTIVA'")
            campana = cursor.fetchone()[0]
            if campana is None:
                sys.exit("No hay una campaña ACTIVA. Indica una con --campana <ID>.")
        cursor.execute(f"""
            SELECT {', '.join(COLUMNAS)}
              FROM AUTOM.SOX_C7_VPN_INTERNAS
             WHERE ID_CAMPANA = :p_camp
             ORDER BY TIPO_ACCESO, GERENTE, USUARIO
        """, {"p_camp": campana})
        filas = [dict(zip(COLUMNAS, (_texto(v) for v in fila))) for fila in cursor.fetchall()]
    finally:
        oracle.close()

    columnas = list(COLUMNAS)
    if args.comparar_ldap:
        from services.sox.control_7.ldap_vpn import read_internal_access
        print("Consultando los grupos de VPN en AD...", flush=True)
        ldap = read_internal_access()
        vigentes = {(u["usuario"].lower(), fuente) for u in ldap["usuarios"] for fuente in u["fuentes"]}
        columnas.append("EN_LDAP_HOY")
        for fila in filas:
            fila["EN_LDAP_HOY"] = "SI" if (fila["USUARIO"].lower(), fila["TIPO_ACCESO"]) in vigentes else "NO"

    salida = Path(args.csv or f"vpn_internas_campana_{campana}_{datetime.now():%Y%m%d_%H%M%S}.csv")
    with salida.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=columnas, delimiter=";")
        writer.writeheader()
        writer.writerows(filas)

    print(f"Campaña           : {campana}")
    for tipo in sorted({f["TIPO_ACCESO"] for f in filas}):
        print(f"{tipo:<18}: {sum(1 for f in filas if f['TIPO_ACCESO'] == tipo)}")
    print(f"Total             : {len(filas)}")
    print(f"Confirmadas       : {sum(1 for f in filas if f['CONFIRMACION'] == '1')}")
    print(f"Pendientes        : {sum(1 for f in filas if f['CONFIRMACION'] != '1')}")
    if args.comparar_ldap:
        print(f"Ya no están en AD : {sum(1 for f in filas if f['EN_LDAP_HOY'] == 'NO')}")
    print(f"CSV               : {salida.resolve()}")


if __name__ == "__main__":
    main()
