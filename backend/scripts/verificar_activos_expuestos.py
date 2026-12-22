"""Prueba del módulo Activos expuestos en el propio servidor. NO DEJA CAMBIOS EN LA BASE.

1. Importa main.py igual que uvicorn y confirma que el módulo no quedó deshabilitado.
2. Revisa que las rutas /activos-expuestos/* estén registradas.
3. Ejecuta las consultas reales de los endpoints GET (inventario, tarjetas, historial).
4. Prueba alta, edición, eliminación y carga de archivo (con un equipo repetido) dentro de
   una transacción que se deshace al final: la tabla y el historial quedan igual que antes.
5. Si se indica un archivo (.xlsx o .csv), simula su carga: detecta hoja, delimitador,
   codificación, columnas y cuántos equipos entrarían o se omitirían, sin escribir.

Uso, desde backend/ con el entorno activado:
    python scripts/verificar_activos_expuestos.py
    python scripts/verificar_activos_expuestos.py /ruta/al/archivo.csv
Termina con código 0 si todo está bien y 1 si algo falla.
"""
import io
import sys
from contextlib import redirect_stdout
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

import os  # noqa: E402

# No iniciar recordatorios ni lectura de buzón durante la prueba.
os.environ["SOX_SCHEDULER_DISABLED"] = "true"

fallas = []


def ok(msg):
    print(f"  [OK]    {msg}")


def falla(msg):
    print(f"  [FALLA] {msg}")
    fallas.append(msg)


print("1) Carga de main.py")
salida = io.StringIO()
try:
    with redirect_stdout(salida):
        import main  # noqa: F401
except Exception as exc:  # noqa: BLE001
    falla(f"main.py no carga: {exc!r}")
    print(salida.getvalue())
    sys.exit(1)
if "[activos-expuestos] módulo deshabilitado" in salida.getvalue():
    falla("el módulo quedó deshabilitado:\n" + salida.getvalue())
else:
    ok("main.py carga y el módulo Activos expuestos está habilitado")

print("2) Rutas registradas")
esperadas = {
    ("GET", "/activos-expuestos/dashboard"),
    ("GET", "/activos-expuestos/dashboard/servidores"),
    ("GET", "/activos-expuestos/dashboard/graficos"),
    ("GET", "/activos-expuestos/inventario"),
    ("GET", "/activos-expuestos/inventario/equipos"),
    ("PATCH", "/activos-expuestos/inventario/equipos"),
    ("POST", "/activos-expuestos/inventario"),
    ("PATCH", "/activos-expuestos/inventario/{fila_id}"),
    ("DELETE", "/activos-expuestos/inventario/{fila_id}"),
    ("POST", "/activos-expuestos/cargas"),
    ("GET", "/activos-expuestos/historial"),
    ("GET", "/activos-expuestos/historial/detalle"),
    ("GET", "/activos-expuestos/historial/cves"),
    ("GET", "/activos-expuestos/historial/cves/detalle"),
    ("GET", "/activos-expuestos/cves"),
    ("POST", "/activos-expuestos/cves"),
    ("POST", "/activos-expuestos/cves/autocompletar"),
    ("POST", "/activos-expuestos/cves/correlacionar"),
    ("GET", "/activos-expuestos/cves/gcve/{codigo}"),
    ("GET", "/activos-expuestos/cves-rpa/estado"),
    ("POST", "/activos-expuestos/cves-rpa/ejecutar"),
    ("GET", "/activos-expuestos/cves-rpa/ejecuciones/{ejecucion_id}"),
    ("PATCH", "/activos-expuestos/cves-rpa/productos"),
    ("GET", "/activos-expuestos/cves/{cve_id}"),
    ("PATCH", "/activos-expuestos/cves/{cve_id}"),
    ("DELETE", "/activos-expuestos/cves/{cve_id}"),
    ("POST", "/activos-expuestos/cves/{cve_id}/comparar"),
    ("POST", "/activos-expuestos/cves/{cve_id}/estado"),
    ("POST", "/activos-expuestos/cves/{cve_id}/correlacion"),
    ("POST", "/activos-expuestos/cves/importar"),
}
registradas = {(m, r.path) for r in main.app.routes for m in getattr(r, "methods", set())}
for metodo, ruta in sorted(esperadas):
    (ok if (metodo, ruta) in registradas else falla)(f"{metodo} {ruta}")

print("3) Consultas reales (solo lectura)")
try:
    from database.assets_database import get_assets_db
    from routes.activos_expuestos import cargas, dashboard, historial, inventario

    db = next(get_assets_db())
except Exception as exc:  # noqa: BLE001
    falla(f"no se pudo abrir la conexión a PostgreSQL: {exc!r}")
    db = None

if db is not None:
    try:
        r = dashboard.resumen(db=db)
        ok(f"GET /dashboard -> {r['kpis']}")
    except Exception as exc:  # noqa: BLE001
        falla(f"GET /dashboard: {exc!r}")
    try:
        r = dashboard.servidores_y_dominios(q=None, equipo=None, db=db)
        ok(f"GET /dashboard/servidores -> {r['totales']}, {len(r['items'])} equipos")
    except Exception as exc:  # noqa: BLE001
        falla(f"GET /dashboard/servidores: {exc!r}")
    try:
        r = dashboard.graficos(db=db)
        cv = r["cves"]
        ok(f"GET /dashboard/graficos -> {len(r['aplicaciones_por_equipo'])} equipos, {len(r['tipos'])} tipos, "
           f"{len(r['fabricantes'])} fabricantes, {len(r['actividad'])} meses, "
           + (f"CVEs por estado {cv['por_estado']}" if cv else "sin tablas de CVEs"))
    except Exception as exc:  # noqa: BLE001
        falla(f"GET /dashboard/graficos: {exc!r}")
    try:
        sin = dict(q=None, equipo=None, tipo=None, waf=None, dominio=None, comentario=None, aplicacion=None, version=None)
        r = inventario.listar(**sin, page=1, page_size=5, db=db)
        ok(f"GET /inventario -> {r['total']} registros, primera página con {len(r['items'])}")
        ok(f"tarjetas -> {r['resumen']}")
        r = inventario.listar(**{**sin, "q": "a", "waf": "sin", "dominio": "con", "comentario": "sin"}, page=1, page_size=5, db=db)
        ok(f"GET /inventario?q=a&waf=sin&dominio=con&comentario=sin -> {r['total']} registros")
    except Exception as exc:  # noqa: BLE001
        falla(f"GET /inventario: {exc!r}")
    try:
        from sqlalchemy import text

        from services.activos_expuestos.repository import WAF_SQL

        vals = [r[0] for r in db.execute(text(
            f"SELECT {WAF_SQL} FROM (VALUES (1, 'N/A | N/A'), (2, '1.1.1.1 | N/A'), (3, NULL), (4, 'N/A'), (5, '10.0.0.1')) v(n, ip_waf) ORDER BY n"))]
        (ok if vals == [False, True, False, False, True] else falla)(f"regla de WAF por publicación -> {vals}")
        sin_eq = dict(q=None, waf=None, dominio=None, tipo=None, comentario=None)
        r = inventario.listar_equipos(**sin_eq, page=1, page_size=50, db=db)
        ok(f"GET /inventario/equipos -> {r['total']} equipos; dominios {r['resumen']['dominios']}")
        varios = [e["equipo"] for e in r["items"] if e["variantes"] > 1]
        (ok if not varios else falla)("cada equipo tiene un solo dominio/IPs en todas sus filas"
                                      if not varios else f"equipos con datos de red distintos entre filas: {varios}")
        r = inventario.listar_equipos(**{**sin_eq, "q": "php", "waf": "sin"}, page=1, page_size=50, db=db)
        ok(f"GET /inventario/equipos?q=php&waf=sin -> {r['total']} equipos")
    except Exception as exc:  # noqa: BLE001
        falla(f"GET /inventario/equipos: {exc!r}")
    try:
        filtros = dict(q=None, operacion=None, usuario=None, fecha_inicio=None, fecha_fin=None)
        r = historial.resumen_por_equipo(**filtros, page=1, page_size=5, db=db)
        ok(f"GET /historial -> {r['total']} equipos, {r['eventos']} movimientos")
        if r["items"]:
            d = historial.detalle_equipo(equipo=r["items"][0]["equipo"], **filtros, db=db)
            ok(f"GET /historial/detalle -> {len(d['items'])} movimientos de {r['items'][0]['equipo']}")
    except Exception as exc:  # noqa: BLE001
        falla(f"GET /historial (¿se ejecutó el SQL de aplicaciones_expuestas_historial?): {exc!r}")
    try:
        filtros = dict(q=None, evento=None, usuario=None, fecha_inicio=None, fecha_fin=None)
        r = historial.resumen_por_cve(**filtros, page=1, page_size=5, db=db)
        ok(f"GET /historial/cves -> {r['total']} CVEs, {r['eventos']} movimientos, {r['eliminados']} eliminado(s)")
        if r["items"]:
            d = historial.detalle_cve(cve_id=r["items"][0]["cve_id"], **filtros, db=db)
            ok(f"GET /historial/cves/detalle -> {len(d['items'])} movimientos de {r['items'][0]['id_origen']}")
        from sqlalchemy import text as _sql
        archivo = db.execute(_sql("SELECT to_regclass('expuestos_cve_auditoria_archivo') IS NOT NULL")).scalar()
        (ok if archivo else falla)("tabla expuestos_cve_auditoria_archivo creada (Eliminar CVE)" if archivo else
                                   "falta ejecutar sql/postgres/activos_expuestos_cves_eliminacion.sql (Eliminar CVE)")
    except Exception as exc:  # noqa: BLE001
        falla(f"GET /historial/cves: {exc!r}")
    try:
        from routes.activos_expuestos import cves as cves_routes

        sin_cve = dict(q=None, estado=None, criticidad=None, aplicabilidad=None, correlacion=None, producto=None, vista=None)
        columna = db.execute(cves_routes.text("SELECT COUNT(*) FROM information_schema.columns "
                                              "WHERE table_name = 'expuestos_cves' AND column_name = 'impacto'")).scalar()
        (ok if columna else falla)("columna impacto creada" if columna else
                                   "falta ejecutar sql/postgres/activos_expuestos_cves_impacto.sql (Impacto)")
        r = cves_routes.listar(**sin_cve, page=1, page_size=5, db=db)
        ok(f"GET /cves -> {r['total']} filas, por estado {r['estadisticas']['por_estado']}")
        r = cves_routes.listar(**{**sin_cve, "q": "php", "vista": "pendientes"}, page=1, page_size=5, db=db)
        ok(f"GET /cves?q=php&vista=pendientes -> {r['total']} filas")
        if r["items"]:
            d = cves_routes.detalle(cve_id=r["items"][0]["id"], db=db)
            ok(f"GET /cves/{{id}} -> {len(d['activos'])} activos, {len(d['fuentes'])} fuentes, {len(d['auditoria'])} eventos")
    except Exception as exc:  # noqa: BLE001
        falla(f"GET /cves (¿se ejecutó activos_expuestos_cves_schema.sql?): {exc!r}")
    try:
        from routes.activos_expuestos import cves_rpa

        e = cves_rpa.estado(db=db)
        vig = [p["producto"] for p in e["productos"] if p["activo"] and p["equipos"]]
        ok(f"GET /cves-rpa/estado -> programado {e['programacion']}, próxima búsqueda desde {e['proximo_desde']}, "
           f"{len(e['ultimas'])} ejecuciones, {len(vig)} productos vigilados con equipos ({', '.join(vig)})")
    except Exception as exc:  # noqa: BLE001
        falla(f"GET /cves-rpa/estado (¿se ejecutó activos_expuestos_cves_rpa.sql?): {exc!r}")
    finally:
        db.rollback()
        db.close()

print("4) Escrituras dentro de una transacción que se deshace (no deja cambios)")


class _Usuario:
    username = "verificacion_script"


class _Archivo:
    def __init__(self, nombre, contenido):
        self.filename = nombre
        self._contenido = contenido

    async def read(self, size=-1):
        return self._contenido


conn = trans = None
try:
    import asyncio

    from sqlalchemy import text
    from sqlalchemy.orm import Session

    from database.assets_database import get_assets_engine
    from routes.activos_expuestos import cargas, historial, inventario

    conn = get_assets_engine().connect()
    trans = conn.begin()
    # Los commit() de los endpoints solo cierran un savepoint; el rollback final lo deshace todo.
    tdb = Session(bind=conn, join_transaction_mode="create_savepoint")
    user = _Usuario()
    prueba = "zz-verificacion-script"

    creado = inventario.crear(data={"equipo": prueba, "aplicacion": "nginx", "version": "1.0"}, db=tdb, current=user)["item"]
    ok(f"POST /inventario -> fila {creado['id']} creada")
    r = inventario.actualizar(fila_id=creado["id"], data={"version": "2.0", "comentario": "prueba"}, db=tdb, current=user)
    (ok if r["actualizado"] and r["item"]["version"] == "2.0" else falla)(f"PATCH /inventario -> campos {r.get('campos')}")
    r = inventario.actualizar(fila_id=creado["id"], data={"version": "2.0"}, db=tdb, current=user)
    (ok if not r["actualizado"] else falla)("PATCH sin cambios no escribe historial")
    r = inventario.editar_equipo(data={"equipo_actual": prueba, "cambios": {
        "dominio": "zz1.example.com | zz2.example.com", "ip_waf": "1.1.1.1 | N/A"}}, db=tdb, current=user)
    (ok if r["actualizado"] and r["registros"] == 1 else falla)(f"PATCH /inventario/equipos -> campos {r.get('campos')}")
    r = inventario.listar_equipos(q=prueba, waf=None, dominio=None, tipo=None, comentario=None, page=1, page_size=5, db=tdb)
    pubs = r["items"][0]["publicaciones"] if r["items"] else []
    bien = [p["con_waf"] for p in pubs] == [True, False]
    (ok if bien else falla)(f"equipo de prueba: 2 dominios, solo el primero con WAF -> {[p['con_waf'] for p in pubs]}")

    # La carga compara por aplicación (equipo + aplicación + versión + ruta).
    csv = (f"Equipo;Aplicación;Versión;IP principal\n{prueba.upper()} ;apache;2.4;\n{prueba};NGINX;2.0;\n"
           "zz-verificacion-nuevo;openssl;3.0;10.0.0.1\nzz-verificacion-nuevo;curl;8.0;10.0.0.1\nzz-verificacion-nuevo;curl;8.0;10.0.0.1\n")
    r = asyncio.run(cargas.cargar_archivo(file=_Archivo("prueba.csv", csv.encode()), simular=True, db=tdb, current=user))
    bien = (r["equipos_nuevos"], r["equipos_ampliados"], r["filas_insertadas"], r["filas_omitidas"], r["filas_repetidas"]) == (1, 1, 3, 1, 1)
    (ok if bien else falla)(f"POST /cargas?simular -> equipos nuevos {r['equipos_nuevos']}, con apps nuevas {r['equipos_ampliados']}, "
                            f"filas {r['filas_insertadas']} nuevas / {r['filas_omitidas']} ya existen / {r['filas_repetidas']} repetidas (esperado 1, 1, 3/1/1)")
    r = asyncio.run(cargas.cargar_archivo(file=_Archivo("prueba.csv", csv.encode()), simular=False, db=tdb, current=user))
    (ok if r["filas_insertadas"] == 3 else falla)(f"POST /cargas -> {r['filas_insertadas']} filas ingresadas, {r['filas_omitidas']} omitidas")
    filtros = dict(q=None, equipo=prueba, tipo=None, waf=None, dominio=None, comentario=None, aplicacion=None, version=None)
    apache = inventario.listar(**{**filtros, "q": "apache"}, page=1, page_size=5, db=tdb)
    fila = (apache.get("items") or [{}])[0]
    (ok if fila.get("dominio") == "zz1.example.com | zz2.example.com" else falla)(
        f"la aplicación nueva de un equipo existente toma su dominio -> {fila.get('dominio')!r}")
    r = inventario.listar(**filtros, page=1, page_size=5, db=tdb)
    (ok if r["opciones"]["aplicacion"] == ["apache", "nginx"] else falla)(f"desplegable Aplicación del equipo -> {r['opciones']['aplicacion']}")
    r = inventario.listar(**{**filtros, "aplicacion": "NGINX"}, page=1, page_size=5, db=tdb)
    (ok if r["total"] == 1 and r["opciones"]["version"] == ["2.0"] else falla)(
        f"filtro Aplicación=nginx -> {r['total']} fila(s), versiones {r['opciones']['version']}")
    r = inventario.listar(**{**filtros, "version": "2.4"}, page=1, page_size=5, db=tdb)
    (ok if r["total"] == 1 and r["items"][0]["aplicacion"] == "apache" else falla)(f"filtro Versión=2.4 -> {r['total']} fila(s)")
    r = asyncio.run(cargas.cargar_archivo(file=_Archivo("prueba.csv", csv.encode()), simular=False, db=tdb, current=user))
    (ok if r["filas_insertadas"] == 0 and r["filas_omitidas"] == 5 else falla)(
        f"segunda carga del mismo archivo -> {r['filas_insertadas']} nuevas, {r['filas_omitidas']} omitidas (esperado 0 y 5)")

    inventario.eliminar(fila_id=creado["id"], db=tdb, current=user)
    ok("DELETE /inventario -> fila eliminada")
    d = historial.detalle_equipo(equipo=prueba, q=None, operacion=None, usuario=None, fecha_inicio=None, fecha_fin=None, db=tdb)
    ops = sorted(e["operacion"] for e in d["items"])
    esperado = ["CARGA", "CREACION", "EDICION", "EDICION", "EDICION", "EDICION", "ELIMINACION"]
    (ok if ops == esperado else falla)(f"historial del equipo de prueba -> {ops}")
    d = historial.detalle_equipo(equipo="zz-verificacion-nuevo", q=None, operacion="CARGA", usuario=None, fecha_inicio=None, fecha_fin=None, db=tdb)
    (ok if len(d["items"]) == 1 else falla)(f"historial de la carga -> {len(d['items'])} evento(s) CARGA (esperado 1)")

    # --- CVEs: importación, edición, verificación y correlación con el SQL real ---
    from routes.activos_expuestos import cves as cves_routes

    def _xlsx(hojas):
        """Excel mínimo en memoria (celdas de texto en línea)."""
        import zipfile as _zf
        from xml.sax.saxutils import escape as _esc

        def col(i):
            letters = ""
            i += 1
            while i:
                i, rem = divmod(i - 1, 26)
                letters = chr(65 + rem) + letters
            return letters

        buf = io.BytesIO()
        with _zf.ZipFile(buf, "w") as z:
            rels, sheets = [], []
            for n, (name, filas) in enumerate(hojas.items(), start=1):
                xml_rows = "".join(
                    f'<row r="{r}">' + "".join(
                        f'<c r="{col(c)}{r}" t="inlineStr"><is><t>{_esc(str(v))}</t></is></c>'
                        for c, v in enumerate(fila) if v is not None) + "</row>"
                    for r, fila in enumerate(filas, start=1))
                z.writestr(f"xl/worksheets/sheet{n}.xml",
                           '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                           f"<sheetData>{xml_rows}</sheetData></worksheet>")
                rels.append(f'<Relationship Id="r{n}" Target="worksheets/sheet{n}.xml" '
                            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"/>')
                sheets.append(f'<sheet name="{name}" sheetId="{n}" r:id="r{n}"/>')
            z.writestr("xl/workbook.xml",
                       '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                       'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                       f"<sheets>{''.join(sheets)}</sheets></workbook>")
            z.writestr("xl/_rels/workbook.xml.rels",
                       '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                       f"{''.join(rels)}</Relationships>")
        return buf.getvalue()

    libro = _xlsx({
        "CVEs Portal": [
            ["CVE", "SERVICIO AFECTADO", "TRAMA DE VERSIÓN AFECTADA", "VERSIONES AFECTADAS", "VERSIÓN CORREGIDA",
             "ACCIÓN PREVENTIVA", "REMEDIACIÓN DEFINITIVA", "ESTADO", "OBSERVACIÓN"],
            ["CVE-2099-99001", "Servicio de prueba", "X 1.0–1.9", "X 1.2 observada", "X 2.0", "WAF preventivo",
             "Actualizar X", "Mitigado temporalmente", "X 1.2 · validar\nzz-verificacion-host;10.0.0.1"],
            ["Alerta sin CVE", "Servicio de prueba 2", None, None, None, None, None, None, None],
        ],
        "Correlación CVE": [
            ["ID ORIGEN", "REVISIÓN", "PRODUCTO VALIDADO", "FUENTE PÚBLICA", "FECHA REVISIÓN"],
            ["ZZ-VERIF-1", "VALIDAR APLICABILIDAD", "Producto X", "https://example.org/advisory", "2026-12-09"],
            ["ZZ-VERIF-2", "Sin CVE", None, None, None],
        ],
    })
    r = asyncio.run(cves_routes.importar(file=_Archivo("verif.xlsx", libro), simular=True, db=tdb, current=user))
    (ok if r["nuevos"] == 2 else falla)(f"POST /cves/importar?simular -> {r['nuevos']} nuevas (esperado 2)")
    r = asyncio.run(cves_routes.importar(file=_Archivo("verif.xlsx", libro), simular=False, db=tdb, current=user))
    (ok if r["nuevos"] == 2 else falla)(f"POST /cves/importar -> {r['nuevos']} filas importadas")
    r = asyncio.run(cves_routes.importar(file=_Archivo("verif.xlsx", libro), simular=False, db=tdb, current=user))
    (ok if r["nuevos"] == 0 and r["omitidos"] == 2 else falla)("reimportar el mismo Excel -> 0 nuevas")
    # El semáforo de 4 estados necesita la restricción nueva (activos_expuestos_cves_estados.sql).
    chk = tdb.execute(text(
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'expuestos_cves_estado_chk'")).scalar()
    (ok if chk and "EN_VALIDACION" in chk else falla)(
        "restricción de estado con los 4 estados" if chk and "EN_VALIDACION" in chk
        else "falta ejecutar backend/sql/postgres/activos_expuestos_cves_estados.sql")
    sin_cve = dict(q="zz-verif", estado=None, criticidad=None, aplicabilidad=None, correlacion=None, producto=None, vista=None)
    lista = cves_routes.listar(**sin_cve, page=1, page_size=10, db=tdb)
    (ok if lista["total"] == 2 else falla)(f"GET /cves?q=zz-verif -> {lista['total']} filas")
    fila = next(i for i in lista["items"] if i["id_origen"] == "ZZ-VERIF-1")
    (ok if fila["estado"] == "MITIGADO_TEMPORAL" else falla)(f"estado importado -> {fila['estado']} (esperado MITIGADO_TEMPORAL, del registro original)")
    d = cves_routes.detalle(cve_id=fila["id"], db=tdb)
    (ok if len(d["activos"]) == 1 and len(d["fuentes"]) == 1 else falla)("detalle con 1 activo y 1 fuente")
    r = cves_routes.editar(cve_id=fila["id"], data={"observacion": "prueba", "version": d["item"]["actualizado_en"].isoformat()}, db=tdb, current=user)
    (ok if r["actualizado"] else falla)("PATCH /cves/{id} con control de versión")
    r = cves_routes.cambiar_estado(cve_id=fila["id"], data={"estado": "MITIGADO", "comentario": "prueba-script", "evidencia": "prueba-script"}, db=tdb, current=user)
    (ok if r["item"]["estado"] == "MITIGADO" else falla)(f"POST /cves/{{id}}/estado -> {r['item']['estado']}")
    r = cves_routes.revisar_correlacion(cve_id=fila["id"], data={"correlacion_estado": "CONFIRMADA", "aplicabilidad": "APLICABLE", "motivo": "prueba-script"}, db=tdb, current=user)
    (ok if r["item"]["correlacion_estado"] == "CONFIRMADA" else falla)("revisar correlación")
    d = cves_routes.detalle(cve_id=fila["id"], db=tdb)
    eventos = sorted(a["evento"] for a in d["auditoria"])
    esperados = sorted(["IMPORTACION", "EDICION", "ESTADO_MANUAL", "CORRELACION"])
    (ok if all(e in eventos for e in esperados) else falla)(
        f"auditoría del CVE de prueba -> {len(eventos)} eventos ({', '.join(eventos)})")
    (ok if all("equipo_inventario" in a for a in d["activos"]) else falla)("detalle: activos con equipo del inventario (por nombre o IP)")
    esperado = cves_routes._formato_id(cves_routes._ultimo_id(tdb) + 1)
    r = cves_routes.crear(data={"cve_codigo": "CVE-2099-99002", "servicio_afectado": "Servicio de prueba 3",
                                "criticidad": "Crítica", "cvss": "9.1", "fuente_url": "https://example.org/aviso",
                                "autocompletado": {"origen": {"producto_validado": "página"}}}, db=tdb, current=user)
    (ok if r["item"]["estado"] == "PENDIENTE" and r["item"]["id_origen"] == esperado else falla)(
        f"POST /cves -> alta manual con ID automático {r['item']['id_origen']} (esperado {esperado})")
    d = cves_routes.detalle(cve_id=r["item"]["id"], db=tdb)
    (ok if [f["url"] for f in d.get("fuentes", [])] == ["https://example.org/aviso"] else falla)("alta manual guarda la URL como fuente")
    r = cves_routes.crear(data={"cve_codigo": "CVE-2099-99003", "servicio_afectado": "Servicio de prueba PHP",
                                "producto_validado": "PHP", "trama_version_afectada": "PHP 8.2.0–8.2.34"}, db=tdb, current=user)
    c = r["correlacion"]
    d = cves_routes.detalle(cve_id=r["item"]["id"], db=tdb)
    auto_act = [a for a in d["activos"] if a["fuente_deteccion"] == "Inventario (automático)"]
    (ok if len(auto_act) == c["equipos"] and r["item"]["activos"] == c["equipos"] else falla)(
        f"alta con producto PHP -> correlacionado con {c['equipos']} equipo(s) del inventario "
        f"({c['en_rango']} en rango, {c['por_validar']} por validar)")
    # Al revés: un equipo nuevo en el inventario con PHP 8.2.10 se vincula solo al CVE de PHP.
    php_id = r["item"]["id"]
    def _auto(equipo):
        return [a for a in cves_routes.detalle(cve_id=php_id, db=tdb)["activos"]
                if a["equipo"] == equipo and a["fuente_deteccion"] == "Inventario (automático)"]
    fila_php = inventario.crear(data={"equipo": "ZZ-VERIF-PHP", "aplicacion": "php", "version": "8.2.10"},
                                db=tdb, current=user)
    (ok if [a["confianza"] for a in _auto("ZZ-VERIF-PHP")] == ["EN_RANGO"] else falla)(
        "alta en el inventario se correlaciona sola con el CVE -> " + ", ".join(
            f"{k}: {(fila_php.get('correlacion') or {}).get(k)}" for k in ("cves", "nuevos", "en_rango", "por_validar", "error")
            if k in (fila_php.get("correlacion") or {})))
    inventario.actualizar(fila_id=fila_php["item"]["id"], data={"version": "8.2.99"}, db=tdb, current=user)
    (ok if [a["confianza"] for a in _auto("ZZ-VERIF-PHP")] == ["POR_VALIDAR"] else falla)("edición de versión recalcula (pasa a Por validar)")
    inventario.eliminar(fila_id=fila_php["item"]["id"], db=tdb, current=user)
    (ok if not _auto("ZZ-VERIF-PHP") else falla)("eliminar la aplicación retira el vínculo automático")
    # Botón «Correlacionar con el inventario»: solo la vista previa (no guarda).
    v = cves_routes.correlacionar_todo(simular=True, db=tdb, current=user)
    (ok if "nuevos" in v and "sin_producto" in v else falla)(
        f"vista previa de «Correlacionar con el inventario» -> {v['cves_revisados']} CVEs revisados, "
        f"{v['nuevos']} vínculo(s) por agregar en {v['cves_con_cambios']} CVE(s), {len(v['sin_producto'])} sin producto reconocible")
    # RPA GCVE: búsqueda en vista previa contra db.gcve.eu (comprueba la salida a internet; no crea CVEs).
    from routes.activos_expuestos import cves_rpa
    v = cves_rpa.ejecutar(tdb, "verificacion_script", "MANUAL", simular=True)
    (ok if v["estado"] == "OK" else falla)(
        f"RPA GCVE vista previa -> {v['revisados']} CVEs publicados leídos desde {v['desde']}, {v['coincidencias']} coinciden con el inventario"
        if v["estado"] == "OK" else f"RPA GCVE: {v['error']} (el servidor necesita salida a internet hacia db.gcve.eu)")
    previo = cves_routes._ultimo_id(tdb)
    r = cves_routes.crear(data={"nombre_alerta": "Prueba 4", "servicio_afectado": "Servicio 4"}, db=tdb, current=user)
    (ok if cves_routes._numero_id(r["item"]["id_origen"]) == previo + 1 else falla)(
        f"el siguiente alta toma el ID siguiente -> {r['item']['id_origen']} (el último era {cves_routes._formato_id(previo)})")
    tdb.close()
except Exception as exc:  # noqa: BLE001
    falla(f"escrituras de prueba: {exc!r}")
finally:
    if trans is not None:
        trans.rollback()
    if conn is not None:
        conn.close()
    print("  (transacción de prueba deshecha: no quedó nada guardado)")

print("5) Lectura de archivos (simulación, no escribe)")
try:
    from services.activos_expuestos.archivo_reader import leer_archivo

    muestras = {
        "punto y coma": "Equipo;Aplicación;Versión\nsrv1;nginx;1.20\n",
        "coma": "Equipo,Aplicación,Versión\nsrv1,nginx,1.20\n",
        "tabulador": "Equipo\tAplicación\tVersión\nsrv1\tnginx\t1.20\n",
        "barra": "Equipo|Aplicación|Versión\nsrv1|nginx|1.20\n",
    }
    for nombre, contenido in muestras.items():
        r = leer_archivo("muestra.csv", contenido.encode("utf-8"))
        bien = r["resumen"]["filas"] == 1 and r["registros"][0]["aplicacion"] == "nginx"
        (ok if bien else falla)(f"CSV con {nombre}: detectado {r['resumen']['delimitador']}")
except Exception as exc:  # noqa: BLE001
    falla(f"lector de archivos: {exc!r}")

if len(sys.argv) > 1:
    ruta = Path(sys.argv[1])
    try:
        r = leer_archivo(ruta.name, ruta.read_bytes())
        ok(f"{ruta.name}: {r['resumen']}")
        if r["registros"]:
            ok(f"primera fila: {r['registros'][0]}")
    except Exception as exc:  # noqa: BLE001
        falla(f"{ruta.name}: {exc}")

print()
if fallas:
    print(f"RESULTADO: {len(fallas)} falla(s). No reinicies uvicorn hasta corregirlas.")
    sys.exit(1)
print("RESULTADO: todo correcto. Ya puedes reiniciar uvicorn.")
