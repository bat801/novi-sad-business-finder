"""phase 7 performance indexes

Revision ID: 7c1e4a9b2d30
Revises: 9f3b7d2e6a10
Create Date: 2026-12-25 18:30:00.000000+00:00
"""

from typing import Sequence, Union

from alembic import op

revision: str = '7c1e4a9b2d30'
down_revision: Union[str, None] = '9f3b7d2e6a10'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Indexes matched to common directory sorting, dashboard recent activity,
    # discovery-history windowing, import history ordering and contact presence checks.
    op.create_index('ix_companies_updated_at', 'companies', ['updated_at'], unique=False)
    op.create_index('ix_companies_quality_score', 'companies', ['data_quality_score'], unique=False)
    op.create_index('ix_companies_last_discovered_at', 'companies', ['last_discovered_at'], unique=False)
    op.create_index(
        'ix_contacts_company_type_status',
        'contacts',
        ['company_id', 'contact_type', 'verification_status'],
        unique=False,
    )
    op.create_index('ix_discovery_runs_created_at', 'discovery_runs', ['created_at'], unique=False)
    op.create_index('ix_import_batches_created_at', 'import_batches', ['created_at'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_import_batches_created_at', table_name='import_batches')
    op.drop_index('ix_discovery_runs_created_at', table_name='discovery_runs')
    op.drop_index('ix_contacts_company_type_status', table_name='contacts')
    op.drop_index('ix_companies_last_discovered_at', table_name='companies')
    op.drop_index('ix_companies_quality_score', table_name='companies')
    op.drop_index('ix_companies_updated_at', table_name='companies')
