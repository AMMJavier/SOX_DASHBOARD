"""Prueba del aviso de CIERRE del Control 7 (gerente terminó de validar sus VPN) sin tocar decisiones.

No cambia ninguna VPN: lee las decisiones actuales de la campaña activa.

Uso (en el servidor, desde la carpeta backend):
    .venv/bin/python scripts/probar_cierre_gerente.py                       # lista gerentes: respondidas / pendientes
    .venv/bin/python scripts/probar_cierre_gerente.py "galarza"             # solo los que coinciden (nombre, usuario o correo)
    .venv/bin/python scripts/probar_cierre_gerente.py "galarza" --pdf       # genera el PDF en /tmp para revisarlo
    .venv/bin/python scripts/probar_cierre_gerente.py "galarza" --enviar    # envía el correo [PRUEBA]
Opciones de --enviar:
    --forzar    envía aunque el gerente aún tenga VPN sin responder (solo para ver el formato).
    --repetir   permite reenviar la prueba aunque ya se haya enviado con las mismas decisiones.

Evidencia REAL (para gerentes que terminaron antes de activar el aviso automático):
    .venv/bin/python scripts/probar_cierre_gerente.py "galarza" --real
    Envía el correo y el PDF a cierre_gerente.destinatarios con copias, SIN [PRUEBA]. Solo si el gerente
    respondió todas sus VPN, pide escribir SI antes de enviar y no se repite si esas decisiones ya se enviaron.
El correo de prueba va SIEMPRE a correos.json > controles.7.cierre_gerente.modo_prueba.destinatarios
(nunca a Gino / Danny ni a los gerentes), con asunto [PRUEBA], y queda en SOX_MAIL_OUTBOX.
"""
import os
import sys
import unicodedata
from uuid import uuid4

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

from sqlalchemy import text  # noqa: E402

from database.oracle_database import SessionLocal  # noqa: E402
from services.sox.common import mail_config  # noqa: E402
from services.sox.control_7 import closure_notice as closure  # noqa: E402
from services.sox.control_7 import notifications as ext  # noqa: E402
from services.sox.control_7.decision_rules import is_answered  # noqa: E402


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
        externas, internas = closure._load(db, campaign)
        groups, _ = closure._groups(db, externas, internas)
        found = [g for g in groups.values()
                 if not search or search in plain(g["gerente"]) or search in plain(g["id"])
                 or any(search in plain(k) for k in g["claves"])]
        print(f"Campaña activa: {campaign['nombre']} | gerentes encontrados: {len(found)}")
        for g in sorted(found, key=lambda x: x["gerente"]):
            rows = g["externas"] + g["internas"]
            done = sum(1 for r in rows if is_answered(r["estado"], r["confirmacion"]))
            status = "COMPLETO" if closure._complete(g) else "PENDIENTE"
            print(f"  {status:<9} {g['gerente']:<40} externas={len(g['externas']):<4} internas={len(g['internas']):<4}"
                  f" respondidas={done}/{len(rows)}  correo={g['correo'] or '-'}")
        if not ({"--pdf", "--enviar", "--real"} & flags):
            return
        if len(found) != 1:
            sys.exit("Para --pdf / --enviar / --real la búsqueda debe dejar UN solo gerente.")
        item = found[0]
        if "--pdf" in flags:
            path = f"/tmp/cierre_{'_'.join(plain(item['gerente']).split())}.pdf"
            with open(path, "wb") as handle:
                handle.write(closure.build_pdf(campaign, item, False, "PRUEBA"))
            print(f"PDF generado: {path}")
        if "--enviar" in flags and "--real" in flags:
            sys.exit("Usa --enviar (prueba) o --real (evidencia real), no ambas.")
        if "--real" in flags:
            if {"--forzar", "--repetir"} & flags:
                sys.exit("--real no admite --forzar ni --repetir: solo se envía la evidencia completa y una sola vez.")
            if not closure._complete(item):
                sys.exit("El gerente aún tiene VPN sin responder: no se envía la evidencia real.")
            config = dict(mail_config.c7_closure())
            if not config["activo"] or not config["destinatarios"]:
                sys.exit("cierre_gerente debe tener activo=true y destinatarios en correos.json.")
            config["modo_prueba"] = False
            print(f"Gerente: {item['gerente']}")
            print(f"Para:   {', '.join(config['destinatarios'])}")
            print(f"CC:     {', '.join(config['copias']) or '-'}")
            if input("Escribe SI para enviar la evidencia REAL: ").strip().upper() != "SI":
                sys.exit("Cancelado: no se envió nada.")
        if "--enviar" in flags:
            if not closure._complete(item) and "--forzar" not in flags:
                sys.exit("El gerente aún tiene VPN sin responder. Usa --forzar para enviar la prueba igual.")
            config = dict(mail_config.c7_closure())
            if not config["destinatarios_prueba"]:
                sys.exit("Falta correos.json > controles.7.cierre_gerente.modo_prueba.destinatarios.")
            config["modo_prueba"] = True  # La prueba nunca va a los destinatarios reales.
        if {"--enviar", "--real"} & flags:
            if "--repetir" in flags:
                original = closure._signature
                closure._signature = lambda group: original(group)[:8] + uuid4().hex
            admin = db.execute(text("""
                SELECT ID, USERNAME FROM AUTOM.USUARIOS
                 WHERE ROL IN ('administrador', 'desarrollador') AND ACTIVO = 1 ORDER BY ID FETCH FIRST 1 ROWS ONLY
            """)).first()
            if not admin:
                sys.exit("No hay un usuario administrador activo para registrar el envío.")
            real = "--real" in flags
            if real:
                print("Enviando evidencia REAL ...")
            else:
                print(f"Enviando [PRUEBA] a {', '.join(config['destinatarios_prueba'])} ...")
            ok = closure._send(db, config, campaign, item, admin[0],
                               f"{admin[1]} ({'envío manual' if real else 'prueba manual'})")
            if ok:
                print("ENVIADO." if real else "ENVIADO: revisa tu bandeja.")
            elif real:
                print("NO ENVIADO: ya se había enviado esta evidencia con las mismas decisiones o falló Graph (ver SOX_MAIL_OUTBOX).")
            else:
                print("NO ENVIADO: ya se había enviado esta misma prueba (usa --repetir) o falló Graph (ver SOX_MAIL_OUTBOX).")
    finally:
        db.close()


if __name__ == "__main__":
    main()
