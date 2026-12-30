from datetime import datetime, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from blog.models import Article
from designers.models import Designer
from exhibition.forms import ApplicationForm
from exhibition.models import ConsentLog, Exhibitors, Exhibitions, Jury, Organizer, Partners

User = get_user_model()

LOCMEM_CACHE = {
	'default': {
		'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
	}
}


def application_data(**overrides):
	data = {
		'name': 'Иван',
		'email': 'ivan@example.com',
		'phone': '+7 999 123-45-67',
		'message': 'Хочу участвовать в выставке',
		'privacy_consent': 'on',
		'smart_token': 'test-token',
	}
	data.update(overrides)
	return data


@override_settings(DISABLE_CAPTCHA_IN_DEBUG=True)
class ApplicationFormTests(TestCase):
	def test_valid_form(self):
		form = ApplicationForm(application_data())
		self.assertTrue(form.is_valid(), form.errors)

	def test_honeypot_blocks_bot(self):
		form = ApplicationForm(application_data(website='http://spam.example'))
		self.assertFalse(form.is_valid())

	def test_privacy_consent_required(self):
		data = application_data()
		data.pop('privacy_consent')
		self.assertFalse(ApplicationForm(data).is_valid())

	@override_settings(
		DISABLE_CAPTCHA_IN_DEBUG=False,
		YANDEX_CAPTCHA_CLIENT_KEY='test-client-key',
		YANDEX_CAPTCHA_SERVER_KEY='test-secret',
	)
	def test_missing_captcha_token(self):
		data = application_data()
		data.pop('smart_token')
		form = ApplicationForm(data)
		self.assertFalse(form.is_valid())
		self.assertIn('Токен капчи', str(form.non_field_errors()))

	@override_settings(
		DISABLE_CAPTCHA_IN_DEBUG=False,
		YANDEX_CAPTCHA_CLIENT_KEY='',
		YANDEX_CAPTCHA_SERVER_KEY='',
	)
	def test_unconfigured_captcha_does_not_block(self):
		data = application_data()
		data.pop('smart_token')
		form = ApplicationForm(data)
		self.assertTrue(form.is_valid(), form.errors)

	@override_settings(
		DISABLE_CAPTCHA_IN_DEBUG=False,
		YANDEX_CAPTCHA_CLIENT_KEY='test-client-key',
		YANDEX_CAPTCHA_SERVER_KEY='test-secret',
	)
	@patch('crm.captcha.requests.post')
	def test_captcha_rejected(self, post):
		post.return_value.status_code = 200
		post.return_value.content = b'{"status": "failed"}'
		form = ApplicationForm(application_data())
		self.assertFalse(form.is_valid())
		self.assertIn('Пройдите проверку безопасности', str(form.non_field_errors()))


@override_settings(CACHES=LOCMEM_CACHE, DISABLE_CAPTCHA_IN_DEBUG=True)
class ContactsViewTests(TestCase):
	url = reverse('exhibition:contacts-url')

	def setUp(self):
		cache.clear()

	def test_valid_application_sends_email(self):
		with patch('exhibition.views.send_email', return_value=True) as send:
			response = self.client.post(self.url, application_data())
		self.assertRedirects(response, '/success/', fetch_redirect_response=False)
		send.assert_called_once()

	def test_honeypot_blocks_submission(self):
		with patch('exhibition.views.send_email') as send:
			response = self.client.post(self.url, application_data(website='http://spam.example'))
		self.assertEqual(response.status_code, 200)
		send.assert_not_called()

	def test_rate_limit(self):
		with patch('exhibition.views.send_email', return_value=True):
			for _ in range(5):
				self.client.post(self.url, application_data())
			response = self.client.post(self.url, application_data())
		self.assertEqual(response.status_code, 429)

	@override_settings(
		DISABLE_CAPTCHA_IN_DEBUG=False,
		YANDEX_CAPTCHA_CLIENT_KEY='test-client-key',
	)
	def test_captcha_widget_rendered(self):
		response = self.client.get(self.url)
		self.assertContains(response, 'smartcaptcha.yandexcloud.net/captcha.js')
		self.assertContains(response, 'id_smart_token')


@override_settings(CACHES=LOCMEM_CACHE, DISABLE_CAPTCHA_IN_DEBUG=True)
class ExhibitionDetailTests(TestCase):
    def test_non_ended_exhibition_detail_opens_for_public(self):
        """Новая (незавершённая) выставка открывается для публики без 500.

        Раньше при show_projects=False переменная projects_by_nomination не
        попадала в контекст, в шаблоне резолвилась в строку, и фильтр
        get_item падал с AttributeError: 'str' object has no attribute 'get'.
        """
        exhibition = Exhibitions.objects.create(
            title='Текущая выставка',
            slug='test-exhibition-current',
            date_start=timezone.now() - timedelta(days=5),
            date_end=timezone.now() + timedelta(days=30),
        )
        url = reverse('exhibition:exhibition-detail-url', kwargs={'exh_year': exhibition.slug})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)


@override_settings(CACHES=LOCMEM_CACHE, DISABLE_CAPTCHA_IN_DEBUG=True)
class HomePageTests(TestCase):
    def setUp(self):
        cache.clear()
        self.jury_1 = Jury(name='Жюри 1', slug='jury-test-1', status=True)
        self.jury_1.save()
        self.jury_2 = Jury(name='Жюри 2', slug='jury-test-2', status=True)
        self.jury_2.save()
        self.jury_hidden = Jury(name='Скрытое', slug='jury-hidden', status=False)
        self.jury_hidden.save()

        self.past_exh = Exhibitions.objects.create(
            title='Прошлая 2025',
            slug='2025',
            date_start=timezone.make_aware(datetime(2025, 2, 10, 10, 0)),
            date_end=timezone.make_aware(datetime(2025, 2, 13, 18, 0)),
        )
        self.past_exh.jury.add(self.jury_1, self.jury_2, self.jury_hidden)

        self.upcoming_exh = Exhibitions.objects.create(
            title='2027 КУРС НА СЧАСТЬЕ',
            slug='2027',
            date_start=timezone.now() + timedelta(days=30),
            date_end=timezone.now() + timedelta(days=33),
            location='зал ВЯТКА',
        )
        self.upcoming_exh.jury.add(self.jury_1)
        Article.objects.create(title='Тест статьи', slug='test-article-home', content='<p>Текст</p>')

    def test_homepage_stats_hero_and_original_block_order(self):
        response = self.client.get(reverse('exhibition:index'))
        self.assertEqual(response.status_code, 200)
        stats = response.context['stats']
        self.assertNotIn('designers', stats)
        self.assertEqual(stats['jury'], 2)
        self.assertEqual(stats['years'], int(self.upcoming_exh.exh_year) - 2008 + 1)

        html = response.content.decode()
        self.assertNotIn('hero-overlay', html)
        self.assertIn('Предстоящая выставка', html)
        self.assertLess(html.index('class="stats-section"'), html.index('class="articles-section"'))
        self.assertIn(f'href="{reverse("exhibition:exhibitions-list-url")}"', html)
        self.assertIn(f'href="{reverse("exhibition:category-list-url")}"', html)
        self.assertIn(f'href="{reverse("exhibition:winners-list-all")}"', html)
        self.assertIn(f'href="{reverse("exhibition:jury-list-all")}"', html)

        stats_html = html[html.index('class="stats-section"'):]
        self.assertLess(stats_html.index('лет выставке'), stats_html.index('проектов'))
        self.assertLess(stats_html.index('проектов'), stats_html.index('победителей'))
        self.assertLess(stats_html.index('победителей'), stats_html.index('>жюри<'))

    def test_upcoming_badge_hidden_when_exhibition_started(self):
        self.upcoming_exh.date_start = timezone.now() - timedelta(days=1)
        self.upcoming_exh.save()
        response = self.client.get(reverse('exhibition:index'))
        self.assertNotContains(response, 'Предстоящая выставка')


@override_settings(CACHES=LOCMEM_CACHE, DISABLE_CAPTCHA_IN_DEBUG=True)
class PrivacyAndComplianceTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_instagram_removed_from_models_and_templates(self):
        for model in (Exhibitors, Partners, Organizer):
            field_names = [f.name for f in model._meta.get_fields()]
            self.assertNotIn('instagram', field_names)
        response = self.client.get(reverse('exhibition:privacy-url'))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'logo-instagram')

    def test_no_google_analytics_and_cookie_banner_present(self):
        response = self.client.get(reverse('exhibition:privacy-url'))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'googletagmanager.com')
        self.assertNotContains(response, 'G-Q63J4DDV30')
        self.assertContains(response, 'id="cookieBanner"')
        self.assertContains(response, 'initSd43Metrika')
        self.assertContains(response, 'artservice08@yandex.ru')
        self.assertContains(response, 'Яндекс ID')

    def test_yandex_oauth_callback_and_auto_signup_disabled(self):
        from django.conf import settings
        self.assertFalse(settings.SOCIALACCOUNT_AUTO_SIGNUP)
        self.assertIn('allauth.socialaccount.providers.yandex', settings.INSTALLED_APPS)
        for old_provider in (
            'allauth.socialaccount.providers.vk',
            'allauth.socialaccount.providers.odnoklassniki',
            'allauth.socialaccount.providers.google',
        ):
            self.assertNotIn(old_provider, settings.INSTALLED_APPS)
        self.assertEqual(reverse('yandex_callback'), '/accounts/yandex/login/callback/')

    def test_contacts_logs_consent_and_includes_proof_in_email(self):
        with patch('exhibition.views.send_email', return_value=True) as send:
            response = self.client.post(reverse('exhibition:contacts-url'), application_data())
        self.assertRedirects(response, '/success/', fetch_redirect_response=False)
        log = ConsentLog.objects.get(consent_type='application', email='ivan@example.com')
        self.assertTrue(log.policy_url.endswith('/privacy/'))
        email_html = send.call_args.kwargs['html_content']
        self.assertIn('Согласие на обработку ПД подтверждено', email_html)

    def test_deactivate_user_clears_contacts_pauses_designer_and_notifies(self):
        user = User.objects.create_user(
            username='deact-user',
            email='deact@example.com',
            password='test-password',
            first_name='Анна',
            last_name='Тест',
        )
        with patch.object(Exhibitors, 'IMAGE_OPTIMIZE_ASYNC', False), \
                patch.object(Designer, 'IMAGE_OPTIMIZE_ASYNC', False):
            exhibitor = Exhibitors(
                user=user,
                name='Анна Тест',
                slug='anna-test-deact',
                phone='+7 999 000-00-00',
                email='anna@example.com',
                address='г. Киров',
                vk='https://vk.com/anna',
                tg='https://t.me/anna',
                site='https://anna.example.com',
            )
            exhibitor.save()
            designer = Designer(owner=exhibitor, slug='anna-deact', status=2)
            designer.save()

        self.client.force_login(user)
        with patch('exhibition.views.send_email', return_value=True) as send:
            response = self.client.post(
                reverse('exhibition:deactivate-user'),
                {'deactivate': 'on'},
                secure=True,
            )
        self.assertRedirects(response, reverse('account_logout'), fetch_redirect_response=False)
        user.refresh_from_db()
        exhibitor.refresh_from_db()
        designer.refresh_from_db()
        self.assertFalse(user.is_active)
        self.assertEqual(exhibitor.phone, '')
        self.assertEqual(exhibitor.email, '')
        self.assertEqual(exhibitor.address, '')
        self.assertEqual(exhibitor.vk, '')
        self.assertEqual(exhibitor.tg, '')
        self.assertEqual(exhibitor.site, '')
        self.assertEqual(designer.status, 3)
        self.assertTrue(
            ConsentLog.objects.filter(consent_type='withdrawal', user=user, email='deact@example.com').exists()
        )
        send.assert_called_once()

    @override_settings(
        SOCIALACCOUNT_PROVIDERS={
            'yandex': {
                'SCOPE': ['login:info', 'login:email'],
                'APP': {'client_id': 'test-yandex-id', 'secret': 'test-yandex-secret'},
            }
        }
    )
    def test_login_page_shows_only_yandex_id_and_privacy_note(self):
        response = self.client.get(reverse('account_login'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Войти с Яндекс ID')
        self.assertContains(response, '/accounts/yandex/login/')
        self.assertContains(response, reverse('exhibition:privacy-url'))
        self.assertNotContains(response, '/accounts/vk/')
        self.assertNotContains(response, '/accounts/odnoklassniki/')
        self.assertNotContains(response, '/accounts/google/')
