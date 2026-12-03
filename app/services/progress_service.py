"""Real progress aggregation for My Journey.

Every number is read from persisted user data. This service never invents
percentages, completions or recommendations.
"""
from app.models import InterviewAnswer, InterviewQuestion, SkillProgress
from app.services import (
    interview_service,
    project_service,
    recommendation_service,
    roadmap_service,
    skill_gap_service,
)


def _career_id(chosen):
    return (chosen or {}).get('career_id')


def _priorities(chosen, roadmap, analysis, developed, missing, projects, questions):
    items = []
    if not chosen:
        items.append({
            'type': 'career',
            'label': 'Choose or discover a career',
            'reason': 'A selected career unlocks the personalised plan.',
        })
        return items

    for skill in missing:
        if skill not in developed and len(items) < 3:
            items.append({
                'type': 'skill',
                'label': 'Develop ' + skill,
                'reason': 'Listed as a missing skill for your selected career.',
            })
    next_milestone = (roadmap or {}).get('next_milestone')
    if next_milestone and len(items) < 3:
        items.append({
            'type': 'milestone',
            'label': next_milestone['title'],
            'reason': 'This is the next incomplete roadmap milestone.',
        })
    next_project = next((item for item in projects if item['status'] != 'completed'), None)
    if next_project and len(items) < 3:
        items.append({
            'type': 'project',
            'label': next_project['title'],
            'reason': 'A portfolio project is still ' + next_project['status'] + '.',
        })
    unanswered = next((item for item in questions if not item['answered']), None)
    if unanswered and len(items) < 3:
        items.append({
            'type': 'interview',
            'label': unanswered['question'],
            'reason': 'This practice question has not been answered yet.',
        })
    if not items:
        items.append({
            'type': 'review',
            'label': 'Review your saved journey',
            'reason': 'All visible priorities are complete. Ask the mentor for a next step.',
        })
    return items


def get_progress(user_id):
    """Aggregate persisted skill, project, roadmap and interview progress."""
    chosen = recommendation_service.get_chosen_career(user_id)
    career_id = _career_id(chosen)
    roadmap = roadmap_service.get_roadmap(user_id) if career_id else {
        'needs_career': True, 'items': [], 'done_count': 0, 'progress': 0,
    }
    analysis = skill_gap_service.latest(user_id, career_id) if career_id else None
    skill_rows = SkillProgress.query.filter_by(user_id=user_id, career_id=career_id).all() if career_id else []
    projects = project_service.get_projects(user_id, career_id) if career_id else []
    questions = interview_service.get_questions(user_id, career_id) if career_id else []

    completed_milestones = [
        {'id': item['id'], 'title': item['title']}
        for item in roadmap.get('items', []) if item.get('done')
    ]
    developed = [row.skill_name for row in skill_rows if row.status == 'developed']
    learning = [row.skill_name for row in skill_rows if row.status == 'learning']
    known = [row.skill_name for row in skill_rows if row.status == 'known']
    missing = list((analysis or {}).get('missing_skills', []))
    projects_completed = [item['title'] for item in projects if item['status'] == 'completed']
    projects_in_progress = [item['title'] for item in projects if item['status'] == 'in_progress']
    answered = [item for item in questions if item['answered']]
    scores = [item['score'] for item in answered if isinstance(item.get('score'), int)]
    average_score = round(sum(scores) / len(scores)) if scores else None

    priorities = _priorities(
        chosen, roadmap, analysis, developed, missing, projects, questions
    )
    return {
        'career': chosen,
        'has_data': bool(chosen or skill_rows or projects or questions),
        'completed_milestones': completed_milestones,
        'skills_developed': developed,
        'skills_learning': learning,
        'skills_known': known,
        'projects_completed': projects_completed,
        'projects_in_progress': projects_in_progress,
        'roadmap_progress': roadmap.get('progress', 0),
        'roadmap_done_count': roadmap.get('done_count', 0),
        'roadmap_total': len(roadmap.get('items', [])),
        'interview_answered_count': len(answered),
        'interview_total': len(questions),
        'interview_average_score': average_score,
        'current_priorities': priorities,
        'recommended_next_action': priorities[0]['label'] if priorities else None,
        'skill_analysis': analysis,
        'projects': projects,
        'questions': questions,
    }


def get_next_action(user_id):
    """Return only the deterministic next action, for lightweight callers."""
    return get_progress(user_id)['recommended_next_action']
