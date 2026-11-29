"""Persona de los rubros y los ingresos (spec 035).

Revisión: 0011
Anterior: 0010

Añade `budget_items.assignee_id` e `incomes.assignee_id`, nulas y con su
clave foránea a `users`. Todo lo que ya existe queda sin persona, es decir,
compartido: ningún resumen cambia. Solo añade: no toca ninguna fila.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Con una clave foránea, SQLite copia la tabla (modo batch); por eso la
    # restricción lleva nombre, igual que en el modelo.
    for table in ("budget_items", "incomes"):
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column("assignee_id", sa.Integer(), nullable=True))
            batch.create_foreign_key(
                f"fk_{table}_assignee_id", "users", ["assignee_id"], ["id"]
            )


def downgrade() -> None:
    # Las migraciones no se deshacen: la vuelta atrás es restaurar la copia de
    # la base de datos (spec 008, RF-38; ADR 0011).
    raise NotImplementedError("Restaura la copia de la base de datos.")
