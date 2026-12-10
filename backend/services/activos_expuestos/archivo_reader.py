"""Lectura de archivos para aplicaciones_expuestas_activos (solo librería estándar).

- .xlsx: se toma la hoja cuyo encabezado reconoce más columnas de la tabla.
- .csv / .txt: se detectan solos la codificación (UTF-8, UTF-8 con BOM, UTF-16,
  Windows-1252) y el delimitador ( , ; tabulador | ).

Los encabezados se comparan sin tildes, mayúsculas, espacios ni guiones:
"IP Publica", "ip_publica" e "IP PÚBLICA" son la misma columna. Las columnas
que no existen en la tabla se ignoran. No hay validaciones de negocio.
"""
import csv
import io
import re
import unicodedata
import zipfile
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional

# Columnas de public.aplicaciones_expuestas_activos y su longitud máxima (None = TEXT).
TABLE_COLUMNS = {
    "equipo": 200,
    "dominio": None,
    "ip_waf": 100,
    "ip_publica": 100,
    "ip_principal": 100,
    "aplicacion": 500,
    "version": 200,
    "fabricante": 300,
    "tipo": 100,
    "ruta": 1000,
    "comentario": 1000,
}

DELIMITERS = [",", ";", "\t", "|"]
DELIMITER_NAMES = {",": "coma (,)", ";": "punto y coma (;)", "\t": "tabulador", "|": "barra vertical (|)"}
_HEADER_SCAN_ROWS = 30
_OLE_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_MAX_XLSX_UNCOMPRESSED = 300 * 1024 * 1024


class ArchivoError(ValueError):
    pass


def normalize_header(value) -> str:
    text = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def _header_map(row: list) -> Dict[int, str]:
    """{índice de columna: columna de la tabla} para una fila candidata a encabezado."""
    mapping = {}
    for i, value in enumerate(row):
        name = normalize_header(value)
        if name in TABLE_COLUMNS and name not in mapping.values():
            mapping[i] = name
    return mapping


def _find_header(rows: List[list]) -> tuple:
    best = (-1, {})
    for idx, row in enumerate(rows[:_HEADER_SCAN_ROWS]):
        mapping = _header_map(row)
        if len(mapping) > len(best[1]):
            best = (idx, mapping)
    return best


def _clean(value, limit: Optional[int]) -> Optional[str]:
    if value is None:
        return None
    text = str(value).replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return None
    return text[:limit] if limit else text


def _records(rows: List[list], header_idx: int, mapping: Dict[int, str]) -> tuple:
    records, skipped = [], 0
    for row in rows[header_idx + 1:]:
        record = {
            col: _clean(row[i] if i < len(row) else None, TABLE_COLUMNS[col])
            for i, col in mapping.items()
        }
        if not any(record.values()):
            continue  # fila vacía
        if not record.get("equipo"):
            skipped += 1  # equipo es NOT NULL en la tabla
            continue
        records.append(record)
    return records, skipped


# ---------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------
def _decode(content: bytes) -> tuple:
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        return content.decode("utf-16"), "UTF-16"
    for encoding, label in (("utf-8-sig", "UTF-8"), ("cp1252", "Windows-1252"), ("latin-1", "Latin-1")):
        try:
            return content.decode(encoding), label
        except UnicodeDecodeError:
            continue
    raise ArchivoError("No se pudo leer la codificación del archivo")


def detect_delimiter(text: str) -> str:
    """Elige el delimitador que mejor arma el encabezado y deja columnas consistentes."""
    sample_lines = [line for line in text.splitlines()[:200] if line.strip()]
    sample = "\n".join(sample_lines)
    best, best_score = None, None
    for delim in DELIMITERS:
        rows = list(csv.reader(io.StringIO(sample), delimiter=delim))
        if not rows:
            continue
        _, mapping = _find_header(rows)
        widths = [len(r) for r in rows if any(c.strip() for c in r)]
        common = max(set(widths), key=widths.count) if widths else 1
        consistency = widths.count(common) / len(widths) if widths else 0
        score = (len(mapping), common > 1, consistency, common)
        if best_score is None or score > best_score:
            best, best_score = delim, score
    if best is None:
        raise ArchivoError("El archivo CSV está vacío")
    return best


def read_csv(content: bytes) -> dict:
    text, encoding = _decode(content)
    delimiter = detect_delimiter(text)
    rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
    return {"rows": rows, "delimitador": DELIMITER_NAMES[delimiter], "codificacion": encoding, "hoja": None}


# ---------------------------------------------------------------------------
# XLSX
# ---------------------------------------------------------------------------
_NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}
_T = "{%s}t" % _NS["m"]


def _col_index(ref: str) -> int:
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n - 1


def _xlsx_number(text: str) -> str:
    """Excel guarda números como texto; 12.0 -> '12' para no ensuciar versiones/IPs."""
    try:
        number = float(text)
    except ValueError:
        return text
    if number.is_integer() and "e" not in text.lower():
        return str(int(number))
    return text


def xlsx_sheets(content: bytes) -> List[tuple]:
    """[(nombre de hoja, filas)] de un .xlsx, en el orden del libro."""
    if content[:8] == _OLE_SIGNATURE:
        raise ArchivoError(
            "El Excel está protegido (etiqueta de confidencialidad o contraseña) o es .xls antiguo. "
            "Guárdelo como .xlsx sin protección o expórtelo a CSV."
        )
    try:
        zf = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile as exc:
        raise ArchivoError("El archivo no es un Excel .xlsx válido") from exc
    if sum(i.file_size for i in zf.infolist()) > _MAX_XLSX_UNCOMPRESSED:
        raise ArchivoError("El Excel es demasiado grande")

    shared: List[str] = []
    if "xl/sharedStrings.xml" in zf.namelist():
        for si in ET.fromstring(zf.read("xl/sharedStrings.xml")).findall("m:si", _NS):
            shared.append("".join(t.text or "" for t in si.iter(_T)))

    workbook = ET.fromstring(zf.read("xl/workbook.xml"))
    rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
    targets = {r.get("Id"): r.get("Target") for r in rels}

    result = []
    for sheet in workbook.find("m:sheets", _NS):
        target = targets[sheet.get("{%s}id" % _NS["r"])].lstrip("/")
        if not target.startswith("xl/"):
            target = "xl/" + target
        rows: List[list] = []
        for row in ET.fromstring(zf.read(target)).iter("{%s}row" % _NS["m"]):
            values = {}
            for cell in row.findall("m:c", _NS):
                kind, v = cell.get("t"), cell.find("m:v", _NS)
                if kind == "s" and v is not None:
                    value = shared[int(v.text)]
                elif kind == "inlineStr":
                    value = "".join(t.text or "" for t in cell.iter(_T))
                elif kind in (None, "n") and v is not None:
                    value = _xlsx_number(v.text)
                else:
                    value = v.text if v is not None else None
                values[_col_index(cell.get("r"))] = value
            rows.append([values.get(i) for i in range(max(values) + 1)] if values else [])
        result.append((sheet.get("name"), rows))
    return result


def read_xlsx(content: bytes) -> dict:
    best = None
    for name, rows in xlsx_sheets(content):
        _, mapping = _find_header(rows)
        if best is None or len(mapping) > best[0]:
            best = (len(mapping), name, rows)
    if best is None:
        raise ArchivoError("El Excel no tiene hojas")
    return {"rows": best[2], "delimitador": None, "codificacion": None, "hoja": best[1]}


# ---------------------------------------------------------------------------
def leer_archivo(filename: str, content: bytes) -> dict:
    """Devuelve filas listas para insertar y un resumen de lo detectado."""
    name = (filename or "").lower()
    if name.endswith(".xlsx"):
        data = read_xlsx(content)
    elif name.endswith((".csv", ".txt")):
        data = read_csv(content)
    else:
        raise ArchivoError("Formato no admitido: use .xlsx o .csv")

    header_idx, mapping = _find_header(data["rows"])
    if "equipo" not in mapping.values():
        raise ArchivoError("No se encontró la columna Equipo en el encabezado del archivo")
    header = data["rows"][header_idx]
    ignored = [str(h).strip() for i, h in enumerate(header) if i not in mapping and str(h or "").strip()]
    records, skipped = _records(data["rows"], header_idx, mapping)
    return {
        "registros": records,
        "resumen": {
            "formato": "xlsx" if name.endswith(".xlsx") else "csv",
            "hoja": data["hoja"],
            "delimitador": data["delimitador"],
            "codificacion": data["codificacion"],
            "columnas_cargadas": [mapping[i] for i in sorted(mapping)],
            "columnas_ignoradas": ignored,
            "filas": len(records),
            "filas_sin_equipo": skipped,
        },
    }
