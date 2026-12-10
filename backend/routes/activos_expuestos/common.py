from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError


def db_error(exc: SQLAlchemyError) -> HTTPException:
    print(f"[activos-expuestos] error de base de datos: {exc.__class__.__name__}: {exc}")
    return HTTPException(
        status_code=503,
        detail=(
            "No se pudo consultar PostgreSQL (tablas aplicaciones_expuestas_activos / "
            "aplicaciones_expuestas_historial). Revise que el script SQL del módulo esté ejecutado."
        ),
    )
