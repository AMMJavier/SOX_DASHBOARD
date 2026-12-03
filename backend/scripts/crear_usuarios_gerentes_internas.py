"""Crea como usuarios de la plataforma a los gerentes de VPN internas que aún no tienen cuenta.

Cada VPN interna de la campaña activa guarda el usuario de red de su responsable
(SOX_C7_VPN_INTERNAS.GERENTE_USUARIO, tomado de AD). Este script cruza esos usuarios con
AUTOM.USUARIOS, comprueba en LDAP que la cuenta siga ACTIVA y crea a los que faltan como
usuarios LDAP con rol "gerencial" (sin contraseña: entran con su clave de red).

Uso (en el servidor, desde la carpeta backend):
    .venv/bin/python scripts/crear_usuarios_gerentes_internas.py           # solo muestra, NO crea
    .venv/bin/python scripts/crear_usuarios_gerentes_internas.py --crear   # crea (pide escribir SI)
No modifica las VPN ni a los usuarios que ya existen (aunque tengan otro rol o estén inactivos).
"""
from __future__ import annotations  # Python 3.9 en el servidor

import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

from sqlalchemy import text  # noqa: E402

from database.oracle_database import SessionLocal  # noqa: E402
from models import Usuario  # noqa: E402
from services.sox.control_7.internal_vpn import active_campaign  # noqa: E402
from services.sox.control_7.ldap_vpn import LDAPAccessError, search_people  # noqa: E402

ROL = "gerencial"


def pending_managers(db, campaign_id):
    """Gerentes de la campaña sin usuario en la plataforma, con su número de VPN."""
    return db.execute(text("""
        SELECT LOWER(i.GERENTE_USUARIO) AS "usuario", MIN(i.GERENTE) AS "nombre",
               MAX(i.GERENTE_CORREO) AS "correo", COUNT(*) AS "vpns"
          FROM AUTOM.SOX_C7_VPN_INTERNAS i
         WHERE i.ID_CAMPANA = :p_camp AND i.GERENTE_USUARIO IS NOT NULL
           AND NOT EXISTS (SELECT 1 FROM AUTOM.USUARIOS u
                            WHERE LOWER(u.USERNAME) = LOWER(i.GERENTE_USUARIO))
         GROUP BY LOWER(i.GERENTE_USUARIO)
         ORDER BY MIN(i.GERENTE)
    """), {"p_camp": campaign_id}).mappings().all()


def ad_account(usuario):
    """La cuenta exacta en AD si está ACTIVA; None si no existe o está deshabilitada."""
    return next((p for p in search_people(usuario) if p["usuario"] == usuario.lower()), None)


def main():
    create = "--crear" in sys.argv
    db = SessionLocal()
    try:
        campaign = active_campaign(db)
        if not campaign:
            sys.exit("No hay una campaña activa.")
        rows = pending_managers(db, campaign["id"])
        print(f"Campaña activa: {campaign['nombre']} (ID {campaign['id']})")
        if not rows:
            print("Todos los gerentes de VPN internas ya tienen usuario en la plataforma.")
            return

        ready, review = [], []
        for r in rows:
            try:
                person = ad_account(r["usuario"])
            except LDAPAccessError as exc:
                sys.exit(f"No se pudo consultar LDAP: {exc}. No se creó nada.")
            line = f"{r['usuario']:<15} {r['nombre'] or '-'} | {r['correo'] or '-'} | {r['vpns']} VPN"
            if person:
                ready.append(r["usuario"])
                print(f"POR CREAR  {line} | {person.get('cargo') or '-'}")
            else:
                review.append(r["usuario"])
                print(f"REVISAR    {line} | no está activo en AD (no se crea)")

        print(f"\nPor crear: {len(ready)} | Para revisar: {len(review)} | Rol: {ROL} (LDAP)")
        if not create:
            print("Solo consulta. Para crearlos: añade --crear")
            return
        if not ready:
            return
        if input(f"Escribe SI para crear {len(ready)} usuario(s): ").strip() != "SI":
            print("Cancelado. No se creó nada.")
            return

        now = datetime.now(timezone.utc).replace(tzinfo=None)
        for usuario in ready:
            db.add(Usuario(username=usuario, auth_provider="ldap", rol=ROL, password_hash=None,
                           activo=1, creado_en=now, actualizado_en=now))
        db.commit()
        print(f"Creados: {len(ready)} usuario(s) gerencial(es) LDAP.")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
