"""Control 7 - AUDITORÍA: muestra paso a paso cómo se extraen de Check Point las VPN externas.

Solo LECTURA: no escribe en Oracle ni en Check Point. La sesión en la API de Check Point se
abre en modo read-only y se cierra al terminar. Usa la misma configuración y la misma consulta
paginada que la plataforma (checkpoint/extract_vpn.py) y aplica la misma regla de separación del
comentario que el trigger de Oracle TRG_FUENTE_CHECKPOINT_TRANSFORM, de modo que lo que ve
auditoría es lo mismo que se carga en FUENTE_CHECKPOINT / CHECKPOINT_TRANSFORM.

Pasos que imprime:
  1. Conexión: URL de la API de gestión, usuario de servicio y verificación TLS
     (la contraseña y el identificador de sesión NUNCA se muestran).
  2. Extracción: comando "show-users" (details-level full) paginado de 50 en 50.
  3. Transformación: el comentario de cada usuario VPN debe tener el formato
     "REQ - SOLICITANTE - GERENTE" (exactamente dos separadores " - " y ninguna parte vacía).
     Las que no cumplen quedan como "VPN sin parametrizar" con su motivo.
  4. Exporta el resultado a CSV para la evidencia.

Uso (en backend, con el entorno virtual de la API activado):
  python3 scripts/c7_auditoria_checkpoint_vpn_externas.py
  python3 scripts/c7_auditoria_checkpoint_vpn_externas.py --csv /tmp/vpn_externas_checkpoint.csv
"""
import argparse
import csv
import sys
from datetime import datetime
from pathlib import Path

import requests

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from checkpoint.extract_vpn import _checkpoint_client  # noqa: E402

PAGINA = 50          # mismo tamaño de página que checkpoint/extract_vpn.py
SEPARADOR = " - "    # mismo separador que el trigger TRG_FUENTE_CHECKPOINT_TRANSFORM


def linea(texto=""):
    print(texto, flush=True)


def titulo(texto):
    linea()
    linea("=" * 78)
    linea(texto)
    linea("=" * 78)


def separar_comentario(comentario):
    """Misma regla que TRG_FUENTE_CHECKPOINT_TRANSFORM: (req, solicitante, gerente, motivo)."""
    texto = comentario or ""
    if not texto.strip():
        return None, None, None, "Comentario vacío"
    partes = texto.count(SEPARADOR)
    if partes == 0:
        return None, None, None, 'Sin separador " - " (formato: REQ - SOLICITANTE - GERENTE)'
    if partes == 1:
        return None, None, None, "Solo 2 partes: falta una (formato: REQ - SOLICITANTE - GERENTE)"
    if partes > 2:
        return None, None, None, 'Más de 3 partes: el separador " - " aparece más de dos veces'
    req, solicitante, gerente = (p.strip() for p in texto.split(SEPARADOR))
    if not (req and solicitante and gerente):
        return None, None, None, "Una de las 3 partes está vacía"
    return req, solicitante, gerente, ""


def main():
    parser = argparse.ArgumentParser(description="Auditoría de la extracción de VPN externas de Check Point (Control 7)")
    parser.add_argument("--csv", default=None, help="Ruta del CSV de evidencia (por defecto en la carpeta actual)")
    args = parser.parse_args()

    ahora = datetime.now()
    salida = Path(args.csv or f"auditoria_vpn_externas_checkpoint_{ahora:%Y%m%d_%H%M%S}.csv")

    titulo("1. CONEXIÓN A LA API DE GESTIÓN DE CHECK POINT")
    client = _checkpoint_client()   # misma configuración que la plataforma (.env)
    linea(f"Fecha/hora de la consulta : {ahora:%Y-%m-%d %H:%M:%S}")
    linea(f"URL de la API             : {client.url}/web_api/")
    linea(f"Usuario de servicio       : {client.username}")
    linea("Contraseña                : ******** (no se muestra)")
    linea(f"Verificación TLS          : {'sí' if client.verify_tls else 'no (CHECKPOINT_VERIFY_TLS=false)'}")
    respuesta = requests.post(f"{client.url}/web_api/login",
                              json={"user": client.username, "password": client.password, "read-only": True},
                              verify=client.verify_tls, timeout=60)
    respuesta.raise_for_status()
    client.sid = respuesta.json()["sid"]
    linea("Resultado                 : sesión abierta en modo SOLO LECTURA (read-only)")

    usuarios = []
    try:
        titulo("2. EXTRACCIÓN DE USUARIOS VPN (comando show-users)")
        linea(f'Comando : POST {client.url}/web_api/show-users')
        linea(f'Cuerpo  : {{"details-level": "full", "limit": {PAGINA}, "offset": <n>}}')
        offset = 0
        while True:
            datos = client.call_api("show-users", {"details-level": "full", "limit": PAGINA, "offset": offset})
            objetos = datos.get("objects", [])
            usuarios.extend(objetos)
            total = datos.get("total", 0)
            linea(f"  Página offset {offset:>5}: recibidos {len(objetos):>3} | acumulados {len(usuarios)} de {total}")
            if len(usuarios) >= total or not objetos:
                break
            offset += PAGINA
        linea(f"Usuarios VPN extraídos : {len(usuarios)}")
    finally:
        client.logout()

    titulo("3. TRANSFORMACIÓN DEL COMENTARIO (REQ - SOLICITANTE - GERENTE)")
    linea("Regla (trigger Oracle TRG_FUENTE_CHECKPOINT_TRANSFORM): el comentario debe tener")
    linea('exactamente dos separadores " - " y ninguna de las 3 partes vacía.')
    linea("Cumple    -> CHECKPOINT_TRANSFORM (REQ, SOLICITANTE, GERENTE).")
    linea('No cumple -> "VPN sin parametrizar" con el motivo.')
    filas = []
    for u in usuarios:
        comentario = u.get("comments", "") or ""
        req, solicitante, gerente, motivo = separar_comentario(comentario)
        filas.append({
            "checkpoint_uid": u.get("uid", ""),
            "nombre_vpn": u.get("name", ""),
            "comentario": comentario,
            "color": u.get("color", ""),
            "req": req or "",
            "solicitante": solicitante or "",
            "gerente": gerente or "",
            "resultado": "PARAMETRIZADA" if not motivo else "SIN PARAMETRIZAR",
            "motivo": motivo,
        })
    ok = sum(1 for f in filas if not f["motivo"])
    linea(f"Parametrizadas     : {ok}")
    linea(f"Sin parametrizar   : {len(filas) - ok}")
    linea(f"Gerentes distintos : {len({f['gerente'].strip().lower() for f in filas if f['gerente']})}")

    titulo("4. RESUMEN Y EVIDENCIA")
    linea(f"Total VPN externas en Check Point : {len(filas)}")
    linea(f"Con gerente asignado (parametrizadas) : {ok}")
    linea("Nota: son los usuarios VPN definidos en Check Point; no son sesiones VPN conectadas.")

    with salida.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(filas[0].keys()) if filas else ["checkpoint_uid"],
                                delimiter=";")
        writer.writeheader()
        writer.writerows(filas)
    linea(f"CSV de evidencia : {salida.resolve()}")


if __name__ == "__main__":
    try:
        main()
    except (requests.RequestException, RuntimeError, KeyError) as exc:
        sys.exit(f"ERROR Check Point: {type(exc).__name__}: {exc}")
