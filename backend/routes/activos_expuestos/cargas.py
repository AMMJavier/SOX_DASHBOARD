from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import column, insert, table, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from auth.dependencies import get_current_user
from database.assets_database import get_assets_db
from models import Usuario
from services.activos_expuestos.archivo_reader import TABLE_COLUMNS, ArchivoError, leer_archivo
from services.activos_expuestos.repository import TABLE, equipo_key, log_events, rows

from .common import db_error

router = APIRouter()

MAX_BYTES = 50 * 1024 * 1024
_CHUNK = 2000
_LISTA_MAX = 200  # equipos que se devuelven en el resumen (el conteo siempre es completo)
_tabla = table(TABLE, *[column(c) for c in TABLE_COLUMNS])


@router.post("/cargas")
async def cargar_archivo(
    file: UploadFile = File(...),
    simular: bool = Query(default=False, description="Solo lee y resume el archivo, sin escribir en la base"),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Agrega un .xlsx o .csv a aplicaciones_expuestas_activos. Se puede cargar n veces.

    - CSV: el delimitador ( , ; tabulador | ) y la codificación se detectan solos.
    - Un equipo que ya existe en la tabla se omite completo (no se sobrescribe ni se duplica).
    - Los equipos nuevos entran con todas sus filas y quedan en el historial como CARGA.
    - Todo ocurre en una sola transacción: si algo falla, la tabla queda como estaba."""
    content = await file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="El archivo supera 50 MB")
    try:
        data = leer_archivo(file.filename, content)
    except ArchivoError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    registros = [{c: r.get(c) for c in TABLE_COLUMNS} for r in data["registros"]]
    try:
        if not simular:
            # Evita que dos cargas simultáneas ingresen el mismo equipo nuevo.
            db.execute(text(f"LOCK TABLE {TABLE} IN SHARE ROW EXCLUSIVE MODE"))
        existentes = {r["e"] for r in rows(db, f"SELECT DISTINCT LOWER(TRIM(equipo)) AS e FROM {TABLE}")}
        nuevos, omitidos = {}, {}  # clave -> [nombre mostrado, filas]
        a_insertar = []
        for r in registros:
            key = equipo_key(r["equipo"])
            destino = omitidos if key in existentes else nuevos
            destino.setdefault(key, [r["equipo"].strip(), 0])[1] += 1
            if key not in existentes:
                a_insertar.append(r)

        resumen = {
            **data["resumen"],
            "archivo": file.filename,
            "simulado": simular,
            "equipos_nuevos": len(nuevos),
            "equipos_omitidos": len(omitidos),
            "filas_insertadas": len(a_insertar),
            "filas_omitidas": len(registros) - len(a_insertar),
            "lista_nuevos": [{"equipo": n, "filas": c} for n, c in sorted(nuevos.values(), key=lambda x: x[0].lower())][:_LISTA_MAX],
            "lista_omitidos": [{"equipo": n, "filas": c} for n, c in sorted(omitidos.values(), key=lambda x: x[0].lower())][:_LISTA_MAX],
        }
        if simular:
            db.rollback()
            return resumen

        for i in range(0, len(a_insertar), _CHUNK):
            db.execute(insert(_tabla), a_insertar[i:i + _CHUNK])
        log_events(db, ({
            "usuario": current.username, "operacion": "CARGA", "origen": file.filename,
            "equipo": nombre, "campo": "carga_archivo",
            "valor_nuevo": f"{filas} aplicación(es) cargada(s)",
        } for nombre, filas in nuevos.values()))
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise db_error(exc)
    return resumen
