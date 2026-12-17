"""Control 7 - EVIDENCIA de un gerente: reaperturas, historial de sus VPN y correos de cierre.

Solo LECTURA en Oracle (no cambia ninguna VPN). Sirve para revisar reclamos como
"confirmé todas mis VPN pero aparecen vencidas". Reúne en un informe .txt:

  1. Reaperturas (script c7_reabrir_vpn_gerente.py): fecha y hora exactas.
  2. Historial de sus VPN INTERNAS en la campaña (SOX_C7_VPN_INTERNAS_LOG): cada decisión,
     quién la guardó y cuándo; así se ve si confirmó DESPUÉS de la reapertura.
  3. Historial de sus VPN EXTERNAS (LOG_VALIDACION_SOX).
  4. Estado actual de sus VPN internas y externas.
  5. Correos de CIERRE enviados a jefatura (los que reciben Danny y Gino) desde
     SOX_MAIL_OUTBOX: fecha, destinatarios, asunto y cuerpo completo.
     (El PDF adjunto no se guarda en la base; el cuerpo trae el resumen de decisiones.)

Con --enviar-a envía el informe a ese correo (Microsoft Graph, mismo buzón emisor de SOX),
con el .txt adjunto. Solo dominios permitidos en la configuración de correo.

Uso (en backend, con el entorno virtual de la API activado):
  python3 scripts/c7_evidencia_cierre_gerente.py "Cecilia Tutiven"
  python3 scripts/c7_evidencia_cierre_gerente.py "Cecilia Tutiven" --enviar-a usuario@claro.com.ec
  python3 scripts/c7_evidencia_cierre_gerente.py "Cecilia Tutiven" --campana 381
"""
import argparse
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from dotenv import load_dotenv
    load_dotenv(BACKEND / ".env")
except ImportError:
    pass

from database.oracle_connection import OracleConnection  # noqa: E402
from c7_reabrir_vpn_gerente import coincide, _key  # noqa: E402

# Las VPN internas guardan las fechas en UTC; Ecuador continental es UTC-5 todo el año.
UTC_A_ECUADOR = timedelta(hours=-5)
NL = "\n"


def _txt(valor):
    if valor is None:
        return ""
    if hasattr(valor, "read"):  # CLOB
        valor = valor.read()
    if isinstance(valor, datetime):
        return valor.strftime("%Y-%m-%d %H:%M:%S")
    return str(valor)


def _ecuador(valor_utc):
    if not isinstance(valor_utc, datetime):
        return _txt(valor_utc)
    return (valor_utc + UTC_A_ECUADOR).strftime("%Y-%m-%d %H:%M:%S")


def _rows(cursor, sql, params):
    cursor.execute(sql, params)
    cols = [c[0] for c in cursor.description]
    return [dict(zip(cols, r)) for r in cursor.fetchall()]


def main():
    parser = argparse.ArgumentParser(description="Evidencia de reaperturas, decisiones y correos de cierre de un gerente")
    parser.add_argument("gerente", help='Nombre y apellido, p. ej. "Cecilia Tutiven"')
    parser.add_argument("--campana", type=int, default=None, help="ID de campaña (por defecto la ACTIVA o la última)")
    parser.add_argument("--enviar-a", default=None, help="Correo al que se envía el informe (opcional)")
    parser.add_argument("--salida", default=None, help="Ruta del .txt (por defecto en la carpeta actual)")
    args = parser.parse_args()
    if len(_key(args.gerente).split()) < 2:
        sys.exit("Escribe nombre y apellido del gerente.")

    lineas = []

    def out(texto=""):
        print(texto)
        lineas.append(texto)

    oracle = OracleConnection()
    try:
        cursor = oracle.connect().cursor()
        if args.campana is None:
            cursor.execute("""
                SELECT ID_CAMPANA FROM AUTOM.CAMPANAS_SOX
                 ORDER BY CASE WHEN ESTADO = 'ACTIVA' THEN 0 ELSE 1 END, ID_CAMPANA DESC
                 FETCH FIRST 1 ROWS ONLY""")
            fila = cursor.fetchone()
            if not fila:
                sys.exit("No hay campañas.")
            campana = fila[0]
        else:
            campana = args.campana
        info = _rows(cursor, """
            SELECT ID_CAMPANA, NOMBRE_CAMPANA, ESTADO, FECHA_LIMITE, FECHA_FIN
              FROM AUTOM.CAMPANAS_SOX WHERE ID_CAMPANA = :p_camp""", {"p_camp": campana})
        if not info:
            sys.exit(f"No existe la campaña {campana}.")
        info = info[0]

        out(f"INFORME CONTROL 7 - {args.gerente}")
        out(f"Generado: {datetime.now():%Y-%m-%d %H:%M:%S}")
        out(f"Campaña : {info['ID_CAMPANA']} - {_txt(info['NOMBRE_CAMPANA'])} ({_txt(info['ESTADO'])})")
        out(f"Fecha límite: {_txt(info['FECHA_LIMITE'])}   Cierre: {_txt(info['FECHA_FIN']) or '-'}")

        # ---- VPN internas del gerente (estado actual) ----
        internas = [r for r in _rows(cursor, """
            SELECT ID, USUARIO, NOMBRE, TIPO_ACCESO, GERENTE, GERENTE_USUARIO, ESTADO, OBSERVACION,
                   CONFIRMACION, CONFIRMADO_POR, FECHA_MODIFICACION
              FROM AUTOM.SOX_C7_VPN_INTERNAS WHERE ID_CAMPANA = :p_camp
             ORDER BY TIPO_ACCESO, USUARIO""", {"p_camp": campana}) if coincide(args.gerente, r["GERENTE"])]
        ids_internas = {r["ID"] for r in internas}
        nombres = sorted({_txt(r["GERENTE"]) for r in internas})
        out(f"Gerente en VPN internas: {', '.join(nombres) or 'no encontrado'}")

        # ---- Historial de internas (todas las acciones sobre sus cuentas o a su nombre) ----
        log_int = [r for r in _rows(cursor, """
            SELECT ID, INTERNA_ID, FECHA, USUARIO_SOX, GERENTE, CUENTA, TIPO_ACCESO, ACCION,
                   ESTADO_ANTERIOR, ESTADO_NUEVO, OBSERVACION_NUEVA
              FROM AUTOM.SOX_C7_VPN_INTERNAS_LOG WHERE ID_CAMPANA = :p_camp
             ORDER BY FECHA, ID""", {"p_camp": campana})
            if r["INTERNA_ID"] in ids_internas or coincide(args.gerente, r["GERENTE"])]

        # ---- Historial de externas ----
        log_ext = [r for r in _rows(cursor, """
            SELECT FECHA_EVENTO, USUARIO, GERENTE, REQ, NOMBRE_VPN, ACCION,
                   ESTADO_ANTERIOR, ESTADO_NUEVO, OBSERVACION_NUEVA
              FROM AUTOM.LOG_VALIDACION_SOX
             WHERE FECHA_EVENTO >= (SELECT NVL(MIN(FECHA_INICIO), SYSDATE - 365)
                                      FROM AUTOM.CAMPANAS_SOX WHERE ID_CAMPANA = :p_camp)
             ORDER BY FECHA_EVENTO""", {"p_camp": campana}) if coincide(args.gerente, r["GERENTE"])]

        # 1. Reaperturas
        out("")
        out("=" * 100)
        out("1. REAPERTURAS (script c7_reabrir_vpn_gerente.py)")
        out("=" * 100)
        reap_int = [r for r in log_int if _txt(r["ACCION"]) == "REAPERTURA_GERENTE"]
        reap_ext = [r for r in log_ext if _txt(r["ACCION"]) == "REAPERTURA_GERENTE"]
        if reap_int:
            fechas = sorted(r["FECHA"] for r in reap_int)
            out(f"Internas: {len(reap_int)} VPN reabiertas. Hora Ecuador: {_ecuador(fechas[0])}"
                + (f" a {_ecuador(fechas[-1])}" if fechas[-1] != fechas[0] else "")
                + f"  (UTC guardado: {_txt(fechas[0])})")
        else:
            out("Internas: sin reaperturas registradas.")
        if reap_ext:
            fechas = sorted(r["FECHA_EVENTO"] for r in reap_ext)
            out(f"Externas: {len(reap_ext)} VPN reabiertas. Fecha: {_txt(fechas[0])}"
                + (f" a {_txt(fechas[-1])}" if fechas[-1] != fechas[0] else ""))
        else:
            out("Externas: sin reaperturas registradas.")

        # 2. Historial internas
        out("")
        out("=" * 100)
        out("2. HISTORIAL VPN INTERNAS (hora Ecuador)")
        out("=" * 100)
        out(f"{'Fecha':<20} {'Usuario SOX':<14} {'Cuenta':<14} {'Acceso':<13} {'Acción':<24} {'Antes':<13} {'Después':<13} Observación")
        for r in log_int:
            out(f"{_ecuador(r['FECHA']):<20} {_txt(r['USUARIO_SOX'])[:14]:<14} {_txt(r['CUENTA'])[:14]:<14} "
                f"{_txt(r['TIPO_ACCESO'])[:13]:<13} {_txt(r['ACCION'])[:24]:<24} {_txt(r['ESTADO_ANTERIOR'])[:13]:<13} "
                f"{_txt(r['ESTADO_NUEVO'])[:13]:<13} {_txt(r['OBSERVACION_NUEVA'])[:60]}")
        if not log_int:
            out("(sin registros)")
        ultima_reap = max((r["FECHA"] for r in reap_int), default=None)
        if ultima_reap:
            despues = [r for r in log_int if r["FECHA"] > ultima_reap and _txt(r["ACCION"]) != "REAPERTURA_GERENTE"]
            out("")
            out(f"Acciones sobre internas DESPUÉS de la última reapertura ({_ecuador(ultima_reap)}): {len(despues)}")

        # 3. Historial externas
        out("")
        out("=" * 100)
        out("3. HISTORIAL VPN EXTERNAS")
        out("=" * 100)
        for r in log_ext:
            out(f"{_txt(r['FECHA_EVENTO']):<20} {_txt(r['USUARIO'])[:14]:<14} {_txt(r['REQ'])[:12]:<12} "
                f"{_txt(r['NOMBRE_VPN'])[:28]:<28} {_txt(r['ACCION'])[:24]:<24} {_txt(r['ESTADO_ANTERIOR'])[:13]:<13} "
                f"{_txt(r['ESTADO_NUEVO'])[:13]:<13} {_txt(r['OBSERVACION_NUEVA'])[:50]}")
        if not log_ext:
            out("(sin registros)")

        # 4. Estado actual
        out("")
        out("=" * 100)
        out("4. ESTADO ACTUAL VPN INTERNAS")
        out("=" * 100)
        confirmadas = sum(1 for r in internas if _txt(r["CONFIRMACION"]) == "1")
        out(f"Total: {len(internas)}   Confirmadas: {confirmadas}   Pendientes: {len(internas) - confirmadas}")
        for r in internas:
            out(f"{_txt(r['USUARIO'])[:14]:<14} {_txt(r['NOMBRE'])[:30]:<30} {_txt(r['TIPO_ACCESO'])[:13]:<13} "
                f"estado={_txt(r['ESTADO']):<13} conf={_txt(r['CONFIRMACION'])} por={_txt(r['CONFIRMADO_POR']) or '-':<12} "
                f"modif={_ecuador(r['FECHA_MODIFICACION']) or '-'}")

        # 5. Correos de cierre
        out("")
        out("=" * 100)
        out("5. CORREOS DE CIERRE ENVIADOS A JEFATURA (SOX_MAIL_OUTBOX)")
        out("=" * 100)
        correos = [r for r in _rows(cursor, """
            SELECT ID, FECHA_SOLICITUD, FECHA_ENVIO, ESTADO, DETALLE, DESTINATARIOS, CC, ASUNTO, CUERPO,
                   GERENTE, GERENTE_KEY, INTERNET_MESSAGE_ID
              FROM AUTOM.SOX_MAIL_OUTBOX
             WHERE CONTROL_NUMERO = 7 AND TIPO_EVIDENCIA = 'cierre_gerente' AND ID_CAMPANA = :p_camp
             ORDER BY ID""", {"p_camp": campana}) if coincide(args.gerente, r["GERENTE"])]
        if not correos:
            out("No hay correos de cierre registrados para este gerente en la campaña.")
        for r in correos:
            out("-" * 100)
            out(f"Referencia SOX : C7-{r['ID']}")
            out(f"Solicitado     : {_txt(r['FECHA_SOLICITUD'])}")
            out(f"Enviado        : {_txt(r['FECHA_ENVIO']) or '-'}   Estado: {_txt(r['ESTADO'])} {_txt(r['DETALLE'])}")
            out(f"Para           : {_txt(r['DESTINATARIOS'])}")
            out(f"CC             : {_txt(r['CC']) or '-'}")
            out(f"Asunto         : {_txt(r['ASUNTO'])}")
            out(f"Message-ID     : {_txt(r['INTERNET_MESSAGE_ID']) or '-'}")
            out("")
            out(_txt(r["CUERPO"]))
            out("")
    finally:
        oracle.close()

    slug = "_".join(_key(args.gerente).split())
    salida = Path(args.salida or f"evidencia_c7_{slug}_campana_{campana}_{datetime.now():%Y%m%d_%H%M%S}.txt")
    salida.write_text(NL.join(lineas) + NL, encoding="utf-8")
    print(f"\nInforme guardado en: {salida.resolve()}")

    if args.enviar_a:
        from services.sox.common import mail_service as mail
        destino = args.enviar_a.strip()
        dominio = destino.rsplit("@", 1)[-1].lower()
        if not mail.EMAIL_RE.fullmatch(destino) or dominio not in mail.allowed_domains():
            sys.exit(f"Correo no permitido: {destino} (dominios permitidos: {', '.join(sorted(mail.allowed_domains()))})")
        cuerpo = NL.join([
            "Informe de evidencia Control 7 generado por script (solo lectura).",
            "",
            f"Gerente: {args.gerente}",
            f"Campaña: {campana}",
            f"Correos de cierre encontrados: {len(correos)}",
            "",
            "Se adjunta el informe completo: reaperturas, historial de decisiones (internas y externas),",
            "estado actual y el cuerpo de cada correo de cierre enviado a jefatura.",
        ])
        code, res = mail._run_worker("enviar", {
            "emisor": mail.sender(), "destinatarios": [destino], "cc": [],
            "asunto": f"Evidencia Control 7 - {args.gerente} - campaña {campana}",
            "cuerpo": cuerpo, "formato": "texto", "correlacion": os.urandom(16).hex(),
            "adjuntos": [{"nombre": salida.name, "ruta": str(salida.resolve()), "content_type": "text/plain"}],
        }, timeout=120)
        if code == 0 and res.get("ok"):
            print(f"Informe enviado a {destino}.")
        else:
            sys.exit(f"No se pudo enviar el correo: {res.get('error')}")


if __name__ == "__main__":
    main()
