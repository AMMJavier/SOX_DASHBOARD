"""PROVISIONAL (solo esta campaña, no se sube a git).

Reasigna las VPN externas de un gerente a otro justo después de "Actualizar campaña"
(sincronización con Check Point), antes de sincronizar contactos LDAP.

SOLO POR ESTA OCASIÓN: se aplica únicamente a la campaña que ya está activa (iniciada hasta
VALIDO_HASTA_INICIO). Una campaña nueva, iniciada después, no se ve afectada aunque este
archivo siga en el servidor; al iniciar campaña tampoco se ejecuta.

Delegaciones por vacaciones (solo esta campaña): Paola Galecio -> Adolfo Maridueña,
Ruth Terrelonge -> Lucia Ochoa, Néstor Mujica -> Ligia Quinde, Simon Cevallos -> Jose Rendon,
Jonson Peñafiel -> Kristell Aguilar. Los nombres se comparan sin acentos ni mayúsculas, palabra
por palabra y tolerando una letra de diferencia (Jonson/Jhonson, Kristell/Kristel).

Ejemplo: "TIC Rodrigo Moscoso" pasa a "TIC Adolfo Plua". Si Adolfo ya tiene VPN propias en
Check Point se usa exactamente su nombre, para que todo quede bajo el mismo gerente. Después la
sincronización de contactos busca a Adolfo en LDAP y le vincula su usuario y correo, así que
Adolfo ve y valida esas VPN y recibe los avisos.

VPN internas (apply_internas): las cuentas del gerente original pasan al delegado en la
campaña activa, también la propia cuenta del delegado si era del original (se la valida él mismo,
solo esta vez).
Se ejecuta con "Actualizar campaña" y después de "Cargar desde LDAP" en VPN internas.
No marca GERENTE_MANUAL: la próxima campaña toma el gerente de AD (el original) como siempre.

Para desactivarlo: deja REASIGNAR vacío ({}) y reinicia la API.
"""
import re
from datetime import date, datetime
from difflib import SequenceMatcher

from services.sox.control_7.decision_rules import manager_key

# nombre del gerente original -> nombre del gerente que valida (sin prefijo de área).
REASIGNAR = {
    "Rodrigo Moscoso": "Adolfo Plua",
    # Vacaciones: delegaron sus VPN a un colega solo por esta campaña.
    "Paola Galecio": "Adolfo Maridueña",
    "Ruth Terrelonge": "Lucia Ochoa",
    "Néstor Mujica": "Ligia Quinde",
    # Simón Zevallos ya valida: lo que pasó a Rendon y luego a Veronica Vivero vuelve a él
    # (nombre completo de AD, con prefijo de área, para encontrarlo en LDAP).
    "Veronica Vivero": "JUR Simón Zevallos",
    "Jonson Peñafiel": "Kristell Aguilar",
    "Jean Jaramillo": "Nicole Salmon",
}

# Solo campañas iniciadas hasta esta fecha (la campaña activa de hoy).
VALIDO_HASTA_INICIO = date(2026, 12, 7)


def _similar(a, b):
    """Misma palabra, o casi (una letra de diferencia en palabras de 4 letras o más)."""
    return a == b or (min(len(a), len(b)) >= 4 and SequenceMatcher(None, a, b).ratio() >= 0.8)


def _matches(person, name):
    """True si TODAS las palabras de person (nombre y apellido) están en name, en cualquier
    orden, sin acentos ni mayúsculas: "Néstor Mujica" = "TIC Nestor Alfonso Mujica"."""
    words = manager_key(name).split()
    return bool(words) and all(any(_similar(p, w) for w in words) for p in manager_key(person).split())


def _target_name(original, old, new, existing):
    """Nombre final: el de Check Point del nuevo gerente si ya existe; si no, el original
    con el nombre cambiado (conserva el prefijo de área, p. ej. 'TIC')."""
    for name in existing:
        if _matches(new, name):
            return name
    # El nuevo ya trae su prefijo de área ("JUR Veronica Vivero"): se usa tal cual.
    first = new.split()[0] if new.split() else ""
    if len(new.split()) > 2 and first.isupper() and first.isalpha() and len(first) <= 4:
        return new
    words = re.sub(r"\s+", " ", (original or "").replace("\xa0", " ")).strip().split(" ")
    old_words = manager_key(old).split()
    hits = [i for i, w in enumerate(words) if any(_similar(manager_key(w), o) for o in old_words)]
    if hits:
        return " ".join(words[:hits[0]] + [new] + words[hits[-1] + 1:])
    return new


def _this_campaign(cursor):
    """ID de la campaña activa si es la de esta ocasión; None en cualquier otro caso."""
    cursor.execute("""
        SELECT ID_CAMPANA, FECHA_INICIO FROM AUTOM.CAMPANAS_SOX
         WHERE ESTADO = 'ACTIVA' ORDER BY ID_CAMPANA DESC FETCH FIRST 1 ROWS ONLY
    """)
    campaign = cursor.fetchone()
    started = campaign[1] if campaign else None
    if isinstance(started, datetime):
        started = started.date()
    if not started or started > VALIDO_HASTA_INICIO:
        print(f"[SOX C7 REASIGNACION] No se aplica: la campaña activa ({campaign[0] if campaign else '-'}) "
              f"no es la de esta ocasión", flush=True)
        return None
    return campaign[0]


def _new_manager(cursor, new):
    """(nombre, usuario LDAP, correo) del gerente que valida: de SOX_GERENTES_CONTACTO (lo llena
    "Actualizar campaña" con las externas) o, si no está, directamente de LDAP."""
    cursor.execute("""
        SELECT NOMBRE_COMPLETO, LDAP_CN, CORREO FROM AUTOM.SOX_GERENTES_CONTACTO
         WHERE ACTIVO = 1 AND LDAP_CN IS NOT NULL
    """)
    for nombre, usuario, correo in cursor.fetchall():
        if _matches(new, nombre):
            return nombre, usuario.strip().lower(), correo
    from auth.ldap_service import get_user_email_by_cn
    found = get_user_email_by_cn(new)
    if found and found.get("username"):
        return new, found["username"].strip().lower(), found.get("correo")
    return None


def apply_internas():
    """Reasigna las VPN internas de la campaña activa (solo la de esta ocasión). Hace su commit."""
    if not REASIGNAR:
        return {}
    from database.oracle_connection import OracleConnection
    oracle = OracleConnection()
    try:
        connection = oracle.connect()
        cursor = connection.cursor()
        campaign_id = _this_campaign(cursor)
        if campaign_id is None:
            return {}
        cursor.execute("""
            SELECT DISTINCT GERENTE, GERENTE_USUARIO FROM AUTOM.SOX_C7_VPN_INTERNAS
             WHERE ID_CAMPANA = :p_camp AND GERENTE_USUARIO IS NOT NULL
        """, {"p_camp": campaign_id})
        managers = cursor.fetchall()
        result = {}
        for old, new in REASIGNAR.items():
            old_users = {u.strip().lower() for g, u in managers if _matches(old, g)}
            if not old_users:
                print(f"[SOX C7 REASIGNACION INTERNAS] Sin cuentas de {old} en la campaña {campaign_id}", flush=True)
                continue
            target = _new_manager(cursor, new)
            if not target:
                print(f"[SOX C7 REASIGNACION INTERNAS] No se encontró a {new} en contactos ni en LDAP", flush=True)
                continue
            nombre, usuario, correo = target
            for old_user in old_users:
                # Solo el gerente: ESTADO, decisión y GERENTE_MANUAL no se tocan.
                cursor.execute("""
                    UPDATE AUTOM.SOX_C7_VPN_INTERNAS
                       SET GERENTE = :p_ger, GERENTE_USUARIO = :p_user, GERENTE_CORREO = :p_mail
                     WHERE ID_CAMPANA = :p_camp AND LOWER(TRIM(GERENTE_USUARIO)) = :p_old
                """, {"p_ger": nombre, "p_user": usuario, "p_mail": correo,
                      "p_camp": campaign_id, "p_old": old_user})
                result[old_user] = {"nuevo_gerente": usuario, "cuentas": cursor.rowcount}
                print(f"[SOX C7 REASIGNACION INTERNAS] {old_user} -> {usuario} ({nombre}): "
                      f"{cursor.rowcount} cuentas", flush=True)
        connection.commit()
        return result
    finally:
        oracle.close()


def apply(cursor):
    """Aplica REASIGNAR sobre AUTOM.CHECKPOINT_TRANSFORM. El commit lo hace quien llama."""
    if not REASIGNAR or _this_campaign(cursor) is None:
        return {}
    cursor.execute("SELECT DISTINCT GERENTE FROM AUTOM.CHECKPOINT_TRANSFORM WHERE GERENTE IS NOT NULL")
    existing = [row[0] for row in cursor.fetchall()]
    result = {}
    for old, new in REASIGNAR.items():
        for original in [name for name in existing if _matches(old, name)]:
            target = _target_name(original, old, new, existing)
            cursor.execute(
                "UPDATE AUTOM.CHECKPOINT_TRANSFORM SET GERENTE = :p_new WHERE GERENTE = :p_old",
                {"p_new": target, "p_old": original},
            )
            result[original] = {"nuevo_gerente": target, "vpn": cursor.rowcount}
            print(f"[SOX C7 REASIGNACION] {original!r} -> {target!r}: {cursor.rowcount} registros", flush=True)
    if not result:
        print(f"[SOX C7 REASIGNACION] Sin VPN de {', '.join(REASIGNAR)} en Check Point", flush=True)
    for old in REASIGNAR:
        if not any(_matches(old, name) for name in result):
            print(f"[SOX C7 REASIGNACION] {old}: sin VPN externas en Check Point (o ya reasignadas)", flush=True)
    return result
