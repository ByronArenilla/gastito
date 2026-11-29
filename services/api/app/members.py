"""Personas de un espacio (spec 035): quiénes son sus miembros y a quién se le
puede asignar un rubro o un ingreso.

Funciones sin HTTP, que se prueban con una sesión de base de datos
(principio 10). Todas las consultas filtran por `space_id` (principio 13).
"""

from sqlalchemy import select, union
from sqlalchemy.orm import Session

from app.models import (
    BudgetItem,
    Expense,
    Income,
    Membership,
    SavingsWithdrawal,
    User,
)
from app.schemas import MemberOut


class NotAMember(Exception):
    """La persona elegida no es miembro del espacio."""


def current_member_ids(db: Session, space_id: int) -> set[int]:
    return set(
        db.scalars(select(Membership.user_id).where(Membership.space_id == space_id))
    )


def check_assignee(
    db: Session, space_id: int, assignee_id: int | None, current: int | None = None
) -> None:
    """Un rubro o un ingreso solo se asigna a un miembro actual del espacio
    (decisión 4). `None` (compartido) siempre vale, y también reenviar la
    persona que ya tenía (`current`), aunque haya salido: así una fila suya
    sigue editándose sin perder su nombre."""
    if assignee_id is None or assignee_id == current:
        return
    if assignee_id not in current_member_ids(db, space_id):
        raise NotAMember


def space_people(db: Session, space_id: int) -> list[MemberOut]:
    """Los miembros del espacio, por orden de llegada, y después quienes ya
    salieron pero siguen nombrados en un rubro, un ingreso, un gasto o un
    retiro del espacio: la web los necesita para mostrar su nombre y
    filtrar por ellos."""
    members = db.execute(
        select(User.id, User.name)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.space_id == space_id)
        .order_by(Membership.id)
    ).all()
    current = {user_id for user_id, _ in members}
    named = union(
        select(BudgetItem.assignee_id.label("user_id")).where(
            BudgetItem.space_id == space_id
        ),
        select(Income.assignee_id).where(Income.space_id == space_id),
        select(Expense.created_by).where(Expense.space_id == space_id),
        select(SavingsWithdrawal.created_by).where(
            SavingsWithdrawal.space_id == space_id
        ),
    ).subquery()
    former = db.execute(
        select(User.id, User.name)
        .where(User.id.in_(select(named.c.user_id)), User.id.not_in(current))
        .order_by(User.id)
    ).all()
    return [
        MemberOut(id=user_id, name=name, current=True) for user_id, name in members
    ] + [MemberOut(id=user_id, name=name, current=False) for user_id, name in former]
