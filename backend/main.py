"""API unificada HITSS: autenticación, SOX (incluido control 7) y Assets.

Ejecutar desde el directorio backend_integrado: uvicorn main:app --host 0.0.0.0 --port 8000
"""
import os
from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

load_dotenv()
from auth.auth import router as auth_router
from auth.users import router as users_router
from auth.dependencies import require_sox_access, require_assets_access
from routes.sox import router as sox_router
from routes.assets import router as assets_router

# Módulo nuevo: si falla al cargar (archivo faltante, dependencia, etc.) la API
# sigue arrancando sin él, para no bloquear el login ni los demás módulos.
try:
    from auth.dependencies import require_activos_expuestos_access
    from routes.activos_expuestos import router as activos_expuestos_router
except Exception as exc:  # noqa: BLE001
    import traceback
    print(f"[activos-expuestos] módulo deshabilitado, no se pudo cargar: {exc!r}")
    traceback.print_exc()
    activos_expuestos_router = None

try:
    from auth.dependencies import require_tac_checkpoint_access
    from routes.tac_checkpoint import router as tac_checkpoint_router
except Exception as exc:  # noqa: BLE001
    import traceback
    print(f"[tac-checkpoint] módulo deshabilitado, no se pudo cargar: {exc!r}")
    traceback.print_exc()
    tac_checkpoint_router = None

app = FastAPI(title="HITSS / SOX Dashboard API", version="1.1.0", swagger_ui_parameters={"defaultModelsExpandDepth": -1})

# Exigir una lista precisa de orígenes para habilitar cookies/credenciales.
_origins = [x.strip() for x in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if x.strip()]
if "*" in _origins:
    raise RuntimeError("CORS_ORIGINS no puede contener '*' con credenciales habilitadas")
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)

app.include_router(auth_router)
app.include_router(users_router)
# No cambiar las rutas internas: son consumidas por el frontend actual.
app.include_router(sox_router, dependencies=[Depends(require_sox_access)])
app.include_router(assets_router, dependencies=[Depends(require_assets_access)])
if activos_expuestos_router is not None:
    app.include_router(activos_expuestos_router, dependencies=[Depends(require_activos_expuestos_access)])
if tac_checkpoint_router is not None:
    app.include_router(tac_checkpoint_router, dependencies=[Depends(require_tac_checkpoint_access)])

@app.get("/", tags=["Salud"])
def root():
    return {"message": "SOX Backend funcionando correctamente", "version": "1.1.0"}

@app.get("/health", tags=["Salud"])
def health():
    # No simula una comprobación de bases externas.
    return {"status": "up"}


@app.on_event("startup")
def start_reminder_scheduler():
    """Recordatorios y alertas automáticas por control (correos.json > automatico / calendario).
    No envía nada mientras "automatico.activo" sea false. Desactivable con SOX_SCHEDULER_DISABLED=true."""
    if os.getenv("SOX_SCHEDULER_DISABLED", "false").strip().lower() == "true":
        return
    from services.sox.common import reminder_scheduler, reply_service
    reminder_scheduler.start()
    # Respuestas a correos con código (formatos.json): revisión del buzón cada N minutos.
    reply_service.start()
    # Activos expuestos: búsqueda diaria de CVEs nuevos en GCVE (si el módulo cargó).
    if activos_expuestos_router is not None:
        try:
            from routes.activos_expuestos.cves_rpa import iniciar_programacion
            iniciar_programacion()
        except Exception as exc:  # noqa: BLE001
            print(f"[activos-expuestos/cves-rpa] no se pudo programar: {exc!r}")
