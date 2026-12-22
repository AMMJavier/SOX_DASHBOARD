"""Impacto de un CVE en español: qué consigue un atacante si lo explota.

Se deduce del título y la descripción publicados (en inglés), del CWE y del vector CVSS. Es una
sugerencia: el campo «Impacto» se puede corregir a mano. No agrega nada que la fuente no diga.
"""
import re
from typing import Iterable, List, Optional

_ESCALA = re.compile(r"privilege escalation|escalat\w+ (?:of )?(?:\w+ )?privileges?|elevat\w+ (?:of )?(?:\w+ )?privileges?|"
                     r"gain(?:s|ing)? (?:root|elevated|administrat\w+|system) ")
_COMANDO = re.compile(r"arbitrary (?:\w+ )?commands?|command injection|execut\w+ (?:os |system |shell )?commands?")
_CODIGO = re.compile(r"arbitrary code|code execution|execut\w+ (?:\w+ )?code|code injection")
_OTROS = [
    (re.compile(r"sql injection"), "Inyección SQL: lectura o modificación de la base de datos"),
    (re.compile(r"cross[- ]site scripting|\bxss\b"), "Ejecución de scripts en el navegador de los usuarios (XSS)"),
    (re.compile(r"(?:authentication|authorization|access control) bypass|bypass\w* (?:\w+ )?(?:authentication|authorization|access control)"),
     "Evasión de la autenticación o de los controles de acceso"),
    (re.compile(r"request smuggling"), "Manipulación de solicitudes HTTP (request smuggling)"),
    (re.compile(r"server[- ]side request forgery|\bssrf\b"), "Solicitudes a sistemas internos desde el servidor (SSRF)"),
    (re.compile(r"(?:path|directory) traversal"), "Acceso a archivos fuera del directorio permitido"),
    (re.compile(r"information disclosure|sensitive information|disclos\w+ (?:of )?(?:\w+ )?(?:information|data|memory|credentials)|"
                r"out[- ]of[- ]bounds read|read arbitrary files|leak\w* (?:\w+ )?(?:credentials|information|passwords?)"),
     "Exposición de información sensible"),
    (re.compile(r"denial[- ]of[- ]service|\bdos\b|\bcrash\w*|infinite loop|(?:memory|resource|cpu) (?:exhaustion|consumption)"),
     "Denegación de servicio (caída o bloqueo del servicio)"),
]
_MEMORIA = re.compile(r"use[- ]after[- ]free|buffer overflow|heap overflow|out[- ]of[- ]bounds write|memory corruption")
_NEGADO = re.compile(r"\b(?:not|cannot|no|without|never)\b[^.;,]{0,40}$")
_CWE = {
    "CWE-77": "Ejecución de comandos en el equipo", "CWE-78": "Ejecución de comandos en el equipo",
    "CWE-94": "Ejecución de código", "CWE-89": "Inyección SQL: lectura o modificación de la base de datos",
    "CWE-79": "Ejecución de scripts en el navegador de los usuarios (XSS)",
    "CWE-22": "Acceso a archivos fuera del directorio permitido",
    "CWE-200": "Exposición de información sensible", "CWE-269": "Escalamiento de privilegios",
    "CWE-287": "Evasión de la autenticación o de los controles de acceso",
    "CWE-400": "Denegación de servicio (caída o bloqueo del servicio)",
    "CWE-918": "Solicitudes a sistemas internos desde el servidor (SSRF)",
}


def _dice(patron, texto: str) -> bool:
    return any(not _NEGADO.search(texto[max(0, m.start() - 60):m.start()]) for m in patron.finditer(texto))


def _cia(vector: str) -> Optional[str]:
    """«Impacto alto en confidencialidad, integridad y disponibilidad» según el vector CVSS."""
    m = dict(p.split(":", 1) for p in (vector or "").split("/") if ":" in p)
    grupos = {"alto": [], "bajo": []}
    for nombre, v3, v4 in (("confidencialidad", "C", "VC"), ("integridad", "I", "VI"), ("disponibilidad", "A", "VA")):
        valor = m.get(v4) or m.get(v3)
        if valor in ("H", "C"):
            grupos["alto"].append(nombre)
        elif valor in ("L", "P"):
            grupos["bajo"].append(nombre)
    partes = []
    for nivel, nombres in grupos.items():
        if nombres:
            lista = nombres[0] if len(nombres) == 1 else ", ".join(nombres[:-1]) + " y " + nombres[-1]
            partes.append(f"{nivel} en {lista}")
    return "Impacto " + "; ".join(partes) if partes else None


def impacto(titulo: Optional[str], descripcion: Optional[str], cwes: Iterable[str] = (), vector: str = "") -> Optional[str]:
    """Una consecuencia por línea, o None si la fuente no permite deducir ninguna."""
    t = f"{titulo or ''}. {descripcion or ''}".lower()
    vector = vector or ""
    salida: List[str] = []
    escala, comando = _dice(_ESCALA, t), _dice(_COMANDO, t)
    if escala:
        local = "/AV:L" in vector or re.search(r"local privilege|\blocal (?:\w+ )?(?:user|attacker)", t)
        salida.append("Escalamiento local de privilegios" if local else "Escalamiento de privilegios")
    if comando:
        salida.append("Ejecución de comandos con privilegios elevados" if escala else "Ejecución de comandos en el equipo")
    if _dice(_CODIGO, t):
        remoto = "/AV:N" in vector or re.search(r"remote code execution", t)
        salida.append("Ejecución remota de código" if remoto else "Ejecución de código")
    salida += [texto for patron, texto in _OTROS if _dice(patron, t)]
    if not salida and _dice(_MEMORIA, t):
        salida.append("Corrupción de memoria (puede provocar la caída del servicio)")
    if not salida:
        salida += [_CWE[c] for c in cwes if c in _CWE]
    cia = _cia(vector)
    return "\n".join(list(dict.fromkeys(salida))[:4] + ([cia] if cia else [])) or None
