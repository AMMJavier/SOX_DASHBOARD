import json
import re
from datetime import date, datetime
from typing import Any, List, Optional

from fastapi import APIRouter, Body, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from auth.dependencies import get_current_user
from database.assets_database import get_assets_db
from models import Usuario
from services.activos_expuestos.archivo_reader import ArchivoError
from services.activos_expuestos.cves import (
    ACTIVOS_TABLE, APLICABILIDADES, ARCHIVO_TABLE, AUDIT_TABLE, CORRELACIONES, EVENTOS_HISTORIAL, EVENTOS_REGISTRO, EDITABLES, ESTADOS, ESTADOS_CON_EVIDENCIA,
    CVE_RE, FUENTES_TABLE, TABLE, leer_excel_cves,
)
from services.activos_expuestos import cve_autocompletar as auto
from services.activos_expuestos import cve_gcve as gcve
from services.activos_expuestos.cve_actualizar import actualizar as actualizar_desde_gcve
from services.activos_expuestos.cve_sincronizar import (
    RECORRELACIONAN, archivar_y_borrar, cambios_de, guardar_cambios, registrados, unir_repetidos, vacio,
)
from services.activos_expuestos.cve_impacto import impacto as deducir_impacto
from services.activos_expuestos.correlacion import correlacionar
from services.activos_expuestos.repository import TABLE as INVENTARIO_TABLE
from services.activos_expuestos.repository import rows
from services.activos_expuestos.seguimiento import etiquetar

router = APIRouter(prefix="/cves")

MAX_BYTES = 20 * 1024 * 1024
_SEARCH = ("id_origen", "cve_codigo", "nombre_alerta", "servicio_afectado", "producto_componente",
           "producto_validado", "observacion")
# Columnas que se guardan desde el Excel (las que empiezan con _ son tablas hijas).
_INSERT_FIELDS = (
    "id_origen", "cve_codigo", "nombre_alerta", "producto_componente", "producto_validado",
    "servicio_afectado", "criticidad", "cvss", "exposicion", "responsable_tecnico", "duenio_aplicacion",
    "dependencia", "fecha_deteccion", "aplicabilidad", "revision", "correlacion_estado",
    "observacion_correlacion", "trama_version_afectada", "versiones_afectadas", "version_corregida",
    "accion_preventiva", "accion_preventiva_ejecutada", "mitigacion_verificada",
    "riesgo_neutralizado_verificado", "remediacion_definitiva", "remediacion_verificada",
    "no_aplica_verificado", "estado", "estado_reportado", "proximo_paso", "observacion",
)


def _db_error(exc: SQLAlchemyError) -> HTTPException:
    print(f"[activos-expuestos/cves] error de base de datos: {exc.__class__.__name__}: {exc}")
    if "impacto" in str(getattr(exc, "orig", None) or exc).split("\n")[0]:
        return HTTPException(status_code=503, detail="Falta la columna «impacto»: ejecute activos_expuestos_cves_impacto.sql en PostgreSQL.")
    return HTTPException(
        status_code=503,
        detail="No se pudo consultar las tablas de CVEs en PostgreSQL. Revise que activos_expuestos_cves_schema.sql esté ejecutado.",
    )


def _json(value) -> Optional[str]:
    return None if value is None else json.dumps(value, ensure_ascii=False, default=str)


def _audit(db: Session, cve_id: int, usuario: str, evento: str, anterior=None, nuevo=None, comentario=None):
    db.execute(text(
        f"INSERT INTO {AUDIT_TABLE} (cve_id, usuario, evento, anterior, nuevo, comentario) "
        "VALUES (:cve_id, :usuario, :evento, CAST(:anterior AS JSONB), CAST(:nuevo AS JSONB), :comentario)"
    ), {"cve_id": cve_id, "usuario": usuario, "evento": evento,
        "anterior": _json(anterior), "nuevo": _json(nuevo), "comentario": comentario})


def _fila(db: Session, cve_id: int) -> Optional[dict]:
    found = rows(db, f"""
        SELECT c.*, (SELECT COUNT(*) FROM {ACTIVOS_TABLE} a WHERE a.cve_id = c.id) AS activos
        FROM {TABLE} c WHERE c.id = :id""", {"id": cve_id})
    if not found:
        return None
    fila = dict(found[0])
    _completar_impacto(db, [fila])
    return fila


def _completar_impacto(db: Session, filas: List[dict]) -> None:
    """CVEs registrados antes de existir «Impacto»: se deduce de la descripción guardada de su fuente.
    Solo para mostrarlo; se guarda cuando alguien edita el campo."""
    faltan = {f["id"]: f for f in filas if not f.get("impacto")}
    if not faltan:
        return
    for r in rows(db, f"""
            SELECT cve_id, datos_json->>'titulo' AS titulo, datos_json->>'descripcion' AS descripcion
            FROM {FUENTES_TABLE} WHERE cve_id = ANY(:ids) AND datos_json->>'descripcion' IS NOT NULL ORDER BY id""",
            {"ids": list(faltan)}):
        f = faltan[r["cve_id"]]
        f["impacto"] = f.get("impacto") or deducir_impacto(r["titulo"], r["descripcion"])


# Evento de auditoría de un cambio de estado hecho a mano desde la web. En esas filas un archivo
# puede avanzar el estado, pero no devolverlo a uno anterior.
EVENTO_ESTADO_MANUAL = "ESTADO_MANUAL"


def _actualizar(db: Session, cve_id: int, cambios: dict) -> None:
    assignments = ", ".join(f"{k} = :{k}" for k in cambios)
    db.execute(text(f"UPDATE {TABLE} SET {assignments}, actualizado_en = NOW() WHERE id = :id"),
               {**cambios, "id": cve_id})


def _check_version(before: dict, version: Optional[str]):
    """Control de concurrencia: version = actualizado_en que el usuario tenía en pantalla."""
    if not version:
        return
    try:
        sent = datetime.fromisoformat(str(version).replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=422, detail="version inválida")
    if sent != before["actualizado_en"]:
        raise HTTPException(status_code=409, detail="Otra persona modificó este registro. Vuelve a abrirlo para ver los cambios.")


def _filtros(q, estado, criticidad, aplicabilidad, correlacion, producto, vista) -> tuple:
    clauses, params = [], {}
    if q and q.strip():
        params["q"] = f"%{q.strip().lower()}%"
        clauses.append("(" + " OR ".join(f"LOWER(COALESCE({f}, '')) LIKE :q" for f in _SEARCH) + ")")
    if estado:
        params["estado"] = estado
        clauses.append("estado = :estado")
    if criticidad:
        params["criticidad"] = criticidad.strip().lower()
        clauses.append("LOWER(TRIM(COALESCE(criticidad, ''))) = :criticidad")
    if aplicabilidad:
        params["aplicabilidad"] = aplicabilidad
        clauses.append("aplicabilidad = :aplicabilidad")
    if correlacion:
        params["correlacion"] = correlacion
        clauses.append("correlacion_estado = :correlacion")
    if producto:
        params["producto"] = producto.strip().lower()
        clauses.append("LOWER(TRIM(COALESCE(producto_validado, producto_componente, ''))) = :producto")
    if vista == "riesgo":
        clauses.append("estado = 'PENDIENTE'")
    elif vista == "pendientes":
        clauses.append("correlacion_estado NOT IN ('CONFIRMADA', 'NO_APLICA')")
    return "".join(f" AND {c}" for c in clauses), params


_ESTADO_RE = "^(" + "|".join(ESTADOS) + ")$"
_APLIC_RE = "^(" + "|".join(APLICABILIDADES) + ")$"
_CORR_RE = "^(" + "|".join(CORRELACIONES) + ")$"


@router.get("")
def listar(
    q: Optional[str] = Query(default=None, max_length=200),
    estado: Optional[str] = Query(default=None, pattern=_ESTADO_RE),
    criticidad: Optional[str] = Query(default=None, max_length=30),
    aplicabilidad: Optional[str] = Query(default=None, pattern=_APLIC_RE),
    correlacion: Optional[str] = Query(default=None, pattern=_CORR_RE),
    producto: Optional[str] = Query(default=None, max_length=300),
    vista: Optional[str] = Query(default=None, pattern="^(riesgo|pendientes)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    db: Session = Depends(get_assets_db),
):
    """Listado paginado con filtros, conteos por estado y fecha de última actualización."""
    where, params = _filtros(q, estado, criticidad, aplicabilidad, correlacion, producto, vista)
    try:
        total = rows(db, f"SELECT COUNT(*) AS n FROM {TABLE} WHERE 1 = 1 {where}", params)[0]["n"]
        items = rows(db, f"""
            SELECT c.id, c.id_origen, c.cve_codigo, c.nombre_alerta, c.servicio_afectado, c.producto_componente,
                   c.producto_validado, c.criticidad, c.cvss, c.aplicabilidad, c.correlacion_estado,
                   c.trama_version_afectada, c.versiones_afectadas, c.version_corregida, c.accion_preventiva,
                   c.accion_preventiva_ejecutada, c.remediacion_definitiva, c.estado, c.estado_reportado,
                   to_jsonb(c)->>'impacto' AS impacto,  -- así la lista funciona aunque falte ejecutar el SQL de la columna
                   c.observacion, c.verificado_por, c.verificado_en, c.actualizado_en,
                   0 AS activos
            FROM {TABLE} c WHERE 1 = 1 {where}
            ORDER BY CASE LOWER(COALESCE(c.criticidad, '')) WHEN 'crítica' THEN 0 WHEN 'critica' THEN 0
                     WHEN 'alta' THEN 1 WHEN 'media' THEN 2 WHEN 'baja' THEN 3 ELSE 4 END,
                     c.cvss DESC NULLS LAST, c.id_origen
            LIMIT :limit OFFSET :offset""", {**params, "limit": page_size, "offset": (page - 1) * page_size})
        items = [dict(r) for r in items]
        _completar_impacto(db, items)
        relacionados = etiquetar(db, items)  # mismos equipos que muestra el detalle, sin repetidos
        for r in items:
            r["activos"] = len(relacionados[r["id"]])
        por_estado = {r["estado"]: int(r["n"]) for r in rows(db, f"SELECT estado, COUNT(*) AS n FROM {TABLE} GROUP BY estado")}
        general = rows(db, f"""
            SELECT COUNT(*) AS total,
                   COUNT(*) FILTER (WHERE correlacion_estado NOT IN ('CONFIRMADA', 'NO_APLICA')) AS pendientes_validacion,
                   COUNT(DISTINCT cve_codigo) AS cves_distintos,
                   COUNT(*) FILTER (WHERE cve_codigo IS NULL) AS alertas_sin_cve,
                   MAX(actualizado_en) AS ultima_actualizacion
            FROM {TABLE}""")[0]
        criticidades = [r["v"] for r in rows(db, f"SELECT DISTINCT TRIM(criticidad) AS v FROM {TABLE} WHERE criticidad IS NOT NULL ORDER BY 1")]
        productos = [r["v"] for r in rows(db, f"""
            SELECT DISTINCT TRIM(COALESCE(producto_validado, producto_componente)) AS v FROM {TABLE}
            WHERE COALESCE(producto_validado, producto_componente) IS NOT NULL ORDER BY 1""")]
    except SQLAlchemyError as exc:
        raise _db_error(exc)
    return {
        "total": int(total or 0),
        "page": page,
        "page_size": page_size,
        "items": [{**r, "cvss": float(r["cvss"]) if r["cvss"] is not None else None, "activos": int(r["activos"])} for r in items],
        "estadisticas": {
            "por_estado": {e: por_estado.get(e, 0) for e in ESTADOS},
            "total": int(general["total"] or 0),
            "pendientes_validacion": int(general["pendientes_validacion"] or 0),
            "cves_distintos": int(general["cves_distintos"] or 0),
            "alertas_sin_cve": int(general["alertas_sin_cve"] or 0),
        },
        "ultima_actualizacion": general["ultima_actualizacion"],
        "opciones": {"criticidad": criticidades, "producto": productos},
    }


_CRITICIDADES = ("Crítica", "Alta", "Media", "Baja")
# ID automático: CVE-001, CVE-002... (continúa desde el mayor CVE-NNN que exista, venga del Excel o de la web).
_ID_AUTO_RE = re.compile(r"^CVE-(\d{1,6})$", re.IGNORECASE)


def _numero_id(id_origen: Optional[str]) -> int:
    m = _ID_AUTO_RE.match((id_origen or "").strip())
    return int(m.group(1)) if m else 0


def hay_archivo(db: Session) -> bool:
    """¿Existe la tabla del historial de CVEs eliminados? (activos_expuestos_cves_eliminacion.sql)"""
    r = rows(db, "SELECT to_regclass(:t) IS NOT NULL AS ok", {"t": ARCHIVO_TABLE})
    return bool(r and r[0]["ok"])


def _ultimo_id(db: Session) -> int:
    """Mayor número de ID usado, contando los CVEs eliminados: un ID no se vuelve a asignar."""
    sql = f"SELECT id_origen FROM {TABLE} WHERE id_origen ~* '^CVE-[0-9]{{1,6}}$'"
    if hay_archivo(db):
        sql += (f" UNION ALL SELECT id_origen FROM {ARCHIVO_TABLE}"
                " WHERE evento = 'ELIMINACION' AND id_origen ~* '^CVE-[0-9]{1,6}$'")
    return max((_numero_id(r["id_origen"]) for r in rows(db, sql)), default=0)


def _formato_id(n: int) -> str:
    return f"CVE-{n:03d}"


def _url_fuente(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    if len(url) > 1000 or not re.match(r"^https?://[^\s/]+", url, re.IGNORECASE):
        raise HTTPException(status_code=422, detail="La URL de la fuente debe empezar con http:// o https://")
    return url


class CveYaRegistrado(Exception):
    """El número de CVE ya tiene un registro: se actualiza ese, no se crea otro."""


def insertar_cve(db: Session, valores: dict, fuentes: list, usuario: str, comentario: str) -> int:
    """Inserta un CVE ya validado con el siguiente ID automático (CVE-0NN), sus fuentes y el evento
    CREACION. No hace commit. La usan el alta manual y el RPA de GCVE."""
    # El bloqueo evita que dos altas simultáneas tomen el mismo ID.
    db.execute(text(f"LOCK TABLE {TABLE} IN SHARE ROW EXCLUSIVE MODE"))
    if valores.get("cve_codigo") and registrados(db, valores["cve_codigo"]):
        raise CveYaRegistrado(valores["cve_codigo"])
    valores["id_origen"] = _formato_id(_ultimo_id(db) + 1)
    campos = [k for k, v in valores.items() if v is not None]
    nuevo_id = db.execute(text(
        f"INSERT INTO {TABLE} ({', '.join(campos)}) VALUES ({', '.join(':' + k for k in campos)}) RETURNING id"
    ), {k: valores[k] for k in campos}).scalar_one()
    for f in fuentes:
        db.execute(text(f"""
            INSERT INTO {FUENTES_TABLE} (cve_id, url, proveedor, fecha_consulta, datos_json)
            VALUES (:cve_id, :url, :proveedor, :fecha, CAST(:datos AS JSONB)) ON CONFLICT DO NOTHING"""),
            {"cve_id": nuevo_id, "url": f["url"], "proveedor": f.get("proveedor"),
             "fecha": f.get("fecha_consulta"), "datos": _json(f.get("datos"))})
    _audit(db, nuevo_id, usuario, "CREACION", None,
           {**{k: valores[k] for k in campos}, **({"fuente_url": fuentes[0]["url"]} if fuentes else {})}, comentario)
    return nuevo_id


@router.post("", status_code=201)
def crear(
    data: Any = Body(...),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Alta manual de un CVE. Si el número ya está registrado se actualiza ese registro (no se duplica) y la
    respuesta trae actualizado=true con los campos que cambiaron. Obligatorios: código CVE (o nombre de la alerta) y
    servicio afectado. El ID es automático (CVE-001, CVE-002...). La URL de la fuente y lo que
    se autocompletó con ella quedan en las fuentes del CVE. Queda en auditoría."""
    if not isinstance(data, dict):
        raise HTTPException(status_code=422, detail="Se esperaba un objeto")
    autocompletado = data.pop("autocompletado", None)
    if autocompletado is not None and not isinstance(autocompletado, dict):
        raise HTTPException(status_code=422, detail="Valor inválido en autocompletado")
    permitidos = set(EDITABLES) | {"cve_codigo", "nombre_alerta", "cvss", "estado", "fuente_url"}
    desconocidos = sorted(set(data) - permitidos)
    if desconocidos:
        raise HTTPException(status_code=422, detail=f"Campos no permitidos: {', '.join(desconocidos)}")
    valores = {}
    for k, v in data.items():
        if v is not None and not isinstance(v, (str, int, float)):
            raise HTTPException(status_code=422, detail=f"Valor inválido en {k}")
        valores[k] = (str(v).strip() if v is not None else "") or None

    codigo = (valores.pop("cve_codigo", None) or "").upper() or None
    if codigo and not CVE_RE.match(codigo):
        raise HTTPException(status_code=422, detail="El código debe tener el formato CVE-AAAA-NNNN (ej.: CVE-2024-4577)")
    valores["cve_codigo"] = codigo
    valores["nombre_alerta"] = valores.get("nombre_alerta") or codigo
    if not valores["nombre_alerta"]:
        raise HTTPException(status_code=422, detail="Escriba el código CVE o el nombre de la alerta")
    if not valores.get("servicio_afectado"):
        raise HTTPException(status_code=422, detail="Servicio afectado es obligatorio")
    if valores.get("criticidad") and valores["criticidad"] not in _CRITICIDADES:
        raise HTTPException(status_code=422, detail=f"Criticidad debe ser: {', '.join(_CRITICIDADES)}")
    estado_elegido = valores.pop("estado", None)  # si el CVE ya existe y no se elige estado, conserva el suyo
    estado = estado_elegido or "PENDIENTE"
    if estado not in ESTADOS or estado in ESTADOS_CON_EVIDENCIA:
        raise HTTPException(status_code=422, detail="Un CVE nuevo empieza como Pendiente o En validación")
    valores["estado"] = estado
    if valores.get("cvss"):
        try:
            cvss = float(valores["cvss"].replace(",", "."))
        except ValueError:
            raise HTTPException(status_code=422, detail="CVSS debe ser un número entre 0 y 10")
        if not 0 <= cvss <= 10:
            raise HTTPException(status_code=422, detail="CVSS debe ser un número entre 0 y 10")
        valores["cvss"] = round(cvss, 1)
    if valores.get("exposicion"):
        valores["exposicion"] = valores["exposicion"][:40]
    fuente_url = _url_fuente(valores.pop("fuente_url", None))

    try:
        proveedor = gcve.FUENTE if fuente_url and fuente_url.startswith(gcve.url_gcve("")) else valores.get("producto_validado")
        fuentes = [{"url": fuente_url, "proveedor": proveedor,
                    "fecha_consulta": date.today() if autocompletado else None, "datos": autocompletado}] if fuente_url else []
        db.execute(text(f"LOCK TABLE {TABLE} IN SHARE ROW EXCLUSIVE MODE"))
        previos = registrados(db, codigo) if codigo else []
        if previos:
            sugeridos = (autocompletado or {}).get("campos")
            return _actualizar_registrado(db, previos[0], valores, estado_elegido, fuentes,
                                          sugeridos if isinstance(sugeridos, dict) else {}, current.username)
        nuevo_id = insertar_cve(db, valores, fuentes, current.username, "Alta manual desde la web")
        correlacion = _correlacionar_inventario(db, nuevo_id, valores, current.username)
        db.commit()
        item = _fila(db, nuevo_id)
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_error(exc)
    item["cvss"] = float(item["cvss"]) if item["cvss"] is not None else None
    item["activos"] = int(item["activos"])
    return {"item": item, "correlacion": correlacion}


def _guardar_fuente(db: Session, cve_id: int, f: dict) -> None:
    """Agrega la fuente o, si ya estaba, la deja con la última consulta."""
    db.execute(text(f"""
        INSERT INTO {FUENTES_TABLE} (cve_id, url, proveedor, fecha_consulta, datos_json)
        VALUES (:cve_id, :url, :proveedor, :fecha, CAST(:datos AS JSONB))
        ON CONFLICT (cve_id, url) DO UPDATE SET fecha_consulta = COALESCE(EXCLUDED.fecha_consulta, {FUENTES_TABLE}.fecha_consulta),
                                                datos_json = COALESCE(EXCLUDED.datos_json, {FUENTES_TABLE}.datos_json)"""),
        {"cve_id": cve_id, "url": f["url"], "proveedor": f.get("proveedor"), "fecha": f.get("fecha_consulta"), "datos": _json(f.get("datos"))})


def _actualizar_registrado(db: Session, previo: dict, valores: dict, estado: Optional[str], fuentes: list,
                           sugeridos: dict, usuario: str) -> dict:
    """«Nuevo CVE» con un número que ya existe: se sobrescribe lo que se escribió en el formulario.
    Lo vacío no borra nada, y el nombre y el servicio que solo sugirió GCVE no reemplazan a los que ya tiene."""
    nuevos = {k: v for k, v in valores.items() if v is not None and k not in ("cve_codigo", "estado", "id_origen")}
    for k in ("nombre_alerta", "servicio_afectado"):
        propio = previo.get(k)
        if k in nuevos and not vacio(propio) and str(propio).strip().upper() != previo["cve_codigo"].strip().upper() \
                and nuevos[k] in (str(sugeridos.get(k) or "").strip(), previo["cve_codigo"], valores["cve_codigo"]):
            del nuevos[k]
    if estado:
        nuevos["estado"] = estado
    if previo.get("cvss") is not None and nuevos.get("cvss") == float(previo["cvss"]):
        del nuevos["cvss"]
    cambios = {k: v for k, v in nuevos.items() if v != previo.get(k)}
    if cambios:
        guardar_cambios(db, previo["id"], previo, cambios, usuario, "EDICION",
                        "Se volvió a registrar desde «Nuevo CVE»: ya existía y se actualizó")
    for f in fuentes:
        _guardar_fuente(db, previo["id"], f)
    if RECORRELACIONAN & set(cambios):
        correlacionar(db, usuario, "Actualización del CVE", cve_ids=[previo["id"]])
    db.commit()
    item = _fila(db, previo["id"])
    item["cvss"] = float(item["cvss"]) if item["cvss"] is not None else None
    item["activos"] = int(item["activos"])
    return {"item": item, "correlacion": None, "actualizado": True, "campos": list(cambios)}


def _correlacionar_inventario(db, cve_id: int, valores: dict, usuario: str) -> dict:
    """Resumen de la correlación automática para el alta manual (lo muestra la lista al guardar)."""
    producto, _ = auto.producto_correlacionable(valores.get("producto_validado"))
    if not producto:
        return {"producto": None, "equipos": 0, "en_rango": 0, "por_validar": 0, "no_afectados": 0,
                "aviso": "No se correlacionó con el inventario: escriba en Producto el nombre de un solo producto."}
    r = correlacionar(db, usuario, "Alta del CVE", cve_ids=[cve_id])
    resumen = {"producto": producto, "equipos": r["nuevos"], "en_rango": r["en_rango"], "por_validar": r["por_validar"],
               "no_afectados": r["no_afectados"]}
    if not r["nuevos"]:
        resumen["aviso"] = f"Ningún equipo del inventario tiene {producto}."
    return resumen


_SEVERIDADES = {"CRITICAL": "Crítica", "HIGH": "Alta", "MEDIUM": "Media", "LOW": "Baja"}


@router.post("/autocompletar")
def autocompletar(
    data: Any = Body(...),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Sugiere producto, trama de versión afectada, versiones afectadas (observadas en el inventario)
    y versión corregida a partir de la URL de la fuente y, si se conoce, del código CVE (NVD).
    No guarda nada: el formulario muestra lo sugerido para revisarlo antes de crear el CVE."""
    if not isinstance(data, dict) or not isinstance(data.get("url"), str):
        raise HTTPException(status_code=422, detail="Escriba la URL de la fuente")
    codigo = str(data.get("cve_codigo") or "").strip().upper() or None
    if codigo and not CVE_RE.match(codigo):
        raise HTTPException(status_code=422, detail="El código debe tener el formato CVE-AAAA-NNNN")
    avisos, origen, campos = [], {}, {}

    try:
        url_final, contenido = auto.descargar(data["url"])
    except auto.AutocompletarError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    titulo, texto = auto.texto_plano(contenido)
    encontrados = list(dict.fromkeys(c.upper() for c in auto.CVE_TEXTO_RE.findall(f"{titulo} {texto}")))
    if not codigo and len(encontrados) == 1:
        codigo = encontrados[0]
        campos["cve_codigo"], origen["cve_codigo"] = codigo, "página"
    elif not codigo and len(encontrados) > 1:
        avisos.append(f"La página menciona {len(encontrados)} CVEs ({', '.join(encontrados[:6])}"
                      f"{'…' if len(encontrados) > 6 else ''}); escriba el código para completar con NVD.")

    # 1) NVD
    producto, rangos = None, []
    if codigo:
        try:
            registro = auto.consultar_nvd(codigo)
        except auto.AutocompletarError as exc:
            registro = None
            avisos.append(f"{exc}. Se completa solo con la página.")
        if registro:
            nvd = auto.datos_nvd(registro)
            if nvd["rangos"]:
                # Producto principal: el que tiene más rangos (o el que aparece en la página).
                en_pagina = auto.producto_en_texto(titulo, texto)
                producto = en_pagina if en_pagina in nvd["rangos"] else max(nvd["rangos"], key=lambda k: len(nvd["rangos"][k]))
                rangos = nvd["rangos"][producto]
                trama, corregida = auto._texto_rangos(producto, rangos)
                for k, v in (("producto_validado", producto), ("trama_version_afectada", trama), ("version_corregida", corregida)):
                    if v:
                        campos[k], origen[k] = v, "NVD"
            else:
                avisos.append(f"NVD todavía no publica los productos afectados de {codigo}.")
            if nvd["cvss"] is not None:
                campos["cvss"], origen["cvss"] = nvd["cvss"], "NVD"
            if _SEVERIDADES.get(str(nvd["severidad"]).upper()):
                campos["criticidad"], origen["criticidad"] = _SEVERIDADES[str(nvd["severidad"]).upper()], "NVD"
        elif registro is None and not any("NVD" in a for a in avisos):
            avisos.append(f"{codigo} no está en NVD (puede ser muy reciente).")

    # 2) La página, para lo que NVD no dio
    if not producto:
        producto = auto.producto_en_texto(titulo, texto)
        if producto:
            campos["producto_validado"], origen["producto_validado"] = producto, "página"
    if "trama_version_afectada" not in campos or "version_corregida" not in campos:
        rangos_txt, corregidas = auto.rangos_en_texto(texto, producto)
        prefijo = f"{producto} " if producto else ""
        if rangos_txt and "trama_version_afectada" not in campos:
            campos["trama_version_afectada"], origen["trama_version_afectada"] = prefijo + "; ".join(rangos_txt), "página"
        if corregidas and "version_corregida" not in campos:
            campos["version_corregida"], origen["version_corregida"] = prefijo + " / ".join(corregidas) + " o posterior", "página"

    # 3) Inventario: versiones observadas del producto en nuestros equipos
    if producto:
        try:
            filas = rows(db, f"""
                SELECT equipo, aplicacion, version FROM {INVENTARIO_TABLE}
                WHERE aplicacion ~* :patron AND version IS NOT NULL LIMIT 5000""",
                {"patron": auto.patron_inventario(auto.clave_producto(producto))})
        except SQLAlchemyError as exc:
            raise _db_error(exc)
        campos["versiones_afectadas"] = auto.versiones_observadas(filas, producto, rangos)
        origen["versiones_afectadas"] = "inventario"
    else:
        avisos.append("No se reconoció el producto en la página; complete Producto a mano.")

    faltan = [n for k, n in (("producto_validado", "el producto"), ("trama_version_afectada", "la trama de versión afectada"),
                             ("version_corregida", "la versión corregida")) if k not in campos]
    if faltan:
        avisos.append(f"No se encontró {', '.join(faltan)} en la fuente; complételo a mano.")
    return {
        "url": url_final,
        "titulo": titulo or None,
        "cve_codigo": codigo,
        "cves_en_pagina": encontrados[:30],
        "campos": campos,
        "origen": origen,
        "avisos": avisos,
    }


@router.get("/gcve/{codigo}")
def desde_gcve(
    codigo: str,
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Datos de un CVE leídos de db.gcve.eu (Vulnerability-Lookup) para llenar «Nuevo CVE».
    Las versiones afectadas salen del inventario. No guarda nada."""
    codigo = codigo.strip().upper()
    if not CVE_RE.match(codigo):
        raise HTTPException(status_code=422, detail="El código debe tener el formato CVE-AAAA-NNNN")
    try:
        reg = gcve.consultar(codigo)
    except gcve.GcveError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    if reg is None:
        raise HTTPException(status_code=404, detail=f"{codigo} no está publicado en db.gcve.eu (revise el código o complete a mano).")

    titulo, descripcion = gcve.titulo_y_descripcion(reg)
    cvss, criticidad, version_cvss = gcve.severidad(reg)
    pub = gcve.publicado(reg)
    url = gcve.url_gcve(codigo)
    campos = {"cve_codigo": codigo, "fuente_url": url}
    if titulo:
        campos["nombre_alerta"] = titulo
    if criticidad:
        campos["criticidad"] = criticidad
    if cvss is not None:
        campos["cvss"] = cvss
    impacto = deducir_impacto(titulo, descripcion, gcve.cwes(reg), gcve.vector_cvss(reg))
    if impacto:
        campos["impacto"] = impacto
    avisos = []

    # Producto: el de la lista de productos reconocidos (con los nombres extra que se hayan agregado
    # en la búsqueda automática); si hay varios, el que más equipos tiene en el inventario.
    try:
        from .cves_rpa import _config, _extra
        extras = {p: _extra(c.get("alias_extra")) for p, c in _config(db).items()}
    except SQLAlchemyError:
        db.rollback()
        extras = {}
    encontrados = gcve.productos_de(reg, {p: extras.get(p, []) for p in gcve.ALIAS})
    afectados = (reg.get("containers", {}).get("cna", {}) or {}).get("affected") or []
    filas, producto, entradas, mejor = [], None, [], -1
    try:
        for prod, ents in encontrados.items():
            f = rows(db, f"""
                SELECT equipo, aplicacion, version FROM {INVENTARIO_TABLE}
                WHERE aplicacion ~* :patron AND version IS NOT NULL LIMIT 5000""",
                {"patron": auto.patron_inventario(auto.clave_producto(prod))})
            n = len({(r.get("equipo") or "").lower() for r, _ in auto.versiones_del_producto(f, prod)})
            if n > mejor:
                producto, entradas, filas, mejor = prod, ents, f, n
    except SQLAlchemyError as exc:
        raise _db_error(exc)
    if producto is None and afectados:
        # Producto fuera de la lista: el nombre del paquete o, si no hay, el producto tal como lo publica
        # el fabricante. Si es un producto conocido con otro nombre, igual se buscan sus versiones.
        def _nombre(x):  # «virt:rhel/libvirt» -> «libvirt»
            return str(x.get("packageName") or x.get("product") or "").split("/")[-1].strip()

        a = next((x for x in afectados if x.get("versions")), afectados[0])
        nombre = _nombre(a)
        # Todas las plataformas del mismo paquete (RHEL 8, 9, 10...), no solo la primera.
        entradas = [x for x in afectados if _nombre(x).lower() == nombre.lower()] or [a]
        conocido = auto.producto_en_texto(nombre, "") if nombre else None
        producto = conocido or nombre or None
        if conocido:
            try:
                filas = rows(db, f"""
                    SELECT equipo, aplicacion, version FROM {INVENTARIO_TABLE}
                    WHERE aplicacion ~* :patron AND version IS NOT NULL LIMIT 5000""",
                    {"patron": auto.patron_inventario(auto.clave_producto(conocido))})
            except SQLAlchemyError as exc:
                raise _db_error(exc)
            encontrados = {conocido: entradas}
        elif producto:
            # Producto que no está en la lista: se busca en el inventario por su nombre completo.
            condicion, params = auto.filtro_inventario(producto, False)
            try:
                filas = rows(db, f"""
                    SELECT equipo, aplicacion, version FROM {INVENTARIO_TABLE}
                    WHERE {condicion} AND version IS NOT NULL LIMIT 5000""", params)
            except SQLAlchemyError as exc:
                raise _db_error(exc)
            avisos.append(f"«{producto}» no está entre los productos reconocidos del inventario; "
                          "revise Producto y Versiones afectadas.")
    if len(encontrados) > 1:
        avisos.append(f"El CVE afecta a varios productos del inventario ({', '.join(encontrados)}); se usó {producto}.")

    if producto:
        rs = gcve.rangos(entradas)
        trama, corregida = gcve.texto_rangos(producto, rs, gcve.sin_correccion(entradas), gcve.no_afectados(entradas))
        campos["producto_validado"] = producto
        campos["servicio_afectado"] = f"Aplicaciones y servidores que utilizan {producto}"
        if trama:
            campos["trama_version_afectada"] = trama
        if corregida:
            campos["version_corregida"] = corregida
        # Las versiones de paquetes de una distribución (rpm de Red Hat) no se comparan con el inventario:
        # dependen de la versión del sistema operativo de cada equipo.
        campos["versiones_afectadas"] = auto.versiones_observadas(filas, producto, auto.rangos_desde_trama(trama))
        if any(r.get("plataforma") for r in rs):
            avisos.append("Las versiones corregidas dependen del sistema operativo (p. ej. Red Hat); al guardar, "
                          "cada equipo se compara con la que corresponde a su sistema.")
    else:
        avisos.append("GCVE todavía no publica el producto afectado; complete Producto a mano.")
    for k, nombre in (("trama_version_afectada", "las versiones afectadas"), ("version_corregida", "la versión corregida")):
        if producto and k not in campos:
            avisos.append(f"GCVE no indica {nombre}; complétela a mano si la conoce.")

    try:
        ya = rows(db, f"SELECT id_origen FROM {TABLE} WHERE UPPER(TRIM(cve_codigo)) = :c ORDER BY id", {"c": codigo})
    except SQLAlchemyError as exc:
        raise _db_error(exc)
    if ya:
        avisos.insert(0, f"{codigo} ya está registrado como {ya[0]['id_origen']}: al guardar se actualiza ese registro, no se crea otro.")

    origen = {k: "GCVE" for k in campos}
    if "versiones_afectadas" in campos:
        origen["versiones_afectadas"] = "inventario"
    return {
        "url": url,
        "titulo": titulo or None,
        "descripcion": descripcion or None,
        "publicado": pub.isoformat() if pub else None,
        "cvss_version": version_cvss,
        "cve_codigo": codigo,
        "ya_existe": [r["id_origen"] for r in ya],
        "campos": campos,
        "origen": origen,
        "avisos": avisos,
    }


@router.get("/{cve_id}")
def detalle(cve_id: int, db: Session = Depends(get_assets_db)):
    """Fila completa con activos relacionados, fuentes y auditoría."""
    try:
        fila = _fila(db, cve_id)
        if fila is None:
            raise HTTPException(status_code=404, detail="Registro no encontrado")
        en_inventario = {r["id"]: r["equipo_inventario"] for r in rows(db, f"""
            SELECT a.id,
                   (SELECT TRIM(i.equipo) FROM {INVENTARIO_TABLE} i
                    WHERE LOWER(TRIM(i.equipo)) = LOWER(TRIM(a.equipo))
                       OR (NULLIF(TRIM(a.ip), '') IS NOT NULL
                           AND (TRIM(i.ip_principal) = TRIM(a.ip) OR TRIM(i.ip_publica) = TRIM(a.ip)))
                    ORDER BY (LOWER(TRIM(i.equipo)) = LOWER(TRIM(a.equipo))) DESC LIMIT 1) AS equipo_inventario
            FROM {ACTIVOS_TABLE} a WHERE a.cve_id = :id""", {"id": cve_id})}
        # Los del seguimiento también se comparan; los que ya salieron por el inventario se unen a su fila.
        activos = etiquetar(db, [fila])[cve_id]
        fila["activos"] = len(activos)
        for a in activos:
            a["equipo_inventario"] = en_inventario.get(a["id"])
            a["en_inventario"] = a["equipo_inventario"] is not None
        fuentes = rows(db, f"SELECT id, url, proveedor, fecha_consulta FROM {FUENTES_TABLE} WHERE cve_id = :id ORDER BY id", {"id": cve_id})
        # Historial: solo cambios sobre el CVE ya registrado; el alta se informa aparte (registro).
        auditoria = rows(db, f"""
            SELECT id, usuario, evento, anterior, nuevo, comentario, fecha FROM {AUDIT_TABLE}
            WHERE cve_id = :id AND evento = ANY(:eventos) ORDER BY fecha DESC, id DESC LIMIT 300""",
            {"id": cve_id, "eventos": list(EVENTOS_HISTORIAL)})
        registro = rows(db, f"""
            SELECT usuario, evento, fecha, nuevo->>'archivo' AS archivo FROM {AUDIT_TABLE}
            WHERE cve_id = :id AND evento = ANY(:eventos) ORDER BY fecha, id LIMIT 1""",
            {"id": cve_id, "eventos": list(EVENTOS_REGISTRO)})
        mismos = rows(db, f"""
            SELECT id, id_origen, producto_validado, servicio_afectado FROM {TABLE}
            WHERE cve_codigo = :cve AND id <> :id ORDER BY id_origen""", {"cve": fila["cve_codigo"], "id": cve_id}) if fila["cve_codigo"] else []
    except SQLAlchemyError as exc:
        raise _db_error(exc)
    fila["cvss"] = float(fila["cvss"]) if fila["cvss"] is not None else None
    fila["activos"] = int(fila["activos"])
    return {"item": fila, "activos": activos, "fuentes": fuentes, "auditoria": auditoria,
            "registro": registro[0] if registro else None, "mismo_cve": mismos}


@router.patch("/{cve_id}")
def editar(
    cve_id: int,
    data: Any = Body(...),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Edita textos (observación, acciones, versiones, responsables...). El estado no se edita
    aquí: va por POST /{id}/estado con motivo."""
    if not isinstance(data, dict):
        raise HTTPException(status_code=422, detail="Se esperaba un objeto")
    version = data.pop("version", None)
    desconocidos = sorted(set(data) - set(EDITABLES))
    if desconocidos:
        raise HTTPException(status_code=422, detail=f"Campos no editables: {', '.join(desconocidos)}")
    valores = {}
    for k, v in data.items():
        if v is not None and not isinstance(v, str):
            raise HTTPException(status_code=422, detail=f"Valor inválido en {k}")
        valores[k] = (v or "").strip() or None
    if "servicio_afectado" in valores and not valores["servicio_afectado"]:
        raise HTTPException(status_code=422, detail="Servicio afectado es obligatorio")
    for k, limit in (("criticidad", 30), ("exposicion", 40)):
        if valores.get(k):
            valores[k] = valores[k][:limit]
    try:
        before = _fila(db, cve_id)
        if before is None:
            raise HTTPException(status_code=404, detail="Registro no encontrado")
        _check_version(before, version)
        cambios = {k: v for k, v in valores.items() if v != before.get(k)}
        if not cambios:
            return {"item": before, "actualizado": False}
        _audit(db, cve_id, current.username, "EDICION",
               {k: before.get(k) for k in cambios}, cambios)
        _actualizar(db, cve_id, cambios)
        correlacion = None
        if {"producto_validado", "trama_version_afectada"} & set(cambios):
            correlacion = correlacionar(db, current.username, "Edición del producto o las versiones afectadas", cve_ids=[cve_id])
        db.commit()
        item = _fila(db, cve_id)
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_error(exc)
    return {"item": item, "actualizado": True, "campos": list(cambios), "correlacion": correlacion}


@router.delete("/{cve_id}")
def eliminar(
    cve_id: int,
    data: Any = Body(...),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Elimina el CVE con sus equipos relacionados y sus fuentes. Antes se archiva su historial y un
    evento ELIMINACION con la fila completa, para que siga en Historial de cambios › CVEs.
    Cuerpo: {"motivo": "..."} (obligatorio)."""
    motivo = data.get("motivo") if isinstance(data, dict) else None
    if not isinstance(motivo, str) or len(motivo.strip()) < 5:
        raise HTTPException(status_code=422, detail="Escriba el motivo de la eliminación (mínimo 5 caracteres).")
    motivo = motivo.strip()[:1000]
    try:
        if not hay_archivo(db):
            raise HTTPException(status_code=503, detail=(
                "Falta ejecutar activos_expuestos_cves_eliminacion.sql: sin esa tabla el historial del CVE "
                "se perdería, por eso no se elimina."))
        encontrada = rows(db, f"SELECT * FROM {TABLE} WHERE id = :id FOR UPDATE", {"id": cve_id})
        if not encontrada:
            raise HTTPException(status_code=404, detail="Registro no encontrado")
        fila = encontrada[0]
        equipos = archivar_y_borrar(db, dict(fila), current.username, motivo)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_error(exc)
    return {"eliminado": True, "id_origen": fila.get("id_origen"), "cve_codigo": fila.get("cve_codigo"),
            "equipos": equipos}


@router.post("/{cve_id}/comparar")
def comparar(
    cve_id: int,
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Vuelve a leer el aviso del CVE en GCVE y compara otra vez los equipos del inventario.
    No toca textos escritos a mano ni los equipos ya revisados o que vinieron del Excel."""
    try:
        fila = _fila(db, cve_id)
        if fila is None:
            raise HTTPException(status_code=404, detail="Registro no encontrado")
        r = actualizar_desde_gcve(db, fila, current.username)
        db.commit()
        item = _fila(db, cve_id)
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_error(exc)
    return {"item": item, **r}


@router.post("/{cve_id}/estado")
def cambiar_estado(
    cve_id: int,
    data: Any = Body(...),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Cambia el semáforo a mano: estado = PENDIENTE | EN_VALIDACION | MITIGADO_TEMPORAL | MITIGADO.
    El motivo es obligatorio; marcar como mitigado exige además evidencia. Queda en auditoría."""
    if not isinstance(data, dict) or data.get("estado") not in ESTADOS:
        raise HTTPException(status_code=422, detail="Estado inválido")
    estado = data["estado"]
    evidencia = (str(data.get("evidencia") or "")).strip()
    comentario = (str(data.get("comentario") or "")).strip()
    if len(comentario) < 5:
        raise HTTPException(status_code=422, detail="Indica el motivo del cambio de estado")
    if estado in ESTADOS_CON_EVIDENCIA and len(evidencia) < 5:
        raise HTTPException(status_code=422, detail="Indica la evidencia (ticket, enlace o documento) que respalda la mitigación")
    try:
        before = _fila(db, cve_id)
        if before is None:
            raise HTTPException(status_code=404, detail="Registro no encontrado")
        _check_version(before, data.get("version"))
        if before["estado"] == estado:
            raise HTTPException(status_code=422, detail="El registro ya está en ese estado")
        cambios = {"estado": estado, "verificado_por": current.username}
        if evidencia:
            cambios["evidencia_referencia"] = evidencia[:2000]
        _audit(db, cve_id, current.username, EVENTO_ESTADO_MANUAL,
               {"estado": before["estado"]}, {"estado": estado, "evidencia": evidencia or None}, comentario)
        _actualizar(db, cve_id, cambios)
        db.execute(text(f"UPDATE {TABLE} SET verificado_en = NOW() WHERE id = :id"), {"id": cve_id})
        db.commit()
        item = _fila(db, cve_id)
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_error(exc)
    return {"item": item}


@router.post("/{cve_id}/correlacion")
def revisar_correlacion(
    cve_id: int,
    data: Any = Body(...),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Confirma/descarta la asociación producto-versión con motivo obligatorio."""
    if not isinstance(data, dict):
        raise HTTPException(status_code=422, detail="Se esperaba un objeto")
    correlacion = data.get("correlacion_estado")
    aplicabilidad = data.get("aplicabilidad")
    motivo = (str(data.get("motivo") or "")).strip()
    if correlacion not in CORRELACIONES:
        raise HTTPException(status_code=422, detail="Estado de correlación inválido")
    if aplicabilidad is not None and aplicabilidad not in APLICABILIDADES:
        raise HTTPException(status_code=422, detail="Aplicabilidad inválida")
    if len(motivo) < 5:
        raise HTTPException(status_code=422, detail="Indica el motivo de la revisión")
    try:
        before = _fila(db, cve_id)
        if before is None:
            raise HTTPException(status_code=404, detail="Registro no encontrado")
        _check_version(before, data.get("version"))
        cambios = {"correlacion_estado": correlacion}
        if aplicabilidad:
            cambios["aplicabilidad"] = aplicabilidad
            if aplicabilidad != "NO_APLICA":
                cambios["no_aplica_verificado"] = False
        _audit(db, cve_id, current.username, "CORRELACION", {k: before.get(k) for k in cambios}, cambios, motivo)
        _actualizar(db, cve_id, cambios)
        db.commit()
        item = _fila(db, cve_id)
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_error(exc)
    return {"item": item}


@router.post("/correlacionar")
def correlacionar_todo(
    simular: bool = Query(default=True),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Cruza todos los CVEs con todo el inventario (puesta al día de lo ya cargado).

    Con simular=true (por defecto) calcula y deshace: sirve de vista previa. Con simular=false
    guarda. Mismas reglas que la correlación automática: no toca los activos del Excel de
    seguimiento ni los ya revisados por el analista."""
    try:
        if not simular:
            # Evita que dos personas lo corran a la vez sobre los mismos activos.
            db.execute(text(f"LOCK TABLE {ACTIVOS_TABLE} IN SHARE ROW EXCLUSIVE MODE"))
        r = correlacionar(db, current.username, "Correlación general con el inventario")
        if simular:
            db.rollback()
        else:
            db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_error(exc)
    cambios = [d for d in r["detalle"] if d["nuevos"] or d["actualizados"] or d["retirados"]]
    return {
        "simulado": simular,
        "cves_revisados": len(r["detalle"]) + len(r["sin_producto"]),
        "cves_con_cambios": len(cambios),
        "nuevos": r["nuevos"], "actualizados": r["actualizados"], "retirados": r["retirados"],
        "en_rango": r["en_rango"], "por_validar": r["por_validar"], "no_afectados": r["no_afectados"],
        "detalle": sorted(cambios, key=lambda d: (-d["nuevos"], d["id_origen"] or "")),
        "sin_cambios": len(r["detalle"]) - len(cambios),
        "sin_producto": r["sin_producto"],
    }


@router.post("/importar")
async def importar(
    file: UploadFile = File(...),
    simular: bool = Query(default=False),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Importa el seguimiento (.xlsx o .csv). Un número de CVE que ya existe no se crea de nuevo: se actualizan
    los datos que cambiaron o que faltaban (reglas en cve_sincronizar.py). El motivo del cambio de estado es
    opcional. Las alertas sin número se reconocen por su ID o por su nombre y servicio."""
    content = await file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="El archivo supera 20 MB")
    try:
        data = leer_excel_cves(file.filename, content)
    except ArchivoError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    try:
        if not simular:
            db.execute(text(f"LOCK TABLE {TABLE} IN SHARE ROW EXCLUSIVE MODE"))
        plataforma = [dict(r) for r in rows(db, f"""
            SELECT c.*, EXISTS (SELECT 1 FROM {AUDIT_TABLE} a WHERE a.cve_id = c.id AND a.evento = :manual) AS manual
            FROM {TABLE} c ORDER BY c.id""", {"manual": EVENTO_ESTADO_MANUAL})]
        _codigo = lambda r: (r.get("cve_codigo") or "").strip().upper()
        _clave = lambda r: (" ".join((r.get("nombre_alerta") or "").split()).lower(),
                            " ".join((r.get("servicio_afectado") or "").split()).lower())
        existentes = {e["id_origen"]: e for e in plataforma}
        por_codigo, por_clave = {}, {}
        for e in plataforma:  # si hubiera repetidos, manda el más antiguo
            if _codigo(e):
                por_codigo.setdefault(_codigo(e), []).append(e)
            else:
                por_clave.setdefault(_clave(e), e)
        leidos, repetidos = unir_repetidos(data["registros"])
        advertencias = list(data["resumen"].get("advertencias", [])) + repetidos

        siguiente = max([_ultimo_id(db)] + [_numero_id(r["id_origen"]) for r in leidos])
        usados, nuevos, sincronizar, sin_cambios, conflictos = set(existentes), [], [], [], 0
        for r in leidos:
            nombre = r["cve_codigo"] or r["nombre_alerta"]
            if _codigo(r):
                previos = por_codigo.get(_codigo(r), [])
                previo = previos[0] if previos else None
                if len(previos) > 1:
                    advertencias.append(f"{nombre} está {len(previos)} veces en la plataforma ({', '.join(e['id_origen'] for e in previos)}): "
                                        f"se actualiza {previo['id_origen']}. Para juntarlos ejecute scripts/unir_cves_duplicados.py")
            else:
                previo = existentes.get(r["id_origen"]) if r["id_origen"] else None
                if previo and _clave(previo)[0] != _clave(r)[0]:
                    conflictos += 1
                    advertencias.append(f"{r['id_origen']}: en la plataforma ese ID ya es «{previo['nombre_alerta']}» y en el archivo es "
                                        f"«{r['nombre_alerta']}»; la fila se omite. Cambie el ID en el archivo o déjelo vacío.")
                    continue
                previo = previo or por_clave.get(_clave(r))
            if previo:
                cambios, aviso = cambios_de(previo, r)
                if aviso:
                    advertencias.append(f"{nombre} ({previo['id_origen']}): {aviso}")
                (sincronizar if cambios else sin_cambios).append((previo, r, cambios))
                continue
            if not r["servicio_afectado"]:
                if not r["producto_validado"]:
                    advertencias.append(f"{nombre}: es nuevo y no trae servicio afectado ni producto, se omite")
                    continue
                r = {**r, "servicio_afectado": f"Aplicaciones y servidores que utilizan {r['producto_validado']}"}
            if not r["id_origen"] or r["id_origen"] in usados:
                siguiente += 1
                motivo = f"el ID {r['id_origen']} ya lo usa otro CVE" if r["id_origen"] else "sin ID en el archivo"
                r = {**r, "id_origen": _formato_id(siguiente)}
                advertencias.append(f"{nombre}: {motivo}, se le asigna {r['id_origen']}")
            usados.add(r["id_origen"])
            nuevos.append(r)
        texto_plano = lambda v: None if v is None else str(v)
        resumen = {
            **data["resumen"],
            "advertencias": advertencias,
            "conflictos": conflictos,
            "archivo": file.filename,
            "simulado": simular,
            "nuevos": len(nuevos),
            "lista_nuevos": [{"id_origen": r["id_origen"], "cve": r["cve_codigo"] or r["nombre_alerta"], "estado": r["estado"],
                              "activos": len(r["_activos"])} for r in nuevos],
            "actualizados": len(sincronizar),
            "lista_actualizados": [{"id_origen": e["id_origen"], "cve": r["cve_codigo"] or r["nombre_alerta"],
                                    "cambios": [{"campo": k, "antes": texto_plano(e.get(k)), "despues": texto_plano(v)}
                                                for k, v in cambios.items() if k != "estado_reportado"]}
                                   for e, r, cambios in sincronizar],
            "sin_cambios": len(sin_cambios),
            "lista_sin_cambios": [e["id_origen"] for e, _, _ in sin_cambios],
        }
        if simular:
            db.rollback()
            return resumen

        def guardar_hijos(cve_id, r):
            for a in r["_activos"]:
                db.execute(text(f"""
                    INSERT INTO {ACTIVOS_TABLE} (cve_id, equipo, ip, producto_detectado, version_detectada,
                                                 justificacion, fuente_deteccion)
                    VALUES (:cve_id, :equipo, :ip, :producto_detectado, :version_detectada, :justificacion, :fuente)
                    ON CONFLICT DO NOTHING"""), {**a, "cve_id": cve_id, "fuente": "Seguimiento CVE (observación)"})
            for f in r["_fuentes"]:
                db.execute(text(f"""
                    INSERT INTO {FUENTES_TABLE} (cve_id, url, proveedor, fecha_consulta)
                    VALUES (:cve_id, :url, :proveedor, :fecha_consulta) ON CONFLICT DO NOTHING"""), {**f, "cve_id": cve_id})

        cruzar = []
        for e, r, cambios in sincronizar:
            guardar_cambios(db, e["id"], e, cambios, current.username, "SINCRONIZACION",
                            f"Archivo {file.filename}" + (f": {r['motivo']}" if r.get("motivo") else ""))
            if "observacion" in cambios:
                guardar_hijos(e["id"], r)
            if RECORRELACIONAN & set(cambios):
                cruzar.append(e["id"])

        for r in nuevos:
            guardar = [f for f in _INSERT_FIELDS + ("impacto", "evidencia_referencia") if r.get(f) is not None]
            cve_id = db.execute(text(f"INSERT INTO {TABLE} ({', '.join(guardar)}) VALUES ({', '.join(':' + f for f in guardar)}) RETURNING id"),
                                {f: r[f] for f in guardar}).scalar_one()
            guardar_hijos(cve_id, r)
            _audit(db, cve_id, current.username, "IMPORTACION", None,
                   {"archivo": file.filename, "estado": r["estado"], "estado_reportado": r["estado_reportado"],
                    "correlacion_estado": r["correlacion_estado"]}, r.get("motivo"))
            cruzar.append(cve_id)
        # Los CVEs nuevos y los que cambiaron de producto o versiones se cruzan con el inventario (además de los equipos que trae la Observación).
        c = correlacionar(db, current.username, f"Importación de {file.filename}", cve_ids=cruzar)
        resumen["correlacion"] = {k: c[k] for k in ("cves", "nuevos", "en_rango", "por_validar", "no_afectados")}
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_error(exc)
    return resumen
