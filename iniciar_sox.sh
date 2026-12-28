#!/bin/bash
# Levanta el sistema SOX si no está activo. Pensado para crontab de root:
#
#   ##si el servidor se reinicia, vuelve a levantar el sistema SOX (API y nginx)
#   @reboot sleep 60 && /data/sisauto/Proyecto_Sox/sox-dashboard/iniciar_sox.sh >> /var/log/sox_arranque.log 2>&1
#
# - Si la API ya responde, no hace nada: se puede ejecutar varias veces.
# - La API siempre corre con el usuario sisauto, aunque lo lance root.
# - No detiene procesos ni ejecuta el extractor de Check Point.
# Termina con código 0 si todo quedó activo y 1 si algo falló.

USUARIO="${SOX_USUARIO:-sisauto}"
BACKEND="${SOX_BACKEND:-/data/sisauto/Proyecto_Sox/sox-dashboard/backend}"
PUERTO="${SOX_PUERTO:-8000}"
INTENTOS="${SOX_INTENTOS:-5}"        # veces que intenta levantar la API
ESPERA="${SOX_ESPERA:-60}"           # segundos que espera la respuesta en cada intento
PAUSA="${SOX_PAUSA:-30}"             # segundos entre intentos

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') [SOX] $*"; }

api_activa() {
    curl -fs --noproxy '*' --max-time 5 "http://127.0.0.1:${PUERTO}/health" >/dev/null 2>&1
}

puerto_ocupado() {
    (exec 3<>"/dev/tcp/127.0.0.1/${PUERTO}") 2>/dev/null
}

# 9>&- : la API no debe heredar el candado de este script.
lanzar_api() {
    local orden="cd '${BACKEND}' && { nohup .venv/bin/python -m uvicorn main:app --host 0.0.0.0 --port ${PUERTO} >> uvicorn.log 2>&1 < /dev/null & }"
    if [ "$(id -u)" -eq 0 ]; then
        runuser -l "$USUARIO" -s /bin/bash -c "$orden" 9>&-
    else
        bash -c "$orden" 9>&-
    fi
}

levantar_api() {
    local intento segundos
    if api_activa; then
        log "API: ya estaba activa en el puerto ${PUERTO}."
        return 0
    fi
    if [ ! -x "${BACKEND}/.venv/bin/python" ]; then
        log "API: ERROR, no existe ${BACKEND}/.venv/bin/python."
        return 1
    fi
    for ((intento = 1; intento <= INTENTOS; intento++)); do
        if puerto_ocupado; then
            log "API: el puerto ${PUERTO} está ocupado; se espera su respuesta sin lanzar otra."
        else
            log "API: no está activa, levantando (intento ${intento} de ${INTENTOS})..."
            lanzar_api
        fi
        for ((segundos = 0; segundos < ESPERA; segundos += 2)); do
            sleep 2
            if api_activa; then
                log "API: activa en el puerto ${PUERTO}."
                return 0
            fi
        done
        [ "$intento" -lt "$INTENTOS" ] && sleep "$PAUSA"
    done
    log "API: ERROR, no respondió. Revisar ${BACKEND}/uvicorn.log"
    return 1
}

levantar_nginx() {
    if systemctl is-active --quiet nginx; then
        log "nginx: ya estaba activo."
        return 0
    fi
    if [ "$(id -u)" -ne 0 ]; then
        log "nginx: no está activo y se necesita root (sudo) para levantarlo."
        return 1
    fi
    log "nginx: no está activo, levantando..."
    if systemctl start nginx; then
        log "nginx: activo."
        return 0
    fi
    log "nginx: ERROR al iniciar. Revisar: sudo nginx -t"
    return 1
}

# Candado: evita dos ejecuciones a la vez (se libera solo al terminar).
exec 9<"$0"
if ! flock -n 9; then
    log "Ya hay otra ejecución en curso; no se hace nada."
    exit 0
fi

estado=0
log "Verificando el sistema SOX..."
levantar_nginx || estado=1
levantar_api || estado=1
if [ "$estado" -eq 0 ]; then log "Sistema SOX activo."; else log "Sistema SOX con errores."; fi
exit "$estado"
