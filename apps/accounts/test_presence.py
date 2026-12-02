from datetime import timedelta
from importlib import import_module

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.http import HttpResponse
from django.test import Client, RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from NDOH_regulatory_bodies.middleware import IdleSessionTimeoutMiddleware
from .presence import staff_presence


class StaffPresenceTests(TestCase):
    def setUp(self):
        self.now = timezone.now()
        self.medical = get_user_model().objects.create_user(
            username='medical.presence', role='registrar', department='Medical Board', password='test-pass')
        self.nursing = get_user_model().objects.create_user(
            username='nursing.presence', role='registrar', department='Nursing Council', password='test-pass')

    def session_for(self, user, age=0, **overrides):
        store = import_module(settings.SESSION_ENGINE).SessionStore()
        store.update({'_auth_user_id': str(user.pk),
                      '_auth_user_backend': settings.AUTHENTICATION_BACKENDS[0],
                      '_auth_user_hash': user.get_session_auth_hash(),
                      'last_activity': (self.now - timedelta(seconds=age)).timestamp(), **overrides})
        store.save()
        return store

    def test_counts_unique_users_and_distinguishes_away(self):
        self.session_for(self.medical, 10)
        self.session_for(self.medical, 40)
        self.session_for(self.nursing, 121)
        data = staff_presence(self.now)
        self.assertEqual(data['online'], 1)
        self.assertEqual(data['counts'], {'medical': 1, 'nursing': 0, 'other': 0})
        self.assertEqual(len(data['users']), 2)
        self.assertEqual(data['users'][1]['status'], 'away')
        self.assertNotIn('email', data['users'][0])

    def test_ignores_expired_revoked_inactive_and_malformed_sessions(self):
        self.session_for(self.medical, settings.SESSION_COOKIE_AGE + 1)
        self.session_for(self.medical, _auth_user_hash='revoked')
        self.session_for(self.medical, last_activity='invalid')
        self.session_for(self.medical, last_activity=float('nan'))
        self.session_for(self.medical, -60)
        expired = self.session_for(self.medical)
        Session.objects.filter(session_key=expired.session_key).update(expire_date=self.now-timedelta(seconds=1))
        self.session_for(self.nursing)
        self.nursing.is_active = False
        self.nursing.save()
        self.assertEqual(staff_presence(self.now)['users'], [])

    def test_logout_removes_presence(self):
        self.client.force_login(self.medical)
        session = self.client.session
        session['last_activity'] = self.now.timestamp()
        session.save()
        self.assertEqual(staff_presence(self.now)['online'], 1)
        self.client.logout()
        self.assertEqual(staff_presence(self.now)['online'], 0)

    def test_endpoint_staff_only_and_not_cached(self):
        url = reverse('staff_presence')
        self.assertEqual(self.client.get(url).status_code, 401)
        applicant = get_user_model().objects.create_user(username='applicant', role='nurse')
        self.client.force_login(applicant)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.medical)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn('no-store', response['Cache-Control'])
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.medical)
        self.assertEqual(csrf_client.post(url, HTTP_ACCEPT="application/json").status_code, 403)

    def test_read_poll_does_not_extend_activity_but_heartbeat_does(self):
        factory = RequestFactory()
        middleware = IdleSessionTimeoutMiddleware(lambda request: HttpResponse())
        original = (self.now-timedelta(seconds=90)).timestamp()
        for method in ('get', 'post'):
            request = getattr(factory, method)(reverse('staff_presence'))
            request.user = self.medical
            request.session = import_module(settings.SESSION_ENGINE).SessionStore()
            request.session['last_activity'] = original
            middleware(request)
            if method == 'get':
                self.assertEqual(request.session['last_activity'], original)
            else:
                self.assertGreater(request.session['last_activity'], original)

    def test_idle_poll_logs_out_instead_of_keeping_session_alive(self):
        self.client.force_login(self.medical)
        session = self.client.session
        session['last_activity'] = (self.now-timedelta(seconds=settings.SESSION_COOKIE_AGE+1)).timestamp()
        session.save()
        response = self.client.get(reverse('staff_presence'))
        self.assertEqual(response.status_code, 302)
        self.assertNotIn('_auth_user_id', self.client.session)
