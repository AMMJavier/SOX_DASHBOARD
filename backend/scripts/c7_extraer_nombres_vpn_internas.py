"""Control 7 - EXTRAE solo el nombre de cada VPN interna de una campaña CERRADA (desde el histórico).

Lee el histórico de VPN internas (AUTOM.SOX_C7_VPN_INTERNAS, la misma tabla que usa la pantalla
"Histórico" de VPN internas) y saca una lista sin repetidos, una por línea, en un archivo .txt.

Solo LECTURA: no modifica nada en Oracle.

- Por defecto toma la ÚLTIMA campaña cerrada (ESTADO 'CERRADA').
- Por defecto saca la cuenta de la VPN (USUARIO, p. ej. "mviverot"). Con --columna nombre saca
  el nombre de la persona (NOMBRE).
- Una cuenta con acceso RDP y APLICACIONES sale una sola vez (salvo que filtres con --tipo).

Uso (en backend, con el entorno virtual de la API activado):
  python3 scripts/c7_extraer_nombres_vpn_internas.py
  python3 scripts/c7_extraer_nombres_vpn_internas.py --columna nombre
  python3 scripts/c7_extraer_nombres_vpn_internas.py --campana 12 --tipo RDP --salida /tmp/vpn_rdp.txt
"""
import argparse
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

try:
    from dotenv import load_dotenv
    load_dotenv(BACKEND / ".env")
except ImportError:
    pass

from database.oracle_connection import OracleConnection  # noqa: E402

COLUMNAS = {"usuario": "USUARIO", "nombre": "NOMBRE"}


def main():
    parser = argparse.ArgumentParser(description="Extrae el nombre de cada VPN interna de una campaña cerrada")
    parser.add_argument("--campana", type=int, default=None, help="ID de campaña (por defecto la última CERRADA)")
    parser.add_argument("--columna", choices=sorted(COLUMNAS), default="usuario",
                        help="usuario = cuenta de la VPN (por defecto); nombre = nombre de la persona")
    parser.add_argument("--tipo", choices=["RDP", "APLICACIONES"], default=None, help="Solo un tipo de acceso")
    parser.add_argument("--salida", default=None, help="Ruta del .txt (por defecto en la carpeta actual)")
    args = parser.parse_args()
    columna = COLUMNAS[args.columna]

    oracle = OracleConnection()
    try:
        cursor = oracle.connect().cursor()
        if args.campana is None:
            cursor.execute("""
                SELECT ID_CAMPANA, NOMBRE_CAMPANA, ESTADO FROM AUTOM.CAMPANAS_SOX
                 WHERE ESTADO = 'CERRADA'
                   AND EXISTS (SELECT 1 FROM AUTOM.SOX_C7_VPN_INTERNAS i WHERE i.ID_CAMPANA = CAMPANAS_SOX.ID_CAMPANA)
                 ORDER BY ID_CAMPANA DESC FETCH FIRST 1 ROWS ONLY
            """)
        else:
            cursor.execute("SELECT ID_CAMPANA, NOMBRE_CAMPANA, ESTADO FROM AUTOM.CAMPANAS_SOX "
                           "WHERE ID_CAMPANA = :p_camp", {"p_camp": args.campana})
        campana = cursor.fetchone()
        if campana is None:
            sys.exit("No se encontró la campaña (o no hay campañas cerradas con VPN internas).")
        id_campana, nombre_campana, estado = campana
        if estado != "CERRADA":
            print(f"Aviso: la campaña {id_campana} está {estado}, no cerrada.")

        sql = f"""
            SELECT DISTINCT TRIM({columna}) FROM AUTOM.SOX_C7_VPN_INTERNAS
             WHERE ID_CAMPANA = :p_camp AND TRIM({columna}) IS NOT NULL
        """
        params = {"p_camp": id_campana}
        if args.tipo:
            sql += " AND TIPO_ACCESO = :p_tipo"
            params["p_tipo"] = args.tipo
        cursor.execute(sql, params)
        nombres = sorted({fila[0] for fila in cursor.fetchall()}, key=str.casefold)
    finally:
        oracle.close()

    sufijo = f"_{args.tipo.lower()}" if args.tipo else ""
    salida = Path(args.salida or f"vpn_internas_{args.columna}_campana_{id_campana}{sufijo}.txt")
    salida.write_text("\n".join(nombres) + ("\n" if nombres else ""), encoding="utf-8")

    print(f"Campaña : {id_campana} - {nombre_campana} ({estado})")
    print(f"Columna : {columna}" + (f"   Tipo: {args.tipo}" if args.tipo else ""))
    print(f"Total   : {len(nombres)}")
    print(f"Archivo : {salida.resolve()}")


if __name__ == "__main__":
    main()
