"""Control 7: aviso individual a cada gerente al abrir una campaña de validación VPN.

- Gerentes: solo los que tienen VPN en la campaña ACTIVA (AUTOM.CHECKPOINT_TRANSFORM).
- Correos: AUTOM.SOX_GERENTES_CONTACTO (no se consulta LDAP al enviar ni se duplican contactos).
- Auditoría: AUTOM.SOX_MAIL_OUTBOX con ORIGEN='CAMPANA' (intento, destinatario y resultado).
- Sin duplicados: un gerente con aviso ACEPTADO o sin confirmar (PENDIENTE) no vuelve a
  recibirlo; solo los FALLIDO pueden reintentarse, con un nuevo intento auditado.
- Aviso CONJUNTO: un gerente con VPN externas e internas (mismo correo) recibe UN solo aviso
  con ambos totales; el envío de internas lo marca como incluido y no le manda otro.
- El aviso es una notificación de apertura, NO evidencia de revisión: la evidencia sigue
  siendo la validación registrada por el gerente en el portal con su cuenta.
"""
from datetime import datetime
from hashlib import sha256
import logging
import re
import subprocess
import threading
import time
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import Integer, outparam, text
from sqlalchemy.exc import IntegrityError

from services.sox.common import mail_config
from services.sox.common import mail_service as mail
from services.sox.control_7.decision_rules import REPORTED_SQL, manager_key

logger = logging.getLogger(__name__)
_batch_lock = threading.Lock()

READY, NO_CONTACT, AMBIGUOUS, DOMAIN = "LISTO", "SIN_CONTACTO", "AMBIGUO", "DOMINIO_NO_PERMITIDO"

# ---------------------------------------------------------------- MODO PRUEBA
# Se configura en backend/config/correos.json > controles.7.aviso_gerentes.modo_prueba.
# Con "activo": true y destinatarios, los avisos NO usan AUTOM.SOX_GERENTES_CONTACTO:
# el aviso de cada gerente se envía a esas direcciones con asunto [PRUEBA] y una nota.
# Para usar los correos reales de Oracle: "activo": false.


def modo_prueba():
    return mail_config.c7_notice()["modo_prueba"]


def correos_prueba():
    return mail_config.c7_notice()["destinatarios_prueba"] if modo_prueba() else []


def _resolve_contact(contacts, key):
    """Devuelve (estado_contacto, lista_de_correos) para un gerente."""
    if modo_prueba():
        emails = correos_prueba()
    else:
        found = list(contacts.get(key, {}).values())
        if not found:
            return NO_CONTACT, []
        if len(found) > 1:
            return AMBIGUOUS, []
        emails = found
    # Las direcciones fijas también pasan por la lista blanca de dominios.
    domains = mail.allowed_domains()
    valid = all(mail.EMAIL_RE.fullmatch(e) and e.rsplit("@", 1)[1].lower() in domains for e in emails)
    return (READY if valid else DOMAIN), emails


# ---------------------------------------------------------------- utilidades

def _key_hash(key):
    return sha256(key.encode("utf-8")).hexdigest()[:24]


def batch_running():
    return _batch_lock.locked()


def active_campaign(db):
    row = db.execute(text("""
        SELECT ID_CAMPANA AS "id", NOMBRE_CAMPANA AS "nombre", ANIO AS "anio", SEMESTRE AS "semestre",
               FECHA_INICIO AS "fecha_inicio", FECHA_LIMITE AS "fecha_limite"
          FROM AUTOM.CAMPANAS_SOX WHERE ESTADO = 'ACTIVA'
         ORDER BY ID_CAMPANA DESC FETCH FIRST 1 ROWS ONLY
    """)).mappings().first()
    return dict(row) if row else None


def _campaign_managers(db):
    rows = db.execute(text(f"""
        SELECT GERENTE AS "gerente", COUNT(*) AS "vpn",
               SUM(CASE WHEN NVL(CONFIRMACION, 0) = 1 AND NOT ({REPORTED_SQL}) THEN 1 ELSE 0 END) AS "confirmadas",
               SUM(CASE WHEN {REPORTED_SQL} THEN 1 ELSE 0 END) AS "reportadas"
          FROM (SELECT t.GERENTE, t.CONFIRMACION, t.ESTADO,
                       ROW_NUMBER() OVER (PARTITION BY t.CHECKPOINT_UID ORDER BY t.FECHA_ALMACENADO DESC) rn
                  FROM AUTOM.CHECKPOINT_TRANSFORM t)
         WHERE rn = 1
         GROUP BY GERENTE
    """)).mappings()
    managers, without_manager, total = {}, 0, 0
    for row in rows:
        count = int(row["vpn"] or 0)
        total += count
        key = manager_key(row["gerente"])
        if not key:
            without_manager += count
            continue
        item = managers.setdefault(key, {"key": key, "gerente": re.sub(r"\s+", " ", row["gerente"].replace("\xa0", " ")).strip(),
                                         "vpn": 0, "confirmadas": 0, "reportadas": 0})
        item["vpn"] += count
        item["confirmadas"] += int(row["confirmadas"] or 0)
        item["reportadas"] += int(row["reportadas"] or 0)  # Otro / No pertenece: siguen pendientes
    return managers, without_manager, total


def _vpns_by_manager(db):
    """VPN de la campaña agrupadas por gerente normalizado (misma deduplicación que _campaign_managers)."""
    rows = db.execute(text("""
        SELECT GERENTE AS "gerente", NOMBRE_VPN AS "nombre_vpn", REQ AS "req", SOLICITANTE AS "solicitante"
          FROM (SELECT t.GERENTE, t.NOMBRE_VPN, t.REQ, t.SOLICITANTE,
                       ROW_NUMBER() OVER (PARTITION BY t.CHECKPOINT_UID ORDER BY t.FECHA_ALMACENADO DESC) rn
                  FROM AUTOM.CHECKPOINT_TRANSFORM t)
         WHERE rn = 1
         ORDER BY NOMBRE_VPN
    """)).mappings()
    result = {}
    for row in rows:
        key = manager_key(row["gerente"])
        if key:
            result.setdefault(key, []).append(dict(row))
    return result


def _vpn_table(vpns):
    """Lista de VPN del gerente, una por línea (el aviso se envía en texto).

    Sin encabezado ni línea de guiones: en Outlook (letra proporcional) las
    columnas armadas con espacios salían desalineadas.
    """
    def cell(value):
        return re.sub(r"\s+", " ", str(value or "-")).strip() or "-"
    return "\n".join(
        f"- {cell(v['nombre_vpn'])} | REQ: {cell(v['req'])} | Solicitante: {cell(v['solicitante'])}"
        for v in vpns
    )


# ---------------------------------------------------------------- aviso conjunto (externas + internas)

def joint_groups(db, campaign_id):
    """Gerentes unidos por su correo REAL: correo de SOX_GERENTES_CONTACTO (externas) y correo
    LDAP (internas). Devuelve {clave_aviso: {"externas": n, "internas": n, "claves": {...}}}.
    n = VPN SIN CONFIRMAR (Otro / No pertenece cuentan como pendientes): si el gerente ya validó
    unas y luego se le agregan otras, el aviso solo cuenta las nuevas.
    Una clave sin correo único queda sola (solo con el total de su lado)."""
    from services.sox.control_7 import internal_notifications as internal

    contacts = _contacts(db)  # siempre los reales, también en modo prueba
    groups, by_key = {}, {}

    def add(email, key, field, count):
        group = groups.setdefault(email.casefold() if email else "solo:" + key,
                                  {"externas": 0, "internas": 0, "claves": set()})
        group[field] += count
        group["claves"].add(key)
        by_key[key] = group

    managers, _, _ = _campaign_managers(db)
    for key, item in managers.items():
        found = list(contacts.get(key, {}).values())
        add(found[0] if len(found) == 1 else None, key, "externas", _pending(item))
    managers, _, _ = internal._managers(db, campaign_id)
    for key, item in managers.items():
        add(item["correo"] if item["correo"] and not item["ambiguo"] else None, key, "internas", _pending(item))
    return by_key


def _pending(item):
    """VPN del gerente que aún no confirmó."""
    return max(int(item.get("vpn") or 0) - int(item.get("confirmadas") or 0), 0)


def covered(key, groups, attempts):
    """(estado, "externas"|"internas") si el aviso del MISMO gerente por el otro lado ya salió o
    está en curso: entonces este no se envía (un solo correo por gerente). None si no."""
    group = (groups or {}).get(key) or {}
    for other in sorted(group.get("claves", set()) - {key}):
        state, _ = _notification_state(attempts.get(other, []))
        if state in ("ACEPTADO", "PENDIENTE"):
            return state, ("internas" if other.startswith("int:") else "externas")
    return None


def _contacts(db):
    rows = db.execute(text("""
        SELECT NOMBRE_COMPLETO AS "nombre", CORREO AS "correo"
          FROM AUTOM.SOX_GERENTES_CONTACTO WHERE ACTIVO = 1 AND CORREO IS NOT NULL
    """)).mappings()
    contacts = {}
    for row in rows:
        email = (row["correo"] or "").strip()
        if email:
            contacts.setdefault(manager_key(row["nombre"]), {})[email.casefold()] = email
    return contacts


def _notifications(db, campaign_id):
    """Intentos de aviso de la campaña, SOLO del modo vigente.

    Los envíos de prueba (asunto "[PRUEBA]...") se cuentan aparte de los reales: así una
    prueba nunca marca a un gerente como notificado ni le impide recibir su aviso real.
    """
    rows = db.execute(text("""
        SELECT ID AS "id", GERENTE_KEY AS "key", ESTADO AS "estado", DESTINATARIOS AS "correo",
               DETALLE AS "detalle", FECHA_SOLICITUD AS "fecha_solicitud", FECHA_ENVIO AS "fecha_envio"
          FROM AUTOM.SOX_MAIL_OUTBOX
         WHERE ORIGEN = 'CAMPANA' AND ID_CAMPANA = :p_camp
           AND (CASE WHEN ASUNTO LIKE '[PRUEBA]%' THEN 1 ELSE 0 END) = :p_test
         ORDER BY ID
    """), {"p_camp": campaign_id, "p_test": 1 if modo_prueba() else 0}).mappings()
    result = {}
    for row in rows:
        result.setdefault(row["key"], []).append(dict(row))
    return result


def _address_set(value):
    """Conjunto normalizado de direcciones ("a@x, b@y" -> {"a@x", "b@y"})."""
    if isinstance(value, (list, tuple, set)):
        value = ",".join(value)
    return {x.strip().casefold() for x in re.split(r"[,;]", value or "") if x.strip()}


def _for_current_email(attempts, emails):
    """Intentos dirigidos al correo ACTUAL del gerente.

    Un gerente queda notificado solo en el correo al que se le envió: si su correo
    cambia en SOX_GERENTES_CONTACTO, vuelve a estar pendiente para el correo nuevo.
    """
    if not emails:
        return attempts
    current = _address_set(emails)
    return [a for a in attempts if _address_set(a["correo"]) == current]


def _notification_state(attempts):
    """Estado que decide si se puede (re)enviar a un gerente."""
    if not attempts:
        return None, 0
    states = {a["estado"] for a in attempts}
    if "ACEPTADO" in states:
        return "ACEPTADO", len(attempts)
    if "PENDIENTE" in states:
        return "PENDIENTE", len(attempts)
    return "FALLIDO", len(attempts)


def _can_send(state):
    """Real: un aviso por gerente (solo se reintenta si falló). Prueba: se puede repetir."""
    if modo_prueba():
        return state != "PENDIENTE"
    return state in (None, "FALLIDO")


def _fmt(value):
    if isinstance(value, datetime):
        return value.isoformat()
    return value


# ---------------------------------------------------------------- vista previa

def preview(db):
    campaign = active_campaign(db)
    if not campaign:
        return {"campana": None, "gerentes": [], "resumen": None, "en_proceso": batch_running()}
    managers, without_manager, total = _campaign_managers(db)
    contacts = {} if modo_prueba() else _contacts(db)
    sent = _notifications(db, campaign["id"])  # incluye los avisos de internas ("int:...")
    groups = joint_groups(db, campaign["id"])
    items = []
    for key, item in sorted(managers.items(), key=lambda kv: kv[1]["gerente"]):
        contact_state, emails = _resolve_contact(contacts, key)
        email = ", ".join(emails) if emails else None
        all_attempts = sent.get(key, [])
        attempts = _for_current_email(all_attempts, emails)
        state, _ = _notification_state(attempts)
        joint = covered(key, groups, sent) if state in (None, "FALLIDO") else None
        count = len(all_attempts)
        last = attempts[-1] if attempts else None
        changed = bool(all_attempts) and not attempts and bool(emails)
        items.append({
            "gerente": item["gerente"], "clave": _key_hash(key), "vpn": item["vpn"],
            "pendientes": item["vpn"] - item["confirmadas"], "correo": email,
            "correos_encontrados": len(emails), "contacto": contact_state,
            "notificacion": joint[0] if joint else state, "intentos": count,
            "detalle": (f"Incluido en el aviso de VPN {joint[1]} (un solo correo por gerente)" if joint else
                        f"Correo cambió desde el último aviso (antes: {all_attempts[-1]['correo']})"
                        if changed else (last["detalle"] if last else None)),
            "fecha_envio": _fmt(last["fecha_envio"]) if last else None,
            "enviable": contact_state == READY and not joint and _can_send(state),
        })
    summary = {
        "gerentes": len(items),
        "listos": sum(x["enviable"] for x in items),
        "notificados": sum(x["notificacion"] == "ACEPTADO" for x in items),
        "sin_confirmar": sum(x["notificacion"] == "PENDIENTE" for x in items),
        "fallidos": sum(x["notificacion"] == "FALLIDO" for x in items),
        "sin_contacto": sum(x["contacto"] == NO_CONTACT for x in items),
        "ambiguos": sum(x["contacto"] == AMBIGUOUS for x in items),
        "dominio_no_permitido": sum(x["contacto"] == DOMAIN for x in items),
        "registros": total,
        "registros_sin_gerente": without_manager,
    }
    return {"campana": {k: _fmt(v) for k, v in campaign.items()}, "gerentes": items, "resumen": summary,
            "envio_habilitado": mail._env_bool("SOX_MAIL_ENABLED"), "en_proceso": batch_running(),
            "modo_prueba": modo_prueba(), "correos_prueba": correos_prueba(),
            "copias": mail_config.cc(7)}


# ---------------------------------------------------------------- mensaje

DEFAULT_SUBJECT = "Control SOX - Soporte VPN {anio} {semestre} Semestre - {gerente}"
DEFAULT_BODY = (
    "Estimado(a) {nombre},\n\n"
    "Saludos cordiales,\n\n"
    "En el marco del cumplimiento de controles SOX, estamos llevando a cabo la revisión de la vigencia de "
    "los accesos VPN asignados a los usuarios bajo su Gerencia.\n"
    "Agradecemos su colaboración confirmando si se requiere mantener la VPN de los usuarios a su cargo:\n\n"
    "{lineas_vpn}\n\n"
    "Para revisar el detalle e indicar la decisión de cada acceso, ingrese con su cuenta "
    "corporativa a la plataforma: {portal}\n\n"
    "Opciones de decisión en la plataforma:\n"
    "• Mantener: el usuario pertenece a su área y aún necesita el acceso VPN.\n"
    "• Eliminar: el usuario ya no necesita el acceso VPN; se dará de baja.\n"
    "• Cesante: el usuario ya no labora en la empresa; el acceso se dará de baja.\n"
    "• No pertenece a mi área: el usuario no está bajo su Gerencia; Ciberseguridad lo asignará al gerente "
    "correspondiente.\n"
    "• Otro: cualquier otro caso (por ejemplo, si conoce a qué gerente corresponde); es obligatorio "
    "detallarlo en la observación.\n\n"
    "Cabe mencionar que la evidencia es la confirmación registrada por la Gerencia en la plataforma.\n\n"
    "La fecha límite para recibir su confirmación es el {fecha_limite_texto}. Pasada esta fecha, en caso de "
    "requerir nuevamente el acceso VPN, deberá gestionarse un requerimiento normal a través del sistema Remedy.\n\n"
    "Quedamos atentos a su gentil respuesta.\n\n"
    "Saludos cordiales,\n"
    "CIBERSEGURIDAD OPERATIVA Y REDES • INFRAESTRUCTURA TI"
)
DEFAULT_TEST_NOTE = ("*** CORREO DE PRUEBA ***\nEste aviso corresponde al gerente: {gerente}.\n"
                     "No se envió al gerente: el sistema está en modo prueba con destinatarios fijos.\n\n")


NL = chr(10)  # Python 3.9: sin barras invertidas dentro de los f-strings
MONTHS = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
          "octubre", "noviembre", "diciembre")


def _first_name(display):
    """ "COM Gonzalo Chicaiza" -> "Gonzalo" (quita el prefijo de área en mayúsculas)."""
    words = str(display or "").split()
    if len(words) > 1 and words[0].isupper() and len(words[0]) <= 4:
        words = words[1:]
    return words[0] if words else ""


def vpn_lines(externas, internas):
    """Solo los tipos que el gerente tiene: una línea por tipo (sin listar cada VPN)."""
    lines = []
    if externas:
        lines.append(f"- VPN externas: {externas}")
    if internas:
        lines.append(f"- VPN internas: {internas}")
    if externas and internas:
        lines.append(f"- Total de VPN: {externas + internas}")
    return NL.join(lines)


def compose(campaign, manager_name, vpn_count, vpns=None, totals=None):
    """Asunto y cuerpo del aviso de apertura (UNO por gerente, externas e internas).

    Los textos salen de correos.json > controles.7.aviso_gerentes. totals = {"externas", "internas"}
    del gerente (joint_groups); sin totals se usa vpn_count como total de externas.
    """
    config = mail_config.c7_notice()
    totals = totals or {"externas": vpn_count, "internas": 0}
    externas, internas = int(totals.get("externas") or 0), int(totals.get("internas") or 0)
    deadline = campaign["fecha_limite"]
    deadline_txt = deadline.strftime("%d/%m/%Y") if isinstance(deadline, datetime) else str(deadline or "por confirmar")
    deadline_long = (f"{deadline.day} de {MONTHS[deadline.month - 1]} de {deadline.year}"
                     if isinstance(deadline, datetime) else deadline_txt)
    semester = "Primer" if int(campaign["semestre"]) == 1 else "Segundo"
    period = f"{campaign['anio']} - {semester.lower()} semestre"
    portal = config["portal"]
    values = {
        "gerente": manager_name, "nombre": _first_name(manager_name) or manager_name,
        "campana": campaign["nombre"], "periodo": period, "anio": campaign["anio"], "semestre": semester,
        "total_externas": externas, "total_internas": internas, "total_vpn": externas + internas,
        "lineas_vpn": vpn_lines(externas, internas),
        "cantidad_vpn": vpn_count, "fecha_limite": deadline_txt, "fecha_limite_texto": deadline_long,
        "portal": portal,
        "linea_portal": (f"Ingrese al portal SOX ({portal}) con su cuenta corporativa" if portal
                         else "Ingrese al portal SOX con su cuenta corporativa"),
        "tabla_vpn": f"Sus VPN ({len(vpns)}):{NL}{NL}{_vpn_table(vpns)}{NL}{NL}" if vpns else "",
    }
    subject = mail_config.render(config["asunto"] or DEFAULT_SUBJECT, **values)
    body = mail_config.render(config["cuerpo"] or DEFAULT_BODY, **values)
    if modo_prueba():
        subject = f"[PRUEBA] {subject}"
        body = mail_config.render(config["nota_prueba"] or DEFAULT_TEST_NOTE, **values) + body
    return " ".join(subject.split())[:200], body


# ---------------------------------------------------------------- envío

def _check_ready(db, user, confirmar):
    if user.rol != "administrador":
        raise HTTPException(403, "Solo un administrador SOX puede notificar a los gerentes")
    if confirmar is not True:
        raise HTTPException(422, "Requiere confirmación explícita")
    if not mail._env_bool("SOX_MAIL_ENABLED"):
        raise HTTPException(503, "Envíos deshabilitados: configurar SOX_MAIL_ENABLED=true tras autorización")
    if 7 not in mail.enabled_controls():
        raise HTTPException(503, "Las notificaciones del Control 7 no están habilitadas (SOX_MAIL_CONTROLS)")
    if not mail.sender():
        raise HTTPException(503, "No hay remitente válido (correos.json > remitente)")
    if not mail.allowed_domains():
        raise HTTPException(503, "No hay dominios permitidos (correos.json > dominios_permitidos); envío bloqueado")
    mail._graph_paths()  # Falla aquí, antes de encolar, si la integración no está instalada
    campaign = active_campaign(db)
    if not campaign:
        raise HTTPException(409, "No existe una campaña activa")
    deadline = campaign["fecha_limite"]
    if isinstance(deadline, datetime) and deadline.date() < datetime.now().date():
        raise HTTPException(409, "La fecha límite de la campaña ya venció; no se envían avisos de apertura")
    return campaign


def start_batch(db, user, *, claves=None, confirmar=False):
    """Valida y devuelve qué gerentes se notificarán; el envío se ejecuta en segundo plano."""
    campaign = _check_ready(db, user, confirmar)
    data = preview(db)
    selected = set(claves or [])
    targets = [x for x in data["gerentes"] if x["enviable"] and (not selected or x["clave"] in selected)]
    if not targets:
        raise HTTPException(409, "No hay gerentes pendientes de notificar con un contacto válido")
    if not _batch_lock.acquire(blocking=False):
        raise HTTPException(409, "Ya hay un envío de notificaciones en curso")
    return campaign, [x["clave"] for x in targets]


def run_batch(campaign_id, claves, user_id, username):
    """Ejecución en segundo plano (BackgroundTasks). Libera el bloqueo al terminar."""
    from database.oracle_database import SessionLocal
    db = SessionLocal()
    sent = failed = skipped = 0
    start_batch_t = time.monotonic()
    mail.console(f"AVISOS C7 LOTE INICIO | campaña={campaign_id} gerentes={len(claves)} usuario={username} "
                 f"modo={'PRUEBA' if modo_prueba() else 'REAL (SOX_GERENTES_CONTACTO)'}")
    try:
        campaign = active_campaign(db)
        if not campaign or campaign["id"] != campaign_id:
            mail.console(f"AVISOS C7 LOTE CANCELADO: la campaña {campaign_id} ya no está activa")
            logger.warning("Lote C7 cancelado: la campaña %s ya no está activa", campaign_id)
            return
        wanted = set(claves)
        managers, _, _ = _campaign_managers(db)
        vpns = _vpns_by_manager(db)
        groups = joint_groups(db, campaign_id)
        for key, item in managers.items():
            if _key_hash(key) not in wanted:
                continue
            # Se recalcula por gerente: otro proceso pudo haberlo notificado mientras tanto.
            current = preview_one(db, campaign, key, item, groups)
            if not current:
                skipped += 1
                mail.console(f"AVISO C7 OMITIDO | gerente={item['gerente']!r}: sin contacto válido, ya notificado "
                             f"en su correo actual o incluido en el aviso de internas")
                continue
            start_one = time.monotonic()
            mail.console(f"AVISO C7 INICIO | gerente={item['gerente']!r} para={current['correo']} "
                         f"vpn={item['vpn']} intento={current['intento']}")
            try:
                ok = _send_one(db, campaign, item, current["correo"], current["intento"], user_id, username,
                               vpns.get(key, []), groups.get(key))
                sent += 1 if ok else 0
                failed += 0 if ok else 1
                mail.console(f"AVISO C7 {'ENVIADO' if ok else 'NO ENVIADO'} en {mail.elapsed(start_one)} | gerente={item['gerente']!r}")
            except Exception as exc:
                db.rollback()
                failed += 1
                mail.console(f"AVISO C7 ERROR en {mail.elapsed(start_one)} | gerente={item['gerente']!r}: {type(exc).__name__}: {exc}")
                logger.exception("Aviso C7 a %s no enviado", item["gerente"])
    finally:
        db.close()
        _batch_lock.release()
        total = time.monotonic() - start_batch_t
        mail.console(f"AVISOS C7 LOTE FIN | enviados={sent} fallidos={failed} omitidos={skipped} | "
                     f"tiempo total {total:.2f}s" + (f" | promedio {total / sent:.2f}s por aviso enviado" if sent else ""))
        logger.info("Lote C7 campaña %s: enviados=%s fallidos=%s omitidos=%s", campaign_id, sent, failed, skipped)


def preview_one(db, campaign, key, item, groups=None):
    contacts = {} if modo_prueba() else _contacts(db)
    contact_state, emails = _resolve_contact(contacts, key)
    if contact_state != READY:
        return None
    sent = _notifications(db, campaign["id"])
    all_attempts = sent.get(key, [])
    state, _ = _notification_state(_for_current_email(all_attempts, emails))
    if not _can_send(state):
        return None
    if state in (None, "FALLIDO") and covered(key, groups, sent):
        return None  # ya recibió el aviso conjunto por el lado de internas
    # El número de intento cuenta TODOS los registros del gerente en la campaña (pruebas y reales):
    # así la clave de idempotencia C7-<campaña>-<gerente>-<intento> nunca choca con una anterior.
    return {"correo": emails, "intento": _attempts_total(db, campaign["id"], key) + 1}


def _attempts_total(db, campaign_id, key):
    return int(db.execute(text("""
        SELECT COUNT(*) FROM AUTOM.SOX_MAIL_OUTBOX
         WHERE ORIGEN = 'CAMPANA' AND ID_CAMPANA = :p_camp AND GERENTE_KEY = :p_key
    """), {"p_camp": campaign_id, "p_key": key[:200]}).scalar() or 0)


def _send_one(db, campaign, item, emails, attempt, user_id, username, vpns=None, totals=None):
    subject, body = compose(campaign, item["gerente"], _pending(item), vpns, totals)
    taken = {x.casefold() for x in emails}
    copies = [x for x in mail.fixed_cc(7) if x.casefold() not in taken]
    email = ", ".join(emails)
    correlation = uuid4().hex
    # Real: la clave por intento impide avisos duplicados. Prueba: clave única para poder repetir.
    idem = (f"C7P-{campaign['id']}-{_key_hash(item['key'])}-{correlation[:12]}" if modo_prueba()
            else f"C7-{campaign['id']}-{_key_hash(item['key'])}-{attempt}")
    try:
        result = db.execute(text("""
            INSERT INTO AUTOM.SOX_MAIL_OUTBOX
              (CONTROL_NUMERO, ANIO, SEMESTRE, TIPO_EVIDENCIA, ORIGEN, IDEMPOTENCY_KEY, CORRELACION,
               EMISOR, DESTINATARIOS, CC, ASUNTO, CUERPO, ESTADO, SOLICITADO_POR, FECHA_SOLICITUD,
               ID_CAMPANA, GERENTE, GERENTE_KEY)
            VALUES (7, :p_anio, :p_sem, 'notificacion', 'CAMPANA', :p_idem, :p_corr,
                    :p_emisor, :p_para, :p_cc, :p_asunto, :p_cuerpo, 'PENDIENTE', :p_user, :p_fecha,
                    :p_camp, :p_gerente, :p_key)
            RETURNING ID INTO :p_returned
        """).bindparams(outparam("p_returned", Integer)), {
            "p_anio": campaign["anio"], "p_sem": campaign["semestre"], "p_idem": idem, "p_corr": correlation,
            "p_emisor": mail.sender(), "p_para": email, "p_cc": "; ".join(copies) or None,
            "p_asunto": subject, "p_cuerpo": body,
            "p_user": user_id, "p_fecha": mail._now(), "p_camp": campaign["id"],
            "p_gerente": item["gerente"][:200], "p_key": item["key"][:200]})
        value = result.out_parameters["p_returned"]
        outbox_id = int(value[0] if isinstance(value, (tuple, list)) else value)
        db.commit()
    except IntegrityError as exc:
        db.rollback()  # Otro proceso ya registró este intento: no se envía de nuevo.
        mail.console(f"AVISO C7 NO REGISTRADO | gerente={item['gerente']!r} clave={idem}: Oracle rechazó el "
                     f"registro en SOX_MAIL_OUTBOX (clave repetida o restricción): {str(exc.orig if hasattr(exc, 'orig') else exc)[:300]}")
        return False

    footer = f"\n\n--\nEnviado desde SOX Dashboard por {username}. Referencia SOX: C7-{outbox_id}."
    try:
        code, out = mail._run_worker("enviar", {
            "emisor": mail.sender(), "destinatarios": list(emails), "cc": copies, "asunto": subject,
            "cuerpo": body + footer, "formato": "texto", "correlacion": correlation, "adjuntos": [],
        }, timeout=120)
    except subprocess.TimeoutExpired:
        mail._set_state(db, outbox_id, "PENDIENTE",
                        "Graph no respondió a tiempo. Verificar en Elementos enviados antes de reenviar.")
        return False
    except HTTPException as exc:
        mail.console(f"AVISO C7 #{outbox_id} NO ENVIADO | gerente={item['gerente']!r}: {exc.detail}")
        mail._set_state(db, outbox_id, "FALLIDO", f"No se envió: {exc.detail}")
        return False
    if code != 0 or not out.get("ok"):
        logger.error("Aviso C7 #%s rechazado: %s", outbox_id, out.get("error"))
        mail._set_state(db, outbox_id, "FALLIDO", "Microsoft Graph no aceptó el envío")
        return False
    # Aviso de apertura: ACEPTADO es su estado final (no se archiva como evidencia).
    mail._set_state(db, outbox_id, "ACEPTADO", None, FECHA_ENVIO=mail._now(),
                    INTERNET_MESSAGE_ID=(out.get("internet_message_id") or None))
    return True


def start_summary(db):
    """Resumen sin envío para la respuesta de /campaign/start."""
    try:
        data = preview(db)
    except Exception:
        logger.exception("No se pudo preparar el resumen de notificaciones C7")
        return {"estado": "NO_DISPONIBLE",
                "mensaje": "No se pudo preparar el resumen de notificaciones; revisar desde Campañas."}
    summary = data["resumen"] or {}
    return {"estado": "PREPARADO", "resumen": summary,
            "mensaje": "Notificaciones preparadas, sin enviar. Revisar y enviar desde Campañas > Notificación a gerentes."}
