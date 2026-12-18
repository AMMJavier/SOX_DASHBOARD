"""Carga de la matriz "Seguimiento de casos Check Point" (Excel .xlsx o CSV).

- Se busca la hoja y la fila de encabezado que reconocen más columnas; los encabezados
  se comparan sin tildes, mayúsculas ni signos ("N.º caso" = "n_o_caso").
- Cada fila es de una entidad (Check Point o Ebtel): la de la columna «Entidad» si el archivo
  la trae, o la que se eligió al cargar.
- La llave es entidad + N.º de caso (numero_requerimiento, sin distinguir mayúsculas ni espacios):
    * si no existe, se crea el caso;
    * si existe, solo se actualizan los campos que cambiaron (cada cambio queda en el historial);
    * una celda vacía NO borra el dato guardado.
- Las columnas calculadas del Excel (días abierto, tiempos, cumplimientos, días sin
  actualización) se ignoran: el portal las calcula.
- analizar() no escribe nada (vista previa); aplicar() guarda todo en una transacción,
  con un savepoint por fila para que una fila con error no tumbe las demás.
"""
import csv
import hashlib
import io
import re
import unicodedata
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from services.activos_expuestos.archivo_reader import ArchivoError, normalize_header, xlsx_sheets
from services.tac_checkpoint.repository import (
    DATE_FIELDS, DATETIME_FIELDS, EDITABLE, ENTIDAD_DEFECTO, ETIQUETAS, NUMBER_FIELDS, SELECT_CASOS, SEVERIDADES,
    TABLE,
    ValidacionError, hoy, log_events, parse_datetime, rows, texto_historial, validar,
)

CARGAS_TABLE = "tac_checkpoint_cargas"
MAX_BYTES = 10 * 1024 * 1024
MAX_FILAS = 5000
_HEADER_SCAN_ROWS = 30

# Encabezados aceptados (ya normalizados) para cada campo de la tabla.
ALIAS: Dict[str, Tuple[str, ...]] = {
    "entidad": ("entidad", "proveedor", "fabricante"),
    "numero_requerimiento": ("n_o_caso", "no_caso", "n_caso", "nro_caso", "numero_caso", "numero_de_caso", "caso",
                             "numero_requerimiento", "numero_de_requerimiento", "n_requerimiento",
                             "n_o_requerimiento", "requerimiento", "ticket", "case_number", "case"),
    "asunto": ("subject", "asunto"),
    "descripcion": ("descripcion_del_incidente", "descripcion", "description"),
    "fecha_apertura": ("fecha_apertura", "fecha_de_apertura", "fecha_ingreso", "fecha_de_ingreso"),
    "severidad": ("severidad", "severity", "prioridad"),
    "estado_detalle": ("estado", "status", "estado_check_point"),
    "motivo_abierto": ("motivo_sigue_abierto", "motivo_abierto"),
    "fecha_primera_respuesta": ("fecha_primera_respuesta", "fecha_de_primera_respuesta"),
    "compromiso_respuesta_horas": ("compromiso_respuesta_h", "compromiso_respuesta_horas",
                                   "compromiso_primera_respuesta_h", "compromiso_respuesta"),
    "fecha_ultima_actualizacion": ("fecha_ultima_actualizacion", "fecha_de_ultima_actualizacion"),
    "acciones_realizadas": ("acciones_realizadas",),
    "acciones_pendientes": ("acciones_pendientes",),
    "responsable_siguiente": ("responsable_siguiente_accion", "responsable_siguiente", "responsable"),
    "proximo_seguimiento": ("proximo_seguimiento",),
    "fecha_estimada_solucion": ("fecha_estimada_solucion", "fecha_estimada_de_solucion"),
    "fecha_finalizacion": ("fecha_resolucion_real", "fecha_resolucion", "fecha_finalizacion",
                           "fecha_de_finalizacion"),
    "compromiso_resolucion_dias": ("compromiso_resolucion_dias", "compromiso_resolucion"),
    "impacto_operativo": ("impacto_operativo",),
    "mitigacion_temporal": ("mitigacion_temporal",),
    "escalamiento": ("escalamiento",),
    "solicitante": ("solicitante",),
    "comentario": ("observaciones_fuente_compromiso_proveedor", "observaciones", "comentario", "comentarios"),
}
_CAMPO_POR_ALIAS = {alias: campo for campo, aliases in ALIAS.items() for alias in aliases}

# Columnas que en el Excel son fórmulas: el portal las calcula, no se importan.
CALCULADAS = {
    "dias_abierto", "sla_de_atencion_dias", "sla_de_atencion", "tiempo_primera_respuesta_h",
    "cumplimiento_respuesta", "dias_sin_actualizacion", "tiempo_resolucion_dias", "cumplimiento_resolucion",
}

# Textos que equivalen a "sin dato" en columnas de fecha o número.
_VACIO = re.compile(r"^(n/?a|na|-+|—|–|ninguno|ninguna|sin fecha|sin dato|pendiente|no aplica|no definido|tbd|"
                    r"por definir|por confirmar)$|^no hay\b", re.IGNORECASE)
_CERRADO = re.compile(r"cerrad|resuelt|solucionad|finalizad|closed|resolved")
_DELIMITADORES = {",": "coma (,)", ";": "punto y coma (;)", "\t": "tabulador", "|": "barra vertical (|)"}


def _sin_tildes(value: str) -> str:
    return unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().lower()


# ---------------------------------------------------------------------------
# Lectura del archivo
# ---------------------------------------------------------------------------
def _mapa_encabezado(fila: list) -> Dict[int, str]:
    mapa: Dict[int, str] = {}
    for i, valor in enumerate(fila):
        campo = _CAMPO_POR_ALIAS.get(normalize_header(valor))
        if campo and campo not in mapa.values():
            mapa[i] = campo
    return mapa


def _buscar_encabezado(filas: List[list]) -> Tuple[int, Dict[int, str]]:
    mejor = (-1, {})
    for idx, fila in enumerate(filas[:_HEADER_SCAN_ROWS]):
        mapa = _mapa_encabezado(fila)
        if "numero_requerimiento" in mapa.values() and len(mapa) > len(mejor[1]):
            mejor = (idx, mapa)
    return mejor


def _decodificar(content: bytes) -> str:
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        return content.decode("utf-16")
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ArchivoError("No se pudo leer la codificación del archivo")


def _leer_csv(content: bytes) -> dict:
    texto = _decodificar(content)
    mejor = None
    for delim in _DELIMITADORES:
        filas = list(csv.reader(io.StringIO(texto, newline=""), delimiter=delim))
        idx, mapa = _buscar_encabezado(filas)
        if mejor is None or len(mapa) > len(mejor[2]):
            mejor = (delim, filas, mapa, idx)
    if mejor is None:
        raise ArchivoError("El archivo CSV está vacío")
    return {"filas": mejor[1], "hoja": None, "delimitador": _DELIMITADORES[mejor[0]],
            "encabezado": mejor[3], "mapa": mejor[2]}


def _leer_xlsx(content: bytes) -> dict:
    mejor = None
    for nombre, filas in xlsx_sheets(content):
        idx, mapa = _buscar_encabezado(filas)
        if mejor is None or len(mapa) > len(mejor["mapa"]):
            mejor = {"filas": filas, "hoja": nombre, "delimitador": None, "encabezado": idx, "mapa": mapa}
    if mejor is None:
        raise ArchivoError("El Excel no tiene hojas")
    return mejor


def leer(nombre: str, content: bytes) -> dict:
    """Filas del archivo con el encabezado ya reconocido."""
    nombre_l = (nombre or "").lower()
    if not content:
        raise ArchivoError("El archivo está vacío")
    if len(content) > MAX_BYTES:
        raise ArchivoError(f"El archivo supera {MAX_BYTES // (1024 * 1024)} MB")
    if nombre_l.endswith(".xlsx"):
        data = _leer_xlsx(content)
        data["formato"] = "xlsx"
    elif nombre_l.endswith((".csv", ".txt")):
        data = _leer_csv(content)
        data["formato"] = "csv"
    else:
        raise ArchivoError("Formato no admitido: use Excel (.xlsx) o CSV (.csv)")
    if "numero_requerimiento" not in data["mapa"].values():
        raise ArchivoError("No se encontró la columna «N.º caso» (número de requerimiento) en el encabezado")
    return data


# ---------------------------------------------------------------------------
# Conversión de celdas
# ---------------------------------------------------------------------------
def _es_vacio(valor: str) -> bool:
    return bool(_VACIO.search(valor.strip()))


def _fecha_hora(valor: str) -> Optional[datetime]:
    """Serial de Excel, AAAA-MM-DD [HH:MM[:SS]] o DD/MM/AAAA [HH:MM[:SS]] [a. m./p. m.]."""
    v = valor.strip()
    if re.fullmatch(r"\d{4,6}(\.\d+)?", v):
        serial = float(v)
        if 20000 < serial < 80000:
            momento = datetime(1899, 12, 30) + timedelta(days=serial)
            return (momento + timedelta(seconds=30)).replace(second=0, microsecond=0)
        return None
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?)?", v)
    if m:
        a, mes, d, h, mi, s = m.groups()
        ampm = None
    else:
        m = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})(?:,?\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*"
                         r"(a\.?\s*m\.?|p\.?\s*m\.?)?)?", v, re.IGNORECASE)
        if not m:
            return None
        d, mes, a, h, mi, s, ampm = m.groups()
    hora = int(h or 0)
    if ampm:
        pm = ampm.lower().startswith("p")
        hora = (hora % 12) + (12 if pm else 0)
    try:
        return datetime(int(a), int(mes), int(d), hora, int(mi or 0), int(s or 0))
    except ValueError:
        return None


def convertir(campo: str, valor: Any) -> Tuple[Any, Optional[str]]:
    """(valor convertido o None, aviso). None = celda sin dato (no cambia lo guardado)."""
    if valor is None:
        return None, None
    texto = str(valor).replace("\r\n", "\n").replace("\r", "\n").strip()
    if not texto:
        return None, None
    if len(texto) > 1 and texto[0] == "'" and texto[1] in "=+-@":
        texto = texto[1:]  # el Excel exportado por el portal antepone ' para que no sea fórmula
    etiqueta = ETIQUETAS.get(campo, campo)
    if campo in DATE_FIELDS or campo in DATETIME_FIELDS:
        if _es_vacio(texto):
            return None, None
        momento = _fecha_hora(texto)
        if momento is None:
            return None, f"{etiqueta}: «{texto[:60]}» no es una fecha; se ignoró"
        return (momento if campo in DATETIME_FIELDS else momento.date()), None
    if campo in NUMBER_FIELDS:
        if _es_vacio(texto):
            return None, None
        try:
            numero = float(texto.replace(",", "."))
        except ValueError:
            return None, f"{etiqueta}: «{texto[:60]}» no es un número; se ignoró"
        return round(numero, 2), None
    if campo == "entidad":
        clave = re.sub(r"[^a-z]", "", _sin_tildes(texto))
        if clave == "checkpoint":
            return "CHECK_POINT", None
        if clave == "ebtel":
            return "EBTEL", None
        return None, f"Entidad: «{texto[:40]}» no es Check Point ni Ebtel; se usó la entidad elegida al cargar"
    if campo == "severidad":
        clave = _sin_tildes(texto).upper()
        if clave in SEVERIDADES:
            return clave, None
        return None, f"Severidad: «{texto[:40]}» no es Crítica, Alta, Media ni Baja; se ignoró"
    return texto, None


# ---------------------------------------------------------------------------
# Plan de carga (no escribe)
# ---------------------------------------------------------------------------
def _registros(data: dict) -> Tuple[List[dict], List[str]]:
    filas, mapa, inicio = data["filas"], data["mapa"], data["encabezado"]
    registros, avisos = [], []
    for n, fila in enumerate(filas[inicio + 1:], start=inicio + 2):
        valores, avisos_fila = {}, []
        for i, campo in mapa.items():
            valor, aviso = convertir(campo, fila[i] if i < len(fila) else None)
            if aviso:
                avisos_fila.append(aviso)
            if valor is not None:
                valores[campo] = valor
        if not valores:
            continue  # fila vacía (o solo con fórmulas)
        registros.append({"fila": n, "valores": valores, "avisos": avisos_fila})
        if len(registros) > MAX_FILAS:
            raise ArchivoError(f"El archivo tiene más de {MAX_FILAS} filas con datos")
    return registros, avisos


def _estado_desde_archivo(valores: dict, actual: Optional[dict], today: date) -> Optional[str]:
    """Agrega estado (y fecha de finalización si hace falta) según lo que dice el archivo."""
    if valores.get("fecha_finalizacion"):
        return None  # validar() lo deja CERRADO
    detalle = _sin_tildes(valores.get("estado_detalle") or "")
    if detalle and _CERRADO.search(detalle):
        if actual and actual.get("estado") == "CERRADO":
            return None
        ultima = valores.get("fecha_ultima_actualizacion")
        fin = ultima.date() if isinstance(ultima, datetime) else today
        valores["estado"] = "CERRADO"
        valores["fecha_finalizacion"] = min(fin, today)
        return (f"La columna Estado dice «{valores['estado_detalle']}» y no trae Fecha resolución real: "
                f"se cerró con fecha {valores['fecha_finalizacion'].isoformat()}")
    if actual is None:
        valores["estado"] = "EN_ATENCION" if valores.get("fecha_primera_respuesta") else "SIN_ATENDER"
    elif actual.get("estado") == "SIN_ATENDER" and valores.get("fecha_primera_respuesta"):
        valores["estado"] = "EN_ATENCION"
    return None


def _clave(entidad: str, numero: Any) -> Optional[Tuple[str, str]]:
    numero = str(numero or "").strip().lower()
    return (entidad, numero) if numero else None


def planificar(db: Session, data: dict, entidad: str = ENTIDAD_DEFECTO) -> dict:
    registros, _ = _registros(data)
    today = hoy(db)
    existentes = {_clave(c["entidad"], c["numero_requerimiento"]): c for c in rows(db, SELECT_CASOS)}

    for r in registros:
        r["valores"].setdefault("entidad", entidad)
    ultimo_por_clave: Dict[Tuple[str, str], int] = {}
    for i, r in enumerate(registros):
        clave = _clave(r["valores"]["entidad"], r["valores"].get("numero_requerimiento"))
        if clave:
            ultimo_por_clave[clave] = i

    items = []
    for i, r in enumerate(registros):
        valores = dict(r["valores"])
        numero = valores.get("numero_requerimiento")
        item = {"fila": r["fila"], "entidad": valores["entidad"], "numero_requerimiento": numero,
                "caso_id": None, "accion": "ERROR",
                "cambios": [], "avisos": list(r["avisos"]), "error": None, "_limpio": None}
        items.append(item)
        if not numero:
            item["error"] = "La fila tiene datos pero no tiene N.º caso"
            continue
        clave = _clave(valores["entidad"], numero)
        if ultimo_por_clave[clave] != i:
            item["accion"] = "OMITIDA"
            item["avisos"].append(f"El N.º caso se repite más abajo (fila {registros[ultimo_por_clave[clave]]['fila']}); "
                                  "se usa esa fila")
            continue
        actual = existentes.get(clave)
        if actual:
            valores.pop("numero_requerimiento", None)  # el caso conserva su número tal como está guardado
            item["caso_id"] = actual["id"]
            item["numero_requerimiento"] = actual["numero_requerimiento"]
            # Una celda con solo la fecha (00:00) no pisa la hora ya guardada de ese mismo día.
            for campo in DATETIME_FIELDS:
                nuevo = valores.get(campo)
                if nuevo and (nuevo.hour, nuevo.minute) == (0, 0) and actual.get(campo):
                    try:
                        previo = parse_datetime(actual[campo], campo)
                    except ValidacionError:
                        previo = None
                    if previo and previo.date() == nuevo.date():
                        valores.pop(campo)
        aviso = _estado_desde_archivo(valores, actual, today)
        if aviso:
            item["avisos"].append(aviso)
        try:
            limpio = validar({k: v for k, v in valores.items() if k in EDITABLE}, actual, today)
        except ValidacionError as exc:
            item["error"] = str(exc)
            continue
        if actual:
            cambios = {c: v for c, v in limpio.items()
                       if texto_historial(c, v) != texto_historial(c, actual.get(c))}
            item["accion"] = "ACTUALIZAR" if cambios else "SIN_CAMBIOS"
            item["cambios"] = [{"campo": c, "anterior": texto_historial(c, actual.get(c)),
                                "nuevo": texto_historial(c, v)} for c, v in cambios.items()]
            item["_limpio"] = cambios
        else:
            limpio = {c: v for c, v in limpio.items() if v is not None}
            item["accion"] = "CREAR"
            item["cambios"] = [{"campo": c, "anterior": None, "nuevo": texto_historial(c, v)}
                               for c, v in limpio.items() if c != "numero_requerimiento"]
            item["_limpio"] = limpio

    resumen = {k: sum(1 for it in items if it["accion"] == a) for k, a in (
        ("crear", "CREAR"), ("actualizar", "ACTUALIZAR"), ("sin_cambios", "SIN_CAMBIOS"),
        ("errores", "ERROR"), ("omitidas", "OMITIDA"))}
    resumen["campos"] = sum(len(it["cambios"]) for it in items if it["accion"] == "ACTUALIZAR")
    resumen["filas"] = len(items)
    return {"items": items, "resumen": resumen}


def _columnas(data: dict) -> dict:
    encabezado = data["filas"][data["encabezado"]]
    reconocidas, calculadas, ignoradas = [], [], []
    for i, valor in enumerate(encabezado):
        nombre = str(valor or "").strip()
        if not nombre:
            continue
        if i in data["mapa"]:
            reconocidas.append({"columna": nombre, "campo": data["mapa"][i]})
        elif normalize_header(nombre) in CALCULADAS:
            calculadas.append(nombre)
        else:
            ignoradas.append(nombre)
    return {"reconocidas": reconocidas, "calculadas": calculadas, "ignoradas": ignoradas}


def _publico(plan: dict) -> List[dict]:
    return [{k: v for k, v in it.items() if not k.startswith("_")} for it in plan["items"]]


def analizar(db: Session, nombre: str, content: bytes, entidad: str = ENTIDAD_DEFECTO) -> dict:
    data = leer(nombre, content)
    plan = planificar(db, data, entidad)
    sha = hashlib.sha256(content).hexdigest()
    previa = rows(db, f"SELECT fecha, usuario FROM {CARGAS_TABLE} WHERE sha256 = :sha ORDER BY fecha DESC LIMIT 1",
                  {"sha": sha})
    return {
        "archivo": nombre, "formato": data["formato"], "hoja": data["hoja"], "delimitador": data["delimitador"],
        "fila_encabezado": data["encabezado"] + 1, "columnas": _columnas(data), "resumen": plan["resumen"],
        "items": _publico(plan), "ya_cargado": previa[0] if previa else None, "aplicado": False,
        "entidad": entidad,
    }


# ---------------------------------------------------------------------------
# Aplicar
# ---------------------------------------------------------------------------
def aplicar(db: Session, nombre: str, content: bytes, usuario: str, entidad: str = ENTIDAD_DEFECTO) -> dict:
    data = leer(nombre, content)
    plan = planificar(db, data, entidad)
    nota = f"Carga de archivo: {nombre}"[:4000]
    for it in plan["items"]:
        limpio = it.pop("_limpio")
        if it["accion"] not in ("CREAR", "ACTUALIZAR") or not limpio:
            continue
        try:
            with db.begin_nested():
                if it["accion"] == "CREAR":
                    campos = [c for c in EDITABLE if c in limpio]
                    caso_id = db.execute(text(
                        f"INSERT INTO {TABLE} ({', '.join(campos)}, origen, creado_por) "
                        f"VALUES ({', '.join(':' + c for c in campos)}, 'ARCHIVO', :usuario) RETURNING id"),
                        {**limpio, "usuario": usuario}).scalar()
                    it["caso_id"] = caso_id
                    log_events(db, [{"usuario": usuario, "operacion": "CREACION", "caso_id": caso_id,
                                     "numero_requerimiento": limpio["numero_requerimiento"], "valor_nuevo": nota}])
                else:
                    sets = ", ".join(f"{c} = :{c}" for c in limpio)
                    db.execute(text(f"UPDATE {TABLE} SET {sets}, actualizado_por = :usuario, actualizado_en = NOW() "
                                    "WHERE id = :id"), {**limpio, "usuario": usuario, "id": it["caso_id"]})
                    log_events(db, [{"usuario": usuario, "operacion": "EDICION", "caso_id": it["caso_id"],
                                     "numero_requerimiento": it["numero_requerimiento"], "campo": c["campo"],
                                     "valor_anterior": c["anterior"], "valor_nuevo": c["nuevo"]}
                                    for c in it["cambios"]])
        except IntegrityError as exc:
            it["accion"] = "ERROR"
            it["error"] = ("El N.º caso ya existe en esa entidad" if "ux_tac_cp_casos" in str(exc.orig)
                           else "La base rechazó la fila (revise fechas y estado)")
    resumen = {k: sum(1 for it in plan["items"] if it["accion"] == a) for k, a in (
        ("crear", "CREAR"), ("actualizar", "ACTUALIZAR"), ("sin_cambios", "SIN_CAMBIOS"),
        ("errores", "ERROR"), ("omitidas", "OMITIDA"))}
    resumen["campos"] = sum(len(it["cambios"]) for it in plan["items"] if it["accion"] == "ACTUALIZAR")
    resumen["filas"] = len(plan["items"])
    carga_id = db.execute(text(
        f"INSERT INTO {CARGAS_TABLE} (usuario, entidad, nombre_archivo, sha256, filas, creados, actualizados, sin_cambios, "
        "con_error, campos_cambiados) VALUES (:usuario, :entidad, :nombre, :sha, :filas, :crear, :actualizar, :sin_cambios, "
        ":errores, :campos) RETURNING id"),
        {"usuario": usuario, "entidad": entidad, "nombre": nombre[:255], "sha": hashlib.sha256(content).hexdigest(), **resumen}).scalar()
    db.commit()
    return {
        "archivo": nombre, "formato": data["formato"], "hoja": data["hoja"], "delimitador": data["delimitador"],
        "fila_encabezado": data["encabezado"] + 1, "columnas": _columnas(data), "resumen": resumen,
        "items": plan["items"], "ya_cargado": None, "aplicado": True, "carga_id": carga_id, "entidad": entidad,
    }


def cargas_recientes(db: Session, limite: int = 20) -> List[dict]:
    return rows(db, f"""
        SELECT id, fecha, usuario, entidad, nombre_archivo, filas, creados, actualizados, sin_cambios, con_error,
               campos_cambiados
          FROM {CARGAS_TABLE} ORDER BY fecha DESC, id DESC LIMIT :limite""", {"limite": limite})
