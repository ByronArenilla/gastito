"""La fecha en que empieza cada mes de un espacio.

Por defecto un mes empieza el día de pago, pero en la vida real no siempre
se cierra el mes ese día: con pago el 26, un mes se planea el 26 y otro el
30. Al elegir la fecha de inicio de un mes, el corte con el mes anterior se
mueve, y cada gasto sin rubro y cada retiro de los dos meses queda en el mes
que le toca por su fecha, aunque estuviera guardado en otro (los registrados
con el mes calendario, antes del día de pago). Los gastos con rubro siguen en
el mes de su rubro.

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
class Sync:
    """Lo que queda en otro mes si `period` empieza en `starts_on`: cada gasto
    sin rubro y cada retiro de este mes y del anterior va al mes que le toca
    por su fecha, sin importar en cuál estaba guardado (por ejemplo, uno
    registrado con el mes calendario antes de poner el día de pago)."""

    # (fila, mes en que estaba, mes al que va)
    expenses: list[tuple[Expense, str, str]]
    withdrawals: list[tuple[SavingsWithdrawal, str, str]]
    # Con rubro y en otro mes que el de su fecha: no se mueven.
    kept: list[tuple[Expense, str, str]]


def plan_sync(db: Session, space: Space, period: str, starts_on: date) -> Sync:
    """Lanza `ValueError` si la fecha no vale para el mes."""
    calendar = space.cycle
    calendar.check_start(period, starts_on)
    after = dates.MonthCalendar(
        calendar.day, calendar.second_day, calendar.starts | {period: starts_on}
    )
    previous = dates.previous_period(period)
    low = after.start_of(previous)
    high = after.start_of(dates.shift_period(period, 1))

    def changes(rows: list) -> list:
        found = []
        for row in rows:
            stored = dates.period_of(row.period_start)
            target = after.period_of(row.spent_on)
            if stored != target:
                found.append((row, stored, target))
        return found

    expenses = list(
        db.scalars(
            select(Expense)
            .where(
                Expense.space_id == space.id,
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
                SavingsWithdrawal.spent_on >= low,
                SavingsWithdrawal.spent_on < high,
            )
            .order_by(SavingsWithdrawal.spent_on, SavingsWithdrawal.id)
        )
    )
    return Sync(
        expenses=changes([row for row in expenses if row.budget_item_id is None]),
        withdrawals=changes(withdrawals),
        kept=changes([row for row in expenses if row.budget_item_id is not None]),
    )


def moving_rows(
    db: Session, rows: list[tuple[Expense, str, str]]
) -> list[MovingExpenseOut]:
    """Cada gasto con su nombre (el de su rubro, su descripción o, sin
    ninguno, su categoría), el mes en que estaba y al que iría."""
    categories = dict(
        db.execute(
            select(Category.id, Category.name).where(
                Category.id.in_({row.category_id for row, _, _ in rows})
            )
        ).all()
    )
    items = dict(
        db.execute(
            select(BudgetItem.id, BudgetItem.name).where(
                BudgetItem.id.in_({row.budget_item_id for row, _, _ in rows})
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
            from_period=stored,
            to_period=target,
        )
        for row, stored, target in rows
    ]


def preview(
    db: Session, space: Space, period: str, starts_on: date
) -> MonthStartPreviewOut:
    """Qué pasaría si `period` empieza en `starts_on`, sin guardar nada."""
    sync = plan_sync(db, space, period, starts_on)
    return MonthStartPreviewOut(
        period=period,
        starts_on=starts_on,
        previous_ends_on=starts_on - timedelta(days=1),
        moving=moving_rows(db, sync.expenses),
        kept=moving_rows(db, sync.kept),
        moving_withdrawals=sum(row.amount for row, _, _ in sync.withdrawals),
    )


def check_withdrawals(db: Session, space: Space, sync: Sync) -> None:
    """Lanza `WithdrawalTooLarge` si, con los retiros que llegan y se van, lo
    retirado en algún mes pasa de lo apartado en él (RF-33 de la 013)."""
    delta: dict[str, int] = {}
    for row, stored, target in sync.withdrawals:
        delta[stored] = delta.get(stored, 0) - row.amount
        delta[target] = delta.get(target, 0) + row.amount
    for month, change in delta.items():
        if change <= 0:
            continue
        saved = saved_in(db, space.id, month)
        withdrawn = withdrawn_in(db, space.id, month)
        if withdrawn + change > saved:
            raise WithdrawalTooLarge(month, saved, withdrawn)


def set_start(db: Session, space: Space, period: str, starts_on: date) -> int:
    """Guarda la fecha de inicio de `period` y deja cada gasto sin rubro y
    cada retiro de este mes y del anterior en el mes de su fecha. Devuelve
    cuántos cambiaron de mes. No hace `commit`.

    Con la misma fecha que ya tenía, solo acomoda. Lanza `ValueError` si la
    fecha no vale, y `WithdrawalTooLarge` si los retiros que llegan a un mes
    pasan de lo apartado en él.
    """
    lock_space(db, space.id)
    sync = plan_sync(db, space, period, starts_on)
    check_withdrawals(db, space, sync)

    for row, _, target in [*sync.expenses, *sync.withdrawals]:
        row.period_start = dates.period_bounds(target)[0]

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
    return len(sync.expenses) + len(sync.withdrawals)
