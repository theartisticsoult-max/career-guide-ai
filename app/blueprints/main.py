"""Public pages and assessment pages."""
from flask import Blueprint, flash, redirect, render_template, request, session, url_for

from app.services import (
    assessment_service,
    career_data,
    discovery_service,
    interview_service,
    profile_service,
    progress_service,
    project_service,
    recommendation_service,
    roadmap_service,
    skill_gap_service,
    user_service,
)
from data.assessment_questions import (
    APTITUDE_QUESTIONS,
    INTEREST_STATEMENTS,
    PREFERENCE_QUESTIONS,
)
main_bp = Blueprint('main', __name__)

# Requests that must not create an anonymous identity.
_NO_GUEST_ENDPOINTS = {'static', 'main.health_check'}


@main_bp.before_app_request
def _ensure_public_identity():
    """Give every visitor an isolated anonymous identity, without login."""
    endpoint = request.endpoint
    if not endpoint or endpoint in _NO_GUEST_ENDPOINTS:
        return
    if endpoint.startswith(('auth.', 'admin.')):
        return
    if 'user_id' not in session:
        user_service.ensure_user_session()


@main_bp.route('/')
def index():
    """Open the main application directly for everyone."""
    return redirect(url_for('main.dashboard'))


@main_bp.route('/categories')
def all_categories():
    """Show all career categories - Public access"""
    if not career_data.is_loaded():
        return "Error loading data", 500
    return render_template('categories.html', categories=career_data.get_categories())


@main_bp.route('/discover')
def discover():
    """Path A entry point: search by name or browse by industry."""
    if not career_data.is_loaded():
        return "Error loading data", 500
    query = request.args.get('q', '').strip()
    results = career_data.search_careers(query) if len(query) >= 2 else []
    return render_template(
        'discover.html',
        categories=career_data.get_categories(),
        query=query,
        results=results,
    )


@main_bp.route('/category/<category>')
def category_page(category):
    """Category page - Public access"""
    if not career_data.is_loaded():
        return "Error loading data", 500
    if not career_data.is_valid_category(category):
        return render_template('404.html'), 404
    return render_template('category.html', category=category)


@main_bp.route('/chatbot')
def chatbot():
    """AI chatbot page"""
    return render_template('chatbot.html')


@main_bp.route('/resources')
def resources():
    """Learning resources page."""
    return render_template('resources.html')


@main_bp.route('/assessment', methods=['GET', 'POST'])
def assessment():
    """Combined three-part assessment with resume support."""
    user_id = session['user_id']
    state = assessment_service.get_state(user_id)
    if state['status'] == 'completed':
        return redirect(url_for('main.dashboard'))

    try:
        part = int(request.args.get('part', state['current_part']))
    except (TypeError, ValueError):
        part = state['current_part']
    part = max(1, min(3, part))

    if request.method == 'POST':
        try:
            submitted_part = int(request.form.get('part', part))
        except (TypeError, ValueError):
            submitted_part = part
        submitted_part = max(1, min(3, submitted_part))

        answers = {}
        if submitted_part == 1:
            for question in INTEREST_STATEMENTS:
                value = request.form.get(question['id'])
                if value and value.isdigit() and 1 <= int(value) <= 5:
                    answers[question['id']] = int(value)
        elif submitted_part == 2:
            for question in APTITUDE_QUESTIONS:
                value = request.form.get(question['id'])
                if value and value.isdigit() and int(value) < len(question['options']):
                    answers[question['id']] = int(value)
        else:
            allowed = {
                question['id']: [option['value'] for option in question['options']]
                for question in PREFERENCE_QUESTIONS
            }
            for key, values in allowed.items():
                value = request.form.get(key)
                if value in values:
                    answers[key] = value

        if not answers:
            flash('Please answer at least one question.', 'error')
            return redirect(url_for('main.assessment', part=submitted_part))

        assessment_service.save_part(user_id, state['assessment_id'], submitted_part, answers)
        if submitted_part == 3:
            combined = assessment_service.get_answers(user_id, state['assessment_id'])
            assessment_service.complete(user_id, state['assessment_id'], combined)
            flash('Assessment complete! Here are your career matches.', 'success')
            return redirect(url_for('main.recommendations'))
        return redirect(url_for('main.assessment', part=submitted_part + 1))

    return render_template(
        'assessment.html',
        part=part,
        questions=assessment_service.questions_for_part(part),
        saved=assessment_service.get_answers(user_id, state['assessment_id']),
        progress=int((part - 1) / 3 * 100),
    )


@main_bp.route('/discovery', methods=['GET', 'POST'])
def discovery():
    """One 12-question discovery assessment (primary Path B)."""
    user_id = session['user_id']
    state = discovery_service.get_state(user_id)
    if state['status'] == 'completed':
        return redirect(url_for('main.recommendations'))
    if state['assessment_id'] is None:
        discovery_service.get_or_create(user_id)
        state = discovery_service.get_state(user_id)

    if request.method == 'POST':
        saved = discovery_service.save_answers(
            user_id, state['assessment_id'], request.form
        )
        if not saved['success']:
            for error in saved['errors']:
                flash(error, 'error')
            return redirect(url_for('main.discovery'))
        completed = discovery_service.complete(user_id, state['assessment_id'])
        if not completed['success']:
            flash(completed['error'], 'error')
            return redirect(url_for('main.discovery'))
        flash('Discovery complete! Here are careers worth exploring.', 'success')
        return redirect(url_for('main.recommendations'))

    return render_template(
        'discovery.html',
        questions=discovery_service.questions(),
        saved=state['saved'],
        progress=int(len(state['saved']) / 12 * 100),
    )


@main_bp.route('/recommendations')
def recommendations():
    """Show code-ranked careers from the user's latest assessment."""
    result = recommendation_service.get_recommendations(session['user_id'])
    if result['needs_assessment']:
        flash('Complete the career discovery first to see your career matches.', 'error')
        return redirect(url_for('main.discovery'))
    return render_template(
        'recommendations.html',
        recommendations=result['items'],
        chosen=result['chosen'],
    )


@main_bp.route('/recommendations/choose', methods=['POST'])
def choose_recommendation():
    """Record a career chosen from the recommendations list."""
    result = recommendation_service.choose_career(
        session['user_id'], request.form.get('career_id', '')
    )
    if result['success']:
        flash('Career saved! You can now build your roadmap.', 'success')
    else:
        flash(result['error'], 'error')
    return redirect(url_for('main.recommendations'))


@main_bp.route('/career/<career_id>/choose', methods=['POST'])
def choose_career_direct(career_id):
    """Path A: choose a career directly, without taking an assessment."""
    result = recommendation_service.choose_career_direct(session['user_id'], career_id)
    if result['success']:
        flash('Career saved! Your personal roadmap is ready.', 'success')
        return redirect(url_for('main.roadmap'))
    flash(result['error'], 'error')
    return redirect(url_for('main.career_detail', career_id=career_id))


@main_bp.route('/roadmap', methods=['GET', 'POST'])
def roadmap():
    """View the chosen career's roadmap and update item progress."""
    user_id = session['user_id']
    if request.method == 'POST':
        action = request.form.get('action', 'toggle')
        if action == 'adapt':
            result = roadmap_service.adapt_roadmap(
                user_id,
                request.form.get('hours_per_week', '4'),
                request.form.get('learning_weeks', '6'),
                request.form.get('current_skills', ''),
                request.form.get('experience_level', 'student'),
            )
            message = (
                'Weekly plan created for your available time.'
                if result['success'] else result['error']
            )
        else:
            result = roadmap_service.toggle_item(user_id, request.form.get('item_id', ''))
            message = 'Step updated.' if result['success'] else result['error']
        flash(message, 'success' if result['success'] else 'error')
        return redirect(url_for('main.roadmap'))

    data = roadmap_service.get_roadmap(user_id)
    if data['needs_career']:
        flash('Choose a career first to build your roadmap.', 'error')
        return redirect(url_for('main.recommendations'))
    return render_template('roadmap.html', roadmap_data=data)


@main_bp.route('/quiz')
def quiz():
    """Legacy quiz now enters the combined assessment."""
    return redirect(url_for('main.assessment'))


@main_bp.route('/psychometric-test')
def psychometric_test():
    """Legacy psychometric test now enters the combined assessment."""
    return redirect(url_for('main.assessment'))


@main_bp.route('/results')
def results():
    """Legacy results page now enters the combined assessment."""
    return redirect(url_for('main.assessment'))


@main_bp.route('/career/<career_id>')
def career_detail(career_id):
    if not career_data.is_loaded():
        return "Error loading data", 500

    career = career_data.get_career(career_id)
    if career is None:
        return render_template('404.html'), 404

    return render_template(
        'career.html',
        career=career,
        similar=career_data.get_similar_careers(career_id, top_n=4),
    )


@main_bp.route('/compare')
def compare():
    if not career_data.is_loaded():
        return "Error loading data", 500
    requested_ids = [cid.strip() for cid in request.args.get('ids', '').split(',') if cid.strip()]
    selected_ids = [cid for cid in requested_ids if career_data.get_career(cid) is not None][:3]
    return render_template(
        'compare.html',
        careers=career_data.get_compare_options(),
        selected_ids=selected_ids,
    )


@main_bp.route('/psychometric-results')
def psychometric_results():
    """Legacy results now enter the combined assessment."""
    return redirect(url_for('main.assessment'))


@main_bp.route('/dashboard')
def dashboard():
    """User dashboard"""
    return render_template('dashboard.html', **user_service.get_dashboard_data(session['user_id']))


@main_bp.route('/journey')
def journey():
    """One place for recommendations, the chosen career and the roadmap."""
    user_id = session['user_id']
    recommendations = recommendation_service.get_recommendations(user_id)
    return render_template(
        'journey.html',
        recommendations=recommendations['items'],
        needs_assessment=recommendations['needs_assessment'],
        chosen=recommendations['chosen'],
        roadmap_data=roadmap_service.get_roadmap(user_id),
        progress=progress_service.get_progress(user_id),
    )


@main_bp.route('/skill-gap', methods=['GET', 'POST'])
def skill_gap():
    """Analyze the selected career's skills against the student's skills."""
    user_id = session['user_id']
    if request.method == 'POST':
        action = request.form.get('action', 'analyze')
        if action == 'skill_status':
            result = skill_gap_service.set_skill_status(
                user_id,
                request.form.get('skill_name', ''),
                request.form.get('status', ''),
                career_id=request.form.get('career_id', ''),
            )
            message = 'Skill status saved.' if result['success'] else result['error']
        else:
            result = skill_gap_service.analyze(
                user_id,
                career_id=request.form.get('career_id', ''),
                current_skills=request.form.get('current_skills', ''),
                education_level=request.form.get('education_level', ''),
                experience_level=request.form.get('experience_level', ''),
            )
            message = 'Skill-gap analysis saved.' if result['success'] else result['error']
        flash(message, 'success' if result['success'] else 'error')
        return redirect(url_for('main.skill_gap', career_id=request.form.get('career_id', '')))

    chosen = recommendation_service.get_chosen_career(user_id)
    career_id = request.args.get('career_id') or (chosen or {}).get('career_id') or ''
    return render_template(
        'skill_gap.html',
        careers=career_data.get_compare_options(),
        selected_career_id=career_id,
        analysis=skill_gap_service.latest(user_id, career_id or None),
        chosen=chosen,
    )


@main_bp.route('/projects', methods=['GET', 'POST'])
def projects():
    """Generate and track portfolio projects matched to the chosen career."""
    user_id = session['user_id']
    if request.method == 'POST':
        action = request.form.get('action', 'generate')
        if action == 'status':
            result = project_service.set_status(
                user_id, request.form.get('project_id', ''),
                request.form.get('status', '')
            )
        else:
            result = project_service.recommend(
                user_id, request.form.get('career_id', '')
            )
        flash(
            'Project updated.' if result['success'] else result['error'],
            'success' if result['success'] else 'error',
        )
        return redirect(url_for('main.projects'))

    chosen = recommendation_service.get_chosen_career(user_id)
    career_id = request.args.get('career_id') or (chosen or {}).get('career_id') or ''
    return render_template(
        'projects.html',
        careers=career_data.get_compare_options(),
        selected_career_id=career_id,
        projects=project_service.get_projects(user_id, career_id or None),
        chosen=chosen,
    )


@main_bp.route('/interview', methods=['GET', 'POST'])
def interview():
    """Career-specific interview practice with saved feedback."""
    user_id = session['user_id']
    if request.method == 'POST':
        action = request.form.get('action', 'generate')
        if action == 'answer':
            result = interview_service.submit_answer(
                user_id, request.form.get('question_id', ''),
                request.form.get('answer', '')
            )
            message = (
                'Answer saved with feedback.' if result['success'] else result['error']
            )
        else:
            result = interview_service.generate_questions(
                user_id, request.form.get('career_id', '')
            )
            message = (
                'Practice questions ready.' if result['success'] else result['error']
            )
        flash(message, 'success' if result['success'] else 'error')
        return redirect(url_for('main.interview'))

    chosen = recommendation_service.get_chosen_career(user_id)
    career_id = request.args.get('career_id') or (chosen or {}).get('career_id') or ''
    return render_template(
        'interview.html',
        careers=career_data.get_compare_options(),
        selected_career_id=career_id,
        questions=interview_service.get_questions(user_id, career_id or None),
        chosen=chosen,
    )


@main_bp.route('/profile', methods=['GET', 'POST'])
def profile():
    """One-time profile form shown after registration."""
    user_id = session['user_id']
    if request.method == 'POST':
        stage = request.form.get('stage', '').strip()
        if stage not in profile_service.STAGES:
            flash('Please choose a valid class stage.', 'error')
            return redirect(url_for('main.profile'))
        result = profile_service.save_profile(
            user_id,
            stage,
            stream=request.form.get('stream', '').strip(),
            interests_text=request.form.get('interests_text', '').strip(),
            city=request.form.get('city', '').strip(),
            country=request.form.get('country', '').strip()[:60],
            region=request.form.get('region', '').strip()[:60],
        )
        if not result['success']:
            flash(result['error'], 'error')
            return redirect(url_for('main.profile'))
        flash('Profile saved!', 'success')
        return redirect(url_for('main.dashboard'))

    return render_template('profile.html', profile=profile_service.get_profile(user_id))


@main_bp.route('/iq-test')
def iq_test():
    """Legacy IQ test now enters the combined assessment."""
    return redirect(url_for('main.assessment'))


@main_bp.route('/iq-test-results')
def iq_test_results():
    """Legacy results now enter the combined assessment."""
    return redirect(url_for('main.assessment'))


@main_bp.route('/health')
def health_check():
    return {'status': 'healthy', 'message': 'Career Guide AI is running'}
