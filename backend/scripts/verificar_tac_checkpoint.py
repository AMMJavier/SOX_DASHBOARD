"""Prueba del módulo Casos TAC Checkpoint en el propio servidor. NO DEJA CAMBIOS.

1. Importa main.py igual que uvicorn y confirma que el módulo no quedó deshabilitado.
2. Revisa que las rutas /tac-checkpoint/* estén registradas.
3. Ejecuta las consultas reales del dashboard, la matriz y el historial.
4. Prueba alta, edición (cierre y reapertura), evidencia (.msg), duplicado y eliminación
   dentro de una transacción que se deshace al final. Las evidencias de prueba se
   escriben en una carpeta temporal que se borra: la carpeta real no se toca.
   También prueba la carga de la matriz de seguimiento (CSV): vista previa, alta,
   actualización solo de lo que cambió y una segunda carga sin cambios.
5. Indica dónde se guardarán las evidencias reales y si hay permisos.

Uso, desde backend/ con el entorno activado:
    python scripts/verificar_tac_checkpoint.py
Termina con código 0 si todo está bien y 1 si algo falla.
"""
import io
import os
import shutil
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.chdir(BACKEND)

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
if "[tac-checkpoint] módulo deshabilitado" in salida.getvalue():
    falla("el módulo quedó deshabilitado:\n" + salida.getvalue())
else:
    ok("main.py carga y el módulo Casos TAC Checkpoint está habilitado")

print("2) Rutas registradas")
esperadas = {
    ("GET", "/tac-checkpoint/dashboard"),
    ("GET", "/tac-checkpoint/casos"),
    ("POST", "/tac-checkpoint/casos"),
    ("GET", "/tac-checkpoint/casos/{caso_id}"),
    ("PATCH", "/tac-checkpoint/casos/{caso_id}"),
    ("DELETE", "/tac-checkpoint/casos/{caso_id}"),
    ("POST", "/tac-checkpoint/casos/{caso_id}/evidencias"),
    ("GET", "/tac-checkpoint/evidencias/{evidencia_id}/descargar"),
    ("DELETE", "/tac-checkpoint/evidencias/{evidencia_id}"),
    ("GET", "/tac-checkpoint/historial"),
    ("GET", "/tac-checkpoint/historial/requerimientos"),
    ("POST", "/tac-checkpoint/cargas"),
    ("GET", "/tac-checkpoint/cargas"),
}
registradas = {(m, r.path) for r in main.app.routes for m in getattr(r, "methods", set())}
for metodo, ruta in sorted(esperadas):
    (ok if (metodo, ruta) in registradas else falla)(f"{metodo} {ruta}")

print("3) Consultas de lectura")
from fastapi import HTTPException  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402
from starlette.datastructures import UploadFile  # noqa: E402

from database.assets_database import get_assets_engine  # noqa: E402
from routes.tac_checkpoint import casos, dashboard, evidencias, historial  # noqa: E402
from services.tac_checkpoint import importacion  # noqa: E402

conn = get_assets_engine().connect()
trans = conn.begin()
# Los commit() de los endpoints solo cierran un savepoint; el rollback final lo deshace todo.
db = Session(bind=conn, join_transaction_mode="create_savepoint")
Q = dict(q=None, estado=None, solicitante=None, desde=None, hasta=None, evidencia=None, severidad=None,
         entidad=None,
         orden="ingreso_desc", page=1, page_size=25)
try:
    d = dashboard.resumen(entidad=None, db=db)
    ok(f"dashboard: {d['kpis']['total']} casos, {d['kpis']['abiertos']} abiertos, "
       f"{d['kpis']['cerrados']} cerrados, {len(d['por_mes'])} meses")
    por_ent = {e["entidad"]: e["total"] for e in d["por_entidad"]}
    d_cp = dashboard.resumen(entidad="CHECK_POINT", db=db)
    d_eb = dashboard.resumen(entidad="EBTEL", db=db)
    (ok if d_cp["kpis"]["total"] + d_eb["kpis"]["total"] == d["kpis"]["total"] else falla)(
        f"dashboard por entidad: Check Point {d_cp['kpis']['total']}, Ebtel {d_eb['kpis']['total']} ({por_ent})")
    lista = casos.listar(**Q, db=db)
    ok(f"matriz: {lista['total']} casos")
    h = historial.historial(q=None, operacion=None, caso_id=None, grupo=None, page=1, page_size=10, db=db)
    ok(f"historial: {h['total']} eventos")
    hg = historial.historial_por_requerimiento(q=None, operacion=None, page=1, page_size=10, db=db)
    ok(f"historial agrupado: {hg['total']} requerimientos")
except HTTPException as exc:
    falla(f"consulta: {exc.detail}")
except Exception as exc:  # noqa: BLE001
    falla(f"consulta: {exc!r}")

print("4) Alta, edición, evidencia y eliminación (se deshacen)")
tmp = tempfile.mkdtemp(prefix="tac_verificar_")
evid_real = os.environ.get("TAC_CHECKPOINT_EVIDENCE_DIR")
os.environ["TAC_CHECKPOINT_EVIDENCE_DIR"] = tmp
user = SimpleNamespace(username="verificador", rol="administrador")
REQ = "PRUEBA-VERIFICAR-TAC-0001"
try:
    nuevo = casos.crear(data={"numero_requerimiento": REQ, "descripcion": "Caso de prueba",
                              "fecha_ingreso": "2026-01-05", "solicitante": "Verificador",
                              "comentario": "creado por verificar_tac_checkpoint.py"}, db=db, current=user)
    (ok if nuevo["estado"] == "SIN_ATENDER" and nuevo["sla_dias"] > 0 else falla)(
        f"alta: estado {nuevo['estado']}, SLA {nuevo['sla_dias']} días")
    try:
        casos.crear(data={"numero_requerimiento": REQ.lower(), "fecha_ingreso": "2026-01-05"}, db=db, current=user)
        falla("el requerimiento duplicado entró")
    except HTTPException as exc:
        (ok if exc.status_code == 409 else falla)(f"duplicado rechazado ({exc.status_code})")
    (ok if nuevo["entidad"] == "CHECK_POINT" else falla)(f"entidad por defecto: {nuevo['entidad']}")
    ebtel = casos.crear(data={"entidad": "EBTEL", "numero_requerimiento": REQ, "fecha_ingreso": "2026-01-05"},
                        db=db, current=user)
    (ok if ebtel["entidad"] == "EBTEL" else falla)("el mismo número entra como caso de Ebtel")
    solo_eb = casos.listar(**{**Q, "q": REQ, "entidad": "EBTEL"}, db=db)
    (ok if solo_eb["total"] == 1 and solo_eb["items"][0]["id"] == ebtel["id"] else falla)(
        f"filtro por entidad: {solo_eb['total']} caso(s) de Ebtel")
    casos.eliminar(ebtel["id"], db=db, current=user)
    cerrado = casos.editar(nuevo["id"], data={"estado": "CERRADO", "fecha_finalizacion": "2026-01-15"}, db=db, current=user)
    (ok if cerrado["estado"] == "CERRADO" and cerrado["sla_dias"] == 10 else falla)(
        f"cierre: estado {cerrado['estado']}, SLA {cerrado['sla_dias']} días (esperado 10)")
    reabierto = casos.editar(nuevo["id"], data={"estado": "EN_ATENCION"}, db=db, current=user)
    (ok if reabierto["fecha_finalizacion"] is None else falla)("reapertura borra la fecha de finalización")

    subida = evidencias.subir(nuevo["id"], archivos=[UploadFile(io.BytesIO(b"correo de prueba"), filename="respuesta TAC.msg")],
                              descripcion="prueba", db=db, current=user)
    ev_id = subida["subidos"][0]["id"]
    ok(f"evidencia .msg guardada (id {ev_id})")
    try:
        evidencias.subir(nuevo["id"], archivos=[UploadFile(io.BytesIO(b"x"), filename="malo.exe")],
                         descripcion=None, db=db, current=user)
        falla("se aceptó un .exe")
    except HTTPException as exc:
        (ok if exc.status_code == 415 else falla)(f".exe rechazado ({exc.status_code})")
    resp = evidencias.descargar(ev_id, db=db)
    (ok if Path(resp.path).is_file() else falla)("descarga de evidencia")
    det = casos.detalle(nuevo["id"], db=db)
    (ok if len(det["archivos"]) == 1 and det["evidencias"] == 1 else falla)("detalle con 1 evidencia")
    ops = [x["operacion"] for x in historial.historial(q=None, operacion=None, caso_id=nuevo["id"], grupo=None, page=1,
                                                        page_size=50, db=db)["items"]]
    (ok if {"CREACION", "EDICION", "EVIDENCIA_CARGA"} <= set(ops) else falla)(f"historial del caso: {sorted(set(ops))}")
    grupos = historial.historial_por_requerimiento(q=REQ, operacion=None, page=1, page_size=10, db=db)["items"]
    fila = grupos[0] if len(grupos) == 1 else {}
    (ok if fila.get("caso_id") == nuevo["id"] and fila.get("total_cambios") == len(ops) else falla)(
        f"historial agrupado: 1 renglón con {fila.get('total_cambios')} cambios (esperado {len(ops)})")
    det_g = historial.historial(q=None, operacion=None, caso_id=None, grupo=fila.get("grupo", 0), page=1,
                                page_size=50, db=db)
    (ok if det_g["total"] == len(ops) else falla)(f"desplegable del requerimiento: {det_g['total']} cambios")
    # Carga de archivo: actualiza el caso de prueba y crea otro.
    REQ2 = "PRUEBA-VERIFICAR-TAC-0002"
    csv_prueba = ("N.º caso;Subject;Fecha apertura;Severidad;Estado;Fecha primera respuesta;Días abierto\n"
                  f"{REQ};Asunto de prueba;05/01/2026 09:00;Alta;Pendiente Check Point;05/01/2026 12:00;9\n"
                  f"{REQ2};Otro caso;06/01/2026;Baja;Pendiente Check Point;;\n").encode("utf-8")
    previa_eb = importacion.analizar(db, "prueba.csv", csv_prueba, "EBTEL")
    (ok if {it["accion"] for it in previa_eb["items"]} == {"CREAR"} else falla)(
        "la misma carga elegida como Ebtel crea casos nuevos (no toca los de Check Point)")
    previa = importacion.analizar(db, "prueba.csv", csv_prueba)
    acciones = {it["numero_requerimiento"].upper(): it["accion"] for it in previa["items"]}
    (ok if acciones.get(REQ) == "ACTUALIZAR" and acciones.get(REQ2) == "CREAR" else falla)(
        f"vista previa de la carga: {acciones}")
    aplicado = importacion.aplicar(db, "prueba.csv", csv_prueba, "verificador")["resumen"]
    (ok if aplicado["crear"] == 1 and aplicado["actualizar"] == 1 and aplicado["errores"] == 0 else falla)(
        f"carga aplicada: {aplicado['crear']} nuevo(s), {aplicado['actualizar']} actualizado(s), {aplicado['campos']} campo(s)")
    tras = casos.detalle(nuevo["id"], db=db)
    (ok if tras["severidad"] == "ALTA" and float(tras["tiempo_primera_respuesta_h"] or 0) == 3.0
     and tras["estado"] == "EN_ATENCION" else falla)(
        f"caso actualizado por la carga: severidad {tras['severidad']}, primera respuesta "
        f"{tras['tiempo_primera_respuesta_h']} h, estado {tras['estado']}")
    repetida = importacion.analizar(db, "prueba.csv", csv_prueba)
    (ok if repetida["resumen"]["sin_cambios"] == 2 and repetida["ya_cargado"] else falla)(
        "segunda carga del mismo archivo: sin cambios y avisa que ya se cargó")
    casos.eliminar(nuevo["id"], db=db, current=user)
    (ok if not Path(resp.path).exists() else falla)("eliminar caso borra sus evidencias")
except HTTPException as exc:
    falla(f"prueba de escritura: {exc.status_code} {exc.detail}")
except Exception as exc:  # noqa: BLE001
    falla(f"prueba de escritura: {exc!r}")
finally:
    db.close()
    trans.rollback()
    conn.close()
    shutil.rmtree(tmp, ignore_errors=True)
    if evid_real is None:
        os.environ.pop("TAC_CHECKPOINT_EVIDENCE_DIR", None)
    else:
        os.environ["TAC_CHECKPOINT_EVIDENCE_DIR"] = evid_real
    ok("transacción deshecha; la base queda igual que antes")

print("5) Carpeta real de evidencias")
from services.tac_checkpoint import evidencias as storage  # noqa: E402

try:
    ok(f"las evidencias se guardarán en {storage.storage_root()} (máx. {storage.MAX_MB} MB por archivo)")
except storage.EvidenciaError as exc:
    falla(exc.detail)

print()
if fallas:
    print(f"RESULTADO: {len(fallas)} falla(s)")
    sys.exit(1)
print("RESULTADO: todo OK")
