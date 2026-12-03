"""Regression tests: the core application works without login or registration."""
import unittest
from unittest.mock import patch

from werkzeug.datastructures import MultiDict

from app import app
from app.services import recommendation_service

CORE_PAGES = (
    '/dashboard',
    '/discover',
    '/discover?q=engineer',
    '/career/C001',
    '/categories',
    '/category/Healthcare',
    '/compare',
    '/resources',
    '/chatbot',
    '/discovery',
    '/recommendations',
    '/journey',
    '/profile',
)


class PublicAccessTestCase(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        app.config['WTF_CSRF_ENABLED'] = False
        self.client = app.test_client()
        groq_patch = patch(
            'app.services.chatbot_service.call_groq_completion',
            return_value=None,
        )
        groq_patch.start()
        self.addCleanup(groq_patch.stop)

    def _guest_id(self, client):
        with client.session_transaction() as session:
            return session.get('user_id')

    def _discovery_form(self):
        return MultiDict([
            ('d1', 'working'),
            ('d2', 'Arts'),
            ('d3', 'A'),
            ('d3', 'S'),
            ('d4', 'english'),
            ('d5', 'words'),
            ('d6', 'mixed'),
            ('d7', 'team'),
            ('d8', 'stable'),
            ('d9', '3-5'),
            ('d10', 'low'),
            ('d11', 'town'),
            ('d12', 'yes'),
        ])

    def test_homepage_opens_the_application(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/dashboard', response.location)

        dashboard = self.client.get('/dashboard')
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn(b'I Know What I Want', dashboard.data)

    def test_core_pages_are_public(self):
        for path in CORE_PAGES:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertNotIn(
                    '/login',
                    response.headers.get('Location', ''),
                    'public page redirected to login: ' + path,
                )
                self.assertIn(response.status_code, (200, 302), path)

    def test_navigation_has_no_login_signup_or_logout(self):
        html = self.client.get('/dashboard').data.decode('utf-8', 'replace')
        self.assertIn('Discover Careers', html)
        self.assertIn('My Journey', html)
        self.assertIn('AI Career Mentor', html)
        for removed in ('Sign Up Free', '>Login<', 'Logout (', 'Profile &amp; Settings'):
            self.assertNotIn(removed, html)

    def test_guest_gets_an_isolated_identity(self):
        self.client.get('/dashboard')
        first = self._guest_id(self.client)
        self.assertTrue(first)

        second_client = app.test_client()
        second_client.get('/dashboard')
        second = self._guest_id(second_client)
        self.assertTrue(second)
        self.assertNotEqual(first, second)

    def test_guest_can_complete_the_full_journey(self):
        self.client.get('/dashboard')

        assessment = self.client.get('/discovery')
        self.assertEqual(assessment.status_code, 200)

        submitted = self.client.post('/discovery', data=self._discovery_form())
        self.assertEqual(submitted.status_code, 302)
        self.assertIn('/recommendations', submitted.location)

        recommendations = self.client.get('/recommendations')
        self.assertEqual(recommendations.status_code, 200)
        self.assertNotIn(
            '/login',
            recommendations.headers.get('Location', ''),
        )

        chosen = self.client.post('/career/C001/choose')
        self.assertEqual(chosen.status_code, 302)
        self.assertIn('/roadmap', chosen.location)
        self.assertEqual(self.client.get('/roadmap').status_code, 200)

        journey = self.client.get('/journey')
        self.assertEqual(journey.status_code, 200)
        journey_html = journey.data.decode('utf-8', 'replace')
        guest_id = self._guest_id(self.client)
        with app.app_context():
            choice = recommendation_service.get_chosen_career(guest_id)
        self.assertIsNotNone(choice)
        self.assertIn(choice['Career_Name'], journey_html)

    def test_guest_journeys_do_not_leak_between_visitors(self):
        self.client.get('/dashboard')
        self.client.post('/career/C001/choose')
        first_id = self._guest_id(self.client)
        with app.app_context():
            first_choice = recommendation_service.get_chosen_career(first_id)
        self.assertIsNotNone(first_choice)

        visitor = app.test_client()
        visitor.get('/dashboard')
        second_id = self._guest_id(visitor)
        with app.app_context():
            second_choice = recommendation_service.get_chosen_career(second_id)
        self.assertIsNone(second_choice)
        self.assertNotIn(
            first_choice['Career_Name'],
            visitor.get('/journey').data.decode('utf-8', 'replace'),
        )

    def test_public_api_endpoints_work_without_login(self):
        response = self.client.get('/api/chatbot/history')
        self.assertEqual(response.status_code, 200)
        self.assertIn('logged_in', response.get_json())

    def test_account_pages_remain_available_but_unlinked(self):
        for path in ('/login', '/register'):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)


if __name__ == '__main__':
    unittest.main()
