"""RPA de CVEs desde GCVE / Vulnerability-Lookup (https://db.gcve.eu).

Una vez al día (y con el botón «Buscar ahora») lee los CVEs publicados desde la última ejecución
exitosa y crea en la plataforma solo los que:
  1. afectan a un producto vigilado (nombre exacto del producto en el CVE, ver cve_gcve.ALIAS), y
  2. tienen al menos un equipo del inventario con ese producto.
Lo que ya está en la plataforma (mismo código CVE) no se toca. La primera ejecución arranca el día
en que se instala: no se cargan CVEs anteriores.

Campos automáticos: código, nombre, producto, servicio, severidad, CVSS, trama, versiones afectadas
(del inventario), versión corregida, fuentes y equipos correlacionados. Quedan a mano: responsable,
dueño, acción preventiva, remediación y observación.
"""
import os
import threading
import time
from datetime import date, datetime, time as dtime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from auth.dependencies import get_current_user
from database.assets_database import get_assets_db
from models import Usuario
from services.activos_expuestos import cve_autocompletar as auto
from services.activos_expuestos import cve_gcve as gcve
from services.activos_expuestos.correlacion import correlacionar
from services.activos_expuestos.cve_impacto import impacto as deducir_impacto
from services.activos_expuestos.cves import TABLE as CVES_TABLE
from services.activos_expuestos.repository import TABLE as INVENTARIO_TABLE
from services.activos_expuestos.repository import rows

from .cves import _json, insertar_cve

router = APIRouter(prefix="/cves-rpa")

PRODUCTOS_TABLE = "expuestos_cve_rpa_productos"
EJECUCIONES_TABLE = "expuestos_cve_rpa_ejecuciones"
USUARIO_RPA = "RPA GCVE"
_LOCK_KEY = 741209311  # pg_advisory: una sola ejecución a la vez (programada o manual)


class EnCurso(Exception):
    pass


def _db_error(exc: SQLAlchemyError) -> HTTPException:
    print(f"[activos-expuestos/cves-rpa] error de base de datos: {exc.__class__.__name__}: {exc}")
    return HTTPException(status_code=503, detail="No se pudo usar las tablas del RPA de CVEs. "
                                                 "Revise que activos_expuestos_cves_rpa.sql esté ejecutado.")


# ---------------------------------------------------------------------------
# Productos vigilados
# ---------------------------------------------------------------------------
def _config(db) -> Dict[str, dict]:
    return {r["producto"]: r for r in rows(db, f"SELECT producto, activo, alias_extra, actualizado_por, actualizado_en FROM {PRODUCTOS_TABLE}")}


def _extra(texto: Optional[str]) -> List[str]:
    return [x.strip() for x in (texto or "").split(",") if x.strip()]


def vigilados(db) -> Dict[str, List[str]]:
    """{producto: nombres extra en GCVE} de los productos encendidos."""
    conf = _config(db)
    return {p: _extra(conf.get(p, {}).get("alias_extra")) for p in gcve.ALIAS if conf.get(p, {}).get("activo", True)}


def _filas_inventario(db, producto: str) -> List[dict]:
    return rows(db, f"""
        SELECT equipo, ip_principal, aplicacion, version FROM {INVENTARIO_TABLE}
        WHERE aplicacion ~* :patron AND version IS NOT NULL LIMIT 5000""",
        {"patron": auto.patron_inventario(auto.clave_producto(producto))})


# ---------------------------------------------------------------------------
# Ejecución
# ---------------------------------------------------------------------------
def _inicio_de_hoy() -> datetime:
    return datetime.combine(date.today(), dtime.min).astimezone()


def proximo_desde(db) -> datetime:
    """Donde terminó la última ejecución real exitosa; la primera vez, hoy a las 00:00."""
    r = rows(db, f"SELECT MAX(hasta) AS h FROM {EJECUCIONES_TABLE} WHERE estado = 'OK' AND NOT simulado")
    h = r[0]["h"] if r else None
    if h is None:
        return _inicio_de_hoy()
    return h if h.tzinfo else h.replace(tzinfo=timezone.utc)


def _valores(reg: dict, producto: str, entradas: List[dict], filas: List[dict]) -> Dict[str, Any]:
    titulo, descripcion = gcve.titulo_y_descripcion(reg)
    rs = gcve.rangos(entradas)
    trama, corregida = gcve.texto_rangos(producto, rs, gcve.sin_correccion(entradas), gcve.no_afectados(entradas))
    cvss, criticidad, _ = gcve.severidad(reg)
    pub = gcve.publicado(reg)
    return {
        "cve_codigo": gcve.codigo(reg),
        "nombre_alerta": titulo or gcve.codigo(reg),
        "producto_validado": producto,
        "servicio_afectado": f"Aplicaciones y servidores que utilizan {producto}",
        "criticidad": criticidad,
        "cvss": cvss,
        "impacto": deducir_impacto(titulo, descripcion, gcve.cwes(reg), gcve.vector_cvss(reg)),
        "estado": "PENDIENTE",
        "trama_version_afectada": trama or None,
        "versiones_afectadas": auto.versiones_observadas(filas, producto, auto.rangos_desde_trama(trama)),
        "version_corregida": corregida or None,
        "fecha_deteccion": pub.date() if pub else date.today(),
    }


def _fuentes(reg: dict, entradas: List[dict]) -> List[dict]:
    titulo, descripcion = gcve.titulo_y_descripcion(reg)
    cvss, criticidad, version_cvss = gcve.severidad(reg)
    cve = gcve.codigo(reg)
    refs = gcve.referencias(reg)
    datos = {"fuente": "gcve", "titulo": titulo, "descripcion": descripcion,
             "publicado": reg.get("cveMetadata", {}).get("datePublished"),
             "actualizado": reg.get("cveMetadata", {}).get("dateUpdated"),
             "asignado_por": reg.get("cveMetadata", {}).get("assignerShortName"),
             "cvss": cvss, "cvss_version": version_cvss, "criticidad": criticidad,
             "afectados": [{"vendor": a.get("vendor"), "product": a.get("product"), "versions": a.get("versions")} for a in entradas],
             "referencias": refs}
    salida = [{"url": gcve.url_gcve(cve), "proveedor": gcve.FUENTE, "fecha_consulta": date.today(), "datos": datos}]
    if refs:  # aviso del fabricante (primer enlace del CVE)
        salida.append({"url": refs[0], "proveedor": (entradas[0].get("vendor") if entradas else None) or "Fabricante",
                       "fecha_consulta": date.today(), "datos": None})
    return salida


def ejecutar(db, usuario: str, origen: str, simular: bool, ahora: Optional[datetime] = None, sesion_http=None) -> dict:
    """Lee GCVE, cruza con el inventario y (si no es simulación) crea los CVEs nuevos.
    Hace commit. Siempre deja una fila en la tabla de ejecuciones."""
    got = db.execute(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": _LOCK_KEY}).scalar()
    if not got:
        db.rollback()
        raise EnCurso()
    desde = proximo_desde(db)
    hasta = (ahora or datetime.now(timezone.utc)).astimezone(timezone.utc)
    resumen: Dict[str, Any] = {"origen": origen, "simulado": simular, "estado": "OK", "desde": desde, "hasta": hasta,
                               "revisados": 0, "coincidencias": 0, "creados": 0, "omitidos": 0, "error": None, "lista": []}
    try:
        registros, leido = gcve.publicados_desde(desde, hasta, sesion=sesion_http)
        resumen["hasta"] = leido
        registros = [r for r in registros if (r.get("cveMetadata", {}).get("state") or "").upper() == "PUBLISHED"]
        resumen["revisados"] = len(registros)
        prods = vigilados(db)
        codigos = sorted({gcve.codigo(r) for r in registros})
        existentes = {r["c"] for r in rows(db, f"""
            SELECT DISTINCT UPPER(cve_codigo) AS c FROM {CVES_TABLE} WHERE UPPER(cve_codigo) = ANY(:c)""",
            {"c": codigos})} if codigos else set()
        inventario: Dict[str, List[dict]] = {}
        for reg in registros:
            cve = gcve.codigo(reg)
            for producto, entradas in gcve.productos_de(reg, prods).items():
                if producto not in inventario:
                    inventario[producto] = _filas_inventario(db, producto)
                rs = [r for r in gcve.rangos(entradas) if r["hasta"] and not r.get("plataforma")]
                activos = auto.activos_desde_inventario(inventario[producto], producto, rs)
                if not activos:
                    continue  # nadie en el inventario tiene el producto
                resumen["coincidencias"] += 1
                valores = _valores(reg, producto, entradas, inventario[producto])
                fila = {"cve": cve, "producto": producto, "titulo": valores["nombre_alerta"],
                        "criticidad": valores["criticidad"], "cvss": valores["cvss"],
                        "publicado": reg.get("cveMetadata", {}).get("datePublished"),
                        "equipos": len(activos), "en_rango": sum(1 for a in activos if a["confianza"] == auto.EN_RANGO),
                        "url": gcve.url_gcve(cve), "id_origen": None}
                if cve in existentes:
                    fila["accion"] = "OMITIDO"
                    fila["motivo"] = "Ya está en la plataforma"
                    resumen["omitidos"] += 1
                elif simular:
                    fila["accion"] = "POR_CREAR"
                else:
                    nuevo_id = insertar_cve(db, valores, _fuentes(reg, entradas), usuario,
                                           f"Alta automática desde GCVE ({'ejecución programada' if origen == 'PROGRAMADA' else 'búsqueda manual'})")
                    correlacionar(db, usuario, "Alta automática desde GCVE", cve_ids=[nuevo_id])
                    fila["accion"] = "CREADO"
                    fila["id_origen"] = valores["id_origen"]
                    resumen["creados"] += 1
                    existentes.add(cve)  # otro producto del mismo CVE no crea un segundo registro
                resumen["lista"].append(fila)
        if simular:
            db.rollback()
    except gcve.GcveError as exc:
        db.rollback()
        resumen.update(estado="ERROR", error=str(exc))
    except Exception as exc:  # noqa: BLE001  (se registra y se informa; nada queda a medias)
        db.rollback()
        resumen.update(estado="ERROR", error=f"Error inesperado: {exc.__class__.__name__}: {str(exc)[:300]}")
        print(f"[activos-expuestos/cves-rpa] {resumen['error']}")
    _registrar(db, usuario, resumen)
    db.commit()
    return resumen


def _registrar(db, usuario: str, r: dict) -> None:
    r["ejecucion_id"] = db.execute(text(f"""
        INSERT INTO {EJECUCIONES_TABLE} (origen, usuario, simulado, estado, desde, hasta, fin, revisados,
                                         coincidencias, creados, omitidos, error, detalle)
        VALUES (:origen, :usuario, :simulado, :estado, :desde, :hasta, NOW(), :revisados, :coincidencias,
                :creados, :omitidos, :error, CAST(:detalle AS JSONB)) RETURNING id"""),
        {"origen": r["origen"], "usuario": usuario, "simulado": r["simulado"], "estado": r["estado"],
         "desde": r["desde"], "hasta": r["hasta"], "revisados": r["revisados"], "coincidencias": r["coincidencias"],
         "creados": r["creados"], "omitidos": r["omitidos"], "error": r["error"],
         "detalle": _json(r["lista"])}).scalar_one()


# ---------------------------------------------------------------------------
# Programación diaria (hilo propio; mismo patrón que los recordatorios de SOX)
# ---------------------------------------------------------------------------
def programacion() -> dict:
    hora = os.getenv("AE_CVE_RPA_HORA", "07:00").strip() or "07:00"
    try:
        hh, mm = (int(x) for x in hora.split(":"))
        assert 0 <= hh < 24 and 0 <= mm < 60
    except Exception:  # noqa: BLE001
        hh, mm, hora = 7, 0, "07:00"
    # Apagada por defecto (por ahora la búsqueda automática está oculta); se enciende con AE_CVE_RPA_ACTIVO=true.
    activo = os.getenv("AE_CVE_RPA_ACTIVO", "false").strip().lower() == "true"
    return {"activo": activo, "hora": f"{hh:02d}:{mm:02d}", "hh": hh, "mm": mm}


_iniciado = False
_hilo_lock = threading.Lock()


def _toca_hoy(db) -> bool:
    p = programacion()
    ahora = datetime.now().astimezone()
    if (ahora.hour, ahora.minute) < (p["hh"], p["mm"]):
        return False
    r = rows(db, f"""SELECT 1 AS x FROM {EJECUCIONES_TABLE}
                     WHERE origen = 'PROGRAMADA' AND NOT simulado AND estado = 'OK' AND inicio >= :hoy LIMIT 1""",
             {"hoy": _inicio_de_hoy()})
    return not r


def _ciclo():
    from database.assets_database import get_assets_engine
    from sqlalchemy.orm import sessionmaker
    time.sleep(60)  # deja terminar el arranque de la API
    fabrica = sessionmaker(bind=get_assets_engine(), autocommit=False, autoflush=False)
    while True:
        db = fabrica()
        try:
            if _toca_hoy(db):
                db.rollback()
                r = ejecutar(db, USUARIO_RPA, "PROGRAMADA", simular=False)
                print(f"[activos-expuestos/cves-rpa] ejecución programada: {r['estado']} · {r['revisados']} revisados · "
                      f"{r['creados']} creados · {r['omitidos']} omitidos{' · ' + r['error'] if r['error'] else ''}")
        except EnCurso:
            pass
        except Exception as exc:  # noqa: BLE001
            print(f"[activos-expuestos/cves-rpa] error en la revisión programada: {exc.__class__.__name__}: {exc}")
        finally:
            db.close()
        # Si la ejecución falló (sin internet, sitio caído), se reintenta en el siguiente ciclo.
        time.sleep(15 * 60)


def iniciar_programacion() -> None:
    """Arranca el hilo diario una sola vez por proceso (se llama al iniciar la API)."""
    global _iniciado
    if not programacion()["activo"]:
        print("[activos-expuestos/cves-rpa] ejecución programada apagada (se enciende con AE_CVE_RPA_ACTIVO=true)")
        return
    with _hilo_lock:
        if _iniciado:
            return
        _iniciado = True
    print(f"[activos-expuestos/cves-rpa] programado todos los días desde las {programacion()['hora']}")
    threading.Thread(target=_ciclo, name="cves-rpa-gcve", daemon=True).start()


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
def _ejecucion_publica(r: dict) -> dict:
    return {k: r[k] for k in ("id", "origen", "usuario", "simulado", "estado", "desde", "hasta", "inicio", "fin",
                              "revisados", "coincidencias", "creados", "omitidos", "error") if k in r}


@router.get("/estado")
def estado(db: Session = Depends(get_assets_db)):
    """Programación, próxima ventana de búsqueda, últimas ejecuciones y productos vigilados."""
    try:
        conf = _config(db)
        ultimas = rows(db, f"""
            SELECT id, origen, usuario, simulado, estado, desde, hasta, inicio, fin, revisados, coincidencias,
                   creados, omitidos, error FROM {EJECUCIONES_TABLE} ORDER BY inicio DESC, id DESC LIMIT 20""")
        desde = proximo_desde(db)
        productos = []
        for p, alias in gcve.ALIAS.items():
            filas = _filas_inventario(db, p)
            equipos = {(f["equipo"] or "").strip().lower() for f, _ in auto.versiones_del_producto(filas, p)}
            c = conf.get(p, {})
            productos.append({"producto": p, "activo": c.get("activo", True), "alias": [a for a, _ in alias],
                              "alias_extra": c.get("alias_extra") or "", "equipos": len(equipos),
                              "actualizado_por": c.get("actualizado_por"), "actualizado_en": c.get("actualizado_en")})
    except SQLAlchemyError as exc:
        raise _db_error(exc)
    productos.sort(key=lambda x: (-x["equipos"], x["producto"].lower()))
    return {"programacion": {k: v for k, v in programacion().items() if k in ("activo", "hora")},
            "fuente": gcve.BASE, "proximo_desde": desde, "ultimas": ultimas, "productos": productos}


@router.post("/ejecutar")
def ejecutar_ahora(
    simular: bool = Query(default=True),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Busca ahora. simular=true (por defecto) solo muestra qué se crearía."""
    try:
        r = ejecutar(db, current.username, "MANUAL", simular=simular)
    except EnCurso:
        raise HTTPException(status_code=409, detail="Ya hay una búsqueda de CVEs en curso. Espere a que termine.")
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_error(exc)
    return r


@router.get("/ejecuciones/{ejecucion_id}")
def detalle_ejecucion(ejecucion_id: int, db: Session = Depends(get_assets_db)):
    try:
        r = rows(db, f"SELECT * FROM {EJECUCIONES_TABLE} WHERE id = :id", {"id": ejecucion_id})
    except SQLAlchemyError as exc:
        raise _db_error(exc)
    if not r:
        raise HTTPException(status_code=404, detail="Ejecución no encontrada")
    e = r[0]
    return {**_ejecucion_publica(e), "lista": e.get("detalle") or []}


@router.patch("/productos")
def configurar_producto(
    data: Any = Body(...),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Enciende o apaga un producto vigilado y/o le agrega nombres con que aparece en GCVE.
    Cuerpo: {"producto": "PHP", "activo": true, "alias_extra": "php-fpm, php engine"}."""
    if not isinstance(data, dict) or data.get("producto") not in gcve.ALIAS:
        raise HTTPException(status_code=422, detail="Producto no reconocido")
    cambios = {}
    if "activo" in data:
        if not isinstance(data["activo"], bool):
            raise HTTPException(status_code=422, detail="activo debe ser verdadero o falso")
        cambios["activo"] = data["activo"]
    if "alias_extra" in data:
        if data["alias_extra"] is not None and not isinstance(data["alias_extra"], str):
            raise HTTPException(status_code=422, detail="Valor inválido en alias_extra")
        cambios["alias_extra"] = ", ".join(_extra(data["alias_extra"]))[:1000] or None
    if not cambios:
        raise HTTPException(status_code=422, detail="Nada que cambiar")
    try:
        actual = _config(db).get(data["producto"], {})
        fila = {"producto": data["producto"], "activo": cambios.get("activo", actual.get("activo", True)),
                "alias_extra": cambios.get("alias_extra", actual.get("alias_extra")), "usuario": current.username}
        db.execute(text(f"""
            INSERT INTO {PRODUCTOS_TABLE} (producto, activo, alias_extra, actualizado_por, actualizado_en)
            VALUES (:producto, :activo, :alias_extra, :usuario, NOW())
            ON CONFLICT (producto) DO UPDATE SET activo = EXCLUDED.activo, alias_extra = EXCLUDED.alias_extra,
                actualizado_por = EXCLUDED.actualizado_por, actualizado_en = NOW()"""), fila)
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_error(exc)
    return {"producto": fila["producto"], "activo": fila["activo"], "alias_extra": fila["alias_extra"] or ""}
