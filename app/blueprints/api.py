"""JSON APIs. Routes validate input and delegate to services."""
from flask import Blueprint, current_app, jsonify, request, session

from app import limiter
from app.services import (
    career_data,
    chat_service,
    interview_service,
    progress_service,
    project_service,
    skill_gap_service,
)
from app.services.iq_service import submit_iq_test
from app.services.psychometric_service import submit_psychometric
from app.services.quiz_service import submit_quiz

api_bp = Blueprint('api', __name__)


def _mentor_user_id():
    """Guests keep the original anonymous mentor, without saved user context."""
    if session.get('is_guest'):
        return None
    return session.get('user_id')


@api_bp.route('/api/quiz/submit', methods=['POST'])
def quiz_submit():
    try:
        result = submit_quiz(session['user_id'], request.json)
        return jsonify(result)
    except Exception:
        current_app.logger.exception('Error in submit_quiz')
        return jsonify({'success': False, 'error': 'Internal server error'}), 500


@api_bp.route('/api/psychometric/submit', methods=['POST'])
def psychometric_submit():
    try:
        result = submit_psychometric(session['user_id'], request.json)
        return jsonify(result)
    except Exception:
        current_app.logger.exception('Error in submit_psychometric')
        return jsonify({'success': False, 'error': 'Internal server error'}), 500


@api_bp.route('/api/chatbot', methods=['POST'])
@limiter.limit('20/minute')
def api_chatbot():
    try:
        data = request.json or {}
        message = data.get('message', '').strip()
        history = data.get('history', [])

        if not message:
            return jsonify({'response': "Please enter a question or message."}), 400

        response = chat_service.respond(
            _mentor_user_id(), message, history
        )
        return jsonify({'response': response})
    except Exception:
        current_app.logger.exception('Chatbot error')
        return jsonify({'response': "I'm having trouble processing your request. Please try again later."}), 500


@api_bp.route('/api/chatbot/history')
def api_chatbot_history():
    """Return stored chat messages for the signed-in user."""
    user_id = _mentor_user_id()
    return jsonify({
        'logged_in': bool(user_id),
        'messages': chat_service.get_display_history(user_id),
    })


@api_bp.route('/api/chatbot/clear', methods=['POST'])
def api_chatbot_clear():
    """Clear the logged-in user's stored conversation."""
    try:
        chat_service.clear_history(_mentor_user_id())
        return jsonify({'success': True})
    except Exception:
        current_app.logger.exception('Chatbot clear error')
        return jsonify({'success': False}), 500


@api_bp.route('/api/skill-gap/analyze', methods=['POST'])
@limiter.limit('10/minute')
def api_skill_gap_analyze():
    data = request.json or {}
    result = skill_gap_service.analyze(
        session['user_id'],
        career_id=str(data.get('career_id', '')).strip(),
        current_skills=str(data.get('current_skills', '')).strip(),
        education_level=str(data.get('education_level', '')).strip(),
        experience_level=str(data.get('experience_level', '')).strip(),
    )
    return jsonify(result), (200 if result['success'] else 400)


@api_bp.route('/api/skill-gap/latest')
def api_skill_gap_latest():
    result = skill_gap_service.latest(session['user_id'], request.args.get('career_id'))
    return jsonify({'analysis': result})


@api_bp.route('/api/projects/recommend', methods=['POST'])
@limiter.limit('10/minute')
def api_projects_recommend():
    data = request.json or {}
    result = project_service.recommend(
        session['user_id'], str(data.get('career_id', '')).strip()
    )
    return jsonify(result), (200 if result['success'] else 400)


@api_bp.route('/api/projects/<int:project_id>/status', methods=['POST'])
def api_project_status(project_id):
    data = request.json or {}
    result = project_service.set_status(
        session['user_id'], project_id, str(data.get('status', '')).strip()
    )
    return jsonify(result), (200 if result['success'] else 400)


@api_bp.route('/api/interview/questions', methods=['POST'])
@limiter.limit('10/minute')
def api_interview_questions():
    data = request.json or {}
    result = interview_service.generate_questions(
        session['user_id'], str(data.get('career_id', '')).strip()
    )
    return jsonify(result), (200 if result['success'] else 400)


@api_bp.route('/api/interview/<int:question_id>/answer', methods=['POST'])
def api_interview_answer(question_id):
    data = request.json or {}
    result = interview_service.submit_answer(
        session['user_id'], question_id, str(data.get('answer', '')).strip()
    )
    return jsonify(result), (200 if result['success'] else 400)


@api_bp.route('/api/progress')
def api_progress():
    return jsonify(progress_service.get_progress(session['user_id']))


@api_bp.route('/api/all-careers')
def all_careers():
    return jsonify(career_data.get_all_careers())


@api_bp.route('/api/featured-careers')
def featured_careers():
    return jsonify(career_data.get_featured_careers())


@api_bp.route('/api/categories')
def categories():
    return jsonify(career_data.get_categories())


@api_bp.route('/api/category/<category>')
def category(category):
    return jsonify(career_data.get_careers_by_category(category))


@api_bp.route('/api/career/<career_id>')
def career(career_id):
    if not career_data.is_loaded():
        return jsonify({'error': 'Data not loaded'}), 500

    career_record = career_data.get_career(career_id)
    if career_record is None:
        return jsonify({'error': 'Career not found'}), 404

    return jsonify(career_record)


@api_bp.route('/api/compare', methods=['POST'])
def compare():
    career_ids = request.json.get('career_ids', [])
    return jsonify({'careers': career_data.compare_careers(career_ids)})


@api_bp.route('/api/search')
def search():
    return jsonify(career_data.search_careers(request.args.get('q', '')))


@api_bp.route('/api/iq-test/submit', methods=['POST'])
def iq_test_submit():
    """Save IQ test results"""
    try:
        result = submit_iq_test(session['user_id'], request.json)
        return jsonify(result)
    except Exception:
        current_app.logger.exception('Error in submit_iq_test')
        return jsonify({'success': False, 'error': 'Internal server error'}), 500
