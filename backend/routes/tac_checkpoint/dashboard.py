from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from database.assets_database import get_assets_db
from services.tac_checkpoint.repository import dashboard

from .common import db_error

router = APIRouter()


@router.get("/dashboard")
def resumen(
    entidad: Optional[str] = Query(default=None, pattern="^(CHECK_POINT|EBTEL)$"),
    db: Session = Depends(get_assets_db),
):
    """Tarjetas y gráficos: casos abiertos, sin atender, en atención, cerrados, promedio de
    atención (días de los cerrados), ingresados vs cerrados por mes (12 meses), antigüedad de
    los abiertos, casos por solicitante y los 5 abiertos más antiguos. entidad filtra por
    Check Point o Ebtel (sin entidad: todas, con el reparto en por_entidad)."""
    try:
        return dashboard(db, entidad)
    except SQLAlchemyError as exc:
        raise db_error(exc)
