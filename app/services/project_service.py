"""Personalised project recommendations.

Project selection and skill matching are deterministic: templates are chosen
from the career catalogue and the latest skill-gap analysis. The language model
only rewrites descriptions, outcomes and milestones as validated JSON.
"""
import json

from app.extensions import sqlalchemy
from app.models import RecommendedProject
from app.services import career_data, chatbot_service, skill_gap_service
from app.services.llm_response import parse_project_enrichment

PROJECT_SYSTEM_PROMPT = """You suggest project wording for a student career plan.
Use only the supplied career facts and skill lists. Do not name specific
institutes, employers, tools beyond the supplied technologies, salaries,
rankings or guarantees. Respond with a single valid JSON object and no other
text:
{"projects": {"key": {"description": "...", "outcomes": ["..."],
 "milestones": ["...", "..."]}}}
Use every supplied project key exactly once. Keep outcomes and milestones
practical and short (at most 300 characters each), with 2-5 milestones.
"""

VALID_STATUSES = {'suggested', 'in_progress', 'completed'}


def _as_text(value):
    return '' if value is None else str(value).strip()


def _load_json(value, default=None):
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def _selected_career_id(user_id, career_id=None):
    career_id = _as_text(career_id)
    if not career_id:
        from app.services import recommendation_service
        chosen = recommendation_service.get_chosen_career(user_id)
        career_id = _as_text(chosen.get('career_id')) if chosen else ''
    return career_id if career_data.get_career(career_id) else None


def _skills_for_projects(analysis, career):
    focus = []
    for skill in (analysis or {}).get('missing_skills', []):
        if skill not in focus:
            focus.append(skill)
    for skill in (analysis or {}).get('possessed_skills', []):
        if skill not in focus:
            focus.append(skill)
    if not focus:
        for key in ('Key_Technical_Skills', 'Key_Soft_Skills'):
            for skill in _as_text(career.get(key)).split(','):
                skill = skill.strip()
                if skill and skill not in focus:
                    focus.append(skill)
    return focus[:6]


def _difficulty_for(index, experience_level):
    experience = _as_text(experience_level).lower()
    if experience in {'advanced', 'professional', 'working'}:
        return 'Advanced' if index < 3 else 'Intermediate'
    if experience in {'intermediate', 'college', 'some experience'}:
        return 'Intermediate' if index < 3 else 'Beginner'
    return 'Beginner' if index < 2 else 'Intermediate'


def build_templates(career, analysis):
    """Create four project templates matched to the career and skill gaps."""
    name = _as_text(career.get('Career_Name')) or 'this career'
    skills = _skills_for_projects(analysis, career)
    primary = skills[0] if skills else 'the core fundamentals of ' + name
    secondary = skills[1] if len(skills) > 1 else primary
    pathway = _as_text(career.get('pathway')) or (
        'Learn the fundamentals, practise, then apply for suitable entry roles.'
    )
    experience = _as_text((analysis or {}).get('experience_level')) or 'student'
    templates = [
        {
            'key': 'foundation_guide',
            'title': 'Explain the fundamentals of ' + name,
            'difficulty': _difficulty_for(0, experience),
            'required_skills': [primary],
            'technologies': skills[:2],
            'description': (
                'Create a short beginner guide that explains ' + primary +
                ' in the context of ' + name + '.'
            ),
            'outcomes': [
                'Describe ' + primary + ' in plain language.',
                'Connect the skill to one real task from this career.',
            ],
            'milestones': [
                'Outline three key ideas and one example.',
                'Write the guide with a simple diagram or checklist.',
                'Ask one peer to review it and revise the unclear parts.',
            ],
            'portfolio_value': 'Shows clear communication and a solid grasp of basics.',
        },
        {
            'key': 'skill_practice',
            'title': 'Practise ' + secondary + ' with a small task',
            'difficulty': _difficulty_for(1, experience),
            'required_skills': [secondary],
            'technologies': skills[1:3],
            'description': (
                'Complete one small, self-contained task that uses ' + secondary +
                ' and record the steps you took.'
            ),
            'outcomes': [
                'Apply ' + secondary + ' to a concrete problem.',
                'Explain the choices you made and what you would improve.',
            ],
            'milestones': [
                'Define the problem and success criteria.',
                'Build the task and keep notes on decisions.',
                'Write a short reflection on the result.',
            ],
            'portfolio_value': 'Demonstrates hands-on use of a role-relevant skill.',
        },
        {
            'key': 'portfolio_project',
            'title': 'Build one end-to-end ' + name + ' sample',
            'difficulty': _difficulty_for(2, experience),
            'required_skills': skills[:2],
            'technologies': skills[:4],
            'description': (
                'Combine ' + (primary + ' and ' + secondary if secondary != primary else primary) +
                ' in one small project that could be shown in a portfolio.'
            ),
            'outcomes': [
                'Show a complete piece of work from idea to result.',
                'Document the problem, approach, tools and lessons.',
            ],
            'milestones': [
                'Choose a narrow problem and list the required skills.',
                'Build the first working version.',
                'Test it, fix the biggest issue and publish a short write-up.',
            ],
            'portfolio_value': 'A concrete portfolio artefact reviewers can inspect.',
        },
        {
            'key': 'career_scenario',
            'title': 'Plan a realistic entry route for ' + name,
            'difficulty': _difficulty_for(3, experience),
            'required_skills': skills[:3],
            'technologies': skills[:3],
            'description': (
                'Turn the typical pathway into a practical entry plan: ' + pathway
            ),
            'outcomes': [
                'Identify the most relevant entry route for this career.',
                'Set a realistic sequence of skills and practical experience.',
            ],
            'milestones': [
                'List qualification and entry-route requirements.',
                'Map each requirement to one skill or project.',
                'Write a two-minute explanation of why this route fits you.',
            ],
            'portfolio_value': 'Shows career awareness and practical planning.',
        },
    ]
    return templates


def _enrich(career, templates):
    prompt = (
        'Career: ' + _as_text(career.get('Career_Name')) + '\n'
        'Category: ' + _as_text(career.get('Category')) + '\n'
        'Project templates (do not change keys, titles or skills):\n'
        + json.dumps([
            {
                'key': item['key'],
                'title': item['title'],
                'required_skills': item['required_skills'],
                'technologies': item['technologies'],
                'difficulty': item['difficulty'],
                'description': item['description'],
            }
            for item in templates
        ]) + '\n'
    )
    raw = chatbot_service.call_groq_completion(prompt, PROJECT_SYSTEM_PROMPT, max_tokens=1800)
    enriched = parse_project_enrichment(raw, [item['key'] for item in templates])
    if enriched is None:
        return templates, 'fallback'
    for item in templates:
        item.update(enriched[item['key']])
    return templates, 'ai'


def recommend(user_id, career_id=None):
    """Generate and persist four personalised projects for the selected career."""
    selected = _selected_career_id(user_id, career_id)
    if not selected:
        return {'success': False, 'error': 'Choose a valid career first.'}
    career = career_data.get_career(selected) or {}
    analysis = skill_gap_service.latest(user_id, selected)
    templates, source = _enrich(career, build_templates(career, analysis))

    existing = {
        row.project_key: row for row in RecommendedProject.query.filter_by(
            user_id=user_id, career_id=selected
        ).all()
    }
    projects = []
    for item in templates:
        payload = dict(item)
        payload['source'] = source
        row = existing.get(item['key'])
        if row is None:
            row = RecommendedProject(
                user_id=user_id,
                career_id=selected,
                project_key=item['key'],
                status='suggested',
            )
            sqlalchemy.session.add(row)
        # Regenerating wording must not reset the user's saved project status.
        row.payload_json = json.dumps(payload)
        row.difficulty = item['difficulty']
        row.portfolio_value = item['portfolio_value']
        sqlalchemy.session.flush()
        projects.append(_row_to_dict(row))
    sqlalchemy.session.commit()
    return {'success': True, 'career_id': selected, 'projects': projects, 'source': source}


def _row_to_dict(row):
    payload = _load_json(row.payload_json, {}) or {}
    payload.update({
        'id': row.id,
        'career_id': row.career_id,
        'status': row.status,
        'created_at': row.created_at.isoformat(sep=' ', timespec='seconds') if row.created_at else None,
    })
    return payload


def get_projects(user_id, career_id=None):
    """Return persisted project recommendations for a career."""
    query = RecommendedProject.query.filter_by(user_id=user_id)
    if career_id:
        query = query.filter_by(career_id=career_id)
    rows = query.order_by(RecommendedProject.id).all()
    return [_row_to_dict(row) for row in rows]


def set_status(user_id, project_id, status):
    """Update a project's progress status, with ownership validation."""
    try:
        project_id = int(project_id)
    except (TypeError, ValueError):
        return {'success': False, 'error': 'Invalid project.'}
    status = _as_text(status).lower()
    if status not in VALID_STATUSES:
        return {'success': False, 'error': 'Invalid project status.'}
    row = RecommendedProject.query.filter_by(id=project_id, user_id=user_id).first()
    if row is None:
        return {'success': False, 'error': 'Project not found.'}
    row.status = status
    sqlalchemy.session.commit()
    return {'success': True, 'project_id': row.id, 'status': status}
