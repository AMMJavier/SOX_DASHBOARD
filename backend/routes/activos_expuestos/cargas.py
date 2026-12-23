from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import column, insert, table, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from auth.dependencies import get_current_user
from database.assets_database import get_assets_db
from models import Usuario
from services.activos_expuestos.archivo_reader import TABLE_COLUMNS, ArchivoError, leer_archivo
from services.activos_expuestos.repository import TABLE, equipo_key, log_events, rows

from services.activos_expuestos import reemplazo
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


async def _leer(file: UploadFile) -> dict:
    content = await file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="El archivo supera 50 MB")
    try:
        return leer_archivo(file.filename, content)
    except ArchivoError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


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
    data = await _leer(file)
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


@router.post("/cargas/reemplazar")
async def reemplazar_inventario(
    file: UploadFile = File(...),
    simular: bool = Query(default=False, description="Solo compara el archivo con el inventario, sin escribir en la base"),
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    """Sobrescribe todo el inventario: queda exactamente lo que trae el archivo.

    - Los equipos que ya estaban toman el nombre, dominio, WAF, IPs y aplicaciones del archivo; los que
      no vienen en el archivo se quitan.
    - Un equipo renombrado se reconoce por su IP y sus aplicaciones: conserva sus CVEs y su revisión.
    - Si el archivo no trae Comentario (o la celda está vacía), se conservan los de las aplicaciones que siguen.
    - Cada cambio queda en el historial. Todo ocurre en una sola transacción."""
    data = await _leer(file)
    columnas = data["resumen"]["columnas_cargadas"]
    faltan = [c for c in reemplazo.OBLIGATORIAS if c not in columnas]
    if faltan:
        raise HTTPException(status_code=400, detail=(
            f"Para reemplazar el inventario el archivo debe traer todas las columnas. Faltan: {', '.join(faltan)}"))
    registros, vistas = [], set()
    for r in data["registros"]:
        k = app_key(r)
        if k not in vistas:
            vistas.add(k)
            registros.append({c: r.get(c) for c in TABLE_COLUMNS})
    if not registros:
        raise HTTPException(status_code=400, detail="El archivo no trae equipos: no se reemplaza el inventario")

    try:
        if not simular:
            db.execute(text(f"LOCK TABLE {TABLE} IN SHARE ROW EXCLUSIVE MODE"))
        actuales = rows(db, f"SELECT {', '.join(TABLE_COLUMNS)} FROM {TABLE} ORDER BY id")
        comp = reemplazo.comparar(actuales, registros)
        habia = sum(1 for r in actuales if r["comentario"])
        conservados, cambiados = reemplazo.conservar_comentarios(comp, registros)
        # Igual fila por fila: no hay nada que guardar (por ejemplo, el mismo archivo otra vez).
        fila = lambda r: tuple(r[c] or "" for c in TABLE_COLUMNS)  # noqa: E731
        sin_cambios = sorted(map(fila, actuales)) == sorted(map(fila, registros))
        resumen = {
            **data["resumen"],
            "modo": "reemplazar",
            "archivo": file.filename,
            "simulado": simular,
            "sin_cambios": sin_cambios,
            "equipos_antes": len(comp["antes"]),
            "equipos_despues": len(comp["ahora"]),
            "filas_antes": len(actuales),
            "filas_despues": len(registros),
            "filas_repetidas": len(data["registros"]) - len(registros),
            "renombrados": comp["renombrados"],
            "nuevos": [{"equipo": e["nombre"], "ip": e["red"]["ip_principal"], "filas": e["filas"]} for e in comp["nuevos"]],
            "retirados": [{"equipo": e["nombre"], "ip": e["red"]["ip_principal"], "filas": e["filas"]} for e in comp["retirados"]],
            "cambios_red": comp["cambios_red"],
            "comentarios_conservados": conservados,
            "comentarios_perdidos": habia - conservados - cambiados,
        }
        if simular or sin_cambios:
            db.rollback()
            return resumen

        db.execute(text(f"DELETE FROM {TABLE}"))
        for i in range(0, len(registros), _CHUNK):
            db.execute(insert(_tabla), registros[i:i + _CHUNK])
        log_events(db, reemplazo.eventos(comp, current.username, file.filename))
        reemplazo.renombrar_en_cves(db, comp)
        c = correlacionar_seguro(db, current.username, f"Reemplazo del inventario con {file.filename}")
        reemplazo.actualizar_ip_en_cves(db)
        resumen["correlacion"] = {k: c[k] for k in (
            "cves", "nuevos", "actualizados", "retirados", "en_rango", "por_validar", "no_afectados", "error") if k in c}
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise db_error(exc)
    return resumen
