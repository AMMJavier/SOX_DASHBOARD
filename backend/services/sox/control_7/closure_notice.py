"""Control 7 - aviso de CIERRE: el gerente terminó de validar sus VPN (externas e internas).

Cuando un gerente guarda decisiones y ya no le queda ninguna VPN sin responder en la campaña
activa, se envía un correo a los destinatarios fijos de correos.json > controles.7.cierre_gerente
(p. ej. la jefatura de Ciberseguridad) con un PDF de sus decisiones como evidencia.

- "Terminó": todas sus VPN respondidas. Mantener / Eliminar / Cesante quedan confirmadas; Otro / No pertenece a mi área
  quedan REPORTADAS y el correo las resalta para que se le asigne el gerente correcto.
- Externas e internas del mismo gerente se unen por su correo (igual que el aviso de apertura).
- VPN nuevas después (al actualizar la campaña): cuando vuelve a completar todo, sale otro correo
  "Actualización: VPN nuevas agregadas" con el PDF actualizado.
- Sin duplicados: la clave C7F-<campaña>-<gerente>-<firma de decisiones> es única en
  SOX_MAIL_OUTBOX. Si el administrador solo reasigna una VPN reportada, nadie guarda una decisión
  nueva y no se dispara ningún correo.
- Se ejecuta en segundo plano después de guardar: nunca hace fallar ni demora al gerente.
- Modo prueba (cierre_gerente.modo_prueba): va solo a los destinatarios de prueba con asunto [PRUEBA].
"""
from __future__ import annotations  # Python 3.9 en el servidor

import html
import io
import os
import shutil
import subprocess
import tempfile
import threading
from datetime import datetime, timedelta
from hashlib import sha256
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import Integer, bindparam, outparam, text
from sqlalchemy.exc import IntegrityError

from services.sox.common import mail_config
from services.sox.common import mail_service as mail
from services.sox.control_7 import notifications as ext
from services.sox.control_7.decision_rules import LABELS, decision_key, is_answered, is_reported, manager_key, normalize

_lock = threading.Lock()  # Un cierre a la vez: dos guardados seguidos no compiten por el mismo correo.
NL = chr(10)
TIPO = "cierre_gerente"
KEY_PREFIX = "cierre:"
# Internas guarda FECHA_MODIFICACION en UTC; Ecuador continental es UTC-5 todo el año.
UTC_OFFSET = timedelta(hours=-5)

DEFAULT_SUBJECT = "Control SOX VPN - {gerente} completó la validación de sus VPN"
DEFAULT_UPDATE_SUBJECT = "Actualización: VPN nuevas agregadas - {gerente} completó la validación de sus VPN"
DEFAULT_BODY = NL.join([
    "Estimados,",
    "",
    "{aviso}",
    "",
    "Campaña: {campana}",
    "Gerente: {gerente}",
    "Fecha: {fecha}",
    "",
    "{resumen}",
    "{reportadas}",
    "Se adjunta el PDF con el detalle de cada decisión como evidencia.",
    "",
    "Saludos cordiales,",
    "SOX Dashboard",
])


# ---------------------------------------------------------------- datos

def _chunks(items, size=500):
    items = list(items)
    for start in range(0, len(items), size):
        yield items[start:start + size]


def _keys_for(db, kind, ids):
    """Claves de gerente de las VPN que se acaban de guardar."""
    keys = set()
    if kind == "externas":
        sql = text("SELECT DISTINCT GERENTE FROM AUTOM.CHECKPOINT_TRANSFORM WHERE CHECKPOINT_UID IN :p_ids") \
            .bindparams(bindparam("p_ids", expanding=True))
        for chunk in _chunks(str(x) for x in ids):
            keys.update(manager_key(r[0]) for r in db.execute(sql, {"p_ids": chunk}) if r[0])
    else:
        sql = text("SELECT DISTINCT GERENTE_USUARIO FROM AUTOM.SOX_C7_VPN_INTERNAS WHERE ID IN :p_ids") \
            .bindparams(bindparam("p_ids", expanding=True))
        for chunk in _chunks(int(x) for x in ids):
            keys.update("int:" + str(r[0]).strip().lower() for r in db.execute(sql, {"p_ids": chunk}) if r[0])
    return {k for k in keys if k}


def _load(db, campaign):
    externas = db.execute(text("""
        SELECT CHECKPOINT_UID AS "id", REQ AS "req", NOMBRE_VPN AS "nombre_vpn", SOLICITANTE AS "solicitante",
               GERENTE AS "gerente", ESTADO AS "estado", OBSERVACION AS "observacion",
               CONFIRMACION AS "confirmacion", FECHA_MODIFICACION AS "fecha"
          FROM (SELECT t.*, ROW_NUMBER() OVER (PARTITION BY CHECKPOINT_UID ORDER BY FECHA_ALMACENADO DESC) rn
                  FROM AUTOM.CHECKPOINT_TRANSFORM t)
         WHERE rn = 1
         ORDER BY NOMBRE_VPN
    """)).mappings().all()
    internas = db.execute(text("""
        SELECT ID AS "id", USUARIO AS "usuario", NOMBRE AS "nombre", TIPO_ACCESO AS "tipo_acceso",
               GERENTE AS "gerente", GERENTE_USUARIO AS "gerente_usuario", GERENTE_CORREO AS "correo",
               ESTADO AS "estado", OBSERVACION AS "observacion", CONFIRMACION AS "confirmacion",
               CONFIRMADO_POR AS "confirmado_por", FECHA_MODIFICACION AS "fecha"
          FROM AUTOM.SOX_C7_VPN_INTERNAS
         WHERE ID_CAMPANA = :p_camp AND GERENTE_USUARIO IS NOT NULL
         ORDER BY TIPO_ACCESO, NOMBRE, USUARIO
    """), {"p_camp": campaign["id"]}).mappings().all()
    return [dict(r) for r in externas], [dict(r) for r in internas]


def _groups(db, externas, internas):
    """Gerentes unidos por su correo real: {grupo: {...}} y {clave_gerente: grupo}."""
    contacts = ext._contacts(db)
    int_emails = {}
    for row in internas:
        email = (row["correo"] or "").strip()
        if email:
            int_emails.setdefault(row["gerente_usuario"].strip().lower(), {})[email.casefold()] = email
    groups, by_key = {}, {}

    def group(email, key, name):
        gid = email.casefold() if email else "sin-correo:" + key
        item = groups.setdefault(gid, {"id": gid, "correo": email or "", "gerente": name, "claves": set(),
                                       "externas": [], "internas": []})
        item["claves"].add(key)
        by_key[key] = gid
        return item

    for row in externas:
        key = manager_key(row["gerente"])
        if not key:
            continue
        found = list(contacts.get(key, {}).values())
        name = " ".join(str(row["gerente"]).replace("\xa0", " ").split())
        group(found[0] if len(found) == 1 else None, key, name)["externas"].append(row)
    for row in internas:
        user = row["gerente_usuario"].strip().lower()
        found = list(int_emails.get(user, {}).values())
        item = group(found[0] if len(found) == 1 else None, "int:" + user, row["gerente"] or user)
        item["internas"].append(row)
    return groups, by_key


def _decision(row):
    return LABELS.get(decision_key(row["estado"]), row["estado"] or "")


def _complete(item):
    rows = item["externas"] + item["internas"]
    return bool(rows) and all(is_answered(r["estado"], r["confirmacion"]) for r in rows)


def _signature(item):
    """Firma de las decisiones del gerente: cambia solo si hay VPN o decisiones nuevas."""
    parts = sorted([f"e:{r['id']}:{normalize(r['estado'])}" for r in item["externas"]]
                   + [f"i:{r['id']}:{normalize(r['estado'])}" for r in item["internas"]])
    return sha256("|".join(parts).encode("utf-8")).hexdigest()


def _count(rows):
    result = {"Mantener": 0, "Eliminar": 0, "Cesante": 0, "reportadas": 0}
    for row in rows:
        if is_reported(row["estado"]):
            result["reportadas"] += 1
        elif _decision(row) in result:
            result[_decision(row)] += 1
    return result


def _local(value, utc=False):
    if not isinstance(value, datetime):
        return ""
    return (value + UTC_OFFSET if utc else value).strftime("%d/%m/%Y %H:%M")


# ---------------------------------------------------------------- correo

def _summary(item):
    lines = []
    for label, rows in (("VPN externas", item["externas"]), ("VPN internas", item["internas"])):
        if rows:
            c = _count(rows)
            detail = f"Mantener: {c['Mantener']} | Eliminar: {c['Eliminar']}"
            if c["Cesante"]:
                detail += f" | Cesante: {c['Cesante']}"
            if c["reportadas"]:
                detail += f" | Reportadas (Otro / No pertenece a mi área): {c['reportadas']}"
            lines.append(f"- {label}: {len(rows)} ({detail})")
    total = len(item["externas"]) + len(item["internas"])
    if item["externas"] and item["internas"]:
        lines.append(f"- Total: {total}")
    return NL.join(lines)


def _reported_block(item):
    rows = [("Externa", r["req"] or "", r["nombre_vpn"] or "", r) for r in item["externas"] if is_reported(r["estado"])]
    rows += [("Interna", r["usuario"] or "", r["nombre"] or "", r) for r in item["internas"] if is_reported(r["estado"])]
    if not rows:
        return ""
    lines = [f"ATENCIÓN: {len(rows)} VPN reportada(s) por el gerente como Otro / No pertenece a mi área.",
             "Quedan pendientes hasta que se les asigne el gerente correcto en la plataforma:"]
    for kind, ident, name, row in rows:
        obs = f" - Observación: {row['observacion']}" if row["observacion"] else ""
        label = " ".join(x for x in (kind, ident, name) if x)
        lines.append(f"  * {label} -> {_decision(row)}{obs}")
    return NL + NL.join(lines) + NL


def _compose(config, campaign, item, update, test):
    values = {
        "gerente": item["gerente"], "campana": campaign["nombre"], "fecha": datetime.now().strftime("%d/%m/%Y %H:%M"),
        "resumen": _summary(item), "reportadas": _reported_block(item),
        "aviso": (f"Se agregaron VPN nuevas al gerente {item['gerente']} y ya terminó de validarlas. "
                  "Esta actualización reemplaza el detalle enviado antes." if update
                  else f"El gerente {item['gerente']} terminó de validar todas sus VPN de la campaña."),
    }
    subject_tpl = (config["asunto_actualizacion"] or DEFAULT_UPDATE_SUBJECT) if update else (config["asunto"] or DEFAULT_SUBJECT)
    subject = mail_config.render(subject_tpl, **values)
    body = mail_config.render(config["cuerpo"] or DEFAULT_BODY, **values)
    if test:
        subject = "[PRUEBA] " + subject
        body = ("*** CORREO DE PRUEBA ***" + NL + "No se envió a los destinatarios reales de cierre_gerente." + NL + NL
                + body)
    return " ".join(subject.split())[:200], body


# ---------------------------------------------------------------- PDF

def build_pdf(campaign, item, update, reference):
    """PDF de evidencia: resumen y una tabla por tipo con cada decisión del gerente."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()
    cell = ParagraphStyle("cell", parent=styles["BodyText"], fontSize=7.5, leading=9.5)
    head = ParagraphStyle("head", parent=cell, textColor=colors.white, fontName="Helvetica-Bold")
    small = ParagraphStyle("small", parent=styles["BodyText"], fontSize=8, leading=10, textColor=colors.HexColor("#475569"))

    def p(value, style=cell):
        return Paragraph(html.escape(str(value if value is not None else "")).replace("\n", "<br/>"), style)

    def table(headers, rows, widths):
        data = [[p(h, head) for h in headers]] + [[p(v) for v in r[0]] for r in rows]
        t = Table(data, colWidths=[w * mm for w in widths], repeatRows=1)
        style = [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e3a8a")),
                 ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
                 ("VALIGN", (0, 0), (-1, -1), "TOP")]
        for index, (_, reported) in enumerate(rows, start=1):
            if reported:
                style.append(("BACKGROUND", (0, index), (-1, index), colors.HexColor("#fef3c7")))
        t.setStyle(TableStyle(style))
        return t

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm,
                            topMargin=12 * mm, bottomMargin=12 * mm,
                            title=f"Validación VPN - {item['gerente']}", author="SOX Dashboard")
    story = [
        Paragraph("Control SOX 7 - Validación de VPN por gerente", styles["Title"]),
        p(f"Campaña: {campaign['nombre']}    |    Gerente: {item['gerente']}    |    "
          f"Generado: {datetime.now().strftime('%d/%m/%Y %H:%M')}    |    Referencia SOX: {reference}", small),
    ]
    if update:
        story.append(p("Actualización: se agregaron VPN nuevas al gerente. Este documento reemplaza al anterior.", small))
    story += [Spacer(1, 4 * mm), p(_summary(item), styles["BodyText"]), Spacer(1, 4 * mm)]
    if item["externas"]:
        story.append(Paragraph("VPN externas (Check Point)", styles["Heading3"]))
        rows = [((r["req"], r["nombre_vpn"], r["solicitante"], _decision(r), r["observacion"], _local(r["fecha"])),
                 is_reported(r["estado"])) for r in item["externas"]]
        story += [table(["REQ", "Nombre VPN", "Solicitante", "Decisión", "Observación", "Fecha decisión"],
                        rows, [28, 70, 55, 25, 64, 30]), Spacer(1, 5 * mm)]
    if item["internas"]:
        story.append(Paragraph("VPN internas (LDAP)", styles["Heading3"]))
        rows = [((r["usuario"], r["nombre"], r["tipo_acceso"], _decision(r), r["observacion"], r["confirmado_por"],
                  _local(r["fecha"], utc=True)), is_reported(r["estado"])) for r in item["internas"]]
        story += [table(["Cuenta", "Nombre", "Tipo de acceso", "Decisión", "Observación", "Confirmado por",
                         "Fecha decisión"], rows, [28, 55, 32, 25, 70, 32, 30])]
    story += [Spacer(1, 5 * mm),
              p("Filas resaltadas: VPN reportadas como Otro / No pertenece a mi área, pendientes de asignar al gerente correcto. "
                "Documento generado automáticamente por SOX Dashboard a partir de las decisiones registradas "
                "por el gerente en la plataforma con su cuenta corporativa.", small)]
    doc.build(story)
    return buffer.getvalue()


# ---------------------------------------------------------------- envío

def _allowed(addresses):
    domains = mail.allowed_domains()
    return all(mail.EMAIL_RE.fullmatch(e) and e.rsplit("@", 1)[1].lower() in domains for e in addresses)


def _send(db, config, campaign, item, user_id, username):
    test = config["modo_prueba"]
    to = config["destinatarios_prueba"] if test else config["destinatarios"]
    copies = [] if test else [x for x in config["copias"] if x.casefold() not in {t.casefold() for t in to}]
    gkey = (KEY_PREFIX + item["id"])[:200]
    idem = f"C7F{'P' if test else ''}-{campaign['id']}-{ext._key_hash(gkey)}-{_signature(item)[:20]}"
    if db.execute(text("SELECT COUNT(*) FROM AUTOM.SOX_MAIL_OUTBOX WHERE IDEMPOTENCY_KEY = :p_idem"),
                  {"p_idem": idem}).scalar():
        return False  # Ya se avisó este mismo conjunto de decisiones.
    update = bool(db.execute(text("""
        SELECT COUNT(*) FROM AUTOM.SOX_MAIL_OUTBOX
         WHERE ORIGEN = 'CAMPANA' AND TIPO_EVIDENCIA = :p_tipo AND ID_CAMPANA = :p_camp AND GERENTE_KEY = :p_key
           AND ESTADO IN ('ACEPTADO', 'PENDIENTE')
           AND (CASE WHEN ASUNTO LIKE '[PRUEBA]%' THEN 1 ELSE 0 END) = :p_test
    """), {"p_tipo": TIPO, "p_camp": campaign["id"], "p_key": gkey, "p_test": 1 if test else 0}).scalar())
    subject, body = _compose(config, campaign, item, update, test)
    filename = f"Validacion_VPN_{'_'.join(item['gerente'].split())[:60]}.pdf"
    correlation = uuid4().hex
    try:
        result = db.execute(text("""
            INSERT INTO AUTOM.SOX_MAIL_OUTBOX
              (CONTROL_NUMERO, ANIO, SEMESTRE, TIPO_EVIDENCIA, ORIGEN, IDEMPOTENCY_KEY, CORRELACION,
               EMISOR, DESTINATARIOS, CC, ASUNTO, CUERPO, ADJUNTOS, ESTADO, SOLICITADO_POR, FECHA_SOLICITUD,
               ID_CAMPANA, GERENTE, GERENTE_KEY)
            VALUES (7, :p_anio, :p_sem, :p_tipo, 'CAMPANA', :p_idem, :p_corr,
                    :p_emisor, :p_para, :p_cc, :p_asunto, :p_cuerpo, :p_adj, 'PENDIENTE', :p_user, :p_fecha,
                    :p_camp, :p_gerente, :p_key)
            RETURNING ID INTO :p_returned
        """).bindparams(outparam("p_returned", Integer)), {
            "p_anio": campaign["anio"], "p_sem": campaign["semestre"], "p_tipo": TIPO, "p_idem": idem,
            "p_corr": correlation, "p_emisor": mail.sender(), "p_para": ", ".join(to),
            "p_cc": "; ".join(copies) or None, "p_asunto": subject, "p_cuerpo": body, "p_adj": filename[:2000],
            "p_user": user_id, "p_fecha": mail._now(), "p_camp": campaign["id"],
            "p_gerente": item["gerente"][:200], "p_key": gkey})
        value = result.out_parameters["p_returned"]
        outbox_id = int(value[0] if isinstance(value, (tuple, list)) else value)
        db.commit()
    except IntegrityError:
        db.rollback()  # Otro proceso ya registró este mismo cierre.
        return False

    reference = f"C7-{outbox_id}"
    folder = tempfile.mkdtemp(prefix="sox_cierre_")
    os.chmod(folder, 0o700)
    try:
        try:
            pdf = build_pdf(campaign, item, update, reference)
        except Exception as exc:  # reportlab ausente o dato inesperado: se registra y no se envía.
            mail._set_state(db, outbox_id, "FALLIDO", f"No se pudo generar el PDF: {exc}"[:500])
            db.commit()
            mail.console(f"CIERRE C7 #{outbox_id} NO ENVIADO | gerente={item['gerente']!r}: PDF {exc}")
            return False
        path = os.path.join(folder, "0.pdf")
        with open(path, "wb") as handle:
            handle.write(pdf)
        footer = f"{NL}{NL}--{NL}Enviado automáticamente por SOX Dashboard (guardado de {username}). Referencia SOX: {reference}."
        try:
            code, out = mail._run_worker("enviar", {
                "emisor": mail.sender(), "destinatarios": list(to), "cc": copies, "asunto": subject,
                "cuerpo": body + footer, "formato": "texto", "correlacion": correlation,
                "adjuntos": [{"nombre": filename, "ruta": path, "content_type": "application/pdf"}],
            }, timeout=120)
        except subprocess.TimeoutExpired:
            mail._set_state(db, outbox_id, "PENDIENTE", "Graph no respondió a tiempo. Verificar en Elementos enviados.")
            db.commit()
            return False
        except HTTPException as exc:
            mail._set_state(db, outbox_id, "FALLIDO", f"No se envió: {exc.detail}"[:500])
            db.commit()
            return False
        if code != 0 or not out.get("ok"):
            mail._set_state(db, outbox_id, "FALLIDO", "Microsoft Graph no aceptó el envío")
            db.commit()
            return False
        mail._set_state(db, outbox_id, "ACEPTADO", None, FECHA_ENVIO=mail._now(),
                        INTERNET_MESSAGE_ID=(out.get("internet_message_id") or None))
        db.commit()
        mail.console(f"CIERRE C7 #{outbox_id} ENVIADO | gerente={item['gerente']!r} para={to}"
                     f"{' (actualización)' if update else ''}{' [PRUEBA]' if test else ''}")
        return True
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def run_after_save(kind, ids, user_id, username):
    """Tarea en segundo plano tras guardar decisiones (kind: "externas" | "internas")."""
    config = mail_config.c7_closure()
    if not config["activo"] or not ids:
        return
    to = config["destinatarios_prueba"] if config["modo_prueba"] else config["destinatarios"]
    if not to or not _allowed(to) or not _allowed(config["copias"]):
        mail.console("CIERRE C7: no se envía | revisar destinatarios/copias de cierre_gerente (vacíos o dominio no autorizado)")
        return
    from database.oracle_database import SessionLocal

    with _lock:
        db = SessionLocal()
        try:
            campaign = ext.active_campaign(db)
            if not campaign:
                return
            keys = _keys_for(db, kind, ids)
            if not keys:
                return
            externas, internas = _load(db, campaign)
            groups, by_key = _groups(db, externas, internas)
            for gid in sorted({by_key[k] for k in keys if k in by_key}):
                item = groups[gid]
                if _complete(item):
                    _send(db, config, campaign, item, user_id, username)
        except Exception as exc:  # Nunca afecta al gerente: solo se registra.
            db.rollback()
            mail.console(f"CIERRE C7: error al evaluar/enviar el aviso de cierre: {exc}")
        finally:
            db.close()
