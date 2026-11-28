"""Mes por día de pago y quincenas.

Revisión: 0010
Anterior: 0009

- `spaces.cycle_day` (1 por defecto: el mes calendario de siempre) y
  `spaces.second_half_day`, nula (el espacio planea por mes).
- `budget_items.half` e `incomes.half`, en 1: sin quincenas nadie la mira.
- `expenses.period_start` y `savings_withdrawals.period_start`: el mes en
  que cuenta cada fila. Se rellena con el día 1 del mes de su fecha, que es
  justo el mes en que contaba hasta ahora: ningún resumen cambia.
- `month_starts`: la fecha en que empieza un mes cuando no es el día de
  pago (el día en que de verdad se cerró el anterior). Nace vacía.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def month_start(column: str) -> str:
    """El día 1 del mes de `column`, en SQL de SQLite o de PostgreSQL."""
    if op.get_bind().dialect.name == "sqlite":
        return f"date({column}, 'start of month')"
    return f"CAST(date_trunc('month', {column}) AS date)"


def upgrade() -> None:
    # Añadir una CHECK obliga a SQLite a copiar la tabla (modo batch).
    with op.batch_alter_table("spaces") as batch:
        batch.add_column(
            sa.Column(
                "cycle_day", sa.SmallInteger(), nullable=False, server_default="1"
            )
        )
        batch.add_column(sa.Column("second_half_day", sa.SmallInteger(), nullable=True))
        batch.create_check_constraint(
            "ck_spaces_cycle_day", "cycle_day BETWEEN 1 AND 31"
        )
        batch.create_check_constraint(
            "ck_spaces_second_half_day",
            "second_half_day IS NULL OR second_half_day BETWEEN 1 AND 31",
        )

    for table in ("budget_items", "incomes"):
        with op.batch_alter_table(table) as batch:
            batch.add_column(
                sa.Column("half", sa.SmallInteger(), nullable=False, server_default="1")
            )
            batch.create_check_constraint(f"ck_{table}_half", "half IN (1, 2)")

    for table in ("expenses", "savings_withdrawals"):
        # Primero nula, se rellena y después se exige: una columna nueva NOT
        # NULL sin valor por defecto no se puede añadir a una tabla con filas.
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column("period_start", sa.Date(), nullable=True))
        op.execute(f"UPDATE {table} SET period_start = {month_start('spent_on')}")
        with op.batch_alter_table(table) as batch:
            batch.alter_column("period_start", existing_type=sa.Date(), nullable=False)
        op.create_index(
            f"ix_{table}_space_id_period_start", table, ["space_id", "period_start"]
        )

    # Los meses que empiezan en una fecha elegida: ninguno al migrar.
    op.create_table(
        "month_starts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "space_id",
            sa.Integer(),
            sa.ForeignKey("spaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("space_id", "period_start", name="uq_month_starts_period"),
    )


def downgrade() -> None:
    # Las migraciones no se deshacen: la vuelta atrás es restaurar la copia de
    # la base de datos (spec 008, RF-38; ADR 0011).
    raise NotImplementedError("Restaura la copia de la base de datos.")
