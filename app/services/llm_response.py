"""Validation for LLM-written explanations and roadmaps.

Ranking and scoring are done in Python; the model is only allowed to write
explanatory text. Structured replies are accepted as validated JSON, and
anything unusable falls back to the non-LLM knowledge base.
"""
import json

ANSWER_KEYS = ('answer', 'response', 'explanation', 'roadmap')


def parse_explanation(raw):
    """Return an explanation string from an LLM completion, or None.

    Expected JSON shape: {"answer": "<markdown explanation or roadmap>"}
    Plain-text completions are accepted for compatibility with older clients;
    malformed JSON objects are rejected so callers use their fallback.
    """
    if not raw or not isinstance(raw, str):
        return None

    text = raw.strip()
    if not text:
        return None

    if text.startswith('```'):
        text = text.strip('`').strip()
        if text.lower().startswith('json'):
            text = text[4:].strip()

    try:
        payload = json.loads(text)
    except (ValueError, TypeError):
        # A JSON-shaped reply that does not parse is unusable: let the caller
        # fall back. Bare text from older clients stays compatible.
        if text[0] in '{[':
            return None
        return text

    if not isinstance(payload, dict):
        return None

    for key in ANSWER_KEYS:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()

    return None


def parse_mentor_answer(raw, max_length=6000):
    """Return a validated JSON mentor answer, or None so callers fall back.

    Unlike the legacy chat parser, plain text is not accepted: the mentor
    contract requires a single JSON object with a non-empty answer string.
    """
    if not raw or not isinstance(raw, str):
        return None

    text = raw.strip()
    if text.startswith('```'):
        text = text.strip('`').strip()
        if text.lower().startswith('json'):
            text = text[4:].strip()

    try:
        payload = json.loads(text)
    except (ValueError, TypeError):
        return None

    if not isinstance(payload, dict):
        return None

    for key in ('answer', 'response', 'explanation'):
        value = payload.get(key)
        if isinstance(value, str) and value.strip() and len(value.strip()) <= max_length:
            return value.strip()
    return None


def parse_explanation_map(raw, keys, max_length=800):
    """Return validated ``{key: explanation}`` JSON, or None.

    ``keys`` are supplied by application code (the already-ranked career IDs).
    The model cannot add, remove or reorder careers; it may only replace the
    explanation text. Any missing, empty or oversized value falls back.
    """
    if not raw or not isinstance(raw, str) or not keys:
        return None

    text = raw.strip()
    if text.startswith('```'):
        text = text.strip('`').strip()
        if text.lower().startswith('json'):
            text = text[4:].strip()

    try:
        payload = json.loads(text)
    except (ValueError, TypeError):
        return None

    if not isinstance(payload, dict):
        return None

    result = {}
    for key in keys:
        value = payload.get(key)
        if not isinstance(value, str):
            return None
        value = value.strip()
        if not value or len(value) > max_length:
            return None
        result[key] = value
    return result


ROADMAP_ITEM_TYPES = {'skill', 'course', 'project', 'certification', 'exam'}


def parse_roadmap(raw, max_items=12):
    """Return validated roadmap items, or None so callers use their fallback.

    Expected JSON shape: ``{"roadmap": [ ... ]}`` or a bare list. Every item
    must supply a phase, an allowed type, a title and a detail string.
    """
    if not raw or not isinstance(raw, str):
        return None

    text = raw.strip()
    if text.startswith('```'):
        text = text.strip('`').strip()
        if text.lower().startswith('json'):
            text = text[4:].strip()

    try:
        payload = json.loads(text)
    except (ValueError, TypeError):
        return None

    if isinstance(payload, dict):
        items = payload.get('roadmap')
    elif isinstance(payload, list):
        items = payload
    else:
        return None

    if not isinstance(items, list) or not 3 <= len(items) <= max_items:
        return None

    cleaned = []
    for item in items:
        if not isinstance(item, dict):
            return None
        item_type = item.get('type')
        phase = item.get('phase')
        title = item.get('title')
        detail = item.get('detail')
        weeks = item.get('est_weeks', 0)
        if item_type not in ROADMAP_ITEM_TYPES:
            return None
        if not isinstance(phase, str) or not phase.strip() or len(phase) > 80:
            return None
        if not isinstance(title, str) or not title.strip() or len(title) > 120:
            return None
        if not isinstance(detail, str) or not detail.strip() or len(detail) > 1000:
            return None
        if isinstance(weeks, bool) or not isinstance(weeks, int) or not 0 <= weeks <= 52:
            return None
        cleaned.append({
            'phase': phase.strip(),
            'type': item_type,
            'title': title.strip(),
            'detail': detail.strip(),
            'est_weeks': weeks,
        })
    return cleaned


def _strip_code_fences(raw):
    """Strip optional Markdown fences before JSON parsing."""
    text = (raw or '').strip()
    if text.startswith('```'):
        text = text.strip('`').strip()
        if text.lower().startswith('json'):
            text = text[4:].strip()
    return text


def _load_payload(raw):
    """Parse a fenced JSON payload into a dict or list, or return None."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        return json.loads(_strip_code_fences(raw))
    except (ValueError, TypeError):
        return None


def _clean_string_list(value, max_items, max_length):
    """Return a bounded list of non-empty strings, or None if invalid."""
    if not isinstance(value, list) or not value or len(value) > max_items:
        return None
    cleaned = []
    for entry in value:
        if not isinstance(entry, str):
            return None
        entry = entry.strip()
        if not entry or len(entry) > max_length:
            return None
        cleaned.append(entry)
    return cleaned


def parse_skill_enrichment(raw, skill_names):
    """Validate AI-written priorities/resources/exercises for fixed skills.

    The application chooses required, possessed and missing skills in Python.
    The model may only enrich those exact skills with bounded text, so it cannot
    add, remove or reorder skills.
    """
    payload = _load_payload(raw)
    if not isinstance(payload, dict) or not skill_names:
        return None

    allowed = set(skill_names)
    priorities = payload.get('priorities')
    resources = payload.get('resources')
    exercises = payload.get('exercises')
    if not all(isinstance(part, dict) for part in (priorities, resources, exercises)):
        return None
    if not (set(priorities) == set(resources) == set(exercises) == allowed):
        return None

    clean_priorities = {}
    for skill, value in priorities.items():
        if value not in {'low', 'medium', 'high'}:
            return None
        clean_priorities[skill] = value

    clean_resources = {}
    clean_exercises = {}
    for skill in skill_names:
        skill_resources = _clean_string_list(resources[skill], 4, 240)
        skill_exercises = _clean_string_list(exercises[skill], 4, 240)
        if skill_resources is None or skill_exercises is None:
            return None
        clean_resources[skill] = skill_resources
        clean_exercises[skill] = skill_exercises

    return {
        'priorities': clean_priorities,
        'resources': clean_resources,
        'exercises': clean_exercises,
    }


def parse_project_enrichment(raw, project_keys):
    """Validate AI-written wording for code-selected project templates."""
    payload = _load_payload(raw)
    if not isinstance(payload, dict) or not project_keys:
        return None
    projects = payload.get('projects')
    if not isinstance(projects, dict) or set(projects) != set(project_keys):
        return None

    cleaned = {}
    for key in project_keys:
        item = projects[key]
        if not isinstance(item, dict):
            return None
        description = item.get('description')
        outcomes = _clean_string_list(item.get('outcomes'), 5, 300)
        milestones = _clean_string_list(item.get('milestones'), 5, 300)
        if not isinstance(description, str) or not description.strip():
            return None
        if len(description.strip()) > 1200:
            return None
        if outcomes is None or milestones is None or len(milestones) < 2:
            return None
        cleaned[key] = {
            'description': description.strip(),
            'outcomes': outcomes,
            'milestones': milestones,
        }
    return cleaned


def parse_answer_feedback(raw, max_length=4000):
    """Validate practice-answer feedback as bounded JSON, or return None."""
    payload = _load_payload(raw)
    if not isinstance(payload, dict):
        return None
    score = payload.get('score')
    if isinstance(score, bool) or not isinstance(score, int) or not 0 <= score <= 100:
        return None
    strengths = _clean_string_list(payload.get('strengths'), 4, 300)
    improvements = _clean_string_list(payload.get('improvements'), 4, 300)
    next_action = payload.get('next_action')
    if strengths is None or improvements is None:
        return None
    if not isinstance(next_action, str) or not next_action.strip():
        return None
    if len(next_action.strip()) > max_length:
        return None
    return {
        'score': score,
        'strengths': strengths,
        'improvements': improvements,
        'next_action': next_action.strip(),
    }


def parse_adaptive_roadmap(raw, max_items=12):
    """Validate the base roadmap plus optional weekly-plan fields.

    Unknown or malformed optional fields are ignored rather than rejecting the
    whole roadmap, preserving compatibility with the original 6-8 step format.
    """
    base_items = parse_roadmap(raw, max_items=max_items)
    payload = _load_payload(raw)
    if not base_items or payload is None:
        return None
    raw_items = payload.get('roadmap') if isinstance(payload, dict) else payload
    if not isinstance(raw_items, list) or len(raw_items) != len(base_items):
        return None

    cleaned = []
    for item, extra in zip(base_items, raw_items):
        merged = dict(item)
        if not isinstance(extra, dict):
            extra = {}
        week_label = extra.get('week_label')
        if isinstance(week_label, str) and week_label.strip() and len(week_label) <= 80:
            merged['week_label'] = week_label.strip()
        objective = extra.get('objective')
        if isinstance(objective, str) and objective.strip() and len(objective) <= 500:
            merged['objective'] = objective.strip()
        assignment = extra.get('assignment')
        if isinstance(assignment, str) and assignment.strip() and len(assignment) <= 800:
            merged['assignment'] = assignment.strip()
        project_milestone = extra.get('project_milestone')
        if (isinstance(project_milestone, str) and project_milestone.strip()
                and len(project_milestone) <= 500):
            merged['project_milestone'] = project_milestone.strip()
        next_action = extra.get('next_action')
        if isinstance(next_action, str) and next_action.strip() and len(next_action) <= 500:
            merged['next_action'] = next_action.strip()
        skills = _clean_string_list(extra.get('skills'), 8, 80)
        if skills is not None:
            merged['skills_json'] = json.dumps(skills)
        hours = extra.get('hours_per_week')
        if (isinstance(hours, int) and not isinstance(hours, bool) and 0 <= hours <= 40):
            merged['hours_per_week'] = hours
        cleaned.append(merged)
    return cleaned
