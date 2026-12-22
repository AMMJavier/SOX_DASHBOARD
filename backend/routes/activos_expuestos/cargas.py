from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import column, insert, table, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from auth.dependencies import get_current_user
from database.assets_database import get_assets_db
from models import Usuario
from services.activos_expuestos.archivo_reader import TABLE_COLUMNS, ArchivoError, leer_archivo
from services.activos_expuestos.repository import TABLE, equipo_key, log_events, rows

from services.activos_expuestos.correlacion import correlacionar_seguro

from .common import db_error

router = APIRouter()

MAX_BYTES = 50 * 1024 * 1024
_CHUNK = 2000
_LISTA_MAX = 200  # equipos que se devuelven en el resumen (el conteo siempre es completo)
_tabla = table(TABLE, *[column(c) for c in TABLE_COLUMNS])
RED_FIELDS = ("equipo", "dominio", "ip_waf", "ip_publica", "ip_principal")


def _norm(value) -> str:
    return " ".join(str(value or "").split()).lower()


def app_key(r: dict) -> tuple:
    """Identifica una aplicación instalada: equipo + aplicación + versión + ruta."""
    return (equipo_key(r.get("equipo")), _norm(r.get("aplicacion")), _norm(r.get("version")), _norm(r.get("ruta")))


def _lista(d: dict) -> list:
    return [{"equipo": n, "filas": c} for n, c in sorted(d.values(), key=lambda x: x[0].lower())][:_LISTA_MAX]


@router.post("/cargas")
async def cargar_archivo(
    file: UploadFile = File(...),
    simular: bool = Query(default=False, description="Solo lee y resume el archivo, sin escribir en la base"),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Agrega un .xlsx o .csv a aplicaciones_expuestas_activos. Se puede cargar n veces.

    - CSV: el delimitador ( , ; tabulador | ) y la codificación se detectan solos.
    - La comparación es por aplicación: equipo + aplicación + versión + ruta (sin mayúsculas ni
      espacios extremos). Si esa combinación ya está en la tabla, la fila se omite; si no, entra.
      Una fila repetida dentro del mismo archivo entra una sola vez.
    - Las aplicaciones nuevas de un equipo que ya existe toman el dominio, WAF e IPs que el equipo
      tiene en la tabla (así el equipo no queda con datos de red mezclados). Si el archivo trae
      otros datos de red, se avisa en el resumen para editarlos con el lápiz del inventario.
    - Cada equipo con filas nuevas queda en el historial como CARGA.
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
            # Evita que dos cargas simultáneas ingresen la misma aplicación.
            db.execute(text(f"LOCK TABLE {TABLE} IN SHARE ROW EXCLUSIVE MODE"))
        # Aplicaciones que ya están y datos de red de cada equipo (los de su primera fila).
        existentes, red = set(), {}
        for r in rows(db, f"SELECT {', '.join(RED_FIELDS)}, aplicacion, version, ruta FROM {TABLE} ORDER BY id"):
            existentes.add(app_key(r))
            red.setdefault(equipo_key(r["equipo"]), {f: r[f] for f in RED_FIELDS})

        nuevos, ampliados, omitidos, red_distinta = {}, {}, {}, {}  # clave -> [nombre mostrado, filas]
        a_insertar, vistas, repetidas = [], set(), 0
        for r in registros:
            key, k = equipo_key(r["equipo"]), app_key(r)
            actual = red.get(key)
            if k in existentes:
                omitidos.setdefault(key, [actual["equipo"].strip(), 0])[1] += 1
                continue
            if k in vistas:
                repetidas += 1
                continue
            vistas.add(k)
            if actual:
                if any(r[f] and _norm(r[f]) != _norm(actual[f]) for f in RED_FIELDS[1:]):  # solo lo que el archivo trae
                    red_distinta.setdefault(key, [actual["equipo"].strip(), 0])[1] += 1
                r = {**r, **{f: actual[f] for f in RED_FIELDS}}
                ampliados.setdefault(key, [actual["equipo"].strip(), 0])[1] += 1
            else:
                nuevos.setdefault(key, [r["equipo"].strip(), 0])[1] += 1
            a_insertar.append(r)

        resumen = {
            **data["resumen"],
            "archivo": file.filename,
            "simulado": simular,
            "equipos_nuevos": len(nuevos),
            "equipos_ampliados": len(ampliados),
            "equipos_sin_cambios": len(set(omitidos) - set(ampliados)),
            "filas_insertadas": len(a_insertar),
            "filas_omitidas": sum(c for _, c in omitidos.values()),
            "filas_repetidas": repetidas,
            "equipos_red_distinta": len(red_distinta),
            "lista_nuevos": _lista(nuevos),
            "lista_ampliados": _lista(ampliados),
            "lista_omitidos": _lista(omitidos),
            "lista_red_distinta": _lista(red_distinta),
        }
        if simular:
            db.rollback()
            return resumen

        for i in range(0, len(a_insertar), _CHUNK):
            db.execute(insert(_tabla), a_insertar[i:i + _CHUNK])
        eventos = [(n, f"{c} aplicación(es) cargada(s)") for n, c in nuevos.values()]
        eventos += [(n, f"{c} aplicación(es) nueva(s) agregada(s) a un equipo existente") for n, c in ampliados.values()]
        log_events(db, ({
            "usuario": current.username, "operacion": "CARGA", "origen": file.filename,
            "equipo": nombre, "campo": "carga_archivo", "valor_nuevo": texto,
        } for nombre, texto in eventos))
        # Los equipos nuevos o con aplicaciones nuevas se cruzan con los CVEs registrados.
        cambiados = [n for n, _ in nuevos.values()] + [n for n, _ in ampliados.values()]
        c = correlacionar_seguro(db, current.username, f"Carga de {file.filename}", equipos=cambiados)
        resumen["correlacion"] = {k: c[k] for k in ("cves", "nuevos", "en_rango", "por_validar", "no_afectados", "error") if k in c}
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise db_error(exc)
    return resumen
