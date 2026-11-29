"""Resumen del plan de un mes (spec 008, RF-23 a RF-25; reemplaza al de la 004),
con las deudas de las tarjetas (spec 009, RF-36 a RF-39).

Las deudas con tarjeta no cuentan en su categoría: cuentan como Deudas en
los meses en que se pagan sus cuotas (decisiones 1 y 6 de la 009). Un gasto
del mes con tarjeta cuenta en su mes, como un débito (spec 010).

Un rubro de Ahorro cuenta gastado por lo planeado: el ahorro se aparta al
planearlo (spec 013, RF-38). Lo retirado del ahorro resta de la categoría
Ahorro y de lo gastado del mes (RF-36).

Cada gasto cuenta en el mes que guarda (`period_start`), que sale de su
fecha y del día de pago del espacio, o de su rubro si se adelantó al mes
siguiente. Con quincenas, el resumen trae además cada quincena por aparte.

Funciones sin nada de HTTP, que se prueban con una sesión de base de datos
(principio 10). Todas las consultas filtran por `space_id` (RF-29).
"""

from datetime import date, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import dates
from app.debts import card_debts
from app.models import (
    BudgetItem,
    Card,
    Category,
    Expense,
    Income,
    SavingsWithdrawal,
    Space,
)
from app.savings import SAVINGS_KEY, savings_category_ids, withdrawn_in
from app.schemas import (
    CardDebtOut,
    CategorySummaryOut,
    HalfSummaryOut,
    IncomeSummaryOut,
    ItemSummaryOut,
    SummaryOut,
    TotalSummaryOut,
)


def spent_by_category(db: Session, space_id: int, start: date) -> dict[int, int]:
    """Suma de los gastos de cada categoría que cuentan en el mes que empieza
    (como clave) en `start`, planeados o no (RF-9 de la 003).

    Las categorías sin gastos no aparecen. Las deudas con tarjeta no cuentan:
    van a Deudas (RF-37 de la 009). Sí cuentan el día del gasto los gastos del
    mes con tarjeta (RF-6 de la 010) y los gastos a crédito sin tarjeta de
    antes de la 009.
    """
    rows = db.execute(
        select(Expense.category_id, func.sum(Expense.amount))
        .where(
            Expense.space_id == space_id,
            # Gastos sin tarjeta y gastos del mes con tarjeta (RF-6 de la 010).
            or_(Expense.card_id.is_(None), Expense.is_debt.is_(False)),
            Expense.period_start == start,
        )
        .group_by(Expense.category_id)
    )
    # `int()`: en PostgreSQL, `SUM` de un `bigint` llega como `Decimal`
    # (RF-24, principio 6).
    return {category_id: int(total) for category_id, total in rows}


def spent_by_item(db: Session, space_id: int, start: date) -> dict[int, int]:
    """Suma de los gastos de cada rubro en el periodo. Los gastos no
    planeados no cuentan; los rubros sin gastos no aparecen."""
    rows = db.execute(
        select(Expense.budget_item_id, func.sum(Expense.amount))
        .where(
            Expense.space_id == space_id,
            Expense.budget_item_id.is_not(None),
            Expense.period_start == start,
        )
        .group_by(Expense.budget_item_id)
    )
    return {item_id: int(total) for item_id, total in rows}


def unplanned_by_half(
    db: Session, space: Space, period: str, start: date
) -> dict[int, int]:
    """Lo gastado sin rubro en cada quincena del mes, por la fecha del gasto.
    Las deudas con tarjeta no cuentan, como en `spent_by_category`."""
    found = {1: 0, 2: 0}
    rows = db.execute(
        select(Expense.spent_on, Expense.amount).where(
            Expense.space_id == space.id,
            Expense.budget_item_id.is_(None),
            or_(Expense.card_id.is_(None), Expense.is_debt.is_(False)),
            Expense.period_start == start,
        )
    )
    for spent_on, amount in rows:
        found[space.cycle.half_of(period, spent_on)] += int(amount)
    return found


def withdrawn_by_half(
    db: Session, space: Space, period: str, start: date
) -> dict[int, int]:
    """Lo retirado del ahorro en cada quincena del mes, por su fecha."""
    found = {1: 0, 2: 0}
    rows = db.execute(
        select(SavingsWithdrawal.spent_on, SavingsWithdrawal.amount).where(
            SavingsWithdrawal.space_id == space.id,
            SavingsWithdrawal.period_start == start,
        )
    )
    for spent_on, amount in rows:
        found[space.cycle.half_of(period, spent_on)] += int(amount)
    return found


def due_date_in(start: date, end: date, due_day: int) -> date:
    """El día límite de pago de una tarjeta dentro del ciclo `[start, end)`."""
    return min(dates.first_day_numbered(start, due_day), end - timedelta(days=1))


def debts_by_half(
    db: Session, space: Space, period: str, debts: list[CardDebtOut]
) -> dict[int, int]:
    """La deuda de cada tarjeta va en la quincena en que cae su día límite de
    pago: es de esa quincena de donde sale la plata para pagarla."""
    found = {1: 0, 2: 0}
    if not debts:
        return found
    start, end = space.cycle.bounds(period)
    due_days = dict(
        db.execute(
            select(Card.id, Card.due_day).where(
                Card.space_id == space.id,
                Card.id.in_([row.card_id for row in debts]),
            )
        ).all()
    )
    for row in debts:
        due = due_date_in(start, end, due_days[row.card_id])
        found[space.cycle.half_of(period, due)] += row.amount
    return found


def build_halves(
    db: Session,
    space: Space,
    period: str,
    incomes: list[IncomeSummaryOut],
    items: list[ItemSummaryOut],
    debts: list[CardDebtOut],
) -> list[HalfSummaryOut]:
    """Las dos quincenas del mes, si el espacio planea por quincenas.

    Cada una tiene sus ingresos y sus rubros; la deuda de las tarjetas va en
    la quincena de su día límite, y lo no planeado y lo retirado, por su
    fecha. Lo que queda de la primera pasa a la segunda (`carried`).
    """
    second = space.cycle.half_start(period)
    if second is None:
        return []
    start, end = space.cycle.bounds(period)
    key = dates.period_bounds(period)[0]
    unplanned = unplanned_by_half(db, space, period, key)
    withdrawn = withdrawn_by_half(db, space, period, key)
    debt = debts_by_half(db, space, period, debts)
    ranges = {1: (start, second), 2: (second, end)}

    halves = []
    carried = carried_free = 0
    for half in (1, 2):
        income = sum(row.amount for row in incomes if row.half == half)
        own_items = [row for row in items if row.half == half]
        planned = sum(row.planned for row in own_items) + debt[half]
        plan_spent = sum(row.spent for row in own_items) + debt[half] - withdrawn[half]
        # Como "Te queda este mes" (spec 033): lo que entra menos lo gastado,
        # más lo que sobró de la primera quincena.
        left = carried + income - plan_spent - unplanned[half]
        # Lo que queda sin comprometer: ni gastado ni planeado. De la primera
        # solo pasa lo libre: lo que le queda a un rubro ya tiene destino. Así
        # la segunda termina en lo sin asignar del mes.
        free = carried_free + income - planned - unplanned[half]
        first_day, next_day = ranges[half]
        halves.append(
            HalfSummaryOut(
                half=half,
                starts_on=first_day,
                ends_on=next_day - timedelta(days=1),
                carried=carried,
                income=income,
                planned=planned,
                plan_spent=plan_spent,
                spent_unplanned=unplanned[half],
                debts=debt[half],
                left=left,
                free=free,
            )
        )
        carried, carried_free = left, free
    return halves


def build_summary(db: Session, space_id: int, period: str) -> SummaryOut:
    """Resumen del periodo: ingresos, rubros, categorías y totales (RF-23).

    Un mes sin plan sale con listas vacías y montos en 0, sin crear nada
    (RF-25). `period` debe venir ya validado: un texto inválido lanza
    `ValueError`.
    """
    space = db.get_one(Space, space_id)
    start, _ = dates.period_bounds(period)
    spent_items = spent_by_item(db, space_id, start)
    spent_categories = spent_by_category(db, space_id, start)
    savings_ids = savings_category_ids(db, space_id)

    incomes = [
        IncomeSummaryOut(
            id=income.id,
            name=income.name,
            amount=income.amount,
            half=income.half,
            assignee_id=income.assignee_id,
        )
        for income in db.scalars(
            select(Income)
            .where(Income.space_id == space_id, Income.period_start == start)
            .order_by(Income.id)
        )
    ]
    items = []
    # Lo apartado al planear, por categoría de Ahorro (decisión 29).
    saved_categories: dict[int, int] = {}
    for item in db.scalars(
        select(BudgetItem)
        .where(BudgetItem.space_id == space_id, BudgetItem.period_start == start)
        .order_by(BudgetItem.id)
    ):
        spent_item = spent_items.get(item.id, 0)
        if item.category_id in savings_ids:
            spent_item = item.amount
            saved_categories[item.category_id] = (
                saved_categories.get(item.category_id, 0) + item.amount
            )
        items.append(
            ItemSummaryOut(
                id=item.id,
                name=item.name,
                category_id=item.category_id,
                planned=item.amount,
                spent=spent_item,
                remaining=item.amount - spent_item,
                half=item.half,
                assignee_id=item.assignee_id,
            )
        )
    for category_id, saved in saved_categories.items():
        spent_categories[category_id] = spent_categories.get(category_id, 0) + saved

    planned_categories: dict[int, int] = {}
    for item in items:
        planned_categories[item.category_id] = (
            planned_categories.get(item.category_id, 0) + item.planned
        )

    # Lo retirado del ahorro sale de lo apartado en Ahorro (spec 013). Si un
    # espacio tuviera dos categorías con esa clave (una archivada), se
    # descuenta de la primera con algo apartado.
    withdrawn = withdrawn_in(db, space_id, period)
    pending_withdrawn = withdrawn

    categories = []
    for category in db.scalars(
        select(Category).where(Category.space_id == space_id).order_by(Category.id)
    ):
        planned = planned_categories.get(category.id, 0)
        spent = spent_categories.get(category.id, 0)
        deleted = category.deleted_at is not None
        # Una eliminada solo sale si tiene rubros o gastos en el mes, así los
        # totales por categoría cuadran sin llenar la lista (decisión 18).
        if deleted and category.id not in planned_categories and not spent:
            continue
        taken = 0
        if category.name_key == SAVINGS_KEY and pending_withdrawn and spent:
            taken = min(spent, pending_withdrawn)
            pending_withdrawn -= taken
        categories.append(
            CategorySummaryOut(
                category_id=category.id,
                name=category.name,
                planned=planned,
                spent=spent - taken,
                deleted=deleted,
                withdrawn=taken,
            )
        )

    debts = card_debts(db, space_id, period)
    debt_total = sum(row.amount for row in debts)

    income = sum(row.amount for row in incomes)
    # La deuda del mes cuenta sola en lo planeado y en lo gastado (decisión 3
    # de la 009, RF-38).
    planned = sum(row.planned for row in items) + debt_total
    spent_planned = sum(row.spent for row in items)
    spent_own_day = sum(spent_categories.values())
    # Lo no planeado se mide antes de descontar lo retirado: un retiro no es
    # un gasto con rubro (RF-36).
    spent = spent_own_day - withdrawn + debt_total
    # Las dos bolsas del Mes (spec 033, decisiones 2, 6 y 7). Lo no planeado
    # sale de lo sin asignar; lo retirado del ahorro vuelve al plan.
    spent_unplanned = spent_own_day - spent_planned
    plan_spent = spent_planned + debt_total - withdrawn
    unassigned = income - planned
    cycle_start, cycle_end = space.cycle.bounds(period)
    return SummaryOut(
        period=period,
        starts_on=cycle_start,
        ends_on=cycle_end - timedelta(days=1),
        halves=build_halves(db, space, period, incomes, items, debts),
        incomes=incomes,
        budget_items=items,
        categories=categories,
        debts=debts,
        total=TotalSummaryOut(
            income=income,
            planned=planned,
            debts=debt_total,
            cards_to_pay=sum(row.to_pay for row in debts),
            spent_planned=spent_planned,
            spent_unplanned=spent_unplanned,
            spent=spent,
            unassigned=unassigned,
            balance=income - spent,
            withdrawn=withdrawn,
            plan_spent=plan_spent,
            plan_remaining=planned - plan_spent,
            unassigned_remaining=unassigned - spent_unplanned,
        ),
    )
