from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError


def db_error(exc: SQLAlchemyError) -> HTTPException:
    print(f"[tac-checkpoint] error de base de datos: {exc.__class__.__name__}: {exc}", flush=True)
    return HTTPException(
        status_code=503,
        detail=(
            "No se pudo consultar PostgreSQL (tablas tac_checkpoint_casos / tac_checkpoint_evidencias / "
            "tac_checkpoint_historial). Revise que backend/sql/postgres/tac_checkpoint_schema.sql esté ejecutado."
        ),
    )
