"""La fecha en que empieza cada mes de un espacio.

Por defecto un mes empieza el día de pago, pero en la vida real no siempre
se cierra el mes ese día: con pago el 26, un mes se planea el 26 y otro el
30. Al elegir la fecha de inicio de un mes, el corte con el mes anterior se
mueve y, con él, los gastos sin rubro y los retiros de esos días. Los gastos
con rubro siguen en el mes de su rubro.

Funciones sin HTTP, que se prueban con una sesión de base de datos
(principio 10). Todas las consultas filtran por `space_id`.
"""

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import dates
from app.models import (
    BudgetItem,
    Category,
    Expense,
    MonthStart,
    SavingsWithdrawal,
    Space,
)
from app.savings import WithdrawalTooLarge, lock_space, saved_in, withdrawn_in
from app.schemas import MonthOut, MonthStartPreviewOut, MovingExpenseOut


def month_info(space: Space, period: str) -> MonthOut:
    """Cuándo empieza y termina el mes, y si la fecha es la del día de pago."""
    calendar = space.cycle
    start, end = calendar.bounds(period)
    suggested = calendar.suggested_start(period)
    return MonthOut(
        period=period,
        starts_on=start,
        ends_on=end - timedelta(days=1),
        suggested_starts_on=suggested,
        chosen=start != suggested,
        previous_period=dates.previous_period(period),
    )


@dataclass
class Move:
    """Lo que cambia de mes si `period` empieza en `starts_on`."""

    source: str
    target: str
    expenses: list[Expense]
    # Con rubro: no se mueven, siguen en el mes de su rubro.
    kept: list[Expense]
    withdrawals: list[SavingsWithdrawal]


def plan_move(db: Session, space: Space, period: str, starts_on: date) -> Move:
    """Los gastos y retiros que pasan de un mes al otro. Lanza `ValueError`
    si la fecha no vale para el mes."""
    calendar = space.cycle
    calendar.check_start(period, starts_on)
    previous = dates.previous_period(period)
    current = calendar.start_of(period)
    if starts_on < current:
        # Empieza antes: los días desde `starts_on` pasan del anterior a este.
        low, high, source, target = starts_on, current, previous, period
    else:
        # Empieza después: los días hasta `starts_on` vuelven al anterior.
        low, high, source, target = current, starts_on, period, previous
    key = dates.period_bounds(source)[0]

    found = list(
        db.scalars(
            select(Expense)
            .where(
                Expense.space_id == space.id,
                Expense.period_start == key,
                Expense.spent_on >= low,
                Expense.spent_on < high,
            )
            .order_by(Expense.spent_on, Expense.id)
        )
    )
    withdrawals = list(
        db.scalars(
            select(SavingsWithdrawal)
            .where(
                SavingsWithdrawal.space_id == space.id,
                SavingsWithdrawal.period_start == key,
                SavingsWithdrawal.spent_on >= low,
                SavingsWithdrawal.spent_on < high,
            )
            .order_by(SavingsWithdrawal.spent_on, SavingsWithdrawal.id)
        )
    )
    return Move(
        source=source,
        target=target,
        expenses=[row for row in found if row.budget_item_id is None],
        kept=[row for row in found if row.budget_item_id is not None],
        withdrawals=withdrawals,
    )


def moving_rows(db: Session, rows: list[Expense]) -> list[MovingExpenseOut]:
    """Cada gasto con su nombre: el de su rubro, su descripción o, sin
    ninguno, su categoría."""
    categories = dict(
        db.execute(
            select(Category.id, Category.name).where(
                Category.id.in_({row.category_id for row in rows})
            )
        ).all()
    )
    items = dict(
        db.execute(
            select(BudgetItem.id, BudgetItem.name).where(
                BudgetItem.id.in_({row.budget_item_id for row in rows})
            )
        ).all()
    )
    return [
        MovingExpenseOut(
            id=row.id,
            spent_on=row.spent_on,
            amount=row.amount,
            name=items.get(row.budget_item_id)
            or row.description
            or categories.get(row.category_id, ""),
        )
        for row in rows
    ]


def preview(
    db: Session, space: Space, period: str, starts_on: date
) -> MonthStartPreviewOut:
    """Qué pasaría si `period` empieza en `starts_on`, sin guardar nada."""
    move = plan_move(db, space, period, starts_on)
    return MonthStartPreviewOut(
        period=period,
        starts_on=starts_on,
        previous_ends_on=starts_on - timedelta(days=1),
        source=move.source,
        target=move.target,
        moving=moving_rows(db, move.expenses),
        kept=moving_rows(db, move.kept),
        moving_withdrawals=sum(row.amount for row in move.withdrawals),
    )


def set_start(db: Session, space: Space, period: str, starts_on: date) -> int:
    """Guarda la fecha de inicio de `period` y mueve lo que cambia de mes.
    Devuelve cuántos gastos y retiros se movieron. No hace `commit`.

    Lanza `ValueError` si la fecha no vale, y `WithdrawalTooLarge` si los
    retiros que llegan a un mes pasan de lo apartado en él (RF-33 de la 013).
    """
    lock_space(db, space.id)
    move = plan_move(db, space, period, starts_on)
    target_key = dates.period_bounds(move.target)[0]

    if move.withdrawals:
        arriving = sum(row.amount for row in move.withdrawals)
        saved = saved_in(db, space.id, move.target)
        withdrawn = withdrawn_in(db, space.id, move.target)
        if withdrawn + arriving > saved:
            raise WithdrawalTooLarge(move.target, saved, withdrawn)

    for row in [*move.expenses, *move.withdrawals]:
        row.period_start = target_key

    period_key = dates.period_bounds(period)[0]
    stored = db.scalar(
        select(MonthStart).where(
            MonthStart.space_id == space.id, MonthStart.period_start == period_key
        )
    )
    if starts_on == space.cycle.suggested_start(period):
        # Volver al día de pago no deja una fecha guardada.
        if stored is not None:
            space.month_starts.remove(stored)
            db.delete(stored)
    elif stored is None:
        space.month_starts.append(
            MonthStart(space_id=space.id, period_start=period_key, starts_on=starts_on)
        )
    else:
        stored.starts_on = starts_on
    return len(move.expenses) + len(move.withdrawals)
