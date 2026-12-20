"""website enrichment jobs

Revision ID: 4b8f0c2d9a71
Revises: 80a48b427919
Create Date: 2026-12-19 12:00:00.000000+00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '4b8f0c2d9a71'
down_revision: Union[str, None] = '80a48b427919'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'website_enrichment_jobs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('company_id', sa.Integer(), nullable=False),
        sa.Column('requested_url', sa.String(length=1000), nullable=True),
        sa.Column('website_url', sa.String(length=1000), nullable=True),
        sa.Column('website_domain', sa.String(length=255), nullable=True),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('pages_fetched', sa.Integer(), nullable=False, server_default=sa.text('0')),
        sa.Column('identity_matched', sa.Boolean(), nullable=True),
        sa.Column('identity_evidence', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('summary', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            'warnings',
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column('error_code', sa.String(length=64), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column(
            'origin',
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'company_detail'"),
        ),
        sa.Column('discovery_run_id', sa.Integer(), nullable=True),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('celery_task_id', sa.String(length=100), nullable=True),
        sa.Column(
            'created_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.Column(
            'updated_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ['company_id'],
            ['companies.id'],
            name=op.f('fk_website_enrichment_jobs_company_id_companies'),
            ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['discovery_run_id'],
            ['discovery_runs.id'],
            name=op.f('fk_website_enrichment_jobs_discovery_run_id_discovery_runs'),
            ondelete='SET NULL',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_website_enrichment_jobs')),
    )
    op.create_index(
        op.f('ix_website_enrichment_jobs_company_id'),
        'website_enrichment_jobs',
        ['company_id'],
        unique=False,
    )
    op.create_index(
        op.f('ix_website_enrichment_jobs_discovery_run_id'),
        'website_enrichment_jobs',
        ['discovery_run_id'],
        unique=False,
    )
    op.create_index(
        op.f('ix_website_enrichment_jobs_status'),
        'website_enrichment_jobs',
        ['status'],
        unique=False,
    )
    op.create_index(
        op.f('ix_website_enrichment_jobs_website_domain'),
        'website_enrichment_jobs',
        ['website_domain'],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f('ix_website_enrichment_jobs_website_domain'),
        table_name='website_enrichment_jobs',
    )
    op.drop_index(
        op.f('ix_website_enrichment_jobs_status'),
        table_name='website_enrichment_jobs',
    )
    op.drop_index(
        op.f('ix_website_enrichment_jobs_discovery_run_id'),
        table_name='website_enrichment_jobs',
    )
    op.drop_index(
        op.f('ix_website_enrichment_jobs_company_id'),
        table_name='website_enrichment_jobs',
    )
    op.drop_table('website_enrichment_jobs')
