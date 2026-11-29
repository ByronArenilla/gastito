"""Resumen del plan del mes, sin HTTP (spec 008, RF-23 a RF-25; principio 10)."""

from datetime import date

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app import dates
from app.debts import pay_off
from app.models import (
    BudgetItem,
    Card,
    CardStatement,
    Category,
    Expense,
    Income,
    Prepayment,
    SavingsWithdrawal,
    Space,
    User,
    utc_now,
)
from app.summary import build_summary, spent_by_category, spent_by_item

NOVEMBER = (date(2026, 11, 1), date(2026, 12, 1))


@pytest.fixture
def space(session: Session) -> Space:
    space = Space(name="Casa")
    session.add(space)
    session.flush()
    return space


@pytest.fixture
def user(session: Session) -> User:
    user = User(email="ana@example.com", password_hash="hash")
    session.add(user)
    session.flush()
    return user


def add_category(session: Session, space: Space, name: str) -> Category:
    category = Category(space_id=space.id, name=name)
    session.add(category)
    session.flush()
    return category


def add_item(
    session: Session,
    category: Category,
    name: str,
    amount: int,
    month: date = NOVEMBER[0],
) -> BudgetItem:
    item = BudgetItem(
        space_id=category.space_id,
        period_start=month,
        name=name,
        category_id=category.id,
        amount=amount,
    )
    session.add(item)
    session.flush()
    return item


def add_income(
    session: Session, space: Space, name: str, amount: int, month: date = NOVEMBER[0]
) -> Income:
    income = Income(space_id=space.id, period_start=month, name=name, amount=amount)
    session.add(income)
    session.flush()
    return income


def spend(
    session: Session,
    user: User,
    amount: int,
    day: date,
    *,
    item: BudgetItem | None = None,
    category: Category | None = None,
) -> None:
    """Un gasto planeado (con `item`) o no planeado (con `category`)."""
    category_id = item.category_id if item is not None else category.id
    space_id = item.space_id if item is not None else category.space_id
    session.add(
        Expense(
            space_id=space_id,
            category_id=category_id,
            budget_item_id=item.id if item is not None else None,
            created_by=user.id,
            amount=amount,
            payment_type="debit",
            spent_on=day,
        )
    )
    session.flush()


@pytest.fixture
def november(session: Session, space: Space, user: User) -> dict:
    """El mes del criterio 1.

    - Ingresos: Salario 5.000.000.
    - Rubros: Arriendo (Hogar) 1.500.000 y Mercado (Comida) 800.000.
    - Gastos planeados: Arriendo 1.500.000; Mercado 412.000 + 400.000, que lo
      exceden en 12.000.
    - Gastos no planeados: Transporte 38.000 y Comida 10.000.
    """
    hogar = add_category(session, space, "Hogar")
    comida = add_category(session, space, "Comida")
    transporte = add_category(session, space, "Transporte")
    salud = add_category(session, space, "Salud")
    salario = add_income(session, space, "Salario", 5_000_000)
    arriendo = add_item(session, hogar, "Arriendo", 1_500_000)
    mercado = add_item(session, comida, "Mercado", 800_000)
    spend(session, user, 1_500_000, date(2026, 11, 1), item=arriendo)
    spend(session, user, 412_000, date(2026, 11, 3), item=mercado)
    spend(session, user, 400_000, date(2026, 11, 30), item=mercado)
    spend(session, user, 38_000, date(2026, 11, 10), category=transporte)
    spend(session, user, 10_000, date(2026, 11, 11), category=comida)
    # Fuera de noviembre: no cuentan.
    spend(session, user, 99_000, date(2026, 10, 31), category=comida)
    spend(session, user, 99_000, date(2026, 12, 1), category=comida)
    return {
        "hogar": hogar,
        "comida": comida,
        "transporte": transporte,
        "salud": salud,
        "salario": salario,
        "arriendo": arriendo,
        "mercado": mercado,
    }


# --- Gastado ---


def test_spent_by_item_adds_only_planned_expenses_of_the_month(
    session: Session, space: Space, november: dict
) -> None:
    spent = spent_by_item(session, space.id, NOVEMBER[0])

    assert spent == {
        november["arriendo"].id: 1_500_000,
        november["mercado"].id: 812_000,
    }
    assert all(type(value) is int for value in spent.values())


def test_spent_by_category_adds_planned_and_unplanned(
    session: Session, space: Space, november: dict
) -> None:
    spent = spent_by_category(session, space.id, NOVEMBER[0])

    assert spent == {
        november["hogar"].id: 1_500_000,
        november["comida"].id: 822_000,
        november["transporte"].id: 38_000,
    }


# --- Resumen (criterio 1) ---


def test_the_summary_of_the_month(
    session: Session, space: Space, november: dict
) -> None:
    summary = build_summary(session, space.id, "2026-11").model_dump()

    assert summary["period"] == "2026-11"
    assert summary["incomes"] == [
        {
            "id": november["salario"].id,
            "name": "Salario",
            "amount": 5_000_000,
            "half": 1,
            "assignee_id": None,
        }
    ]
    assert summary["budget_items"] == [
        {
            "id": november["arriendo"].id,
            "name": "Arriendo",
            "category_id": november["hogar"].id,
            "planned": 1_500_000,
            "spent": 1_500_000,
            "remaining": 0,
            "half": 1,
            "assignee_id": None,
        },
        {
            "id": november["mercado"].id,
            "name": "Mercado",
            "category_id": november["comida"].id,
            "planned": 800_000,
            "spent": 812_000,
            "remaining": -12_000,
            "half": 1,
            "assignee_id": None,
        },
    ]
    assert summary["categories"] == [
        {
            "category_id": november["hogar"].id,
            "name": "Hogar",
            "planned": 1_500_000,
            "spent": 1_500_000,
            "deleted": False,
            "withdrawn": 0,
        },
        {
            "category_id": november["comida"].id,
            "name": "Comida",
            "planned": 800_000,
            "spent": 822_000,
            "deleted": False,
            "withdrawn": 0,
        },
        {
            "category_id": november["transporte"].id,
            "name": "Transporte",
            "planned": 0,
            "spent": 38_000,
            "deleted": False,
            "withdrawn": 0,
        },
        {
            "category_id": november["salud"].id,
            "name": "Salud",
            "planned": 0,
            "spent": 0,
            "deleted": False,
            "withdrawn": 0,
        },
    ]
    assert summary["total"] == {
        "income": 5_000_000,
        "planned": 2_300_000,
        "debts": 0,
        "cards_to_pay": 0,
        "spent_planned": 2_312_000,
        "spent_unplanned": 48_000,
        "spent": 2_360_000,
        "unassigned": 2_700_000,
        "balance": 2_640_000,
        "withdrawn": 0,
        # Spec 033: las dos bolsas. Mercado se excedió en 12.000 y resta en
        # el plan; lo no planeado (48.000) sale de lo sin asignar.
        "plan_spent": 2_312_000,
        "plan_remaining": -12_000,
        "unassigned_remaining": 2_652_000,
    }


def test_unassigned_and_balance_can_be_negative(
    session: Session, space: Space, user: User
) -> None:
    # RF-24: se planeó y se gastó más de lo que entra.
    hogar = add_category(session, space, "Hogar")
    add_income(session, space, "Salario", 1_000_000)
    item = add_item(session, hogar, "Arriendo", 1_500_000)
    spend(session, user, 1_200_000, date(2026, 11, 5), item=item)

    total = build_summary(session, space.id, "2026-11").total

    assert total.unassigned == -500_000
    assert total.balance == -200_000


def test_all_amounts_are_ints(session: Session, space: Space, november: dict) -> None:
    summary = build_summary(session, space.id, "2026-11").model_dump()
    amounts = [
        *[row["amount"] for row in summary["incomes"]],
        *[
            row[key]
            for row in summary["budget_items"]
            for key in ("planned", "spent", "remaining")
        ],
        *[row[key] for row in summary["categories"] for key in ("planned", "spent")],
        *summary["total"].values(),
    ]

    assert all(type(amount) is int for amount in amounts)


# --- Mes sin plan (RF-25, decisión 10) ---


def test_a_month_without_plan_is_empty_and_creates_nothing(
    session: Session, space: Space, november: dict
) -> None:
    summary = build_summary(session, space.id, "2027-01").model_dump()

    assert summary["incomes"] == []
    assert summary["budget_items"] == []
    assert [row["planned"] for row in summary["categories"]] == [0, 0, 0, 0]
    assert summary["total"] == {
        "income": 0,
        "planned": 0,
        "debts": 0,
        "cards_to_pay": 0,
        "spent_planned": 0,
        "spent_unplanned": 0,
        "spent": 0,
        "unassigned": 0,
        "balance": 0,
        "withdrawn": 0,
        "plan_spent": 0,
        "plan_remaining": 0,
        "unassigned_remaining": 0,
    }
    assert session.scalar(select(func.count()).select_from(BudgetItem)) == 2
    assert session.scalar(select(func.count()).select_from(Income)) == 1


def test_a_space_without_categories_has_an_empty_summary(
    session: Session, space: Space
) -> None:
    summary = build_summary(session, space.id, "2026-11")

    assert summary.categories == []
    assert summary.total.spent == 0


# --- Categorías eliminadas (decisión 18, RF-40) ---


def test_a_deleted_category_shows_only_where_it_has_data(
    session: Session, space: Space, user: User
) -> None:
    mascotas = add_category(session, space, "Mascotas")
    viajes = add_category(session, space, "Viajes")
    add_item(session, mascotas, "Comida perro", 120_000)
    spend(session, user, 50_000, date(2026, 10, 2), category=viajes)
    mascotas.deleted_at = viajes.deleted_at = utc_now()
    session.flush()

    def rows(period: str) -> list[tuple[str, bool]]:
        summary = build_summary(session, space.id, period)
        return [(row.name, row.deleted) for row in summary.categories]

    # Mascotas tiene un rubro en noviembre; Viajes, un gasto en octubre.
    assert rows("2026-11") == [("Mascotas", True)]
    assert rows("2026-10") == [("Viajes", True)]
    assert rows("2026-12") == []


def test_a_deleted_category_still_counts_in_the_totals(
    session: Session, space: Space, user: User
) -> None:
    mascotas = add_category(session, space, "Mascotas")
    item = add_item(session, mascotas, "Comida perro", 120_000)
    spend(session, user, 130_000, date(2026, 11, 2), item=item)
    mascotas.deleted_at = utc_now()
    session.flush()

    summary = build_summary(session, space.id, "2026-11")

    assert summary.budget_items[0].remaining == -10_000
    assert summary.total.planned == 120_000
    assert summary.total.spent == 130_000


# --- Aislamiento (RF-29) ---


def test_nothing_from_another_space_is_counted(
    session: Session, space: Space, user: User, november: dict
) -> None:
    other = Space(name="Viajes")
    session.add(other)
    session.flush()
    hoteles = add_category(session, other, "Hoteles")
    add_income(session, other, "Salario", 9_000_000)
    item = add_item(session, hoteles, "Hotel", 700_000)
    spend(session, user, 650_000, date(2026, 11, 20), item=item)

    summary = build_summary(session, space.id, "2026-11")

    assert [row.name for row in summary.categories] == [
        "Hogar",
        "Comida",
        "Transporte",
        "Salud",
    ]
    assert summary.total.income == 5_000_000
    assert summary.total.planned == 2_300_000
    assert summary.total.spent == 2_360_000


# --- Deudas (spec 009, RF-34 a RF-39) ---

DECEMBER = date(2026, 12, 1)


def add_card(session: Session, space: Space, **fields: object) -> Card:
    card = Card(
        **{
            "space_id": space.id,
            "name": "Visa",
            "cutoff_day": 25,
            "due_day": 10,
            "monthly_rate_bp": 190,
            **fields,
        }
    )
    session.add(card)
    session.flush()
    return card


def buy(
    session: Session,
    user: User,
    card: Card,
    category: Category,
    description: str | None,
    amount: int,
    day: date,
    installments: int = 1,
) -> Expense:
    """Compra con tarjeta, con el mes de pago que da la regla de la 009."""
    period = dates.first_due_period(day, card.cutoff_day, card.due_day)
    expense = Expense(
        space_id=card.space_id,
        category_id=category.id,
        created_by=user.id,
        amount=amount,
        payment_type="credit",
        spent_on=day,
        description=description,
        card_id=card.id,
        installments=installments,
        first_due_start=dates.period_bounds(period)[0],
        # Deuda, como trataba la 009 toda compra con tarjeta (spec 010).
        is_debt=True,
    )
    session.add(expense)
    session.flush()
    return expense


def prepay(
    session: Session, user: User, purchase: Expense, amount: int, month: date
) -> Prepayment:
    prepayment = Prepayment(
        space_id=purchase.space_id,
        expense_id=purchase.id,
        period_start=month,
        amount=amount,
        reduces="term",
        created_by=user.id,
    )
    session.add(prepayment)
    session.flush()
    return prepayment


def write_statement(session: Session, card: Card, amount: int, month: date) -> None:
    session.add(
        CardStatement(
            space_id=card.space_id, card_id=card.id, period_start=month, amount=amount
        )
    )
    session.flush()


@pytest.fixture
def visa(session: Session, space: Space, user: User) -> dict:
    """Criterio 4: la Visa, el ingreso "Salario" de diciembre, el rubro
    "Arriendo" de diciembre pagado con débito, un "Mercado" de 200.000 a 1
    cuota el 5 de noviembre y la "Compra TV" a 6 cuotas el 12."""
    hogar = add_category(session, space, "Hogar")
    comida = add_category(session, space, "Comida")
    card = add_card(session, space)
    add_income(session, space, "Salario", 5_000_000, DECEMBER)
    arriendo = add_item(session, hogar, "Arriendo", 1_500_000, DECEMBER)
    spend(session, user, 1_500_000, date(2026, 12, 1), item=arriendo)
    mercado = buy(session, user, card, comida, "Mercado", 200_000, date(2026, 11, 5))
    tv = buy(session, user, card, hogar, "Compra TV", 1_200_000, date(2026, 11, 12), 6)
    return {
        "card": card,
        "hogar": hogar,
        "comida": comida,
        "mercado": mercado,
        "tv": tv,
    }


def test_card_purchases_do_not_count_in_their_month(
    session: Session, space: Space, visa: dict
) -> None:
    # Criterio 4: en noviembre ninguna de las dos compras suma (RF-37).
    summary = build_summary(session, space.id, "2026-11")

    assert summary.debts == []
    assert all(row.spent == 0 for row in summary.categories)
    assert summary.total.spent == 0
    assert summary.total.debts == 0


def test_december_debts_of_the_visa(session: Session, space: Space, visa: dict) -> None:
    # Criterio 4 (RF-34 a RF-38).
    summary = build_summary(session, space.id, "2026-12").model_dump()

    assert summary["debts"] == [
        {
            "card_id": visa["card"].id,
            "name": "Visa",
            "deleted": False,
            "installments": [
                {
                    "expense_id": visa["mercado"].id,
                    "name": "Mercado",
                    "number": 1,
                    "count": 1,
                    "capital": 200_000,
                    "interest": 0,
                    "amount": 200_000,
                },
                {
                    "expense_id": visa["tv"].id,
                    "name": "Compra TV",
                    "number": 1,
                    "count": 6,
                    "capital": 200_000,
                    "interest": 22_800,
                    "amount": 222_800,
                },
            ],
            "prepayments": [],
            "estimated": 422_800,
            "statement": None,
            "amount": 422_800,
            # Spec 010: sin gastos del mes, a pagar es la deuda.
            "month_expenses": [],
            "to_pay": 422_800,
        }
    ]
    hogar = next(row for row in summary["categories"] if row["name"] == "Hogar")
    assert hogar["spent"] == 1_500_000
    assert summary["total"] == {
        "income": 5_000_000,
        "planned": 1_922_800,
        "debts": 422_800,
        "cards_to_pay": 422_800,
        "spent_planned": 1_500_000,
        "spent_unplanned": 0,
        "spent": 1_922_800,
        "unassigned": 3_077_200,
        "balance": 3_077_200,
        "withdrawn": 0,
        "plan_spent": 1_922_800,
        "plan_remaining": 0,
        "unassigned_remaining": 3_077_200,
    }


def test_statement_and_prepayments_change_the_debt(
    session: Session, space: Space, user: User, visa: dict
) -> None:
    write_statement(session, visa["card"], 431_500, DECEMBER)
    assert build_summary(session, space.id, "2026-12").total.debts == 431_500

    prepay(session, user, visa["tv"], 400_000, DECEMBER)
    summary = build_summary(session, space.id, "2026-12")
    [debt] = summary.debts
    assert debt.statement == 431_500
    assert debt.estimated == 422_800
    assert [(row.name, row.amount) for row in debt.prepayments] == [
        ("Compra TV", 400_000)
    ]
    assert debt.amount == 831_500

    session.execute(delete(CardStatement))
    assert build_summary(session, space.id, "2026-12").total.debts == 822_800


def test_a_legacy_credit_expense_counts_until_it_gets_a_card(
    session: Session, space: Space, user: User, visa: dict
) -> None:
    # Criterio 5, parte del resumen (RF-17, RF-37).
    mercado = add_item(session, visa["comida"], "Mercado", 800_000)
    legacy = Expense(
        space_id=space.id,
        category_id=visa["comida"].id,
        budget_item_id=mercado.id,
        created_by=user.id,
        amount=90_000,
        payment_type="credit",
        spent_on=date(2026, 11, 2),
    )
    session.add(legacy)
    session.flush()
    november = build_summary(session, space.id, "2026-11")
    assert november.budget_items[0].spent == 90_000
    assert november.total.spent == 90_000

    legacy.budget_item_id = None
    legacy.card_id = visa["card"].id
    legacy.installments = 1
    legacy.first_due_start = DECEMBER
    legacy.is_debt = True
    session.flush()

    assert build_summary(session, space.id, "2026-11").total.spent == 0
    december = build_summary(session, space.id, "2026-12")
    assert december.total.debts == 422_800 + 90_000


def test_an_archived_card_still_shows_its_debts(
    session: Session, space: Space, visa: dict
) -> None:
    # Criterio 7, parte del resumen (decisión 21).
    visa["card"].deleted_at = utc_now()
    session.flush()

    [debt] = build_summary(session, space.id, "2026-12").debts

    assert debt.deleted is True
    assert debt.amount == 422_800


def test_a_new_rate_changes_estimates_but_not_written_statements(
    session: Session, space: Space, visa: dict
) -> None:
    # Criterio 8, segunda parte (decisión 14).
    write_statement(session, visa["card"], 431_500, DECEMBER)
    visa["card"].monthly_rate_bp = 200
    session.flush()

    december = build_summary(session, space.id, "2026-12")
    january = build_summary(session, space.id, "2027-01")

    assert december.total.debts == 431_500
    # Cuota 2 de la TV: 200.000 + 1.000.000 × 2 %.
    assert january.total.debts == 220_000


def test_a_card_with_only_a_statement_shows_up(session: Session, space: Space) -> None:
    # Un mes sin cuotas pero con cuota de manejo en el extracto.
    card = add_card(session, space)
    write_statement(session, card, 15_000, date(2027, 3, 1))

    [debt] = build_summary(session, space.id, "2027-03").debts

    assert (debt.installments, debt.estimated, debt.amount) == ([], 0, 15_000)


def test_paying_off_leaves_only_purchases_after_the_cutoff(
    session: Session, space: Space, user: User, visa: dict
) -> None:
    # Criterio 13, parte del resumen (RF-29, RF-30).
    buy(
        session,
        user,
        visa["card"],
        visa["hogar"],
        "Zapatos",
        150_000,
        date(2026, 11, 30),
    )
    pay_off(session, visa["card"], "2026-12", user.id)
    session.flush()

    december = build_summary(session, space.id, "2026-12")
    [january] = build_summary(session, space.id, "2027-01").debts

    assert december.total.debts == 1_422_800
    assert [
        (row.name, row.number, row.count, row.amount) for row in january.installments
    ] == [("Zapatos", 1, 1, 150_000)]
    assert january.amount == 150_000


def test_a_month_without_debts_and_amounts_are_ints(
    session: Session, space: Space, visa: dict
) -> None:
    empty = build_summary(session, space.id, "2028-01")
    assert empty.debts == []
    assert empty.total.debts == 0

    summary = build_summary(session, space.id, "2026-12").model_dump()
    [debt] = summary["debts"]
    amounts = [
        debt["estimated"],
        debt["amount"],
        *[
            row[key]
            for row in debt["installments"]
            for key in ("capital", "interest", "amount")
        ],
        *summary["total"].values(),
    ]
    assert all(type(amount) is int for amount in amounts)


def test_the_summary_creates_nothing(
    session: Session, space: Space, visa: dict
) -> None:
    counts = [
        session.scalar(select(func.count()).select_from(model))
        for model in (Expense, Prepayment, CardStatement)
    ]

    build_summary(session, space.id, "2026-12")

    assert [
        session.scalar(select(func.count()).select_from(model))
        for model in (Expense, Prepayment, CardStatement)
    ] == counts


# --- Gasto del mes con tarjeta (spec 010, RF-6 a RF-10) ---


def buy_in_plan(
    session: Session,
    user: User,
    card: Card,
    amount: int,
    day: date,
    *,
    item: BudgetItem | None = None,
    category: Category | None = None,
    description: str | None = None,
) -> Expense:
    """Compra con tarjeta a 1 cuota que estaba en el plan: gasto del mes."""
    period = dates.first_due_period(day, card.cutoff_day, card.due_day)
    expense = Expense(
        space_id=card.space_id,
        category_id=item.category_id if item is not None else category.id,
        budget_item_id=item.id if item is not None else None,
        created_by=user.id,
        amount=amount,
        payment_type="credit",
        spent_on=day,
        description=description,
        card_id=card.id,
        installments=1,
        first_due_start=dates.period_bounds(period)[0],
        is_debt=False,
    )
    session.add(expense)
    session.flush()
    return expense


@pytest.fixture
def month_and_debts(session: Session, space: Space, user: User) -> dict:
    """Criterios de la 010: la Visa, "Salario" de noviembre y diciembre, el
    rubro "Mercado" de noviembre; el "Mercado" de 200.000 como gasto del mes,
    la "Compra TV" a 6 cuotas y unos "Zapatos" de 150.000 a 1 cuota como
    deuda."""
    hogar = add_category(session, space, "Hogar")
    comida = add_category(session, space, "Comida")
    card = add_card(session, space)
    add_income(session, space, "Salario", 5_000_000)
    add_income(session, space, "Salario", 5_000_000, DECEMBER)
    mercado_item = add_item(session, comida, "Mercado", 800_000)
    mercado = buy_in_plan(
        session, user, card, 200_000, date(2026, 11, 5), item=mercado_item
    )
    tv = buy(session, user, card, hogar, "Compra TV", 1_200_000, date(2026, 11, 12), 6)
    zapatos = buy(session, user, card, hogar, "Zapatos", 150_000, date(2026, 11, 20))
    return {
        "card": card,
        "comida": comida,
        "mercado_item": mercado_item,
        "mercado": mercado,
        "tv": tv,
        "zapatos": zapatos,
    }


def test_a_month_expense_on_a_card_counts_in_its_month(
    session: Session, space: Space, month_and_debts: dict
) -> None:
    # Criterio 1, parte del resumen (RF-6).
    november = build_summary(session, space.id, "2026-11")

    [mercado] = november.budget_items
    comida = next(row for row in november.categories if row.name == "Comida")
    assert (mercado.spent, mercado.remaining) == (200_000, 600_000)
    assert comida.spent == 200_000
    assert november.debts == []
    assert november.total.spent == 200_000


def test_december_separates_month_expenses_from_debts(
    session: Session, space: Space, month_and_debts: dict
) -> None:
    # Criterio 2 (RF-7 a RF-9).
    december = build_summary(session, space.id, "2026-12").model_dump()

    [visa] = december["debts"]
    assert [
        (row["name"], row["number"], row["count"], row["amount"])
        for row in visa["installments"]
    ] == [
        ("Compra TV", 1, 6, 222_800),
        ("Zapatos", 1, 1, 150_000),
    ]
    assert visa["month_expenses"] == [
        {
            "expense_id": month_and_debts["mercado"].id,
            "name": "Mercado",
            "amount": 200_000,
        }
    ]
    assert (visa["estimated"], visa["statement"], visa["amount"], visa["to_pay"]) == (
        372_800,
        None,
        372_800,
        572_800,
    )
    comida = next(row for row in december["categories"] if row["name"] == "Comida")
    assert comida["spent"] == 0
    assert december["total"] == {
        "income": 5_000_000,
        "planned": 372_800,
        "debts": 372_800,
        "cards_to_pay": 572_800,
        "spent_planned": 0,
        "spent_unplanned": 0,
        "spent": 372_800,
        "unassigned": 4_627_200,
        "balance": 4_627_200,
        "withdrawn": 0,
        "plan_spent": 372_800,
        "plan_remaining": 0,
        "unassigned_remaining": 4_627_200,
    }


def test_the_statement_is_the_total_to_pay(
    session: Session, space: Space, user: User, month_and_debts: dict
) -> None:
    # Criterio 3 (RF-7, RF-8, decisiones 4 y 10).
    card = month_and_debts["card"]
    write_statement(session, card, 581_500, DECEMBER)
    [visa] = build_summary(session, space.id, "2026-12").debts
    assert (visa.amount, visa.to_pay) == (381_500, 581_500)

    prepayment = prepay(session, user, month_and_debts["tv"], 400_000, DECEMBER)
    [visa] = build_summary(session, space.id, "2026-12").debts
    assert (visa.amount, visa.to_pay) == (781_500, 981_500)

    session.delete(prepayment)
    session.execute(delete(CardStatement))
    write_statement(session, card, 150_000, DECEMBER)
    december = build_summary(session, space.id, "2026-12")
    [visa] = december.debts
    assert (visa.amount, visa.to_pay) == (0, 150_000)
    assert december.total.debts == 0


def test_the_name_of_a_month_expense(
    session: Session, space: Space, user: User, month_and_debts: dict
) -> None:
    # RF-10 de la 010 y RF-5 de la 033: rubro y detalle, o rubro, o
    # descripción, o categoría.
    card = month_and_debts["card"]
    described = buy_in_plan(
        session,
        user,
        card,
        30_000,
        date(2026, 11, 6),
        item=month_and_debts["mercado_item"],
        description="Éxito",
    )
    by_category = buy_in_plan(
        session,
        user,
        card,
        40_000,
        date(2026, 11, 7),
        category=month_and_debts["comida"],
    )
    unplanned = buy_in_plan(
        session,
        user,
        card,
        50_000,
        date(2026, 11, 8),
        category=month_and_debts["comida"],
        description="Domicilio",
    )

    [visa] = build_summary(session, space.id, "2026-12").debts
    names = {row.expense_id: row.name for row in visa.month_expenses}

    assert names[month_and_debts["mercado"].id] == "Mercado"
    assert names[described.id] == "Mercado · Éxito"
    assert names[by_category.id] == "Comida"
    assert names[unplanned.id] == "Domicilio"


# --- Ahorro y sus retiros (spec 013, RF-36 y RF-38) ---


def test_a_savings_item_is_saved_when_planned(
    session: Session, space: Space, user: User
) -> None:
    # Agosto: Sueldo 6.500.000; rubro Ahorro de 500.000 sin nada registrado
    # y Mercado de 900.000 con 300.000 gastados. Lo apartado se aparta al
    # planearlo (decisión 29).
    august = date(2026, 8, 1)
    ahorro = add_category(session, space, "Ahorro")
    comida = add_category(session, space, "Comida")
    add_income(session, space, "Sueldo", 6_500_000, august)
    add_item(session, ahorro, "Ahorro", 500_000, august)
    mercado = add_item(session, comida, "Mercado", 900_000, august)
    spend(session, user, 300_000, date(2026, 8, 3), item=mercado)

    summary = build_summary(session, space.id, "2026-08")

    by_item = {row.name: row for row in summary.budget_items}
    assert (by_item["Ahorro"].spent, by_item["Ahorro"].remaining) == (500_000, 0)
    assert (by_item["Mercado"].spent, by_item["Mercado"].remaining) == (
        300_000,
        600_000,
    )
    by_name = {row.name: row for row in summary.categories}
    assert (by_name["Ahorro"].planned, by_name["Ahorro"].spent) == (500_000, 500_000)
    total = summary.total
    assert (total.spent_planned, total.spent_unplanned) == (800_000, 0)
    assert total.spent == 800_000
    assert total.balance == 5_700_000


def test_a_withdrawal_is_subtracted_from_ahorro_and_from_spent(
    session: Session, space: Space, user: User
) -> None:
    # Agosto: Sueldo 6.500.000; rubro Ahorro de 500.000, apartado al
    # planearlo; una urgencia de 200.000 sin rubro, cubierta con un retiro
    # de 200.000.
    august = date(2026, 8, 1)
    ahorro = add_category(session, space, "Ahorro")
    salud = add_category(session, space, "Salud")
    add_income(session, space, "Sueldo", 6_500_000, august)
    add_item(session, ahorro, "Ahorro", 500_000, august)
    spend(session, user, 200_000, date(2026, 8, 14), category=salud)
    session.add(
        SavingsWithdrawal(
            space_id=space.id,
            spent_on=date(2026, 8, 14),
            amount=200_000,
            created_by=user.id,
        )
    )
    session.flush()

    summary = build_summary(session, space.id, "2026-08")

    by_name = {row.name: row for row in summary.categories}
    # Ahorro muestra lo apartado menos lo retirado, con lo retirado aparte.
    assert (by_name["Ahorro"].spent, by_name["Ahorro"].withdrawn) == (300_000, 200_000)
    assert (by_name["Salud"].spent, by_name["Salud"].withdrawn) == (200_000, 0)
    # El rubro sigue con lo apartado: el retiro no es un gasto de ese rubro.
    assert summary.budget_items[0].spent == 500_000
    total = summary.total
    assert total.withdrawn == 200_000
    # Lo no planeado no cambia: la urgencia sigue siendo no planeada.
    assert total.spent_unplanned == 200_000
    assert total.spent_planned == 500_000
    # 500.000 + 200.000 − 200.000: el retiro cubrió la urgencia.
    assert total.spent == 500_000
    assert total.balance == 6_000_000


def test_a_month_without_withdrawals_has_none(
    session: Session, space: Space, november: dict
) -> None:
    summary = build_summary(session, space.id, "2026-11")

    assert summary.total.withdrawn == 0
    assert all(row.withdrawn == 0 for row in summary.categories)


def test_a_withdrawal_of_another_month_or_space_does_not_count(
    session: Session, space: Space, user: User
) -> None:
    other = Space(name="Otro")
    session.add(other)
    session.flush()
    ahorro = add_category(session, space, "Ahorro")
    add_item(session, ahorro, "Ahorro", 300_000, date(2026, 8, 1))
    session.add_all(
        [
            SavingsWithdrawal(
                space_id=space.id,
                spent_on=date(2026, 7, 31),
                amount=100_000,
                created_by=user.id,
            ),
            SavingsWithdrawal(
                space_id=other.id,
                spent_on=date(2026, 8, 10),
                amount=100_000,
                created_by=user.id,
            ),
        ]
    )
    session.flush()

    summary = build_summary(session, space.id, "2026-08")

    assert summary.total.withdrawn == 0
    assert summary.categories[0].spent == 300_000


# --- Las dos bolsas: en el plan y sin asignar (spec 033, RF-3 y RF-4) ---


def test_unplanned_spending_comes_out_of_the_unassigned_bucket(
    session: Session, space: Space, user: User
) -> None:
    # Decisión 2: el "Plomero" de 95.000 sin rubro no toca el plan. Salario
    # 4.200.000; Arriendo 1.200.000 pagado y Servicios 250.000 con 180.000.
    hogar = add_category(session, space, "Hogar")
    add_income(session, space, "Salario", 4_200_000)
    arriendo = add_item(session, hogar, "Arriendo", 1_200_000)
    servicios = add_item(session, hogar, "Servicios", 250_000)
    spend(session, user, 1_200_000, date(2026, 11, 2), item=arriendo)
    spend(session, user, 180_000, date(2026, 11, 5), item=servicios)
    spend(session, user, 95_000, date(2026, 11, 11), category=hogar)

    total = build_summary(session, space.id, "2026-11").total

    assert (total.planned, total.plan_spent, total.plan_remaining) == (
        1_450_000,
        1_380_000,
        70_000,
    )
    assert (total.unassigned, total.spent_unplanned, total.unassigned_remaining) == (
        2_750_000,
        95_000,
        2_655_000,
    )


def test_an_exceeded_item_is_subtracted_inside_the_plan(
    session: Session, space: Space, user: User
) -> None:
    # Decisión 7: Restaurantes se pasó 40.000; lo sin asignar no se toca.
    comida = add_category(session, space, "Comida")
    add_income(session, space, "Salario", 2_000_000)
    mercado = add_item(session, comida, "Mercado", 800_000)
    restaurantes = add_item(session, comida, "Restaurantes", 200_000)
    spend(session, user, 575_000, date(2026, 11, 3), item=mercado)
    spend(session, user, 240_000, date(2026, 11, 8), item=restaurantes)

    total = build_summary(session, space.id, "2026-11").total

    assert total.plan_remaining == 225_000 - 40_000
    assert total.unassigned_remaining == total.unassigned == 1_000_000


def test_the_unassigned_bucket_can_be_exceeded(
    session: Session, space: Space, user: User
) -> None:
    # Decisión 8: lo no planeado supera lo que quedó sin asignar.
    hogar = add_category(session, space, "Hogar")
    add_income(session, space, "Salario", 1_000_000)
    add_item(session, hogar, "Arriendo", 950_000)
    spend(session, user, 80_000, date(2026, 11, 11), category=hogar)

    total = build_summary(session, space.id, "2026-11").total

    assert (total.unassigned, total.unassigned_remaining) == (50_000, -30_000)
    assert total.plan_remaining == 950_000


def test_the_two_buckets_add_up_to_the_balance(
    session: Session, space: Space, user: User, visa: dict
) -> None:
    # RF-4, criterio 1: diciembre con un rubro excedido, un gasto sin rubro,
    # las deudas de la Visa y un retiro de ahorro a la vez.
    ahorro = add_category(session, space, "Ahorro")
    add_item(session, ahorro, "Ahorro", 500_000, DECEMBER)
    mercado = add_item(session, visa["comida"], "Mercado", 800_000, DECEMBER)
    spend(session, user, 850_000, date(2026, 12, 3), item=mercado)
    spend(session, user, 38_000, date(2026, 12, 10), category=visa["hogar"])
    session.add(
        SavingsWithdrawal(
            space_id=space.id,
            spent_on=date(2026, 12, 14),
            amount=100_000,
            created_by=user.id,
        )
    )
    session.flush()

    total = build_summary(session, space.id, "2026-12").total

    assert total.debts > 0
    # Decisión 6: en el plan van los rubros y las deudas; lo retirado del
    # ahorro vuelve al plan.
    assert total.plan_spent == total.spent_planned + total.debts - 100_000
    assert total.plan_remaining == total.planned - total.plan_spent
    # Arriendo completo, Ahorro apartado, Mercado excedido en 50.000 y los
    # 100.000 retirados.
    assert total.plan_remaining == -50_000 + 100_000
    assert total.unassigned_remaining == total.unassigned - 38_000
    assert total.plan_remaining + total.unassigned_remaining == total.balance


def test_a_withdrawal_larger_than_what_was_saved_in_the_month(
    session: Session, space: Space, user: User
) -> None:
    # Se retira ahorro de meses anteriores: la suma sigue cuadrando (RF-4).
    august = date(2026, 8, 1)
    ahorro = add_category(session, space, "Ahorro")
    add_income(session, space, "Sueldo", 1_000_000, august)
    add_item(session, ahorro, "Ahorro", 100_000, august)
    session.add(
        SavingsWithdrawal(
            space_id=space.id,
            spent_on=date(2026, 8, 14),
            amount=300_000,
            created_by=user.id,
        )
    )
    session.flush()

    total = build_summary(session, space.id, "2026-08").total

    assert (total.plan_spent, total.plan_remaining) == (-200_000, 300_000)
    assert total.unassigned_remaining == 900_000
    assert total.plan_remaining + total.unassigned_remaining == total.balance


def test_a_month_without_plan_has_empty_buckets(session: Session, space: Space) -> None:
    total = build_summary(session, space.id, "2027-03").total

    assert (total.plan_spent, total.plan_remaining, total.unassigned_remaining) == (
        0,
        0,
        0,
    )
