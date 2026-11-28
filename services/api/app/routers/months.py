"""Fecha de inicio de cada mes del espacio: verla, ver qué gastos cambiarían
de mes y elegirla (`app/months.py`)."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic_core import PydanticCustomError
from sqlalchemy.orm import Session

from app import dates
from app.db import get_db
from app.deps import INVALID_PERIOD, member_space
from app.models import Space
from app.months import month_info, preview, set_start
from app.routers.savings_withdrawals import too_large
from app.savings import WithdrawalTooLarge
from app.schemas import (
    MonthOut,
    MonthStartIn,
    MonthStartOut,
    MonthStartPreviewOut,
    parse_spent_on,
)

router = APIRouter(prefix="/spaces/{space_id}/months", tags=["months"])


def path_month(period: str) -> str:
    """El mes de la ruta; uno mal escrito responde `422` como en el resto."""
    try:
        dates.period_bounds(period)
    except ValueError:
        raise INVALID_PERIOD from None
    return period


def invalid(error: ValueError) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error))


@router.get("/{period}")
def read_month(
    period: Annotated[str, Depends(path_month)],
    space: Annotated[Space, Depends(member_space)],
) -> MonthOut:
    """Cuándo empieza y termina el mes, y cuándo empezaría por el día de pago."""
    return month_info(space, period)


@router.get("/{period}/start-preview")
def preview_start(
    period: Annotated[str, Depends(path_month)],
    starts_on: str,
    space: Annotated[Space, Depends(member_space)],
    db: Annotated[Session, Depends(get_db)],
) -> MonthStartPreviewOut:
    """Qué gastos y retiros cambiarían de mes con esa fecha, sin guardar."""
    try:
        day = parse_spent_on(starts_on)
    except PydanticCustomError as error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, error.message()
        ) from None
    try:
        return preview(db, space, period, day)
    except ValueError as error:
        raise invalid(error) from None


@router.put("/{period}/start")
def update_start(
    data: MonthStartIn,
    period: Annotated[str, Depends(path_month)],
    space: Annotated[Space, Depends(member_space)],
    db: Annotated[Session, Depends(get_db)],
) -> MonthStartOut:
    """Elige el día en que empieza el mes (el anterior termina el día antes)
    y mueve los gastos sin rubro y los retiros de los días que cambian de
    mes. Cualquier miembro puede, como con el resto del plan. Con la fecha
    del día de pago, vuelve a la de siempre."""
    try:
        moved = set_start(db, space, period, data.starts_on)
    except ValueError as error:
        db.rollback()
        raise invalid(error) from None
    except WithdrawalTooLarge as error:
        db.rollback()
        raise too_large(error) from None
    db.commit()
    return MonthStartOut(month=month_info(space, period), moved=moved)
