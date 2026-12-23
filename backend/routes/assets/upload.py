from datetime import date, datetime
import re
import unicodedata
from typing import Any, Dict, List
import csv, io

from fastapi import APIRouter, Depends, HTTPException, File, UploadFile, Form
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from database.assets_database import get_assets_db, set_audit_context
from auth.dependencies import get_current_user
from models import Usuario


router = APIRouter()

# Columnas admitidas y longitud máxima (VARCHAR en sql/postgres/assets_schema.sql)
TEXT_COLUMNS = {
    "especialidad": 50,
    "plataforma": 50,
    "tipo": 50,
    "dispositivo": 100,
    "estado": 30,
    "soporte_fabricante": 20,
    "soporte_extendido": 2,  # SI / NO
    "criticidad": 20,
    "infraestructura": 50,
    "ip": 255,
    "mask": 15,
    "gateway": 15,
    "mac": 17,
    "localidad": 100,
    "piso": 20,
    "lado": 20,
    "ciudad": 100,
    "so": 255,
    "version": 30,
    "firmware": 50,
    "fabricante": 100,
    "modelo": 50,
    "serial": 50,
    "licencia": 500,
    "comentario": 500,
    "region": 50,
}

REQUIRED_COLUMNS = set()  # Sin campos obligatorios temporalmente

# Fechas y números opcionales e independientes: no se calculan ni se cruzan con otros campos.
DATE_COLUMNS = {
    "fecha_vencimiento_licencia": "Fecha Vencimiento Licencia",
    "vence_blade": "Vence Blade",
}
INTEGER_COLUMNS = {"num_blades": ("# Blade", 999), "cpu": ("CPU (%)", 100)}  # etiqueta y máximo

ALLOWED_COLUMNS = (
    set(TEXT_COLUMNS) | set(DATE_COLUMNS) | set(INTEGER_COLUMNS) | {"eos", "fecha_soporte_extendido"}
)

# Encabezados del Excel exportado desde Inventario (y variantes comunes), sin tildes
# y en minúscula, para poder volver a subir el archivo descargado tal cual.
COLUMN_ALIASES = {
    "hostname": "dispositivo",
    "mascara": "mask",
    "region": "region",
    "sistema operativo": "so",
    "version": "version",
    "soporte fabricante": "soporte_fabricante",
    "soporte extendido": "soporte_extendido",
    "fecha soporte extendido": "fecha_soporte_extendido",
    "fecha de soporte extendido": "fecha_soporte_extendido",
    "fecha de vencimiento de licencia": "fecha_vencimiento_licencia",
    "fecha vencimiento de licencia": "fecha_vencimiento_licencia",
    "vence blades": "vence_blade",
    "# blade": "num_blades",
    "# blades": "num_blades",
    "#blade": "num_blades",
    "cpu %": "cpu",
    "cpu (%)": "cpu",
}


def canonical_column(name):
    """Nombre interno de la columna ('Hostname' -> dispositivo, 'Máscara' -> mask)."""
    key = str(name or "").strip().lower()
    if key in ALLOWED_COLUMNS:
        return key
    plain = "".join(
        c for c in unicodedata.normalize("NFKD", key) if not unicodedata.combining(c)
    )
    plain = re.sub(r"\s+", " ", plain.replace("_", " ")).strip()
    return COLUMN_ALIASES.get(plain, plain.replace(" ", "_"))

# Identificadores genéricos que no representan un equipo físico.
INVALID_SERIALS = {
    "N/A", "NA", "S/N", "SIN SERIAL",
    "UNKNOWN", "0", "NULL"
}

# Meses aceptados en español e inglés.
MONTHS = {
    "ene": 1, "jan": 1,
    "feb": 2,
    "mar": 3,
    "abr": 4, "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "ago": 8, "aug": 8,
    "sep": 9, "set": 9,
    "oct": 10,
    "nov": 11,
    "dic": 12, "dec": 12,
}


def normalize_eos(value):
    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    value = str(value).strip().lower()

    # Fechas con meses escritos: 21-jul-25, 07-abr-2029
    match = re.fullmatch(
        r"(\d{1,2})[-/](\w{3})[-/](\d{2}|\d{4})",
        value
    )

    if match:
        day, month_text, year = match.groups()

        if month_text not in MONTHS:
            raise ValueError(f"Mes EOS no reconocido: {month_text}")

        year = int(year)

        if year < 100:
            year += 2000

        try:
            return date(year, MONTHS[month_text], int(day))
        except ValueError:
            raise ValueError(f"Fecha EOS inválida: {value}")

    # Fechas numéricas.
    formats = (
        "%d-%m-%Y",
        "%d/%m/%Y",
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%d-%m-%y",
        "%d/%m/%y",
        "%Y-%m-%dT%H:%M:%S",
    )

    for fmt in formats:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue

    raise ValueError(f"Formato EOS no reconocido: {value}")


# MAC comparable: solo hexadecimales en mayúscula (40:f4:9f... = 40-F4-9F... = 40F49F...).
SQL_MAC_NORMALIZADA = "REGEXP_REPLACE(UPPER(COALESCE(mac, '')), '[^0-9A-F]', '', 'g')"
# Serial vacío o genérico: el equipo guardado aún no tiene serial confiable.
SQL_SIN_SERIAL = "(serial IS NULL OR UPPER(TRIM(serial)) = ANY(:invalidos))"


def normalize_mac(value):
    mac = re.sub(r"[^0-9A-F]", "", str(value or "").upper())
    # Una MAC real tiene 12 dígitos hexadecimales y no es todo ceros.
    return mac if len(mac) == 12 and mac.strip("0") else ""


def find_existing_device(db: Session, row: Dict[str, Any]):
    """
    Busca el equipo ya guardado que corresponde a la fila, en este orden:
      1. Fabricante + Serial.
      2. Serial + red: mismo serial y misma IP o MAC, sin IP, máscara ni MAC distintas
         (así un cambio de fabricante, plataforma, tipo u hostname actualiza el equipo).
      3. MAC, si el archivo no trae serial o el equipo guardado no lo tiene.
      4. Nombre del dispositivo, si además la MAC no contradice.
    Así un CSV con pocos campos y otro posterior con más campos actualizan
    el mismo registro. Si hay duplicados previos se toma el ID más pequeño.
    """
    invalidos = sorted(INVALID_SERIALS | {"", "-"})
    fabricante = str(row.get("fabricante") or "").strip().upper()
    serial = str(row.get("serial") or "").strip().upper()
    con_serial = fabricante not in invalidos and serial not in invalidos
    mac = normalize_mac(row.get("mac"))
    dispositivo = str(row.get("dispositivo") or "").strip().upper()

    def first(where, params):
        return db.execute(
            text(f"""
                SELECT * FROM inventario_dispositivos
                WHERE {where}
                ORDER BY id
                LIMIT 1
                FOR UPDATE
            """),
            {"invalidos": invalidos, **params},
        ).mappings().first()

    if con_serial:
        found = first(
            "UPPER(TRIM(fabricante)) = :fabricante AND UPPER(TRIM(serial)) = :serial",
            {"fabricante": fabricante, "serial": serial},
        )
        if found is not None:
            return found

    ip = str(row.get("ip") or "").strip().upper()
    mask = str(row.get("mask") or "").strip()
    serial_compacto = re.sub(r"\s+", "", serial)
    if serial_compacto not in invalidos and (ip or mac):
        # Mismo serial (aunque cambie el fabricante, la plataforma, el tipo o el hostname)
        # y la misma red: IP o MAC iguales, y ni IP, ni máscara, ni MAC distintas.
        found = first(
            f"""REGEXP_REPLACE(UPPER(COALESCE(serial, '')), '[[:space:]]', '', 'g') = :serial_compacto
                AND (:ip = '' OR COALESCE(TRIM(ip), '') = '' OR UPPER(TRIM(ip)) = :ip)
                AND (:mask = '' OR COALESCE(TRIM(mask), '') = '' OR TRIM(mask) = :mask)
                AND (:mac = '' OR LENGTH({SQL_MAC_NORMALIZADA}) <> 12 OR {SQL_MAC_NORMALIZADA} = :mac)
                AND ((:ip <> '' AND UPPER(TRIM(ip)) = :ip) OR (:mac <> '' AND {SQL_MAC_NORMALIZADA} = :mac))""",
            {"serial_compacto": serial_compacto, "ip": ip, "mask": mask, "mac": mac},
        )
        if found is not None:
            return found

    # Con serial en el archivo, solo se completa un equipo guardado sin serial:
    # dos seriales distintos son dos equipos distintos.
    serial_compatible = "" if not con_serial else f" AND {SQL_SIN_SERIAL}"

    if mac:
        found = first(
            f"{SQL_MAC_NORMALIZADA} = :mac{serial_compatible}",
            {"mac": mac},
        )
        if found is not None:
            return found

    if dispositivo not in invalidos:
        # Con MAC en el archivo, el guardado no puede tener otra MAC distinta.
        mac_compatible = "" if not mac else f" AND LENGTH({SQL_MAC_NORMALIZADA}) <> 12"
        found = first(
            f"UPPER(TRIM(dispositivo)) = :dispositivo{serial_compatible}{mac_compatible}",
            {"dispositivo": dispositivo},
        )
        if found is not None:
            return found

    return None


def save_inventory_items(db: Session, rows: List[Dict[str, Any]]):
    """
    Inserta equipos nuevos o actualiza únicamente los campos
    modificados de equipos existentes.

    La coincidencia se realiza con find_existing_device
    (fabricante + serial, luego MAC, luego nombre del dispositivo).
    Las operaciones se confirman juntas desde el endpoint.
    """

    counters = {
        "insertados": 0,
        "actualizados": 0,
        "sin_cambios": 0,
    }

    for row in rows:
        existing = find_existing_device(db, row)

        # Normalizar los nombres de columnas devueltos por SQLAlchemy.
        if existing is not None:
            existing = {
                str(key).lower(): value
                for key, value in existing.items()
            }

        if existing is None:
            # Los campos de texto vacíos se guardan como NULL (validate_row).
            # EOS mantiene la fecha provisional porque la columna es DATE NOT NULL.
            row = {**{column: None for column in TEXT_COLUMNS}, **row}
            row["eos"] = row.get("eos") or EOS_SIN_DEFINIR
            row["soporte_fabricante"] = soporte_por_eos(row["eos"])
            # Sin dato, el soporte extendido es NO (y entonces sin fecha).
            row["soporte_extendido"] = row.get("soporte_extendido") or "NO"
            if row["soporte_extendido"] == "NO":
                row["fecha_soporte_extendido"] = None
            columns = list(row.keys())

            statement = text(f"""
                INSERT INTO inventario_dispositivos
                ({", ".join(columns)})
                VALUES ({", ".join(":" + c for c in columns)})
            """)

            db.execute(statement, row)
            counters["insertados"] += 1
            continue

        # Soporte según el EOS final: el del archivo si trae uno (real o 31/12/2099
        # escrito a propósito); si viene vacío o no reconocible, el que ya tenía.
        eos_final = row.get("eos")
        if eos_final is None:
            eos_final = existing.get("eos")
        row = {**row, "soporte_fabricante": soporte_por_eos(eos_final)}

        # Compara únicamente las columnas presentes en el archivo.
        changes = {}

        for column, new_value in row.items():
            # No sobrescribir datos existentes ni generar auditoría por guiones
            # o vacíos provenientes del CSV/formulario.
            if new_value is None:
                continue
            old_value = existing[column]

            # Por compatibilidad, normalizar si la fecha llega como datetime.
            if column == "eos" and isinstance(old_value, datetime):
                old_value = old_value.date()

            # Espacios externos no constituyen una modificación real.
            if isinstance(old_value, str) and isinstance(new_value, str):
                if old_value.strip() == new_value.strip():
                    continue
            if old_value != new_value:
                changes[column] = new_value

        # Con un EOS real en el archivo, la columna Comentario vacía se respeta:
        # se borra el comentario anterior (p. ej. "EOS No anunciado" ya no aplica).
        eos_archivo = row.get("eos")
        if (
            "comentario" in row and row["comentario"] is None
            and eos_archivo is not None and eos_archivo != EOS_SIN_DEFINIR
            and str(existing.get("comentario") or "").strip()
        ):
            changes["comentario"] = None

        # Soporte extendido NO: la fecha de soporte extendido se borra.
        if row.get("soporte_extendido") == "NO" and existing.get("fecha_soporte_extendido") is not None:
            changes["fecha_soporte_extendido"] = None

        if not changes:
            counters["sin_cambios"] += 1
            continue

        assignments = ", ".join(
            f"{column} = :upd_{column}"
            for column in changes
        )

        parameters = {
            f"upd_{column}": value
            for column, value in changes.items()
        }
        parameters["device_id"] = existing["id"]

        db.execute(
            text(f"""
                UPDATE inventario_dispositivos
                SET {assignments}
                WHERE ID = :device_id
            """),
            parameters,
        )

        counters["actualizados"] += 1

    return counters

class UploadRequest(BaseModel):
    items: List[Dict[str, Any]]


# Fecha de referencia para EOS no informado; la columna EOS es DATE NOT NULL.
EOS_SIN_DEFINIR = date(2099, 12, 31)


ESTADOS = {
    "activo": "Activo", "activos": "Activo",
    "inactivo": "Inactivo", "inactivos": "Inactivo",
    # "Obsoluto" es un error de tipeo frecuente en el Excel.
    "obsoleto": "Obsoleto", "obsoletos": "Obsoleto",
    "obsoluto": "Obsoleto", "obsolutos": "Obsoleto",
    "retirado": "Retirado", "retirados": "Retirado",
}
SOPORTES = {"vigente": "Vigente", "no vigente": "No Vigente"}

# Rango de un EOS coherente; fuera de él (o sin formato reconocible) queda "EOS sin definir".
EOS_MINIMO = date(1990, 1, 1)


def eos_valido(value):
    """Fecha EOS real y coherente, o None si no se reconoce o está fuera de rango."""
    try:
        parsed = normalize_eos(value)
    except (ValueError, TypeError):
        return None
    return parsed if EOS_MINIMO <= parsed < EOS_SIN_DEFINIR else None


def eos_de_carga(value):
    """EOS de una fila de carga o edición.

    - Fecha real (1990 a 2099)                      -> esa fecha.
    - 31/12/2099 o "Sin definir" escritos a propósito -> 2099-12-31 (sí sobrescribe).
    - Texto no reconocible o fuera de rango          -> None: no cambia el EOS que ya tenía
      el equipo; un equipo nuevo queda con 2099-12-31 (save_inventory_items).
    """
    parsed = eos_valido(value)
    if parsed is not None:
        return parsed
    if str(value).strip().lower() in {"sin definir", "eos sin definir"}:
        return EOS_SIN_DEFINIR
    try:
        return EOS_SIN_DEFINIR if normalize_eos(value) == EOS_SIN_DEFINIR else None
    except (ValueError, TypeError):
        return None


def hoy_ecuador():
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("America/Guayaquil")).date()
    except Exception:
        return date.today()


def soporte_por_eos(eos):
    """Soporte Fabricante según el EOS final del equipo.

    EOS sin definir (2099-12-31) o EOS hoy/futuro = Vigente; EOS ya pasado = No Vigente.
    """
    if isinstance(eos, datetime):
        eos = eos.date()
    if not isinstance(eos, date) or eos >= EOS_SIN_DEFINIR:
        return "Vigente"
    return "Vigente" if eos >= hoy_ecuador() else "No Vigente"


SOPORTE_EXTENDIDO = {"si": "SI", "sí": "SI", "s": "SI", "yes": "SI", "no": "NO", "n": "NO"}


def normalize_soporte_extendido(value):
    """SI o NO (acepta Sí, si, S, No, N...); cualquier otro valor es un error."""
    key = re.sub(r"\s+", " ", str(value)).strip().casefold()
    if key not in SOPORTE_EXTENDIDO:
        raise ValueError(f"Soporte Extendido debe ser SI o NO (llegó '{value}')")
    return SOPORTE_EXTENDIDO[key]


def fecha_soporte_extendido(value):
    """Fecha de soporte extendido válida (desde 1990) o error."""
    try:
        parsed = normalize_eos(value)
    except (ValueError, TypeError):
        parsed = None
    if parsed is None or parsed < EOS_MINIMO or parsed.year > 2100:
        raise ValueError(
            f"Fecha Soporte Extendido no válida: '{value}'. Usa por ejemplo 31/12/2027 o 2027-12-31"
        )
    return parsed


def fecha_opcional(value, etiqueta):
    """Fecha de licencia o blades válida (1990 a 2100) o error."""
    try:
        parsed = normalize_eos(value)
    except (ValueError, TypeError):
        parsed = None
    if parsed is None or parsed < EOS_MINIMO or parsed.year > 2100:
        raise ValueError(f"{etiqueta} no válida: '{value}'. Usa por ejemplo 31/12/2027 o 2027-12-31")
    return parsed


def entero_en_rango(value, etiqueta, maximo):
    """Número entero de 0 a maximo; acepta '4', '4.0' y '4%'."""
    match = re.fullmatch(r"(\d{1,4})(?:[.,]0+)?\s*%?", str(value).strip())
    if not match or int(match.group(1)) > maximo:
        raise ValueError(f"{etiqueta} debe ser un número entero de 0 a {maximo} (llegó '{value}')")
    return int(match.group(1))


def normalize_estado(value):
    value = re.sub(r"\s+", " ", str(value)).strip()
    return ESTADOS.get(value.casefold(), value.title())


def normalize_soporte(value):
    value = re.sub(r"\s+", " ", str(value)).strip()
    return SOPORTES.get(value.casefold(), value.title())


def validate_row(raw_row):
    cleaned = {}
    ignored = []
    estado_soporte = None

    for original_key, value in raw_row.items():
        key = canonical_column(original_key)
        if key not in ALLOWED_COLUMNS:
            ignored.append(str(original_key))
            continue

        # Un guion es un marcador de campo vacío, nunca un valor de inventario.
        # Aplica tanto para archivos CSV como para edición manual/PATCH.
        raw_text = "" if value is None else str(value).strip()
        if not raw_text or raw_text in {"-", "–", "—"}:
            # EOS vacío = sin dato nuevo (no borra el que ya tiene el equipo).
            cleaned[key] = None
            continue

        if key == "eos":
            cleaned[key] = eos_de_carga(value)
            continue

        if key == "fecha_soporte_extendido":
            cleaned[key] = fecha_soporte_extendido(value)
            continue

        if key in DATE_COLUMNS:
            cleaned[key] = fecha_opcional(value, DATE_COLUMNS[key])
            continue

        if key in INTEGER_COLUMNS:
            cleaned[key] = entero_en_rango(value, *INTEGER_COLUMNS[key])
            continue

        if not isinstance(value, str):
            value = str(value)
        value = value.strip()

        if key == "serial":
            value = value.upper()
        elif key == "fabricante":
            value = value.title()
        elif key == "estado":
            # "Activo/Vigente" se separa: estado = Activo, soporte_fabricante = Vigente.
            first, _, rest = value.partition("/")
            value = normalize_estado(first)
            if rest.strip():
                estado_soporte = rest.strip()
        elif key == "soporte_fabricante":
            value = normalize_soporte(value)
        elif key == "soporte_extendido":
            value = normalize_soporte_extendido(value)
        elif key in (
            "especialidad", "plataforma", "tipo", "criticidad",
            "infraestructura", "ciudad", "localidad", "region",
        ):
            # Quitar espacios no significativos para uniformizar ciudades/localidades.
            value = re.sub(r"\s+", " ", value).title()

        if key == "mask":
            value = value.replace("$", ".")
        if key == "dispositivo":
            value = " ".join(value.splitlines()).strip()

        # "CAC" es una sigla corporativa: no convertirla a "Cac" al
        # normalizar ciudades, localidades o campos importados desde Excel.
        value = re.sub(r"\bCAC\b", "CAC", value, flags=re.IGNORECASE)

        if len(value) > TEXT_COLUMNS[key]:
            raise ValueError(
                f"'{key}' supera los {TEXT_COLUMNS[key]} caracteres"
            )
        cleaned[key] = value

    # Estado antiguo "Activo/Vigente": si no llega la columna soporte_fabricante, se toma
    # de lo que va después de la barra (solo Vigente / No Vigente).
    if estado_soporte and not cleaned.get("soporte_fabricante"):
        soporte = normalize_soporte(estado_soporte)
        if soporte in SOPORTES.values():
            cleaned["soporte_fabricante"] = soporte

    # El soporte se calcula siempre desde el EOS (manda sobre lo que diga el archivo).
    # Al guardar se recalcula con el EOS final del equipo (save_inventory_items / edición web).
    if cleaned.get("eos") is not None:
        cleaned["soporte_fabricante"] = soporte_por_eos(cleaned["eos"])
    else:
        # Sin EOS nuevo, el soporte se recalcula al guardar con el EOS del equipo.
        cleaned.pop("soporte_fabricante", None)

    validar_soporte_extendido(cleaned)
    return cleaned, ignored


def validar_soporte_extendido(cleaned):
    """Reglas de Soporte Extendido para una fila (CSV, carga manual o edición web).

    - SI  -> la Fecha Soporte Extendido es obligatoria en la misma fila.
    - NO  -> no admite fecha (al guardar se borra la que tuviera el equipo).
    - Solo fecha, sin Soporte Extendido -> se entiende SI.
    """
    soporte = cleaned.get("soporte_extendido")
    fecha = cleaned.get("fecha_soporte_extendido")
    if soporte is None and fecha is not None:
        cleaned["soporte_extendido"] = soporte = "SI"
    if soporte == "SI" and fecha is None:
        raise ValueError("Con Soporte Extendido SI la Fecha Soporte Extendido es obligatoria")
    if soporte == "NO" and fecha is not None:
        raise ValueError("La Fecha Soporte Extendido solo se llena cuando Soporte Extendido es SI")


@router.post("/upload/manual")
def upload_manual(
    payload: UploadRequest,
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    if not payload.items:
        raise HTTPException(
            status_code=400,
            detail="Debe enviar al menos un dispositivo.",
        )

    if len(payload.items) > 500:
        raise HTTPException(
            status_code=400,
            detail="Máximo 500 registros por solicitud.",
        )

    validated = []
    errors = []
    ignored_columns = set()

    # Validar todo antes de insertar
    for index, row in enumerate(payload.items, start=1):
        try:
            cleaned, ignored = validate_row(row)
            validated.append(cleaned)
            ignored_columns.update(ignored)
        except ValueError as exc:
            errors.append({
                "fila": index,
                "error": str(exc),
            })

    if errors:
        raise HTTPException(
            status_code=422,
            detail={
                "mensaje": "Existen registros inválidos.",
                "errores": errors,
                "insertados": 0,
            },
        )

    try:
        set_audit_context(db, current.username, "CARGA_MANUAL")
        counters = save_inventory_items(db, validated)
        db.commit()

        return {
            "mensaje": "Carga completada correctamente.",
            **counters,
            "columnas_ignoradas": sorted(ignored_columns),
            "total_procesados": len(validated),
        }
    
    except SQLAlchemyError as exc:
            db.rollback()
    
            raise HTTPException(
                status_code=500,
                detail="No fue posible completar la importación.",
            ) from exc

# ============================================================
# PREVISUALIZACIÓN DE ARCHIVOS CSV
# POST /assets/upload/preview
# ============================================================

MAX_CSV_SIZE = 5 * 1024 * 1024
MAX_CSV_ROWS = 500


@router.post("/upload/preview")
async def preview_csv(
    file: UploadFile = File(...),
    delimiter: str = Form("auto"),
):
    filename = file.filename or ""

    if not filename.lower().endswith(".csv"):
        raise HTTPException(
            status_code=400,
            detail="Solo se permiten archivos CSV.",
        )

    try:
        content = await file.read(MAX_CSV_SIZE + 1)

        if len(content) > MAX_CSV_SIZE:
            raise HTTPException(
                status_code=413,
                detail="El archivo supera el límite de 5 MB.",
            )

        try:
            decoded = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            # Excel en español guarda "CSV (delimitado por comas)" en Windows-1252.
            decoded = content.decode("cp1252", errors="replace")

        allowed_delimiters = {"$", ",", ";", "\t", "|"}
        if delimiter == "tab":
            delimiter = "\t"
        if delimiter != "auto" and delimiter not in allowed_delimiters:
            raise HTTPException(status_code=400, detail="Delimitador CSV no permitido.")

        if delimiter == "auto":
            sample = decoded[:16384]
            try:
                detected = csv.Sniffer().sniff(sample, delimiters="$;,|\t")
                delimiter = detected.delimiter
            except csv.Error:
                # Fallback: encabezados conocidos, sin dividir campos entrecomillados.
                header = next(csv.reader(io.StringIO(decoded)), [])
                candidates = []
                for candidate in ("$", ",", ";", "\t", "|"):
                    cells = next(csv.reader(io.StringIO(decoded), delimiter=candidate), [])
                    matches = sum(canonical_column(cell) in ALLOWED_COLUMNS for cell in cells)
                    candidates.append((matches, candidate))
                best = max(candidates, key=lambda x: x[0])
                if best[0] < 2:
                    raise HTTPException(status_code=400, detail="No se pudo detectar el delimitador. Selecciónalo manualmente.")
                delimiter = best[1]

        # Excel suele exportar columnas sin nombre y totalmente vacías al final.
        # Solo se descartan si NINGUNA fila contiene datos en esas posiciones.
        parsed_rows = list(csv.reader(
            io.StringIO(decoded), delimiter=delimiter, quotechar='"', strict=True
        ))
        if not parsed_rows:
            raise HTTPException(status_code=400, detail="El CSV no contiene encabezados.")
        headers = parsed_rows[0]
        keep_columns = len(headers)
        while keep_columns > 0 and not str(headers[keep_columns - 1]).strip():
            index = keep_columns - 1
            if any(len(row) > index and str(row[index]).strip() for row in parsed_rows[1:]):
                break
            keep_columns -= 1
        empty_columns_removed = len(headers) - keep_columns
        if empty_columns_removed:
            if any(any(str(v).strip() for v in row[keep_columns:]) for row in parsed_rows[1:]):
                raise HTTPException(status_code=400, detail="Existen columnas sin encabezado que contienen datos.")
            rebuilt = io.StringIO()
            writer = csv.writer(rebuilt, delimiter=delimiter, quotechar='"', lineterminator="\n")
            for row in parsed_rows:
                writer.writerow(row[:keep_columns])
            decoded_for_reader = rebuilt.getvalue()
        else:
            decoded_for_reader = decoded

        reader = csv.DictReader(
            io.StringIO(decoded_for_reader), delimiter=delimiter, quotechar='"', strict=True
        )

        if not reader.fieldnames:
            raise HTTPException(
                status_code=400,
                detail="El CSV no contiene encabezados.",
            )

        original_columns = [
            str(column).strip()
            for column in reader.fieldnames
            if column is not None
        ]

        normalized_columns = [
            canonical_column(column)
            for column in original_columns
        ]

        if len(normalized_columns) != len(set(normalized_columns)):
            duplicates = sorted({name for name in normalized_columns if normalized_columns.count(name) > 1})
            raise HTTPException(
                status_code=400,
                detail="El CSV contiene columnas duplicadas: " + ", ".join(name or "(vacía)" for name in duplicates),
            )

        valid_columns = [
            column
            for column in original_columns
            if canonical_column(column) in ALLOWED_COLUMNS
        ]

        ignored_columns = [
            column
            for column in original_columns
            if canonical_column(column) not in ALLOWED_COLUMNS
        ]

        records = []
        errors = []

        for index, raw_row in enumerate(reader, start=2):

            if index > MAX_CSV_ROWS + 1:
                raise HTTPException(
                    status_code=400,
                    detail="El CSV supera el máximo de 500 filas.",
                )

            if None in raw_row:
                errors.append({
                    "fila": index,
                    "error": "La fila contiene más valores que encabezados.",
                })
                continue

            if any(value is None for value in raw_row.values()):
                errors.append({
                    "fila": index,
                    "error": (
                        "La fila tiene menos columnas que el encabezado. "
                        "Verifica el delimitador y las comillas del CSV."
                    ),
                })
                continue

            if all(
                value is None or not str(value).strip()
                for value in raw_row.values()
            ):
                continue

            try:
                cleaned, _ = validate_row(raw_row)

                # Convertir fechas para que el JSON sea serializable.
                serialized = {
                    key: (
                        value.isoformat()
                        if isinstance(value, (date, datetime))
                        else value
                    )
                    for key, value in cleaned.items()
                }

                records.append({
                    "fila": index,
                    "datos": serialized,
                })

            except ValueError as exc:
                errors.append({
                    "fila": index,
                    "error": str(exc),
                })

        identities = {}
        repeated_identities = []
        missing_serial = 0
        bad_identity = INVALID_SERIALS | {"", "-"}
        for record in records:
            data = record["datos"]
            serial = str(data.get("serial") or "").strip().upper()
            fabricante = str(data.get("fabricante") or "").strip().upper()
            if serial in bad_identity:
                missing_serial += 1
            if serial not in bad_identity and fabricante not in bad_identity:
                identity = (fabricante, serial)
                if identity in identities:
                    repeated_identities.append({
                        "fila_primera": identities[identity],
                        "fila_repetida": record["fila"],
                        "fabricante": fabricante,
                        "serial": serial,
                    })
                else:
                    identities[identity] = record["fila"]

        return {
            "archivo": filename,
            "columnas_vacias_omitidas": empty_columns_removed,
            "sin_serial_valido": missing_serial,
            "identidades_repetidas": repeated_identities,
            "delimitador_detectado": "TAB" if delimiter == "\t" else delimiter,
            "columnas_validas": valid_columns,
            "columnas_ignoradas": ignored_columns,
            "total_validos": len(records),
            "total_errores": len(errors),
            "registros_validos": records,
            "errores": errors,
        }

    except csv.Error as exc:
        raise HTTPException(
            status_code=400,
            detail="El archivo CSV contiene un formato inválido.",
        ) from exc

    finally:
        await file.close()

# ============================================================
# CONFIRMAR IMPORTACIÓN CSV
# POST /assets/upload/confirm
# ============================================================

@router.post("/upload/confirm")
def confirm_csv(
    payload: UploadRequest,
    db: Session = Depends(get_assets_db),
    current: Usuario = Depends(get_current_user),
):
    if not payload.items:
        raise HTTPException(
            status_code=400,
            detail="No existen registros para importar.",
        )

    if len(payload.items) > MAX_CSV_ROWS:
        raise HTTPException(
            status_code=400,
            detail="Máximo 500 registros por importación.",
        )

    validated = []
    errors = []
    ignored_columns = set()

    for index, row in enumerate(payload.items, start=1):
        try:
            cleaned, ignored = validate_row(row)
            validated.append(cleaned)
            ignored_columns.update(ignored)

        except ValueError as exc:
            errors.append({
                "fila": index,
                "error": str(exc),
            })

    if errors:
        raise HTTPException(
            status_code=422,
            detail={
                "mensaje": "La importación contiene registros inválidos.",
                "insertados": 0,
                "errores": errors,
            },
        )

    try:
        set_audit_context(db, current.username, "CARGA_CSV")
        counters = save_inventory_items(db, validated)

        db.commit()

        return{
            "mensaje": "Importación completada correctamente.",
            **counters,
            "columnas_ignoradas": sorted(ignored_columns),
            "total_procesados": len(validated),
        }

    except Exception as exc:
            db.rollback()
    
            import traceback
    
            print("\n========== ERROR CONFIRM CSV ==========", flush=True)
            traceback.print_exc()
            print("=======================================\n", flush=True)
    
            raise HTTPException(
                status_code=500,
                detail="No fue posible completar la importación.",
            ) from exc
