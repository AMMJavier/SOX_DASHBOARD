"""Control 7 - REABRIR las VPN de un gerente para que las valide otra vez (externas e internas).

Uso cuando el gerente se equivocó al guardar: sus VPN de la campaña ACTIVA vuelven a quedar
pendientes (ESTADO 'mantener', sin observación, CONFIRMACION 0), igual que al iniciar la campaña,
y vuelven a aparecer en su Dashboard Gerente para que elija la decisión de nuevo.

- Solo toca las VPN de ese gerente (el nombre se compara palabra por palabra, sin acentos ni
  prefijo de área: "Cecilia Tutiven" reconoce "SAC Cecilia Tutivén").
- Cada VPN reabierta deja una fila en el historial (LOG_VALIDACION_SOX / SOX_C7_VPN_INTERNAS_LOG)
  con la decisión anterior, para la evidencia de auditoría.
- Por defecto SOLO MUESTRA lo que reabriría. Para aplicar los cambios agrega --aplicar.
- Cuando el gerente vuelva a terminar, el aviso de cierre se envía como "Actualización"
  (reemplaza el detalle enviado antes a jefatura).

Uso (en backend, con el entorno virtual de la API activado):
  python3 scripts/c7_reabrir_vpn_gerente.py "Cecilia Tutiven"             (solo muestra)
  python3 scripts/c7_reabrir_vpn_gerente.py "Cecilia Tutiven" --aplicar   (reabre)
"""
import argparse
import re
import sys
import unicodedata
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

try:
    from dotenv import load_dotenv
    load_dotenv(BACKEND / ".env")
except ImportError:
    pass

from database.oracle_connection import OracleConnection  # noqa: E402

# Corto a propósito: cabe en la columna ACCION de ambos historiales.
ACCION = "REAPERTURA_GERENTE"


def _key(nombre):
    value = unicodedata.normalize("NFKD", (nombre or "").replace("\xa0", " "))
    value = "".join(c for c in value if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", value).strip().casefold()


def _parecida(a, b):
    return a == b or (min(len(a), len(b)) >= 4 and SequenceMatcher(None, a, b).ratio() >= 0.8)


def coincide(buscado, gerente):
    """Cada palabra buscada aparece (o casi) en el nombre del gerente."""
    palabras = _key(gerente).split()
    return bool(palabras) and all(any(_parecida(p, w) for w in palabras) for p in _key(buscado).split())


def _txt(valor):
    return "" if valor is None else str(valor)


def main():
    parser = argparse.ArgumentParser(description="Reabre las VPN de un gerente en la campaña activa (Control 7)")
    parser.add_argument("gerente", help='Nombre del gerente, p. ej. "Cecilia Tutiven"')
    parser.add_argument("--aplicar", action="store_true", help="Aplica los cambios (sin esto solo muestra)")
    args = parser.parse_args()
    if len(_key(args.gerente).split()) < 2:
        sys.exit("Escribe nombre y apellido del gerente para no tocar a otra persona.")

    oracle = OracleConnection()
    connection = oracle.connect()
    try:
        cursor = connection.cursor()
        cursor.execute("SELECT MAX(ID_CAMPANA) FROM AUTOM.CAMPANAS_SOX WHERE ESTADO = 'ACTIVA'")
        campana = cursor.fetchone()[0]
        if campana is None:
            sys.exit("No hay una campaña ACTIVA.")

        # Nombres de gerente que coinciden (externas e internas).
        cursor.execute("SELECT DISTINCT GERENTE FROM AUTOM.CHECKPOINT_TRANSFORM WHERE GERENTE IS NOT NULL")
        nombres_ext = sorted(n for (n,) in cursor.fetchall() if coincide(args.gerente, n))
        cursor.execute("SELECT DISTINCT GERENTE FROM AUTOM.SOX_C7_VPN_INTERNAS "
                       "WHERE ID_CAMPANA = :p_camp AND GERENTE IS NOT NULL", {"p_camp": campana})
        nombres_int = sorted(n for (n,) in cursor.fetchall() if coincide(args.gerente, n))
        print(f"Campaña activa: {campana}")
        print(f"Gerente buscado: {args.gerente!r}")
        print(f"  En VPN externas (Check Point): {nombres_ext or 'ninguno'}")
        print(f"  En VPN internas (AD):          {nombres_int or 'ninguno'}")
        if not nombres_ext and not nombres_int:
            sys.exit("No se encontró a ese gerente. Revisa el nombre.")

        # VPN externas ya respondidas (confirmadas o reportadas).
        externas = []
        for nombre in nombres_ext:
            cursor.execute("""
                SELECT DISTINCT CHECKPOINT_UID, REQ, NOMBRE_VPN, GERENTE, ESTADO, OBSERVACION, CONFIRMACION
                  FROM AUTOM.CHECKPOINT_TRANSFORM
                 WHERE GERENTE = :p_ger
                   AND (NVL(CONFIRMACION, 0) = 1
                        OR LOWER(TRIM(NVL(ESTADO, 'mantener'))) IN ('no pertenece', 'otro'))
                 ORDER BY NOMBRE_VPN
            """, {"p_ger": nombre})
            externas += cursor.fetchall()

        internas = []
        for nombre in nombres_int:
            cursor.execute("""
                SELECT ID, USUARIO, NOMBRE, TIPO_ACCESO, GERENTE, ESTADO, OBSERVACION, CONFIRMACION
                  FROM AUTOM.SOX_C7_VPN_INTERNAS
                 WHERE ID_CAMPANA = :p_camp AND GERENTE = :p_ger
                   AND (CONFIRMACION = 1 OR ESTADO IN ('no pertenece', 'otro'))
                 ORDER BY TIPO_ACCESO, USUARIO
            """, {"p_camp": campana, "p_ger": nombre})
            internas += cursor.fetchall()

        print(f"\nVPN externas a reabrir: {len(externas)}")
        for uid, req, vpn, ger, estado, obs, conf in externas:
            print(f"  {_txt(req):<12} {_txt(vpn):<30} decisión: {_txt(estado):<14} {_txt(obs)[:40]}")
        print(f"\nVPN internas a reabrir: {len(internas)}")
        for _id, usuario, nombre, tipo, ger, estado, obs, conf in internas:
            print(f"  {_txt(usuario):<14} {_txt(nombre)[:30]:<30} {_txt(tipo):<13} decisión: {_txt(estado):<14} {_txt(obs)[:40]}")

        if not externas and not internas:
            print("\nNo hay VPN respondidas de ese gerente: no hay nada que reabrir.")
            return
        if not args.aplicar:
            print("\nSOLO VISTA PREVIA: no se cambió nada. Si la lista es correcta, vuelve a ejecutar con --aplicar.")
            return

        for uid, req, vpn, ger, estado, obs, conf in externas:
            cursor.execute("""
                UPDATE AUTOM.CHECKPOINT_TRANSFORM
                   SET ESTADO = 'mantener', OBSERVACION = NULL, CONFIRMACION = 0, FECHA_MODIFICACION = SYSDATE
                 WHERE CHECKPOINT_UID = :p_uid
            """, {"p_uid": uid})
            cursor.execute("""
                INSERT INTO AUTOM.LOG_VALIDACION_SOX
                  (CHECKPOINT_UID, REQ, NOMBRE_VPN, GERENTE, ACCION, ESTADO_ANTERIOR, ESTADO_NUEVO,
                   DECISION_ANTERIOR, DECISION_NUEVA, OBSERVACION_ANTERIOR, OBSERVACION_NUEVA, USUARIO)
                VALUES (:p_uid, :p_req, :p_vpn, :p_ger, :p_acc, :p_ant, 'mantener',
                        :p_ant, 'mantener', :p_obs_ant, :p_obs, 'SCRIPT')
            """, {"p_uid": uid, "p_req": req, "p_vpn": vpn, "p_ger": ger, "p_acc": ACCION,
                  "p_ant": estado, "p_obs_ant": obs, "p_obs": "Reabierta para que el gerente la valide otra vez"})

        ahora = datetime.utcnow()  # mismo criterio (UTC) que la plataforma en las VPN internas
        for _id, usuario, nombre, tipo, ger, estado, obs, conf in internas:
            cursor.execute("""
                UPDATE AUTOM.SOX_C7_VPN_INTERNAS
                   SET ESTADO = 'mantener', OBSERVACION = NULL, CONFIRMADO_POR = NULL, CONFIRMACION = 0,
                       FECHA_MODIFICACION = :p_now
                 WHERE ID = :p_id
            """, {"p_id": _id, "p_now": ahora})
            cursor.execute("""
                INSERT INTO AUTOM.SOX_C7_VPN_INTERNAS_LOG
                  (INTERNA_ID, ID_CAMPANA, CUENTA, TIPO_ACCESO, GERENTE, ACCION, ESTADO_ANTERIOR, ESTADO_NUEVO,
                   OBSERVACION_ANTERIOR, OBSERVACION_NUEVA, USUARIO_SOX, FECHA)
                VALUES (:p_id, :p_camp, :p_cuenta, :p_tipo, :p_ger, :p_acc, :p_ant, 'pendiente',
                        :p_obs_ant, :p_obs, 'SCRIPT', :p_now)
            """, {"p_id": _id, "p_camp": campana, "p_cuenta": usuario, "p_tipo": tipo, "p_ger": ger,
                  "p_acc": ACCION, "p_ant": estado, "p_obs_ant": obs,
                  "p_obs": "Reabierta para que el gerente la valide otra vez", "p_now": ahora})

        connection.commit()
        print(f"\nListo: {len(externas)} VPN externas y {len(internas)} VPN internas vuelven a estar pendientes.")
        print("El gerente ya las ve en su Dashboard Gerente para validarlas de nuevo.")
    except Exception:
        connection.rollback()
        raise
    finally:
        oracle.close()


if __name__ == "__main__":
    main()
