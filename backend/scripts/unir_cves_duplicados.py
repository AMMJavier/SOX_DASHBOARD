"""Junta los CVEs repetidos (mismo número) que ya están en la plataforma: queda el más antiguo.

No se pierde nada: los datos que le falten se toman de los repetidos, se conservan los equipos y las
fuentes de todos, y cada repetido queda completo en Historial de cambios > CVEs.
Uso, desde backend/ con el entorno activado:
    python scripts/unir_cves_duplicados.py             solo muestra qué haría
    python scripts/unir_cves_duplicados.py --aplicar   guarda
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402

from database.assets_database import get_assets_db  # noqa: E402
from services.activos_expuestos.cve_sincronizar import codigos_duplicados, unir_registrados  # noqa: E402
from services.activos_expuestos.cves import TABLE  # noqa: E402

aplicar = "--aplicar" in sys.argv[1:]
gen = get_assets_db()
db = next(gen)
try:
    db.execute(text(f"LOCK TABLE {TABLE} IN SHARE ROW EXCLUSIVE MODE"))
    codigos = codigos_duplicados(db)
    for cve in codigos:
        r = unir_registrados(db, cve, "script_unir_duplicados")
        print(f"  {cve}: queda {r['queda']} (estado {r['estado']}) y se le unen {', '.join(r['unidos'])}"
              + (f"; cambia: {', '.join(r['cambios'])}" if r["cambios"] else ""))
    if aplicar:
        db.commit()
    else:
        db.rollback()
    print(f"{'GUARDADO' if aplicar else 'SIMULACIÓN (no se guardó nada; use --aplicar)'}: {len(codigos)} CVE(s) repetido(s)")
except Exception:
    db.rollback()
    raise
finally:
    gen.close()
