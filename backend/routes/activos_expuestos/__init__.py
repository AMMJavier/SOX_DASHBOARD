from fastapi import APIRouter

from .cargas import router as cargas_router
from .cves import router as cves_router
from .cves_evidencias import router as cves_evidencias_router
from .cves_rpa import router as cves_rpa_router
from .dashboard import router as dashboard_router
from .historial import router as historial_router
from .inventario import router as inventario_router

router = APIRouter(prefix="/activos-expuestos", tags=["Activos expuestos"])

router.include_router(dashboard_router)
router.include_router(inventario_router)
router.include_router(cargas_router)
router.include_router(historial_router)
router.include_router(cves_router)
router.include_router(cves_evidencias_router)
router.include_router(cves_rpa_router)
