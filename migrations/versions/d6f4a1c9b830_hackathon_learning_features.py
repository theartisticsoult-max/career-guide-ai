"""Add hackathon skill-gap, project, interview and adaptive-roadmap tables

Revision ID: d6f4a1c9b830
Revises: 9c1d4b7a2e6f
Create Date: 2026-11-29 10:00:00.000000

This revision is additive. Existing users, assessments, roadmaps and chat
messages keep their rows; new columns are nullable and new tables are empty.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'd6f4a1c9b830'
down_revision = '9c1d4b7a2e6f'
branch_labels = None
depends_on = None


NOW = sa.text('(CURRENT_TIMESTAMP)')


def upgrade():
    # Adaptive roadmap fields. Existing rows stay valid with NULL values.
    op.add_column('roadmaps', sa.Column('hours_per_week', sa.Integer(), nullable=True))
    op.add_column('roadmaps', sa.Column('learning_weeks', sa.Integer(), nullable=True))
    op.add_column('roadmaps', sa.Column('experience_level', sa.String(), nullable=True))
    op.add_column('roadmaps', sa.Column('current_skills_json', sa.Text(), nullable=True))
    op.add_column('roadmaps', sa.Column('adapted_at', sa.TIMESTAMP(), nullable=True))

    op.add_column('roadmap_items', sa.Column('week_label', sa.String(), nullable=True))
    op.add_column('roadmap_items', sa.Column('objective', sa.Text(), nullable=True))
    op.add_column('roadmap_items', sa.Column('skills_json', sa.Text(), nullable=True))
    op.add_column('roadmap_items', sa.Column('assignment', sa.Text(), nullable=True))
    op.add_column('roadmap_items', sa.Column('project_milestone', sa.Text(), nullable=True))
    op.add_column('roadmap_items', sa.Column('next_action', sa.Text(), nullable=True))
    op.add_column('roadmap_items', sa.Column('hours_per_week', sa.Integer(), nullable=True))

    op.create_table(
        'skill_gap_analyses',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('career_id', sa.String(), nullable=False),
        sa.Column('education_level', sa.String(), nullable=True),
        sa.Column('experience_level', sa.String(), nullable=True),
        sa.Column('current_skills_json', sa.Text(), nullable=True),
        sa.Column('analysis_json', sa.Text(), nullable=True),
        sa.Column('source', sa.String(), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(), server_default=NOW, nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_table(
        'skill_progress',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('career_id', sa.String(), nullable=False),
        sa.Column('skill_name', sa.String(), nullable=False),
        sa.Column('status', sa.String(), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(), server_default=NOW, nullable=True),
        sa.Column('updated_at', sa.TIMESTAMP(), server_default=NOW, nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint(
            'user_id', 'career_id', 'skill_name',
            name='uq_skill_progress_user_career_skill',
        ),
    )
    op.create_table(
        'recommended_projects',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('career_id', sa.String(), nullable=False),
        sa.Column('project_key', sa.String(), nullable=False),
        sa.Column('payload_json', sa.Text(), nullable=True),
        sa.Column('difficulty', sa.String(), nullable=True),
        sa.Column('status', sa.String(), nullable=True),
        sa.Column('portfolio_value', sa.Text(), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(), server_default=NOW, nullable=True),
        sa.Column('updated_at', sa.TIMESTAMP(), server_default=NOW, nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_table(
        'interview_questions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('career_id', sa.String(), nullable=False),
        sa.Column('category', sa.String(), nullable=True),
        sa.Column('difficulty', sa.String(), nullable=True),
        sa.Column('question', sa.Text(), nullable=False),
        sa.Column('explanation', sa.Text(), nullable=True),
        sa.Column('source', sa.String(), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(), server_default=NOW, nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_table(
        'interview_answers',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('question_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('answer', sa.Text(), nullable=False),
        sa.Column('feedback_json', sa.Text(), nullable=True),
        sa.Column('score', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(), server_default=NOW, nullable=True),
        sa.ForeignKeyConstraint(['question_id'], ['interview_questions.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )


def downgrade():
    op.drop_table('interview_answers')
    op.drop_table('interview_questions')
    op.drop_table('recommended_projects')
    op.drop_table('skill_progress')
    op.drop_table('skill_gap_analyses')

    op.drop_column('roadmap_items', 'hours_per_week')
    op.drop_column('roadmap_items', 'next_action')
    op.drop_column('roadmap_items', 'project_milestone')
    op.drop_column('roadmap_items', 'assignment')
    op.drop_column('roadmap_items', 'skills_json')
    op.drop_column('roadmap_items', 'objective')
    op.drop_column('roadmap_items', 'week_label')
    op.drop_column('roadmaps', 'adapted_at')
    op.drop_column('roadmaps', 'current_skills_json')
    op.drop_column('roadmaps', 'experience_level')
    op.drop_column('roadmaps', 'learning_weeks')
    op.drop_column('roadmaps', 'hours_per_week')
