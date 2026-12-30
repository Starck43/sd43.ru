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
from exhibition.models import ConsentLog, Exhibitors, Exhibitions, Jury, Nominations, Organizer, Partners, Winners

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


@override_settings(CACHES=LOCMEM_CACHE, DISABLE_CAPTCHA_IN_DEBUG=True)
class CacheAndWinnersTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_jury_save_and_m2m_invalidate_all_jury_and_index_caches(self):
        from django.core.cache.utils import make_template_fragment_key
        with patch.object(Exhibitions, 'IMAGE_OPTIMIZE_ASYNC', False):
            exh = Exhibitions.objects.create(
                title='Тест 2027',
                slug='2027',
                date_start=timezone.now() - timedelta(days=1),
                date_end=timezone.now() + timedelta(days=30),
            )
        # Имитируем заполненный кэш (как в Redis на проде)
        key_all = make_template_fragment_key('persons', ['jury', None])
        key_year = make_template_fragment_key('persons', ['jury', '2027'])
        key_exh = make_template_fragment_key('exhibition_content', ['2027'])
        key_idx = make_template_fragment_key('index_page')

        with self.captureOnCommitCallbacks(execute=True):
            cache.set(key_all, 'stale-all', 300)
            cache.set(key_year, 'stale-2027', 300)
            cache.set(key_exh, 'stale-exh', 300)
            cache.set(key_idx, 'stale-idx', 300)
            with patch.object(Jury, 'IMAGE_OPTIMIZE_ASYNC', False):
                jury = Jury(name='Новый Член Жюри', slug='new-jury-member', status=True)
                jury.save()

        self.assertIsNone(cache.get(key_all))
        self.assertIsNone(cache.get(key_year))
        self.assertIsNone(cache.get(key_exh))
        self.assertIsNone(cache.get(key_idx))

        # Повторно заполняем кэш и привязываем жюри к выставке через M2M
        with self.captureOnCommitCallbacks(execute=True):
            cache.set(key_all, 'stale-all-2', 300)
            cache.set(key_year, 'stale-2027-2', 300)
            cache.set(key_exh, 'stale-exh-2', 300)
            cache.set(key_idx, 'stale-idx-2', 300)
            exh.jury.add(jury)

        self.assertIsNone(cache.get(key_all))
        self.assertIsNone(cache.get(key_year))
        self.assertIsNone(cache.get(key_exh))
        self.assertIsNone(cache.get(key_idx))

    def test_winners_page_links_name_with_arrow_to_exhibitor_detail(self):
        with patch.object(Exhibitions, 'IMAGE_OPTIMIZE_ASYNC', False):
            exh = Exhibitions.objects.create(
                title='Выставка 2026',
                slug='2026',
                date_start=timezone.now() - timedelta(days=30),
                date_end=timezone.now() - timedelta(days=20),
            )
        nom = Nominations.objects.create(title='Лучшая гостиная', slug='best-living')
        with patch.object(Exhibitors, 'IMAGE_OPTIMIZE_ASYNC', False):
            exhibitor = Exhibitors(name='Студия Тест', slug='studio-test-win', status=True)
            exhibitor.save()
        Winners.objects.create(exhibition=exh, nomination=nom, exhibitor=exhibitor)

        response = self.client.get(reverse('exhibition:winners-list-year', kwargs={'exh_year': '2026'}))
        self.assertEqual(response.status_code, 200)
        detail_url = reverse('exhibition:exhibitor-detail-url', kwargs={'slug': 'studio-test-win'})
        self.assertContains(response, f'href="{detail_url}"')
        self.assertContains(response, 'winners-profile-arrow')
        self.assertContains(response, '#external-arrow-icon')

        exh.exhibitors.add(exhibitor)
        exh_resp = self.client.get(reverse('exhibition:exhibitors-list-year', kwargs={'exh_year': '2026'}))
        self.assertEqual(exh_resp.status_code, 200)
        self.assertContains(exh_resp, 'profile-link')
        self.assertContains(exh_resp, '#external-arrow-icon')


@override_settings(CACHES=LOCMEM_CACHE, DISABLE_CAPTCHA_IN_DEBUG=True)
class AdminWidgetAndInlineTests(TestCase):
    def setUp(self):
        cache.clear()
        self.staff_user = User.objects.create_superuser(
            username='admin-test',
            email='admin-test@example.com',
            password='admin-password',
        )

    def test_site_version_is_4_2_1(self):
        from crm.project import VERSION
        self.assertEqual(VERSION, '4.2.1')

    def test_media_widget_renders_empty_and_filled_safely(self):
        from types import SimpleNamespace
        from exhibition.widgets import MediaWidget

        widget = MediaWidget()
        widget.is_required = False

        empty_html = widget.render('logo', None, attrs={'id': 'id_logo'})
        self.assertIn('data-media-widget', empty_html)
        self.assertIn('is-empty', empty_html)
        self.assertIn('id="logo-clear_id"', empty_html)
        self.assertNotIn('{name}-clear_id', empty_html)
        self.assertNotIn('<script', empty_html)

        class DummyFile:
            url = '/media/logos/evil"onclick="alert(1).png'
            path = '/nonexistent'

            def __str__(self):
                return 'logos/<img onerror=alert(1)>.png'

        filled_html = widget.render('logo', DummyFile(), attrs={'id': 'id_logo'})
        self.assertIn('is-filled', filled_html)
        self.assertNotIn('<img onerror=alert(1)>', filled_html)
        self.assertIn('&lt;img onerror=alert(1)&gt;.png', filled_html)
        self.assertIn('evil&quot;onclick=&quot;alert(1).png', filled_html)
        self.assertIn('Заменить файл', filled_html)
        # Zoom link must be sibling of preview button, not nested inside role="button"
        self.assertLess(filled_html.index('</div><a class="media-widget__zoom"'), filled_html.index('class="media-widget__meta"'))

        # Persisted clear state after failed POST validation (value is False)
        cleared_html = widget.render('logo', False, attrs={'id': 'id_logo'})
        self.assertIn('is-cleared', cleared_html)
        self.assertIn('class="media-widget__clear-input" checked', cleared_html)

        # Disabled and accept attrs honored
        disabled_html = widget.render('logo', None, attrs={'id': 'id_logo', 'disabled': True, 'accept': '.webp'})
        self.assertIn('is-disabled', disabled_html)
        self.assertIn('accept=".webp"', disabled_html)
        self.assertIn('aria-disabled="true"', disabled_html)

        required_widget = MediaWidget()
        required_widget.is_required = True
        required_html = required_widget.render('cover', DummyFile(), attrs={'id': 'id_cover'})
        self.assertNotIn('cover-clear_id', required_html)

        svg_field = SimpleNamespace(accept='.svg')
        svg_widget = MediaWidget(field=svg_field)
        self.assertIn('accept=".svg"', svg_widget.render('logo', None))

    def test_image_inline_formset_sets_next_sort_for_portfolio_and_exhibition(self):
        from django.forms import inlineformset_factory
        from exhibition.forms import ImageInlineForm, ImageInlineFormSet
        from exhibition.models import Gallery, Image, Portfolio

        with patch.object(Exhibitions, 'IMAGE_OPTIMIZE_ASYNC', False), \
                patch.object(Exhibitors, 'IMAGE_OPTIMIZE_ASYNC', False), \
                patch.object(Portfolio, 'IMAGE_OPTIMIZE_ASYNC', False), \
                patch.object(Image, 'IMAGE_OPTIMIZE_ASYNC', False), \
                patch.object(Gallery, 'IMAGE_OPTIMIZE_ASYNC', False):
            exh = Exhibitions.objects.create(
                title='Сортировка 2027',
                slug='sort-2027',
                date_start=timezone.now(),
                date_end=timezone.now() + timedelta(days=5),
            )
            owner = Exhibitors(name='Автор Сорт', slug='author-sort', status=True)
            owner.save()
            portfolio = Portfolio(owner=owner, exhibition=exh, title='Проект Сорт')
            portfolio.save()
            Image.objects.create(portfolio=portfolio, sort=4)
            Gallery.objects.bulk_create([Gallery(exhibition=exh, file='gallery/test.jpg', sort=7)])

        PortfolioFormSet = inlineformset_factory(
            Portfolio, Image, form=ImageInlineForm, formset=ImageInlineFormSet,
            fields=('file', 'sort'), extra=2,
        )
        p_fs = PortfolioFormSet(instance=portfolio)
        self.assertEqual(p_fs.forms[1].initial['sort'], 5)
        self.assertEqual(p_fs.forms[2].initial['sort'], 6)

        GalleryFormSet = inlineformset_factory(
            Exhibitions, Gallery, form=ImageInlineForm, formset=ImageInlineFormSet,
            fields=('file', 'title', 'sort'), extra=2,
        )
        g_fs = GalleryFormSet(instance=exh)
        self.assertEqual(g_fs.forms[1].initial['sort'], 8)
        self.assertEqual(g_fs.forms[2].initial['sort'], 9)

    def test_admin_save_related_ordering_and_events_cache_invalidation(self):
        from types import SimpleNamespace
        from django.contrib.admin.sites import AdminSite
        from django.core.cache.utils import make_template_fragment_key
        from django.test import RequestFactory
        from exhibition.admin import EventsAdmin, ExhibitionsAdmin, PortfolioAdmin
        from exhibition.models import Events, Gallery, Image, Portfolio

        rf = RequestFactory()
        site = AdminSite()

        with patch.object(Exhibitions, 'IMAGE_OPTIMIZE_ASYNC', False), \
                patch.object(Exhibitors, 'IMAGE_OPTIMIZE_ASYNC', False), \
                patch.object(Portfolio, 'IMAGE_OPTIMIZE_ASYNC', False), \
                patch.object(Image, 'IMAGE_OPTIMIZE_ASYNC', False), \
                patch.object(Gallery, 'IMAGE_OPTIMIZE_ASYNC', False):
            exh_a = Exhibitions.objects.create(
                title='Выставка A', slug='exh-a',
                date_start=timezone.now(), date_end=timezone.now() + timedelta(days=3),
            )
            exh_b = Exhibitions.objects.create(
                title='Выставка B', slug='exh-b',
                date_start=timezone.now(), date_end=timezone.now() + timedelta(days=3),
            )
            owner = Exhibitors(name='Автор Порядок', slug='author-order', status=True)
            owner.save()
            portfolio = Portfolio(owner=owner, exhibition=exh_a, title='Проект Порядок')
            portfolio.save()
            img1 = Image.objects.create(portfolio=portfolio, sort=1)
            img2 = Image.objects.create(portfolio=portfolio, sort=2)
            Gallery.objects.bulk_create([
                Gallery(exhibition=exh_a, file='gallery/a1.jpg', sort=1),
                Gallery(exhibition=exh_a, file='gallery/a2.jpg', sort=2),
            ])
            gal1, gal2 = list(Gallery.objects.filter(exhibition=exh_a).order_by('sort'))

            # Test PortfolioAdmin.save_related with id:pos positions (e.g. staged item at pos 2)
            p_admin = PortfolioAdmin(Portfolio, site)
            req = rf.post('/', {'images_order': f'{img2.pk}:1,{img1.pk}:3'})
            req.user = self.staff_user
            form = SimpleNamespace(instance=portfolio, save_m2m=lambda: None)
            with self.captureOnCommitCallbacks(execute=True):
                p_admin.save_related(req, form, [], change=True)
            img1.refresh_from_db()
            img2.refresh_from_db()
            self.assertEqual(img2.sort, 1)
            self.assertEqual(img1.sort, 3)

            # Test ExhibitionsAdmin.save_related with gallery_order + gallery cache invalidation
            e_admin = ExhibitionsAdmin(Exhibitions, site)
            gal_key = make_template_fragment_key('exhibition_gallery', ['exh-a'])
            cache.set(gal_key, 'stale-gallery', 300)
            req_g = rf.post('/', {'gallery_order': f'{gal2.pk}:1,{gal1.pk}:2'})
            req_g.user = self.staff_user
            form_e = SimpleNamespace(instance=exh_a, save_m2m=lambda: None)
            with self.captureOnCommitCallbacks(execute=True):
                e_admin.save_related(req_g, form_e, [], change=True)
            gal1.refresh_from_db()
            gal2.refresh_from_db()
            self.assertEqual(gal2.sort, 1)
            self.assertEqual(gal1.sort, 2)
            self.assertIsNone(cache.get(gal_key))

            # Test EventsAdmin.save_model changing exhibition clears old_exhibition slug cleanly
            from datetime import time as dt_time
            ev = Events.objects.create(
                exhibition=exh_a,
                title='Лекция',
                date_event=timezone.now().date(),
                time_start=dt_time(10, 0),
                time_end=dt_time(11, 0),
            )
            ev_key_a = make_template_fragment_key('exhibition_events', ['exh-a'])
            ev_key_b = make_template_fragment_key('exhibition_events', ['exh-b'])
            cache.set(ev_key_a, 'stale-ev-a', 300)
            cache.set(ev_key_b, 'stale-ev-b', 300)
            ev.exhibition = exh_b
            ev_admin = EventsAdmin(Events, site)
            ev_admin.save_model(rf.post('/'), ev, form=None, change=True)
            self.assertIsNone(cache.get(ev_key_a))
            self.assertIsNone(cache.get(ev_key_b))

    def test_admin_pages_render_without_broken_assets(self):
        from exhibition.models import Portfolio

        with patch.object(Exhibitions, 'IMAGE_OPTIMIZE_ASYNC', False), \
                patch.object(Exhibitors, 'IMAGE_OPTIMIZE_ASYNC', False), \
                patch.object(Portfolio, 'IMAGE_OPTIMIZE_ASYNC', False), \
                patch.object(Designer, 'IMAGE_OPTIMIZE_ASYNC', False):
            exh = Exhibitions.objects.create(
                title='Админ Тест 2027',
                slug='admin-test-2027',
                date_start=timezone.now(),
                date_end=timezone.now() + timedelta(days=5),
            )
            owner = Exhibitors(name='Дизайнер Админ', slug='designer-admin-test', status=True)
            owner.save()
            portfolio = Portfolio(owner=owner, exhibition=exh, title='Портфолио Админ')
            portfolio.save()
            designer = Designer(owner=owner, slug='des-admin-test', status=2)
            designer.save()

        self.client.force_login(self.staff_user)

        dashboard = self.client.get('/admin/', secure=True)
        self.assertEqual(dashboard.status_code, 200)
        self.assertContains(dashboard, '4.2.1')
        self.assertContains(dashboard, 'media-widget.min.js')

        exh_change = self.client.get(f'/admin/exhibition/exhibitions/{exh.pk}/change/', secure=True)
        self.assertEqual(exh_change.status_code, 200)
        self.assertContains(exh_change, 'data-media-widget')
        self.assertContains(exh_change, 'data-formset-prefix="gallery"')
        self.assertContains(exh_change, 'name="gallery_order"')

        portfolio_change = self.client.get(f'/admin/exhibition/portfolio/{portfolio.pk}/change/', secure=True)
        self.assertEqual(portfolio_change.status_code, 200)
        self.assertContains(portfolio_change, 'data-media-widget')
        self.assertContains(portfolio_change, 'data-formset-prefix="images"')
        self.assertContains(portfolio_change, 'name="images_order"')

        designer_change = self.client.get(f'/admin/designers/designer/{designer.pk}/change/', secure=True)
        self.assertEqual(designer_change.status_code, 200)
        self.assertNotContains(designer_change, 'designers.min.js')


@override_settings(
    CACHES=LOCMEM_CACHE,
    DISABLE_CAPTCHA_IN_DEBUG=True,
    SOCIALACCOUNT_PROVIDERS={
        'yandex': {
            'SCOPE': ['login:info', 'login:email'],
            'EMAIL_AUTHENTICATION': True,
            'APP': {'client_id': 'test-yandex-id', 'secret': 'test-yandex-secret'},
        }
    },
)
class YandexEmailAuthTests(TestCase):
    def setUp(self):
        cache.clear()

    def _run_yandex_login(self, email: str, uid: str = 'ya-uid-1', verified: bool = True):
        from django.contrib.messages.storage.fallback import FallbackStorage
        from django.contrib.sessions.middleware import SessionMiddleware
        from django.test import RequestFactory
        from allauth.account.models import EmailAddress
        from allauth.core.context import request_context
        from allauth.socialaccount.adapter import get_adapter
        from allauth.socialaccount.internal.flows.login import complete_login
        from allauth.socialaccount.models import SocialAccount, SocialLogin

        rf = RequestFactory()
        request = rf.get('/accounts/yandex/login/callback/')
        SessionMiddleware(lambda r: None).process_request(request)
        request.session.save()
        setattr(request, '_messages', FallbackStorage(request))
        from django.contrib.auth.models import AnonymousUser
        request.user = AnonymousUser()

        adapter = get_adapter()
        provider = adapter.get_provider(request, 'yandex')
        with request_context(request):
            sociallogin = provider.sociallogin_from_response(
                request,
                {
                    'id': uid,
                    'default_email': email,
                    'first_name': 'Тест',
                    'last_name': 'Яндекс',
                    'display_name': f'ya_{uid}',
                },
            )
            if not verified:
                for addr in sociallogin.email_addresses:
                    addr.verified = False
            sociallogin.state = {'process': 'login'}
            response = complete_login(request, sociallogin)
        msgs = [str(m) for m in request._messages]
        return response, request, msgs

    def test_verified_regular_user_auto_authenticates_and_connects_keeping_password(self):
        from allauth.account.models import EmailAddress
        from allauth.socialaccount.models import SocialAccount

        user = User.objects.create_user(
            username='designer_verified',
            email='verified@yandex.ru',
            password='keep-this-password',
        )
        EmailAddress.objects.create(user=user, email='verified@yandex.ru', verified=True, primary=True)

        response, request, _ = self._run_yandex_login('verified@yandex.ru', uid='ya-101')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/account/')
        self.assertTrue(request.user.is_authenticated)
        self.assertEqual(request.user.pk, user.pk)

        user.refresh_from_db()
        self.assertTrue(user.check_password('keep-this-password'))
        self.assertTrue(SocialAccount.objects.filter(user=user, provider='yandex', uid='ya-101').exists())

    def test_staff_user_is_not_auto_authenticated_by_email(self):
        from allauth.account.models import EmailAddress
        from allauth.socialaccount.models import SocialAccount

        staff = User.objects.create_superuser(
            username='admin_yandex',
            email='admin@yandex.ru',
            password='admin-secret-password',
        )
        EmailAddress.objects.create(user=staff, email='admin@yandex.ru', verified=True, primary=True)

        from urllib.parse import urlencode
        response, request, msgs = self._run_yandex_login('admin@yandex.ru', uid='ya-staff-1')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response.url,
            f"{reverse('account_login')}?{urlencode({'next': reverse('socialaccount_connections')})}",
        )
        self.assertFalse(request.user.is_authenticated)
        self.assertTrue(any('уже зарегистрирован' in m for m in msgs))

        staff.refresh_from_db()
        self.assertTrue(staff.check_password('admin-secret-password'))
        self.assertFalse(SocialAccount.objects.filter(user=staff).exists())

    def test_legacy_user_without_verified_email_redirects_without_wiping_password(self):
        from allauth.account.models import EmailAddress
        from allauth.socialaccount.models import SocialAccount

        legacy = User.objects.create_user(
            username='legacy_user',
            email='legacy@yandex.ru',
            password='legacy-password',
        )
        response, request, msgs = self._run_yandex_login('legacy@yandex.ru', uid='ya-legacy-1')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/accounts/login/', response.url)
        self.assertFalse(request.user.is_authenticated)
        self.assertTrue(any('уже зарегистрирован' in m for m in msgs))
        legacy.refresh_from_db()
        self.assertTrue(legacy.check_password('legacy-password'))
        self.assertFalse(SocialAccount.objects.filter(user=legacy).exists())

        unverified = User.objects.create_user(
            username='unverified_user',
            email='unverified@yandex.ru',
            password='unverified-password',
        )
        EmailAddress.objects.create(user=unverified, email='unverified@yandex.ru', verified=False, primary=True)
        response2, request2, msgs2 = self._run_yandex_login('unverified@yandex.ru', uid='ya-unver-1')
        self.assertEqual(response2.status_code, 302)
        self.assertIn('/accounts/login/', response2.url)
        self.assertFalse(request2.user.is_authenticated)
        unverified.refresh_from_db()
        self.assertTrue(unverified.check_password('unverified-password'))

    def test_brand_new_user_goes_to_social_signup_for_152fz_consent(self):
        response, request, _ = self._run_yandex_login('brandnew@yandex.ru', uid='ya-new-1')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('socialaccount_signup'))
        self.assertFalse(request.user.is_authenticated)

    def test_inactive_user_redirects_with_error_message(self):
        User.objects.create_user(
            username='deactivated_user',
            email='deactivated@yandex.ru',
            password='old-password',
            is_active=False,
        )
        response, request, msgs = self._run_yandex_login('deactivated@yandex.ru', uid='ya-dead-1')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('account_login'))
        self.assertFalse(request.user.is_authenticated)
        self.assertTrue(any('деактивирован' in m for m in msgs))

    def test_already_connected_staff_logs_in_and_connections_page_renders_russian(self):
        from allauth.socialaccount.models import SocialAccount

        staff = User.objects.create_superuser(
            username='linked_staff',
            email='linked-staff@yandex.ru',
            password='staff-password',
        )
        SocialAccount.objects.create(user=staff, provider='yandex', uid='ya-linked-staff')

        response, request, _ = self._run_yandex_login('linked-staff@yandex.ru', uid='ya-linked-staff')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, '/account/')
        self.assertTrue(request.user.is_authenticated)
        self.assertEqual(request.user.pk, staff.pk)

        self.client.force_login(staff)
        conn_resp = self.client.get(reverse('socialaccount_connections'), secure=True)
        self.assertEqual(conn_resp.status_code, 200)
        self.assertContains(conn_resp, 'Привязанные аккаунты')
        self.assertContains(conn_resp, 'Привязать Яндекс ID')
        self.assertContains(conn_resp, 'Отвязать')

    def test_all_auth_and_account_pages_render_cleanly(self):
        # Public auth pages
        for url_name in (
            'account_login',
            'account_signup',
            'account_reset_password',
            'account_reset_password_done',
            'account_inactive',
        ):
            resp = self.client.get(reverse(url_name), secure=True)
            self.assertEqual(resp.status_code, 200, f'{url_name} returned {resp.status_code}')
            self.assertContains(resp, 'auth-card')

        # Authenticated pages (regular user with password)
        user = User.objects.create_user(username='ui_check', email='ui@example.com', password='user-pass-123')
        self.client.force_login(user)
        for url_name in (
            'account_change_password',
            'account_email',
            'socialaccount_connections',
            'exhibition:deactivate-user',
        ):
            resp = self.client.get(reverse(url_name), secure=True)
            self.assertEqual(resp.status_code, 200, f'{url_name} returned {resp.status_code}')
            self.assertContains(resp, 'auth-card')

        # User without password -> password_set renders cleanly (regression for form.as_p|crispy)
        no_pw_user = User.objects.create_user(username='no_pw_ui', email='nopw@example.com', password=None)
        no_pw_user.set_unusable_password()
        no_pw_user.save()
        self.client.force_login(no_pw_user)
        set_pw_resp = self.client.get(reverse('account_set_password'), secure=True)
        self.assertEqual(set_pw_resp.status_code, 200)
        self.assertContains(set_pw_resp, 'Установить пароль')
