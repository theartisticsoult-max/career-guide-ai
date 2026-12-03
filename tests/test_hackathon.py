"""Tests for the hackathon career-development upgrade.

These tests cover code-owned decisions, validated AI enrichment, non-LLM
fallbacks, saved progress and API ownership. The provider is patched in every
case, so no test makes a live model call.
"""
import json
import unittest
from unittest.mock import patch

from app import app, db
from app.models import InterviewQuestion, RecommendedProject, Roadmap, RoadmapItem
from app.services import (
    chat_service,
    interview_service,
    progress_service,
    project_service,
    recommendation_service,
    roadmap_service,
    skill_gap_service,
)
from app.services.llm_response import (
    parse_adaptive_roadmap,
    parse_answer_feedback,
    parse_project_enrichment,
    parse_skill_enrichment,
)

CAREER_ID = 'C001'
ANSWER = (
    'First I would learn the core skills, then build one small portfolio task. '
    'Because the example is practical, I can explain the result and what I learned.'
)


class HackathonTestCase(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        app.config['WTF_CSRF_ENABLED'] = False
        self.client = app.test_client()
        groq_patch = patch(
            'app.services.chatbot_service.call_groq_completion', return_value=None
        )
        groq_patch.start()
        self.addCleanup(groq_patch.stop)

    def _new_user(self, username):
        conn = db.get_connection()
        conn.execute('DELETE FROM users WHERE username = ?', (username,))
        conn.commit()
        conn.close()
        created = db.create_user(username, f'{username}@example.com', 'password123')
        self.assertTrue(created['success'])
        user = db.get_user_by_username(username)
        with self.client.session_transaction() as session:
            session['user_id'] = user['id']
            session['username'] = username
            session['is_admin'] = 0
        return user

    def _prepare(self, username):
        user = self._new_user(username)
        with app.app_context():
            result = recommendation_service.choose_career_direct(user['id'], CAREER_ID)
            self.assertTrue(result['success'])
        return user


class TestValidatedPayloads(HackathonTestCase):
    def test_skill_enrichment_requires_exact_fixed_skills(self):
        skills = ['Python', 'Communication']
        valid = {
            'priorities': {'Python': 'high', 'Communication': 'low'},
            'resources': {'Python': ['Official tutorial'], 'Communication': ['Practice guide']},
            'exercises': {'Python': ['Write one script'], 'Communication': ['Explain one idea']},
        }
        self.assertEqual(parse_skill_enrichment(json.dumps(valid), skills), valid)

        valid['priorities']['Extra'] = 'high'
        self.assertIsNone(parse_skill_enrichment(json.dumps(valid), skills))

        valid['priorities'].pop('Extra')
        valid['priorities']['Python'] = 'urgent'
        self.assertIsNone(parse_skill_enrichment(json.dumps(valid), skills))
        self.assertIsNone(parse_skill_enrichment('{invalid', skills))

    def test_project_enrichment_requires_every_selected_key(self):
        valid = {
            'projects': {
                'foundation_guide': {
                    'description': 'Write a short guide.',
                    'outcomes': ['Explain one idea'],
                    'milestones': ['Draft', 'Review'],
                },
                'skill_practice': {
                    'description': 'Complete one task.',
                    'outcomes': ['Show the result'],
                    'milestones': ['Plan', 'Build', 'Reflect'],
                },
            }
        }
        self.assertIsNotNone(parse_project_enrichment(
            json.dumps(valid), ['foundation_guide', 'skill_practice']
        ))
        valid['projects']['unknown'] = valid['projects']['skill_practice']
        self.assertIsNone(parse_project_enrichment(
            json.dumps(valid), ['foundation_guide', 'skill_practice']
        ))

    def test_answer_feedback_is_bounded(self):
        valid = {
            'score': 82,
            'strengths': ['Clear structure'],
            'improvements': ['Add one example'],
            'next_action': 'Revise and practise aloud.',
        }
        self.assertEqual(parse_answer_feedback(json.dumps(valid)), valid)
        valid['score'] = 180
        self.assertIsNone(parse_answer_feedback(json.dumps(valid)))
        self.assertIsNone(parse_answer_feedback('```json\n{bad}\n```'))

    def test_adaptive_roadmap_preserves_base_fields(self):
        payload = {
            'roadmap': [
                {
                    'phase': 'Week 1', 'type': 'skill', 'title': 'Step One',
                    'detail': 'Learn the basics.', 'est_weeks': 1,
                    'week_label': 'Week 1', 'objective': 'Understand the basics.',
                    'skills': ['Python'], 'assignment': 'Read and summarise.',
                    'project_milestone': 'Write one example.',
                    'next_action': 'Mark the step done.', 'hours_per_week': 4,
                },
                {'phase': 'Week 2', 'type': 'project', 'title': 'Step Two',
                 'detail': 'Build one task.', 'est_weeks': 2},
                {'phase': 'Week 3', 'type': 'exam', 'title': 'Step Three',
                 'detail': 'Check the entry route.', 'est_weeks': 1},
            ]
        }
        parsed = parse_adaptive_roadmap(json.dumps(payload))
        self.assertEqual(len(parsed), 3)
        self.assertEqual(parsed[0]['title'], 'Step One')
        self.assertEqual(parsed[0]['objective'], 'Understand the basics.')
        self.assertEqual(json.loads(parsed[0]['skills_json']), ['Python'])

        payload['roadmap'][0]['type'] = 'unknown'
        self.assertIsNone(parse_adaptive_roadmap(json.dumps(payload)))


class TestSkillGapFlow(HackathonTestCase):
    def test_fallback_analysis_and_skill_progress(self):
        user = self._prepare('skillgapuser')
        with app.app_context():
            result = skill_gap_service.analyze(
                user['id'], career_id=CAREER_ID, current_skills='',
            )
            self.assertTrue(result['success'])
            self.assertTrue(result['required_skills'])
            self.assertEqual(len(result['possessed_skills']), 0)
            self.assertEqual(result['missing_skills'], result['required_skills'])
            self.assertEqual(result['source'], 'fallback')
            latest = skill_gap_service.latest(user['id'], CAREER_ID)
            self.assertEqual(latest['analysis_id'], result['analysis_id'])

            skill = result['missing_skills'][0]
            update = skill_gap_service.set_skill_status(
                user['id'], skill, 'developed', career_id=CAREER_ID
            )
            self.assertTrue(update['success'])
            self.assertEqual(
                skill_gap_service.latest(user['id'], CAREER_ID)['skill_statuses'][skill],
                'developed',
            )
            invalid = skill_gap_service.set_skill_status(
                user['id'], skill, 'mastered', career_id=CAREER_ID
            )
            self.assertFalse(invalid['success'])

    def test_valid_ai_enrichment_does_not_change_code_selected_skills(self):
        user = self._prepare('skillgapaiuser')
        with app.app_context():
            base = skill_gap_service.analyze(user['id'], career_id=CAREER_ID)
            skills = base['missing_skills']
            enrichment = {
                'priorities': {skill: 'high' for skill in skills},
                'resources': {skill: ['Curated resource'] for skill in skills},
                'exercises': {skill: ['Practical exercise'] for skill in skills},
            }
            with patch(
                'app.services.chatbot_service.call_groq_completion',
                return_value=json.dumps(enrichment),
            ):
                result = skill_gap_service.analyze(user['id'], career_id=CAREER_ID)
            self.assertEqual(result['source'], 'ai')
            self.assertEqual(result['missing_skills'], skills)
            self.assertEqual(result['resources'][skills[0]], ['Curated resource'])

    def test_invalid_ai_reply_keeps_fallback(self):
        user = self._prepare('skillgapbadaiuser')
        with app.app_context(), patch(
            'app.services.chatbot_service.call_groq_completion',
            return_value='not json',
        ):
            result = skill_gap_service.analyze(user['id'], career_id=CAREER_ID)
        self.assertEqual(result['source'], 'fallback')
        self.assertTrue(result['resources'][result['missing_skills'][0]])

    def test_skill_gap_page_is_public(self):
        with self.client.session_transaction() as session:
            session.pop('user_id', None)
            session.pop('is_guest', None)
        response = self.client.get('/skill-gap')
        self.assertEqual(response.status_code, 200)


class TestProjectFlow(HackathonTestCase):
    def test_projects_are_generated_tracked_and_not_reset(self):
        user = self._prepare('projectuser')
        with app.app_context():
            result = project_service.recommend(user['id'], CAREER_ID)
            self.assertTrue(result['success'])
            self.assertEqual(len(result['projects']), 4)
            self.assertEqual(result['source'], 'fallback')
            project_id = result['projects'][0]['id']
            stored = project_service.set_status(user['id'], project_id, 'completed')
            self.assertTrue(stored['success'])

            again = project_service.recommend(user['id'], CAREER_ID)
            self.assertEqual(
                [item['id'] for item in again['projects']],
                [item['id'] for item in result['projects']],
            )
            self.assertEqual(again['projects'][0]['status'], 'completed')
            self.assertFalse(project_service.set_status(user['id'], project_id, 'done')['success'])

    def test_project_status_is_owned_by_the_user(self):
        user = self._prepare('projectowneruser')
        other = self._new_user('projectotheruser')
        with app.app_context():
            project = project_service.recommend(user['id'], CAREER_ID)['projects'][0]
            rejected = project_service.set_status(other['id'], project['id'], 'completed')
            self.assertFalse(rejected['success'])
            stored = RecommendedProject.query.filter_by(id=project['id']).first()
            self.assertEqual(stored.status, 'suggested')

    def test_projects_page_and_api_render(self):
        user = self._prepare('projectpageuser')
        with app.app_context():
            project_service.recommend(user['id'], CAREER_ID)
        page = self.client.get('/projects')
        self.assertEqual(page.status_code, 200)
        html = page.data.decode('utf-8', 'replace')
        self.assertIn('Portfolio Projects', html)
        self.assertIn('Your progress', html)
        response = self.client.get('/api/progress')
        self.assertEqual(response.status_code, 200)


class TestInterviewFlow(HackathonTestCase):
    def test_questions_and_answers_are_saved_once(self):
        user = self._prepare('interviewuser')
        with app.app_context():
            result = interview_service.generate_questions(user['id'], CAREER_ID)
            self.assertTrue(result['success'])
            self.assertEqual(len(result['questions']), 6)
            self.assertEqual(result['source'], 'fallback')
            ids = [item['id'] for item in result['questions']]
            self.assertTrue(result['questions'][0]['explanation'])

            submitted = interview_service.submit_answer(user['id'], ids[0], ANSWER)
            self.assertTrue(submitted['success'])
            self.assertEqual(submitted['feedback']['source'], 'code')
            self.assertGreaterEqual(submitted['score'], 0)
            self.assertLessEqual(submitted['score'], 100)

            repeat = interview_service.generate_questions(user['id'], CAREER_ID)
            self.assertEqual([item['id'] for item in repeat['questions']], ids)
            self.assertTrue(repeat['questions'][0]['answered'])
            self.assertEqual(InterviewQuestion.query.filter_by(
                user_id=user['id'], career_id=CAREER_ID
            ).count(), 6)

            self.assertFalse(interview_service.submit_answer(
                user['id'], ids[0], 'too short'
            )['success'])

    def test_valid_ai_explanations_are_used_without_changing_questions(self):
        user = self._prepare('interviewaiuser')
        keys = ['q{}'.format(index) for index in range(1, 7)]
        payload = {key: 'AI explanation for ' + key for key in keys}
        with app.app_context(), patch(
            'app.services.chatbot_service.call_groq_completion',
            return_value=json.dumps(payload),
        ):
            base = interview_service.generate_questions(user['id'], CAREER_ID)
            self.assertEqual(base['source'], 'ai')
            self.assertEqual(base['questions'][0]['explanation'], 'AI explanation for q1')

            # Regeneration is intentionally idempotent so answers are never lost.
            with patch(
                'app.services.chatbot_service.call_groq_completion', return_value=None
            ):
                saved = interview_service.generate_questions(user['id'], CAREER_ID)
            self.assertEqual(saved['source'], 'ai')
            self.assertEqual([item['id'] for item in saved['questions']],
                             [item['id'] for item in base['questions']])

    def test_answer_is_owned_by_the_user(self):
        user = self._prepare('interviewowneruser')
        other = self._new_user('interviewotheruser')
        with app.app_context():
            question = interview_service.generate_questions(user['id'], CAREER_ID)['questions'][0]
            rejected = interview_service.submit_answer(other['id'], question['id'], ANSWER)
            self.assertFalse(rejected['success'])
            self.assertEqual(interview_service.get_questions(other['id'], CAREER_ID), [])

    def test_interview_page_renders_saved_feedback(self):
        user = self._prepare('interviewpageuser')
        with app.app_context():
            question = interview_service.generate_questions(user['id'], CAREER_ID)['questions'][0]
            interview_service.submit_answer(user['id'], question['id'], ANSWER)
        page = self.client.get('/interview')
        self.assertEqual(page.status_code, 200)
        html = page.data.decode('utf-8', 'replace')
        self.assertIn('Interview Practice', html)
        self.assertIn('Feedback', html)
        self.assertIn('/ 100', html)


class TestAdaptiveRoadmap(HackathonTestCase):
    def test_adaptive_roadmap_is_versioned_and_bounded(self):
        user = self._prepare('adaptiveuser')
        with app.app_context():
            bad = roadmap_service.adapt_roadmap(user['id'], 99, 6, '', 'student')
            self.assertFalse(bad['success'])

            result = roadmap_service.adapt_roadmap(
                user['id'], 4, 6, 'Python, communication', 'student'
            )
            self.assertTrue(result['success'])
            self.assertEqual(result['version'], 1)
            items = result['roadmap']['items']
            self.assertTrue(items)
            self.assertTrue(all(item['week_label'] for item in items))
            self.assertTrue(all(item['objective'] for item in items))
            self.assertEqual(result['roadmap']['adaptive']['hours_per_week'], 4)

            second = roadmap_service.adapt_roadmap(
                user['id'], 6, 6, 'Python', 'student'
            )
            self.assertEqual(second['version'], 2)
            self.assertEqual(Roadmap.query.filter_by(
                user_id=user['id'], career_id=CAREER_ID
            ).count(), 2)
            self.assertTrue(RoadmapItem.query.join(Roadmap).filter(
                Roadmap.user_id == user['id']
            ).count() >= 2)

    def test_roadmap_page_offers_adapt_form(self):
        self._prepare('adaptivepageuser')
        page = self.client.get('/roadmap')
        self.assertEqual(page.status_code, 200)
        html = page.data.decode('utf-8', 'replace')
        self.assertIn('Build my weekly plan', html)
        self.assertIn('name="action" value="adapt"', html)
        response = self.client.post('/roadmap', data={
            'action': 'adapt', 'hours_per_week': '5', 'learning_weeks': '4',
            'current_skills': 'Python', 'experience_level': 'student',
        })
        self.assertEqual(response.status_code, 302)
        self.assertIn('/roadmap', response.location)


class TestApiContracts(HackathonTestCase):
    def test_new_apis_are_public(self):
        with self.client.session_transaction() as session:
            session.pop('user_id', None)
            session.pop('is_guest', None)
        for path in ('/api/skill-gap/latest', '/api/progress'):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)

    def test_apis_validate_and_return_json(self):
        user = self._prepare('hackapiuser')
        with app.app_context():
            skill_gap_service.analyze(user['id'], career_id=CAREER_ID)
            project = project_service.recommend(user['id'], CAREER_ID)['projects'][0]
            question = interview_service.generate_questions(user['id'], CAREER_ID)['questions'][0]

        invalid = self.client.post('/api/skill-gap/analyze', json={'career_id': 'NOPE'})
        self.assertEqual(invalid.status_code, 400)
        self.assertFalse(invalid.get_json()['success'])

        latest = self.client.get('/api/skill-gap/latest?career_id=' + CAREER_ID)
        self.assertEqual(latest.status_code, 200)
        self.assertEqual(latest.get_json()['analysis']['career_id'], CAREER_ID)

        status = self.client.post('/api/projects/{}/status'.format(project['id']),
                                  json={'status': 'completed'})
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.get_json()['status'], 'completed')

        bad_status = self.client.post('/api/projects/{}/status'.format(project['id']),
                                      json={'status': 'unknown'})
        self.assertEqual(bad_status.status_code, 400)

        answer = self.client.post('/api/interview/{}/answer'.format(question['id']),
                                  json={'answer': ANSWER})
        self.assertEqual(answer.status_code, 200)
        self.assertEqual(answer.get_json()['feedback']['source'], 'code')

        progress = self.client.get('/api/progress')
        self.assertEqual(progress.status_code, 200)
        self.assertEqual(progress.get_json()['interview_answered_count'], 1)


class TestProgressAndMentor(HackathonTestCase):
    def test_progress_is_aggregated_from_saved_data(self):
        user = self._prepare('progresshackuser')
        with app.app_context():
            skill_gap_service.analyze(user['id'], career_id=CAREER_ID)
            skill = skill_gap_service.latest(user['id'], CAREER_ID)['missing_skills'][0]
            skill_gap_service.set_skill_status(user['id'], skill, 'developed', CAREER_ID)
            project = project_service.recommend(user['id'], CAREER_ID)['projects'][0]
            project_service.set_status(user['id'], project['id'], 'completed')
            question = interview_service.generate_questions(user['id'], CAREER_ID)['questions'][0]
            interview_service.submit_answer(user['id'], question['id'], ANSWER)
            roadmap = roadmap_service.get_roadmap(user['id'])
            roadmap_service.toggle_item(user['id'], roadmap['items'][0]['id'])

            progress = progress_service.get_progress(user['id'])
            self.assertEqual(progress['roadmap_done_count'], 1)
            self.assertEqual(progress['skills_developed'], [skill])
            self.assertEqual(progress['projects_completed'], [project['title']])
            self.assertEqual(progress['interview_answered_count'], 1)
            self.assertEqual(progress['interview_total'], 6)
            self.assertTrue(progress['current_priorities'])
            self.assertEqual(
                progress['recommended_next_action'],
                progress['current_priorities'][0]['label'],
            )

    def test_mentor_uses_and_falls_back_to_real_progress(self):
        user = self._prepare('mentorhackuser')
        with app.app_context():
            skill_gap_service.analyze(user['id'], career_id=CAREER_ID)
            project_service.recommend(user['id'], CAREER_ID)
            roadmap_service.get_roadmap(user['id'])
            context = chat_service.build_context(user['id'])
            self.assertIn('Skill gaps to check:', context)
            self.assertIn('Recommended next action:', context)
            fallback = chat_service.mentor_fallback('What next?', context)
            self.assertIn('**Practical next steps**', fallback)
            self.assertIn('recorded next action', fallback)

    def test_journey_and_dashboard_show_hackathon_progress(self):
        user = self._prepare('journeyhackuser')
        with app.app_context():
            skill_gap_service.analyze(user['id'], career_id=CAREER_ID)
        html = self.client.get('/journey').data.decode('utf-8', 'replace')
        self.assertIn('Suggested next steps', html)
        self.assertIn('Skill Gap', html)
        dashboard = self.client.get('/dashboard').data.decode('utf-8', 'replace')
        self.assertIn('Build Your Skills', dashboard)
        self.assertIn('Suggested next step', dashboard)


if __name__ == '__main__':
    unittest.main()
