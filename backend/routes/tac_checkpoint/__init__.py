from fastapi import APIRouter

from .cargas import router as cargas_router
from .casos import router as casos_router
from .dashboard import router as dashboard_router
from .evidencias import router as evidencias_router
from .historial import router as historial_router

router = APIRouter(prefix="/tac-checkpoint", tags=["Casos TAC Checkpoint"])

router.include_router(dashboard_router)
router.include_router(casos_router)
router.include_router(evidencias_router)
router.include_router(historial_router)
router.include_router(cargas_router)
