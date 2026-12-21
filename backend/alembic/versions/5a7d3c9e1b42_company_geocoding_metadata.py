"""company geocoding metadata

Revision ID: 5a7d3c9e1b42
Revises: 4b8f0c2d9a71
Create Date: 2026-12-20 12:00:00.000000+00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '5a7d3c9e1b42'
down_revision: Union[str, None] = '4b8f0c2d9a71'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'companies',
        sa.Column('normalized_address', sa.String(length=1000), nullable=True),
    )
    op.add_column(
        'companies',
        sa.Column('geocoding_provider', sa.String(length=64), nullable=True),
    )
    op.add_column(
        'companies',
        sa.Column('geocoded_at', sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column('companies', 'geocoded_at')
    op.drop_column('companies', 'geocoding_provider')
    op.drop_column('companies', 'normalized_address')
