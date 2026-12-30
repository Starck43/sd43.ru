import logging
from itertools import chain

from django.conf import settings
from django.contrib import messages
from django.db.models import Q, OuterRef, Subquery, Prefetch, CharField, Case, When
from django.db.models.expressions import F
from django.http import Http404, JsonResponse
from django.shortcuts import redirect
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views.generic.detail import DetailView

from crm.antispam import is_rate_limited
from exhibition.logic import send_email, log_consent
from exhibition.mixins import MetaSeoMixin
from exhibition.models import Categories, Nominations, Winners, Portfolio, Image
from exhibition.utils import get_client_ip
from .forms import FeedbackForm
from .mixins import DesignerAccessMixin
from .models import Designer, Achievement

logger = logging.getLogger(__name__)


class MainPage(DesignerAccessMixin, MetaSeoMixin, DetailView):
	model = Designer
	template_name = 'designers/main_page.html'
	form_class = FeedbackForm

	def get_portfolio_with_cover(self, portfolio_queryset):
		"""Общий метод для аннотации портфолио с обложкой"""
		return portfolio_queryset.filter(status=True).annotate(
			exh_year=F('exhibition__slug'),
			win_year=Subquery(
				Winners.objects.filter(portfolio_id=OuterRef('pk')).values('exhibition__slug')[:1]
			),
			project_cover=Case(
				When(
					Q(cover__exact='') | Q(cover__isnull=True),
					then=Subquery(Image.objects.filter(portfolio_id=OuterRef('pk')).values('file')[:1])
				),
				default='cover',
				output_field=CharField()
			)
		)

	def get_context_data(self, **kwargs):
		designer = self.object

		# Упрощаем: пробуем выставочные, если нет - дополнительное
		portfolio = self.get_portfolio_with_cover(designer.exh_portfolio).order_by('-exh_year')

		if not portfolio:
			portfolio = self.get_portfolio_with_cover(designer.add_portfolio).order_by('order')

		victories = Nominations.objects.filter(
			nomination_for_winner__exhibitor=designer.owner
		).prefetch_related('nomination_for_winner').annotate(
			exh_year=F('nomination_for_winner__exhibition__slug')
		).values('title', 'slug', 'exh_year').order_by('-exh_year')

		context = super().get_context_data(**kwargs)
		context.update({
			'html_classes': ['designer-page'],
			'about': designer.about or designer.owner.description,
			'portfolio_list': portfolio,
			'exh_victories_list': victories,
			'competitions': designer.achievements.filter(~Q(group=2)),
			'publications': designer.achievements.filter(group=2),
			'form': self.form_class(),
		})
		return context


class PortfolioPage(DesignerAccessMixin, MetaSeoMixin, DetailView):
	model = Designer
	template_name = 'designers/portfolio_page.html'
	form_class = FeedbackForm

	def get_portfolio_with_details(self, designer):
		"""Получить все портфолио"""
		exh_ids = designer.exh_portfolio.values_list('pk', flat=True)
		add_ids = designer.add_portfolio.values_list('pk', flat=True)

		return Portfolio.objects.filter(
			pk__in=list(chain(exh_ids, add_ids)),
			status=True
		).prefetch_related(
			Prefetch('nominations', queryset=Nominations.objects.order_by('slug'), to_attr='nominations_list'),
			Prefetch('categories', queryset=Categories.objects.order_by('slug'), to_attr='categories_list')
		).annotate(
			exh_year=F('exhibition__slug'),
			win_year=Subquery(Winners.objects.filter(portfolio_id=OuterRef('pk')).values('exhibition__slug')[:1]),
			project_cover=Case(
				When(
					Q(cover__exact='') | Q(cover__isnull=True),
					then=Subquery(Image.objects.filter(portfolio_id=OuterRef('pk')).values('file')[:1])
				),
				default='cover',
				output_field=CharField()
			),
		).order_by('order')

	def get_filter_attributes(self, designer):
		"""Получить категории для фильтрации"""
		exh_category = designer.exh_portfolio.prefetch_related('nominations__category').annotate(
			category_slug=F('nominations__category__slug'),
			category_name=F('nominations__category__title')
		).values_list('category_slug', 'category_name')

		add_category = designer.add_portfolio.prefetch_related('categories').annotate(
			category_slug=F('categories__slug'),
			category_name=F('categories__title')
		).values_list('category_slug', 'category_name')

		return list(filter(lambda x: x[0] is not None, set(tuple(exh_category) + tuple(add_category))))

	def get_context_data(self, **kwargs):
		designer = self.object
		context = super().get_context_data(**kwargs)

		context.update({
			'html_classes': ['designer-page', 'portfolio'],
			'portfolio_list': self.get_portfolio_with_details(designer),
			'filter_attributes': self.get_filter_attributes(designer),
			'page_url': self.request.build_absolute_uri(),
			'parent_link': designer.get_absolute_url(),
			'page_path': designer.get_portfolio_url(),
			'form': self.form_class(),
		})
		return context


class PortfolioDetailPage(DesignerAccessMixin, MetaSeoMixin, DetailView):
	model = Designer
	template_name = 'designers/portfolio_detail.html'
	form_class = FeedbackForm

	def get_context_data(self, **kwargs):
		context = super().get_context_data(**kwargs)
		designer = self.object
		project_id = self.kwargs['project_id']

		portfolio = Portfolio.objects.filter(
			owner=designer.owner,
			project_id=project_id,
			status=True
		).first()

		if not portfolio:
			raise Http404('Проект не найден')

		context['html_classes'] = ['designer-page', 'project']
		context['project'] = portfolio
		context['page_url'] = self.request.build_absolute_uri()
		context['parent_link'] = designer.get_portfolio_url()
		context['page_path'] = designer.get_project_url(project_id)
		context['cache_timeout'] = 86400
		context['form'] = FeedbackForm()
		return context


def send_message(request, slug):
	""" Отправка сообщения с формы обратной связи (только POST, с капчей и honeypot) """
	try:
		designer = Designer.objects.get_by_slug(slug=slug)
	except Designer.DoesNotExist:
		raise Http404('Дизайнер не найден')

	owner_email = designer.owner.email or (
		designer.owner.user.email if designer.owner.user else ''
	)
	recipients = [owner_email] if owner_email else []
	is_ajax = request.is_ajax()

	if request.method != 'POST':
		return JsonResponse(
			{'status': 'error', 'message': 'Метод не поддерживается.'},
			status=405,
		)

	def error_response(message, status=400):
		if is_ajax:
			return JsonResponse({'status': 'error', 'message': message}, status=status)
		messages.error(request, message)
		return redirect(designer.get_absolute_url())

	if not recipients:
		logger.error('У дизайнера %s не указан e-mail для обратной связи', designer.slug)
		return error_response('К сожалению, не удалось отправить сообщение. Попробуйте позже.', status=500)

	form = FeedbackForm(request.POST, request=request)
	if not form.is_valid():
		errors = form.errors.get_json_data()
		messages_list = [
			error['message']
			for field_errors in errors.values()
			for error in field_errors
		]
		return error_response(
			' '.join(messages_list) or 'Проверьте правильность заполнения формы.',
		)

	# Ограничение частоты сообщений с одного IP (считаем только валидные)
	if is_rate_limited(request, 'designer_feedback', limit=10, period=3600):
		return error_response(
			'Слишком много сообщений с вашего адреса. Попробуйте позже.',
			status=429,
		)

	data = {
		'subdomain': designer.slug,
		'name': form.cleaned_data['name'],
		'email': form.cleaned_data['from_email'],
		'message': form.cleaned_data['message'],
		'consent_timestamp': timezone.localtime(timezone.now()),
		'client_ip': (get_client_ip(request) or '').strip(),
		'policy_url': f'{settings.DOMAIN_URL}/privacy/',
	}

	if email_confirmation(data, recipients):
		log_consent(request, 'designer_feedback', email=form.cleaned_data['from_email'])
		if is_ajax:
			return JsonResponse({'status': 'success'}, safe=False)
		return redirect('/success/')

	return error_response(
		'К сожалению, не удалось отправить сообщение. Попробуйте позже.',
		status=500,
	)


def email_confirmation(data, recipients):
	""" Отправка уведомления дизайнеру на почту """
	if data['message'] and data['email']:
		template = render_to_string('designers/confirm_email.html', {
			'subdomain': data['subdomain'],
			'name': data['name'],
			'email': data['email'],
			'message': data['message'],
			'consent_timestamp': data.get('consent_timestamp'),
			'client_ip': data.get('client_ip', ''),
			'policy_url': data.get('policy_url', f'{settings.DOMAIN_URL}/privacy/'),
		})
		# отправка письма на почту дизайнера
		return send_email('Сообщение с сайта', template, recipients, reply_to=data['email'])
	return None
