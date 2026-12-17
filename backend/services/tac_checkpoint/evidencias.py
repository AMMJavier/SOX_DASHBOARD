"""Archivos de evidencia de los casos TAC (por lo general correos .msg del TAC de Check Point).

Se guardan en disco, FUERA del proyecto, para no perderlos al reemplazar el código:
    TAC_CHECKPOINT_EVIDENCE_DIR            si está definida en backend/.env
    SOX_EVIDENCE_DIR/tac_checkpoint        si no (se crea la subcarpeta sola)
Estructura: <raíz>/<id del caso>/<uuid>_<nombre original saneado>
"""
import hashlib
import os
import re
import uuid
from pathlib import Path
from typing import Tuple

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[2] / ".env")  # backend/.env

EXTENSIONES = {".msg", ".eml", ".pdf", ".png", ".jpg", ".jpeg", ".txt", ".docx", ".xlsx", ".zip"}
MAX_MB = int(os.getenv("TAC_CHECKPOINT_MAX_MB", "25") or 25)
MAX_BYTES = MAX_MB * 1024 * 1024
CHUNK = 1024 * 1024

MEDIA_TYPES = {
    ".msg": "application/vnd.ms-outlook",
    ".eml": "message/rfc822",
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".txt": "text/plain; charset=utf-8",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".zip": "application/zip",
}


class EvidenciaError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def storage_root() -> Path:
    raw = os.getenv("TAC_CHECKPOINT_EVIDENCE_DIR", "").strip()
    if raw:
        root = Path(raw)
    else:
        base = os.getenv("SOX_EVIDENCE_DIR", "").strip()
        if not base:
            raise EvidenciaError(503, "Configure TAC_CHECKPOINT_EVIDENCE_DIR o SOX_EVIDENCE_DIR en backend/.env")
        if not Path(base).is_dir():
            raise EvidenciaError(503, "El directorio de evidencias (SOX_EVIDENCE_DIR) no existe en el servidor")
        root = Path(base) / "tac_checkpoint"
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise EvidenciaError(503, f"No se pudo crear la carpeta de evidencias TAC: {exc.strerror or exc}")
    root = root.resolve()
    if not os.access(root, os.R_OK | os.W_OK | os.X_OK):
        raise EvidenciaError(503, "Sin permisos de lectura/escritura en la carpeta de evidencias TAC")
    return root


def nombre_seguro(nombre: str) -> str:
    base = Path((nombre or "").replace("\\", "/")).name.strip()
    base = re.sub(r"[^\w.\- ()áéíóúÁÉÍÓÚñÑ]", "_", base)
    base = re.sub(r"\s+", " ", base).strip(" .")
    if not base:
        base = "evidencia"
    stem, ext = os.path.splitext(base)
    return stem[:150] + ext.lower()


def validar_extension(nombre: str) -> str:
    ext = os.path.splitext(nombre)[1].lower()
    if ext not in EXTENSIONES:
        raise EvidenciaError(415, f"Tipo de archivo no permitido ({ext or 'sin extensión'}). Permitidos: "
                             + ", ".join(sorted(EXTENSIONES)))
    return ext


def guardar(caso_id: int, nombre: str, fileobj) -> Tuple[str, int, str]:
    """Copia el archivo por partes. Devuelve (ruta relativa, bytes, sha256)."""
    root = storage_root()
    carpeta = root / str(int(caso_id))
    carpeta.mkdir(parents=True, exist_ok=True)
    final = carpeta / f"{uuid.uuid4().hex[:12]}_{nombre}"
    temporal = final.with_name(final.name + ".part")
    digest, total = hashlib.sha256(), 0
    try:
        with temporal.open("wb") as out:
            while True:
                chunk = fileobj.read(CHUNK)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_BYTES:
                    raise EvidenciaError(413, f"«{nombre}» supera {MAX_MB} MB")
                digest.update(chunk)
                out.write(chunk)
        if total == 0:
            raise EvidenciaError(400, f"«{nombre}» está vacío")
        os.replace(temporal, final)
    finally:
        if temporal.exists():
            temporal.unlink()
    return final.relative_to(root).as_posix(), total, digest.hexdigest()


def ruta(relativa: str) -> Path:
    root = storage_root()
    path = (root / relativa).resolve()
    if root not in path.parents:
        raise EvidenciaError(400, "Ruta de evidencia inválida")
    return path


def borrar(relativa: str) -> None:
    """Borra el archivo; si ya no existe no es error."""
    try:
        path = ruta(relativa)
        if path.is_file():
            path.unlink()
    except (OSError, EvidenciaError) as exc:
        print(f"[tac-checkpoint] no se pudo borrar la evidencia {relativa}: {exc}", flush=True)
