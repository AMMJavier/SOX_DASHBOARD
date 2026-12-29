"""Evidencia de los equipos «Por confirmar» de un CVE: comentario, enlace o archivo.

Si la comparación automática no alcanza para decidir (por ejemplo, una versión más antigua que las publicadas), el
analista registra lo que averiguó y la etiqueta pasa a «No afectado» o «Afectado». Se aplica al mostrar: no cambia
el resultado de la comparación, y si después el aviso sí permite decidir, manda el aviso.

Los archivos se guardan en disco, FUERA del proyecto:
    ACTIVOS_EXPUESTOS_EVIDENCE_DIR           si está definida en backend/.env
    SOX_EVIDENCE_DIR/activos_expuestos       si no (se crea la subcarpeta sola)
"""
import hashlib
import os
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from sqlalchemy import text

from services.tac_checkpoint.evidencias import CHUNK, MEDIA_TYPES, EvidenciaError, nombre_seguro, validar_extension

from . import cve_autocompletar as auto
from .repository import equipo_key, rows

TABLE = "expuestos_cve_evidencias"
SQL_FALTANTE = "Falta la tabla de evidencias: ejecute activos_expuestos_cves_evidencias.sql en PostgreSQL."
RESULTADOS = {"POR_CONFIRMAR": "Por confirmar", "NO_AFECTADO": "No afectado", "AFECTADO": "Afectado"}
_CONFIANZA = {"NO_AFECTADO": auto.NO_AFECTADO, "AFECTADO": auto.EN_RANGO}
MAX_MB = 15
MAX_BYTES = MAX_MB * 1024 * 1024


def hay_tabla(db) -> bool:
    r = rows(db, "SELECT to_regclass(:t) IS NOT NULL AS ok", {"t": TABLE})
    return bool(r and r[0]["ok"])


def de_cves(db, cve_ids: List[int]) -> List[dict]:
    """Evidencias de esos CVEs, de la más reciente a la más antigua (vacío si falta la tabla)."""
    if not cve_ids or not hay_tabla(db):
        return []
    return [dict(e) for e in rows(db, f"""
        SELECT id, cve_id, equipo, version, resultado, comentario, enlace, nombre_archivo, tamanio_bytes, usuario, fecha
        FROM {TABLE} WHERE cve_id = ANY(:ids) ORDER BY id DESC""", {"ids": list(cve_ids)})]


def _version(v: Optional[str]) -> str:
    return (v or "").strip()


def aplicar(db, activos: Dict[int, List[dict]]) -> None:
    """Agrega a cada equipo sus evidencias y, si está «Por confirmar», la etiqueta que deja la más reciente.

    evidenciable: la comparación automática no pudo decidir. vigente: la evidencia es de la versión que tiene hoy."""
    por_cve: Dict[int, List[dict]] = {}
    for e in de_cves(db, list(activos)):
        por_cve.setdefault(e["cve_id"], []).append(e)
    for cve_id, lista in activos.items():
        for a in lista:
            a["evidenciable"] = a["confianza"] == auto.POR_VALIDAR
            a["evidencias"] = []
            for e in por_cve.get(cve_id, []):
                vigente = _version(e["version"]) == _version(a["version_detectada"])
                suya = equipo_key(e["equipo"]) == equipo_key(a["equipo"]) if e["equipo"] else vigente
                if suya:
                    a["evidencias"].append({**{k: v for k, v in e.items() if k != "cve_id"}, "vigente": vigente})
            manda = next((e for e in a["evidencias"] if e["vigente"]), None)
            if a["evidenciable"] and manda and manda["resultado"] in _CONFIANZA:
                a["confianza"] = _CONFIANZA[manda["resultado"]]
                a["justificacion"] = f"{RESULTADOS[manda['resultado']]} según la evidencia registrada por {manda['usuario'] or '—'}."


def renombrar(db, antes: str, nuevo: str) -> None:
    """La evidencia sigue al equipo cuando cambia de nombre. No hace commit."""
    if hay_tabla(db):
        db.execute(text(f"UPDATE {TABLE} SET equipo = :nuevo WHERE LOWER(TRIM(equipo)) = :antes"),
                   {"nuevo": nuevo, "antes": equipo_key(antes)})


def mover(db, desde: int, hacia: int) -> None:
    """Pasa las evidencias de un CVE repetido al registro que queda. No hace commit."""
    if hay_tabla(db):
        db.execute(text(f"UPDATE {TABLE} SET cve_id = :hacia WHERE cve_id = :desde"), {"hacia": hacia, "desde": desde})


# ---------------------------------------------------------------------------
# Archivos
# ---------------------------------------------------------------------------
def _raiz() -> Path:
    propia = os.getenv("ACTIVOS_EXPUESTOS_EVIDENCE_DIR", "").strip()
    base = os.getenv("SOX_EVIDENCE_DIR", "").strip()
    if not propia and not base:
        raise EvidenciaError(503, "Configure ACTIVOS_EXPUESTOS_EVIDENCE_DIR o SOX_EVIDENCE_DIR en backend/.env para subir archivos")
    if not propia and not Path(base).is_dir():
        raise EvidenciaError(503, "El directorio de evidencias (SOX_EVIDENCE_DIR) no existe en el servidor")
    raiz = Path(propia) if propia else Path(base) / "activos_expuestos"
    try:
        raiz.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise EvidenciaError(503, f"No se pudo crear la carpeta de evidencias: {exc.strerror or exc}")
    raiz = raiz.resolve()
    if not os.access(raiz, os.R_OK | os.W_OK | os.X_OK):
        raise EvidenciaError(503, "Sin permisos de lectura/escritura en la carpeta de evidencias")
    return raiz


def guardar(cve_id: int, nombre_original: str, fileobj) -> Tuple[str, str, int, str]:
    """Copia el archivo por partes. Devuelve (nombre, ruta relativa, bytes, sha256)."""
    nombre = nombre_seguro(nombre_original)
    validar_extension(nombre)
    raiz = _raiz()
    final = raiz / str(int(cve_id)) / f"{uuid.uuid4().hex[:12]}_{nombre}"
    temporal = final.with_name(final.name + ".part")
    digest, total = hashlib.sha256(), 0
    try:
        final.parent.mkdir(exist_ok=True)
        with temporal.open("wb") as salida:
            while chunk := fileobj.read(CHUNK):
                total += len(chunk)
                if total > MAX_BYTES:
                    raise EvidenciaError(413, f"«{nombre}» supera {MAX_MB} MB")
                digest.update(chunk)
                salida.write(chunk)
        if not total:
            raise EvidenciaError(422, f"«{nombre}» está vacío")
        os.replace(temporal, final)
    except OSError as exc:
        raise EvidenciaError(503, f"No se pudo guardar el archivo en el servidor: {exc.strerror or exc}")
    finally:
        temporal.unlink(missing_ok=True)
    return nombre, final.relative_to(raiz).as_posix(), total, digest.hexdigest()


def ruta(relativa: str) -> Path:
    raiz = _raiz()
    path = (raiz / relativa).resolve()
    if raiz not in path.parents:
        raise EvidenciaError(400, "Ruta de evidencia inválida")
    return path


def borrar(relativa: Optional[str]) -> None:
    """Borra el archivo; si ya no existe no es error."""
    if not relativa:
        return
    try:
        ruta(relativa).unlink(missing_ok=True)
    except (OSError, EvidenciaError) as exc:
        print(f"[activos-expuestos] no se pudo borrar la evidencia {relativa}: {exc}", flush=True)


def tipo_mime(nombre: str) -> str:
    return MEDIA_TYPES.get(Path(nombre).suffix.lower(), "application/octet-stream")
