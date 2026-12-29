"""Reemplazo completo del inventario con un archivo: lo que trae el archivo es lo que queda.

Compara el inventario actual con el del archivo para saber qué equipos cambian de nombre, cuáles
entran, cuáles salen y qué datos de red cambian. No hace commit: va en la transacción de la carga.
"""
import json
from typing import Dict, List

from sqlalchemy import text

from .cve_autocompletar import FUENTE_AUTOMATICA
from . import evidencias
from .cves import ACTIVOS_TABLE
from .repository import TABLE, equipo_key, rows

RED = ("dominio", "ip_waf", "ip_publica", "ip_principal")
# Sin estas columnas el reemplazo borraría datos que el archivo ni siquiera menciona. Comentario es
# opcional: si no viene o está vacío, se conservan los comentarios de las aplicaciones que siguen.
OBLIGATORIAS = ("equipo", *RED, "aplicacion", "version", "fabricante", "tipo", "ruta")


def _norm(value) -> str:
    return " ".join(str(value or "").split()).lower()


def _app(r: dict) -> tuple:
    return (_norm(r.get("aplicacion")), _norm(r.get("version")), _norm(r.get("ruta")))


def por_equipo(filas: List[dict]) -> Dict[str, dict]:
    """{clave: {nombre, red (de su primera fila), apps {clave de app: fila}, filas}}"""
    equipos: Dict[str, dict] = {}
    for r in filas:
        e = equipos.setdefault(equipo_key(r["equipo"]), {
            "nombre": r["equipo"].strip(), "red": {c: r.get(c) for c in RED}, "apps": {}, "filas": 0})
        e["apps"].setdefault(_app(r), r)
        e["filas"] += 1
    return equipos


def renombrados(antes: Dict[str, dict], ahora: Dict[str, dict]) -> Dict[str, str]:
    """{clave anterior: clave nueva}. Un equipo se considera renombrado si uno que no existía trae casi
    todas sus aplicaciones, o la misma IP principal y alguna aplicación en común. También cuenta cuando el
    nombre anterior sigue en el archivo pero sus aplicaciones pasaron al nombre nuevo."""
    entran = [k for k in ahora if k not in antes]
    candidatos = []
    for v, a in antes.items():
        apps = set(a["apps"])
        if v in ahora and len(apps & set(ahora[v]["apps"])) * 2 >= len(apps):
            continue  # sigue con su nombre y sus aplicaciones
        ip = _norm(a["red"]["ip_principal"])
        propios = []
        for n in entran:
            comunes = len(apps & set(ahora[n]["apps"]))
            casi_todas = len(apps) >= 5 and comunes >= 0.9 * len(apps)
            # Un comentario en lugar de la IP («OCI - confirmar con GAS») lo comparten equipos distintos: exige más.
            misma_ip = bool(ip) and ip == _norm(ahora[n]["red"]["ip_principal"]) and (casi_todas or any(ch.isdigit() for ch in ip))
            # Si el nombre anterior sigue en el archivo se exige más: misma IP y casi todas las aplicaciones.
            if (misma_ip and casi_todas) if v in ahora else (casi_todas or (misma_ip and comunes)):
                propios.append((misma_ip, comunes, v, n))
        # Si alguno tiene su misma IP, los demás no cuentan (solo comparten el nodo).
        if any(c[0] for c in propios):
            propios = [c for c in propios if c[0]]
        # Sin la misma IP solo vale si hay un único candidato: un nodo que está detrás de varias
        # publicaciones no pasó a llamarse como una de ellas.
        elif len(propios) > 1:
            continue
        candidatos += propios
    pares, usados = {}, set()
    for _, _, v, n in sorted(candidatos, key=lambda c: (not c[0], -c[1], c[2], c[3])):
        if v not in pares and n not in usados:
            pares[v] = n
            usados.add(n)
    return pares


def comparar(actuales: List[dict], nuevas: List[dict]) -> dict:
    antes, ahora = por_equipo(actuales), por_equipo(nuevas)
    pares = renombrados(antes, ahora)
    destino = {**{k: k for k in antes if k in ahora and k not in pares}, **pares}
    con_origen = set(destino.values())
    cambios_red, cambios_apps = [], []
    for v, n in destino.items():
        for c in RED:
            if _norm(antes[v]["red"][c]) != _norm(ahora[n]["red"][c]):
                cambios_red.append({"equipo": ahora[n]["nombre"], "campo": c,
                                    "antes": antes[v]["red"][c], "despues": ahora[n]["red"][c]})
        a, b = set(antes[v]["apps"]), set(ahora[n]["apps"])
        if a != b:
            cambios_apps.append({"equipo": ahora[n]["nombre"], "agregadas": len(b - a), "quitadas": len(a - b)})
    return {
        "antes": antes, "ahora": ahora, "destino": destino, "pares": pares,
        "renombrados": [{"antes": antes[v]["nombre"], "despues": ahora[n]["nombre"],
                         "ip": ahora[n]["red"]["ip_principal"], "filas": ahora[n]["filas"]} for v, n in pares.items()],
        "nuevos": [ahora[k] for k in ahora if k not in con_origen],
        "retirados": [antes[k] for k in antes if k not in destino],
        "cambios_red": cambios_red, "cambios_apps": cambios_apps,
    }


def conservar_comentarios(comparacion: dict, nuevas: List[dict]) -> tuple:
    """Si el archivo no trae comentario para una aplicación que sigue, conserva el que tenía.
    Devuelve (conservados, cambiados por los del archivo)."""
    origen = {n: v for v, n in comparacion["destino"].items()}
    conservados = cambiados = 0
    for r in nuevas:
        v = origen.get(equipo_key(r["equipo"]))
        previa = comparacion["antes"][v]["apps"].get(_app(r)) if v else None
        if previa and previa.get("comentario"):
            if r.get("comentario"):
                cambiados += 1
            else:
                r["comentario"] = previa["comentario"]
                conservados += 1
    return conservados, cambiados


def eventos(comparacion: dict, usuario: str, archivo: str) -> List[dict]:
    """Historial: un registro por cambio de nombre o de red, y uno por equipo que entra, sale o cambia de aplicaciones."""
    base = {"usuario": usuario, "origen": archivo}
    salida = []
    for r in comparacion["renombrados"]:
        salida.append({**base, "operacion": "EDICION", "equipo": r["despues"], "campo": "equipo",
                       "valor_anterior": r["antes"], "valor_nuevo": r["despues"]})
    for c in comparacion["cambios_red"]:
        salida.append({**base, "operacion": "EDICION", "equipo": c["equipo"], "campo": c["campo"],
                       "valor_anterior": c["antes"], "valor_nuevo": c["despues"]})
    for e in comparacion["nuevos"]:
        salida.append({**base, "operacion": "CARGA", "equipo": e["nombre"], "campo": "carga_archivo",
                       "valor_nuevo": f"{e['filas']} aplicación(es) cargada(s)"})
    for c in comparacion["cambios_apps"]:
        salida.append({**base, "operacion": "CARGA", "equipo": c["equipo"], "campo": "carga_archivo",
                       "valor_nuevo": f"Reemplazo del inventario: {c['agregadas']} aplicación(es) agregada(s), {c['quitadas']} quitada(s)"})
    for e in comparacion["retirados"]:
        datos = {"equipo": e["nombre"], **{k: v for k, v in e["red"].items() if v},
                 "aplicaciones": e["filas"], "motivo": "No viene en el archivo que reemplazó el inventario"}
        salida.append({**base, "operacion": "ELIMINACION", "equipo": e["nombre"], "campo": "registro_completo",
                       "valor_anterior": json.dumps(datos, ensure_ascii=False)})
    return salida


def renombrar_en_cves(db, comparacion: dict) -> int:
    """Los equipos vinculados a CVEs siguen al nombre nuevo, con la revisión que ya tenían."""
    if not rows(db, "SELECT to_regclass(:t) IS NOT NULL AS ok", {"t": ACTIVOS_TABLE})[0]["ok"]:
        return 0
    cambiados = 0
    for v, n in comparacion["pares"].items():
        cambiados += len(rows(db, f"""
            UPDATE {ACTIVOS_TABLE} a SET equipo = :nuevo
            WHERE LOWER(TRIM(a.equipo)) = :antes AND NOT EXISTS (
                SELECT 1 FROM {ACTIVOS_TABLE} b WHERE b.cve_id = a.cve_id AND LOWER(TRIM(b.equipo)) = :clave
                  AND b.producto_detectado = a.producto_detectado)
            RETURNING a.id""", {"antes": v, "nuevo": comparacion["ahora"][n]["nombre"], "clave": n}))
        evidencias.renombrar(db, v, comparacion["ahora"][n]["nombre"])
    return cambiados


def actualizar_ip_en_cves(db) -> None:
    """La IP de los equipos que vinculó la plataforma es la del inventario (ya reemplazado)."""
    if not rows(db, "SELECT to_regclass(:t) IS NOT NULL AS ok", {"t": ACTIVOS_TABLE})[0]["ok"]:
        return
    db.execute(text(f"""
        UPDATE {ACTIVOS_TABLE} a SET ip = i.ip_principal
        FROM (SELECT DISTINCT ON (LOWER(TRIM(equipo))) LOWER(TRIM(equipo)) AS k, ip_principal
              FROM {TABLE} ORDER BY LOWER(TRIM(equipo)), id) i
        WHERE LOWER(TRIM(a.equipo)) = i.k AND a.fuente_deteccion = :fuente
          AND a.ip IS DISTINCT FROM i.ip_principal"""), {"fuente": FUENTE_AUTOMATICA})
