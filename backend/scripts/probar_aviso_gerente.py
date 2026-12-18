"""Prueba del AVISO DE APERTURA del Control 7 (correo al gerente) enviado SOLO a los correos de prueba.

No cambia nada de la campaña ni registra el aviso como enviado al gerente: el gerente puede
recibir después su aviso real con normalidad. Usa el texto actual de correos.json > aviso_gerentes.

Uso (en el servidor):
    cd /data/sisauto/Proyecto_Sox/sox-dashboard/backend
    .venv/bin/python scripts/probar_aviso_gerente.py                 # lista los gerentes de la campaña
    .venv/bin/python scripts/probar_aviso_gerente.py "galarza"       # muestra el correo en pantalla
    .venv/bin/python scripts/probar_aviso_gerente.py "galarza" --enviar
El correo va SIEMPRE a correos.json > controles.7.aviso_gerentes.modo_prueba.destinatarios,
con asunto [PRUEBA], aunque modo_prueba.activo esté en false.
"""
import os
import sys
import unicodedata
from uuid import uuid4

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(BASE, ".env"))

from database.oracle_database import SessionLocal  # noqa: E402
from services.sox.common import mail_config  # noqa: E402
from services.sox.common import mail_service as mail  # noqa: E402
from services.sox.control_7 import notifications as ext  # noqa: E402

NL = chr(10)


def plain(value):
    return "".join(c for c in unicodedata.normalize("NFD", str(value or "")) if unicodedata.category(c) != "Mn").lower()


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = {a for a in sys.argv[1:] if a.startswith("--")}
    search = plain(args[0]) if args else ""
    db = SessionLocal()
    try:
        campaign = ext.active_campaign(db)
        if not campaign:
            sys.exit("No hay campaña activa.")
        managers, _, _ = ext._campaign_managers(db)
        found = [m for m in managers.values() if not search or search in plain(m["gerente"])]
        print(f"Campaña activa: {campaign['nombre']} | gerentes encontrados: {len(found)}")
        for m in sorted(found, key=lambda x: x["gerente"]):
            print(f"  {m['gerente']:<45} VPN externas={m['vpn']}")
        if not args:
            return
        if len(found) != 1:
            sys.exit("La búsqueda debe dejar UN solo gerente.")
        item = found[0]
        group = ext.joint_groups(db, campaign["id"]).get(item["key"]) or {}
        totals = {"externas": group.get("externas", 0), "internas": group.get("internas", 0)}
        if not totals["externas"] + totals["internas"]:
            totals = {"externas": item["vpn"], "internas": 0}  # ya validó todo: se muestran sus totales
        subject, body = ext.compose(campaign, item["gerente"], ext._pending(item), None, totals)
        if not subject.startswith("[PRUEBA]"):
            subject = f"[PRUEBA] {subject}"
            body = ("*** CORREO DE PRUEBA ***" + NL + f"Este aviso corresponde al gerente: {item['gerente']}." + NL
                    + "No se envió al gerente." + NL + NL + body)
        print(NL + "Asunto: " + subject + NL + "-" * 80 + NL + body + NL + "-" * 80)
        if "--enviar" not in flags:
            print("Para enviarlo a tu correo agrega --enviar.")
            return
        to = mail_config.c7_notice()["destinatarios_prueba"]
        if not to:
            sys.exit("Falta correos.json > controles.7.aviso_gerentes.modo_prueba.destinatarios.")
        print(f"Enviando [PRUEBA] a {', '.join(to)} ...")
        code, out = mail._run_worker("enviar", {
            "emisor": mail.sender(), "destinatarios": list(to), "cc": [], "asunto": subject,
            "cuerpo": body, "formato": "texto", "correlacion": uuid4().hex, "adjuntos": [],
        }, timeout=120)
        if code == 0 and out.get("ok"):
            print("ENVIADO: revisa tu bandeja.")
        else:
            sys.exit(f"NO ENVIADO: {out.get('error') or out}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
