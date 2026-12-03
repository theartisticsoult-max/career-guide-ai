"""User, dashboard and admin data operations."""

import secrets

from flask import session

from app import db
from app.services import profile_service, recommendation_service, roadmap_service


def ensure_user_session():
    """Return the current identity, creating an anonymous guest if needed.

    Guests get a random, unguessable username/email and an unusable password.
    Their records are isolated by the signed browser session, so one visitor
    can never read another visitor's journey.
    """
    user_id = session.get('user_id')
    if user_id:
        return user_id

    for _ in range(3):
        token = secrets.token_urlsafe(18)
        username = f'guest_{token}'
        result = db.create_user(
            username,
            f'{username}@guest.careerguide.local',
            secrets.token_urlsafe(32),
            full_name='Guest',
        )
        if result.get('success'):
            session['user_id'] = result['user_id']
            session['username'] = 'Guest'
            session['is_admin'] = 0
            session['is_guest'] = True
            return result['user_id']
    return None


def authenticate_user(username, password):
    return db.authenticate_user(username, password)


def register_user(username, email, password, full_name, phone, education, stream):
    return db.create_user(username, email, password, full_name, phone, education, stream)


def get_user(user_id):
    return db.get_user_by_id(user_id)


def is_admin(user_id):
    user = db.get_user_by_id(user_id)
    return bool(user and user.get('is_admin'))


def get_dashboard_data(user_id):
    """Assemble everything the dashboard template needs."""
    from app.services import progress_service
    chosen = recommendation_service.get_chosen_career(user_id)
    roadmap = roadmap_service.get_roadmap(user_id) if chosen else None
    recommendations = recommendation_service.get_recommendations(user_id)
    next_milestone = next(
        (item for item in roadmap['items'] if not item['done']), None
    ) if roadmap else None
    return {
        'user': db.get_user_by_id(user_id),
        'psychometric_results': db.get_psychometric_results(user_id, limit=1),
        'quiz_results': db.get_quiz_results(user_id, limit=1),
        'iq_results': db.get_iq_test_results(user_id, limit=1),
        'iq_stats': db.get_iq_test_stats(user_id),
        'needs_profile': profile_service.needs_profile(user_id),
        'assessed': not recommendations['needs_assessment'],
        'recommendation_count': len(recommendations['items']),
        'top_recommendations': recommendations['items'][:3],
        'chosen': chosen,
        'roadmap': roadmap,
        'next_milestone': next_milestone,
        'hackathon_progress': progress_service.get_progress(user_id),
    }


def get_admin_dashboard_data():
    """Assemble everything the admin dashboard template needs."""
    return {
        'stats': db.get_stats(),
        'users': db.get_all_users(),
        'logs': db.get_admin_logs(),
    }


def get_admin_user_data(user_id):
    """Assemble everything the admin user detail template needs."""
    return {
        'user': db.get_user_by_id(user_id),
        'psychometric_results': db.get_psychometric_results(user_id),
        'quiz_results': db.get_quiz_results(user_id),
    }


def delete_user(admin_id, user_id):
    """Delete a user and record the admin action."""
    db.delete_user(user_id)
    db.log_admin_action(admin_id, f'Deleted user {user_id}', user_id)
