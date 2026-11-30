"""SA-21 — période de validité, modalités de paiement et statut des tarifs.

Ajoute à `program_fees` (sans recréer la table ni supprimer de données) :
- valid_from / valid_until : période de validité (bornes incluses) ;
- payment_terms, installments_count, payment_schedule : modalités de paiement ;
- un statut contrôlé : draft / published / archived (défaut draft).

Normalisation des statuts existants : casse et espaces ; une valeur absente ou
inconnue devient `draft`. Seuls les tarifs `published` étaient visibles
publiquement auparavant : la visibilité publique est donc inchangée.

Revision ID: sa21_fees_001
Revises: sa14_align_001
Create Date: 2026-11-28
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "sa21_fees_001"
down_revision: Union[str, None] = "sa14_align_001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("program_fees", sa.Column("valid_from", sa.Date(), nullable=True))
    op.add_column("program_fees", sa.Column("valid_until", sa.Date(), nullable=True))
    op.add_column("program_fees", sa.Column("payment_terms", sa.Text(), nullable=True))
    op.add_column("program_fees", sa.Column("installments_count", sa.Integer(), nullable=True))
    op.add_column(
        "program_fees",
        sa.Column("payment_schedule", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )

    op.execute("UPDATE program_fees SET fee_status = lower(btrim(fee_status)) WHERE fee_status IS NOT NULL")
    op.execute(
        "UPDATE program_fees SET fee_status = 'draft' "
        "WHERE fee_status IS NULL OR fee_status NOT IN ('draft', 'published', 'archived')"
    )
    op.alter_column(
        "program_fees",
        "fee_status",
        existing_type=sa.String(length=30),
        nullable=False,
        server_default=sa.text("'draft'"),
    )

    op.create_check_constraint(
        "ck_program_fees_status_allowed",
        "program_fees",
        "fee_status IN ('draft', 'published', 'archived')",
    )
    op.create_check_constraint(
        "ck_program_fees_validity_period",
        "program_fees",
        "valid_from IS NULL OR valid_until IS NULL OR valid_until >= valid_from",
    )
    op.create_check_constraint(
        "ck_program_fees_installments_positive",
        "program_fees",
        "installments_count IS NULL OR installments_count >= 1",
    )
    op.create_check_constraint(
        "ck_program_fees_schedule_is_array",
        "program_fees",
        "payment_schedule IS NULL OR jsonb_typeof(payment_schedule) = 'array'",
    )


def downgrade() -> None:
    op.drop_constraint("ck_program_fees_schedule_is_array", "program_fees", type_="check")
    op.drop_constraint("ck_program_fees_installments_positive", "program_fees", type_="check")
    op.drop_constraint("ck_program_fees_validity_period", "program_fees", type_="check")
    op.drop_constraint("ck_program_fees_status_allowed", "program_fees", type_="check")
    op.alter_column(
        "program_fees",
        "fee_status",
        existing_type=sa.String(length=30),
        nullable=True,
        server_default=None,
    )
    op.drop_column("program_fees", "payment_schedule")
    op.drop_column("program_fees", "installments_count")
    op.drop_column("program_fees", "payment_terms")
    op.drop_column("program_fees", "valid_until")
    op.drop_column("program_fees", "valid_from")
