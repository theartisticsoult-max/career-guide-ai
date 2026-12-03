"""Career-specific interview practice with validated AI explanations.

Questions, difficulty and skill matching are built in Python. The language model
only writes bounded explanations and optional answer feedback as validated JSON;
deterministic text is used when it is unavailable or invalid.
"""
import json
import re

from app.extensions import sqlalchemy
from app.models import InterviewAnswer, InterviewQuestion
from app.services import career_data, chatbot_service, skill_gap_service
from app.services.llm_response import parse_answer_feedback, parse_explanation_map

INTERVIEW_SYSTEM_PROMPT = """You write concise interview preparation guidance.
Use only the supplied career facts and question text. Do not invent salaries,
rankings, institutes, employer names, admission guarantees or personal details.
Respond with a single valid JSON object and no other text:
{"q1": "explanation", "q2": "explanation", ...}
Use every supplied question key exactly once. Keep each explanation under 1200
characters and make it practical for a student.
"""

FEEDBACK_SYSTEM_PROMPT = """You review a student's practice answer.
Be specific and encouraging. Use only the supplied question, career and answer.
Do not invent scores from facts you cannot see. Respond with a single valid JSON
object and no other text:
{"score": 0-100, "strengths": ["..."], "improvements": ["..."], "next_action": "..."}
Use 1-4 short strengths and 1-4 short improvements.
"""

STRUCTURE_CUES = ('because', 'example', 'first', 'then', 'finally', 'result', 'learned')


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


def _skills(career, analysis):
    focus = list((analysis or {}).get('missing_skills', [])[:2])
    focus += list((analysis or {}).get('possessed_skills', [])[:2])
    for key in ('Key_Technical_Skills', 'Key_Soft_Skills'):
        for skill in _as_text(career.get(key)).split(','):
            skill = skill.strip()
            if skill and skill not in focus:
                focus.append(skill)
    return focus[:4]


def _difficulty(index, experience_level):
    experience = _as_text(experience_level).lower()
    if experience in {'advanced', 'professional', 'working'}:
        return 'Advanced' if index < 3 else 'Intermediate'
    if experience in {'intermediate', 'college', 'some experience'}:
        return 'Intermediate' if index < 4 else 'Beginner'
    return 'Beginner' if index < 4 else 'Intermediate'


def build_questions(career, analysis):
    """Build six career-specific questions in Python."""
    name = _as_text(career.get('Career_Name')) or 'this career'
    category = _as_text(career.get('Category')) or 'this field'
    skills = _skills(career, analysis)
    primary = skills[0] if skills else 'the core fundamentals'
    secondary = skills[1] if len(skills) > 1 else primary
    experience = _as_text((analysis or {}).get('experience_level')) or 'student'
    degree = _as_text(career.get('Required_Degree')) or 'the usual qualification'
    exams = _as_text(career.get('Entrance_Exams')) or 'the usual entry route'
    items = [
        ('technical', 'Explain how you would use ' + primary + ' to solve a simple problem in ' + name + '.'),
        ('technical', 'Describe a small task where ' + secondary + ' would matter in this role.'),
        ('conceptual', 'What qualification and entry route usually lead to ' + name + ', and why?'),
        ('conceptual', 'How is ' + name + ' connected to other roles in ' + category + '?'),
        ('behavioural', 'Tell us about a time you learned a difficult skill and how you tracked progress.'),
        ('situational', 'You have limited time to prepare for ' + name + '. What would you practise first and why?'),
    ]
    return [
        {
            'key': 'q{}'.format(index + 1),
            'category': category_name,
            'difficulty': _difficulty(index, experience),
            'question': question,
        }
        for index, (category_name, question) in enumerate(items)
    ]


def _fallback_explanations(career, questions):
    name = _as_text(career.get('Career_Name')) or 'this career'
    degree = _as_text(career.get('Required_Degree')) or 'the usual qualification'
    exams = _as_text(career.get('Entrance_Exams')) or 'the usual entry route'
    pathway = _as_text(career.get('pathway')) or 'Learn the fundamentals, practise, then apply.'
    answers = {
        'technical': (
            'A good answer names the skill, states the problem in one sentence, gives a '
            'simple example, and explains what result you would check.'
        ),
        'conceptual': (
            'Connect your answer to the career facts: ' + degree + ', ' + exams +
            ', and the pathway: ' + pathway
        ),
        'behavioural': (
            'Use a short situation-action-result structure. Name the skill, the steps you '
            'took, and one thing you would do differently.'
        ),
        'situational': (
            'Prioritise the skills listed for ' + name + ', then one small portfolio task, '
            'then a short explanation of your work.'
        ),
    }
    return {item['key']: answers.get(item['category'], answers['technical']) for item in questions}


def generate_questions(user_id, career_id=None):
    """Generate and persist practice questions for the chosen career."""
    selected = _selected_career_id(user_id, career_id)
    if not selected:
        return {'success': False, 'error': 'Choose a valid career first.'}

    # Questions are generated once per career. Re-running this service returns
    # the saved set so submitted answers and feedback are never discarded.
    existing = InterviewQuestion.query.filter_by(
        user_id=user_id, career_id=selected
    ).order_by(InterviewQuestion.id).all()
    if len(existing) == 6:
        return {
            'success': True,
            'career_id': selected,
            'questions': [_question_to_dict(row) for row in existing],
            'source': existing[0].source,
        }

    career = career_data.get_career(selected) or {}
    analysis = skill_gap_service.latest(user_id, selected)
    questions = build_questions(career, analysis)

    prompt = (
        'Career: ' + _as_text(career.get('Career_Name')) + '\n'
        'Category: ' + _as_text(career.get('Category')) + '\n'
        'Questions (use these exact keys):\n'
        + json.dumps([{'key': item['key'], 'question': item['question']} for item in questions])
        + '\n'
    )
    raw = chatbot_service.call_groq_completion(prompt, INTERVIEW_SYSTEM_PROMPT, max_tokens=1800)
    explanations = parse_explanation_map(
        raw, [item['key'] for item in questions], max_length=1200
    )
    source = 'ai' if explanations else 'fallback'
    if explanations is None:
        explanations = _fallback_explanations(career, questions)

    InterviewQuestion.query.filter_by(user_id=user_id, career_id=selected).delete()
    rows = []
    for item in questions:
        row = InterviewQuestion(
            user_id=user_id,
            career_id=selected,
            category=item['category'],
            difficulty=item['difficulty'],
            question=item['question'],
            explanation=explanations[item['key']],
            source=source,
        )
        sqlalchemy.session.add(row)
        sqlalchemy.session.flush()
        rows.append(_question_to_dict(row))
    sqlalchemy.session.commit()
    return {
        'success': True,
        'career_id': selected,
        'questions': rows,
        'source': source,
    }


def _question_to_dict(row, latest_answer=None):
    answer = latest_answer or (row.answers[0] if row.answers else None)
    data = {
        'id': row.id,
        'career_id': row.career_id,
        'category': row.category,
        'difficulty': row.difficulty,
        'question': row.question,
        'explanation': row.explanation,
        'source': row.source,
        'answered': answer is not None,
    }
    if answer is not None:
        data['answer'] = answer.answer
        data['feedback'] = _load_json(answer.feedback_json, {})
        data['score'] = answer.score
    return data


def get_questions(user_id, career_id=None):
    """Return persisted questions with the latest submitted answer."""
    query = InterviewQuestion.query.filter_by(user_id=user_id)
    if career_id:
        query = query.filter_by(career_id=career_id)
    rows = query.order_by(InterviewQuestion.id).all()
    return [
        _question_to_dict(row, row.answers[-1] if row.answers else None)
        for row in rows
    ]


def _deterministic_feedback(answer, question, career, skills):
    words = [word for word in re.findall(r"[A-Za-z]+", answer) if word]
    word_count = len(words)
    lowered = answer.lower()
    cues = sum(1 for cue in STRUCTURE_CUES if cue in lowered)
    matched = [skill for skill in skills if skill.casefold() in lowered]
    score = 35 + min(30, word_count // 3) + min(20, cues * 6) + min(15, len(matched) * 5)
    score = min(95, score)
    strengths = []
    improvements = []
    if word_count >= 40:
        strengths.append('Your answer has enough detail to show your reasoning.')
    else:
        improvements.append('Add two or three concrete sentences so the reviewer can follow your reasoning.')
    if cues:
        strengths.append('You used structure words that make the sequence clear.')
    else:
        improvements.append('Use a simple first/then/finally structure.')
    if matched:
        strengths.append('You connected the answer to role skills: ' + ', '.join(matched[:3]) + '.')
    else:
        improvements.append(
            'Mention at least one skill linked to ' +
            (_as_text(career.get('Career_Name')) or 'this career') + '.'
        )
    if not strengths:
        strengths.append('You submitted a practice answer, which is the first step.')
    return {
        'score': score,
        'strengths': strengths,
        'improvements': improvements,
        'next_action': 'Revise the answer using the improvement points, then practise it aloud in two minutes.',
        'source': 'code',
    }


def submit_answer(user_id, question_id, answer):
    """Store and review a practice answer, with validated AI feedback if available."""
    try:
        question_id = int(question_id)
    except (TypeError, ValueError):
        return {'success': False, 'error': 'Invalid question.'}
    answer = _as_text(answer)
    if len(answer) < 20:
        return {'success': False, 'error': 'Please write at least 20 characters.'}
    question = InterviewQuestion.query.filter_by(id=question_id, user_id=user_id).first()
    if question is None:
        return {'success': False, 'error': 'Question not found.'}
    career = career_data.get_career(question.career_id) or {}
    analysis = skill_gap_service.latest(user_id, question.career_id)
    skills = _skills(career, analysis)
    feedback = _deterministic_feedback(answer, question, career, skills)

    prompt = (
        'Career: ' + _as_text(career.get('Career_Name')) + '\n'
        'Question: ' + _as_text(question.question) + '\n'
        'Student answer: ' + answer + '\n'
    )
    raw = chatbot_service.call_groq_completion(prompt, FEEDBACK_SYSTEM_PROMPT, max_tokens=1000)
    ai_feedback = parse_answer_feedback(raw)
    if ai_feedback:
        ai_feedback['source'] = 'ai'
        feedback = ai_feedback

    row = InterviewAnswer(
        question_id=question.id,
        user_id=user_id,
        answer=answer,
        feedback_json=json.dumps(feedback),
        score=feedback['score'],
    )
    sqlalchemy.session.add(row)
    sqlalchemy.session.commit()
    return {
        'success': True,
        'question_id': question.id,
        'score': feedback['score'],
        'feedback': feedback,
    }
