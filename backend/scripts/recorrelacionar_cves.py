"""Pone al día los CVEs ya registrados: lee su aviso en GCVE y los compara otra vez con el inventario.

Hace con todos lo mismo que el botón «Volver a comparar» del detalle de un CVE.

No toca los equipos que vinieron del Excel de seguimiento ni los ya revisados.
Uso, desde backend/ con el entorno activado:
    python scripts/recorrelacionar_cves.py             solo muestra qué cambiaría
    python scripts/recorrelacionar_cves.py --aplicar   guarda
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from database.assets_database import get_assets_db  # noqa: E402
from services.activos_expuestos.cve_actualizar import actualizar  # noqa: E402
from services.activos_expuestos.cves import TABLE  # noqa: E402
from services.activos_expuestos.repository import rows  # noqa: E402

aplicar = "--aplicar" in sys.argv[1:]
gen = get_assets_db()
db = next(gen)
try:
    con_cambios = 0
    for cve in rows(db, f"SELECT * FROM {TABLE} ORDER BY id"):
        r = actualizar(db, dict(cve), "script_recorrelacion")
        if r["aviso"]:
            print(f"  {cve['id_origen']}: {r['aviso']}")
        d = next(iter(r["correlacion"]["detalle"]), None)
        if r["campos"] or (d and (d["nuevos"] or d["actualizados"] or d["retirados"])):
            con_cambios += 1
            if r["campos"]:
                print(f"  {cve['id_origen']}: versiones actualizadas desde GCVE")
        if d and (d["nuevos"] or d["actualizados"] or d["retirados"]):
            print(f"  {d['id_origen']} {d['cve']} ({d['producto']}): {d['nuevos']} nuevo(s), "
                  f"{d['actualizados']} actualizado(s), {d['retirados']} retirado(s)")
    if aplicar:
        db.commit()
    else:
        db.rollback()
    print(f"{'GUARDADO' if aplicar else 'SIMULACIÓN (no se guardó nada; use --aplicar)'}: {con_cambios} CVE(s) con cambios")
except Exception:
    db.rollback()
    raise
finally:
    gen.close()
