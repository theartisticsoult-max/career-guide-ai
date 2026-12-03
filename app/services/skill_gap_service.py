"""Personalised skill-gap analysis.

Skill selection, possession checks and missing-skill order are deterministic.
The language model is only allowed to write priorities, resources and exercises
for those exact skill names as validated JSON; invalid replies use a fallback.
"""
import json
import math
import re

from app.extensions import sqlalchemy
from app.models import Profile, SkillGapAnalysis, SkillProgress
from app.services import career_data, chatbot_service, recommendation_service
from app.services.llm_response import parse_skill_enrichment

SKILL_SYSTEM_PROMPT = """You help students plan skill development.
Use only the supplied career facts and skill names. Do not invent salaries,
rankings, institutes, course names, guarantees or personal details.
Respond with a single valid JSON object and no other text:
{"priorities": {"exact skill": "low|medium|high"},
 "resources": {"exact skill": ["resource 1", "resource 2"]},
 "exercises": {"exact skill": ["exercise 1", "exercise 2"]}}
Use every supplied skill exactly once in each object. Keep each item under 240
characters. Prefer official documentation, free syllabuses and hands-on practice.
"""

VALID_STATUSES = {'known', 'learning', 'developed'}


def _as_text(value):
    return '' if value is None else str(value).strip()


def _load_json(value, default=None):
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def _split_skills(value):
    if not value:
        return []
    if isinstance(value, (list, tuple, set)):
        raw = list(value)
    else:
        raw = re.split(r'[,\n;]+', str(value))
    seen = set()
    result = []
    for item in raw:
        text = _as_text(item)
        key = text.casefold()
        if text and key not in seen:
            seen.add(key)
            result.append(text)
    return result


def _required_skills(career):
    technical = _split_skills(_as_text(career.get('Key_Technical_Skills')))
    soft = _split_skills(_as_text(career.get('Key_Soft_Skills')))
    seen = set()
    result = []
    for skill in technical + soft:
        key = skill.casefold()
        if key not in seen:
            seen.add(key)
            result.append(skill)
    return result[:12]


def _matches(skill, current_skills):
    key = skill.casefold()
    for value in current_skills:
        value_key = value.casefold()
        if key == value_key or key in value_key or value_key in key:
            return True
    return False


def _profile_defaults(user_id):
    profile = Profile.query.filter_by(user_id=user_id).first()
    if profile is None:
        return '', '', []
    return (
        _as_text(profile.stage),
        _as_text(profile.stream),
        _split_skills(profile.interests_text),
    )


def _assessment_themes(user_id):
    context = recommendation_service.build_context(user_id)
    if not context:
        return []
    riasec = context.get('riasec') or {}
    ranked = sorted(riasec.items(), key=lambda pair: -float(pair[1] or 0))[:2]
    return [letter for letter, _ in ranked if letter]


def _fallback_enrichment(missing):
    if not missing:
        return {'priorities': {}, 'resources': {}, 'exercises': {}}, False
    high_count = max(1, math.ceil(len(missing) / 3))
    priorities = {}
    resources = {}
    exercises = {}
    for index, skill in enumerate(missing):
        priorities[skill] = 'high' if index < high_count else (
            'medium' if index < len(missing) - 1 else 'low'
        )
        resources[skill] = [
            'Read the official beginner documentation or syllabus for ' + skill + '.',
            'Follow one free introductory tutorial, then summarise the key ideas in your own words.',
            'Review the ' + skill + ' requirements listed for this career and make a short checklist.',
        ]
        exercises[skill] = [
            'Complete a small hands-on task that uses ' + skill + ' end to end.',
            'Explain one ' + skill + ' concept in five lines and give a concrete example.',
            'Add what you built to a portfolio note with the problem, steps and result.',
        ]
    return {'priorities': priorities, 'resources': resources, 'exercises': exercises}, False


def _generate_enrichment(career, missing, education_level, experience_level, themes):
    fallback, used_ai = _fallback_enrichment(missing)
    if not missing:
        return fallback, used_ai
    prompt = (
        'Career: ' + _as_text(career.get('Career_Name')) + '\n'
        'Category: ' + _as_text(career.get('Category')) + '\n'
        'Education level: ' + (_as_text(education_level) or 'not specified') + '\n'
        'Experience level: ' + (_as_text(experience_level) or 'student') + '\n'
        'Assessment themes: ' + (', '.join(themes) or 'none recorded') + '\n'
        'Missing skills (use these exact keys): ' + json.dumps(missing) + '\n'
    )
    raw = chatbot_service.call_groq_completion(prompt, SKILL_SYSTEM_PROMPT, max_tokens=1600)
    enriched = parse_skill_enrichment(raw, missing)
    if enriched is None:
        return fallback, False
    return enriched, True


def _selected_career_id(user_id, career_id):
    career_id = _as_text(career_id)
    if not career_id:
        chosen = recommendation_service.get_chosen_career(user_id)
        career_id = _as_text(chosen.get('career_id')) if chosen else ''
    return career_id if career_data.get_career(career_id) else None


def _upsert_skill_progress(user_id, career_id, skills, status):
    for skill in skills:
        row = SkillProgress.query.filter_by(
            user_id=user_id, career_id=career_id, skill_name=skill
        ).first()
        if row is None:
            sqlalchemy.session.add(SkillProgress(
                user_id=user_id, career_id=career_id, skill_name=skill, status=status
            ))
        elif row.status != 'developed':
            row.status = status


def analyze(user_id, career_id='', current_skills='', education_level='',
            experience_level=''):
    """Build, enrich and persist a skill-gap analysis for one career."""
    selected = _selected_career_id(user_id, career_id)
    if not selected:
        return {'success': False, 'error': 'Choose a valid career first.'}

    career = career_data.get_career(selected) or {}
    profile_stage, profile_stream, profile_interests = _profile_defaults(user_id)
    current = _split_skills(current_skills)
    if not current:
        current = profile_interests
    required = _required_skills(career)
    possessed = [skill for skill in required if _matches(skill, current)]
    missing = [skill for skill in required if not _matches(skill, current)]
    education = _as_text(education_level) or profile_stage or profile_stream or 'not specified'
    experience = _as_text(experience_level) or 'student'
    themes = _assessment_themes(user_id)

    enrichment, used_ai = _generate_enrichment(
        career, missing, education, experience, themes
    )
    result = {
        'success': True,
        'career_id': selected,
        'career_name': _as_text(career.get('Career_Name')) or selected,
        'category': _as_text(career.get('Category')),
        'education_level': education,
        'experience_level': experience,
        'assessment_themes': themes,
        'current_skills': current,
        'possessed_skills': possessed,
        'required_skills': required,
        'missing_skills': missing,
        'priorities': enrichment['priorities'],
        'resources': enrichment['resources'],
        'exercises': enrichment['exercises'],
        'source': 'ai' if used_ai else 'fallback',
    }

    row = SkillGapAnalysis(
        user_id=user_id,
        career_id=selected,
        education_level=education,
        experience_level=experience,
        current_skills_json=json.dumps(current),
        analysis_json=json.dumps(result),
        source=result['source'],
    )
    sqlalchemy.session.add(row)
    sqlalchemy.session.flush()
    result['analysis_id'] = row.id
    _upsert_skill_progress(user_id, selected, possessed, 'known')
    _upsert_skill_progress(user_id, selected, missing, 'learning')
    sqlalchemy.session.commit()
    return result


def latest(user_id, career_id=None):
    """Return the newest saved analysis, enriched with skill progress states."""
    query = SkillGapAnalysis.query.filter_by(user_id=user_id)
    if career_id:
        query = query.filter_by(career_id=career_id)
    row = query.order_by(SkillGapAnalysis.id.desc()).first()
    if row is None:
        return None
    result = _load_json(row.analysis_json, {}) or {}
    result['analysis_id'] = row.id
    result['created_at'] = row.created_at.isoformat(sep=' ', timespec='seconds') if row.created_at else None
    result['source'] = row.source
    statuses = {
        item.skill_name: item.status
        for item in SkillProgress.query.filter_by(
            user_id=user_id, career_id=row.career_id
        ).all()
    }
    result['skill_statuses'] = statuses
    return result


def set_skill_status(user_id, skill_name, status, career_id=None):
    """Mark a stored skill as known, learning or developed."""
    skill_name = _as_text(skill_name)
    status = _as_text(status).lower()
    if not skill_name or status not in VALID_STATUSES:
        return {'success': False, 'error': 'Invalid skill update.'}
    selected = _selected_career_id(user_id, career_id)
    if not selected:
        return {'success': False, 'error': 'Choose a valid career first.'}
    row = SkillProgress.query.filter_by(
        user_id=user_id, career_id=selected, skill_name=skill_name
    ).first()
    if row is None:
        return {'success': False, 'error': 'Skill not found in this career analysis.'}
    row.status = status
    sqlalchemy.session.commit()
    return {'success': True, 'skill_name': skill_name, 'status': status}
