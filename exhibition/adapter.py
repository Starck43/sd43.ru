from allauth.account.adapter import DefaultAccountAdapter
from allauth.account.models import EmailAddress
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from allauth.socialaccount.providers.base import AuthProcess
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.shortcuts import redirect
from django.urls import reverse
from urllib.parse import urlencode

from .models import Exhibitors
from .utils import get_client_ip

User = get_user_model()


class CustomAccountAdapter(DefaultAccountAdapter):
	""" Hook for overriding the send_mail method of the account adapter """

	def get_client_ip(self, request):
		"""
		Override to handle cases where client IP cannot be determined.
		Instead of raising PermissionDenied, return None or a default IP.
		"""
		client_ip = get_client_ip(request)
		if not client_ip:
			# Return a default IP to avoid rate limiting issues, or None
			return '127.0.0.1'  # Or return None if rate limiting should be skipped
		return client_ip

	def send_mail(self, template_prefix, email, context):
		if not email or not context['user'].email:
			return

		try:
			is_exhibitor = context['user'].groups.filter(name='Exhibitors').exists()
			if is_exhibitor and template_prefix == 'account/email/password_reset_key':
				try:
					protocol = 'https' if self.request.is_secure() else 'http'
					context['exhibitor'] = Exhibitors.objects.filter(user__email=email)[0]
					context['site_path'] = "%s://%s" % (protocol, context['current_site'].domain)
					msg = self.render_mail('account/email/exhibitors/password_reset_key', email, context)
				except Exhibitors.DoesNotExist:
					msg = self.render_mail(template_prefix, email, context)
			else:
				msg = self.render_mail(template_prefix, email, context)

			msg.send()
		except Exception:
			pass

	def pre_login(self, request, user, **kwargs):
		"""
		Блокируем вход, если email не подтвержден.
		Но не блокируем автоматический вход после регистрации.
		"""

		# 1️⃣ Если это auto-login после signup — разрешаем
		if kwargs.get("signup"):
			return super().pre_login(request, user, **kwargs)

		# 2️⃣ Проверяем primary email
		email_address = (
			EmailAddress.objects
			.filter(user=user, primary=True)
			.first()
		)

		# 3️⃣ Если email есть и не подтвержден — блокируем
		if email_address and not email_address.verified:
			raise ValidationError(
				"Подтвердите email перед входом в систему."
			)

		return super().pre_login(request, user, **kwargs)


class CustomSocialAccountAdapter(DefaultSocialAccountAdapter):
	"""Безопасный вход и привязка через Яндекс ID:

	- Подтверждённые обычные аккаунты (EmailAddress.verified=True, не staff/superuser)
	  подхватываются автоматически без сброса пароля и без повторной регистрации.
	- Администраторы (is_staff/is_superuser) и старые/неподтверждённые аккаунты
	  не подхватываются автоматически: пользователь перенаправляется на обычный вход
	  с последующим переходом на страницу привязки Яндекс ID.
	- Новые пользователи проходят форму регистрации с согласием на обработку ПД (152-ФЗ).
	"""

	def _collect_emails(self, sociallogin) -> list[str]:
		emails = []
		seen = set()
		for addr in getattr(sociallogin, 'email_addresses', []) or []:
			raw = (addr.email or '').strip()
			key = raw.lower()
			if raw and key not in seen:
				seen.add(key)
				emails.append(raw)
		user_email = (getattr(sociallogin.user, 'email', '') or '').strip()
		if user_email and user_email.lower() not in seen:
			emails.append(user_email)
		return emails

	def authenticate_by_email(self, sociallogin):
		if sociallogin.account.provider != 'yandex':
			return None

		verified_emails = [
			(e.email or '').strip()
			for e in (sociallogin.email_addresses or [])
			if e.verified and (e.email or '').strip()
		]

		for email in verified_emails:
			if not self.can_authenticate_by_email(sociallogin, email):
				continue

			verified_rows = list(
				EmailAddress.objects
				.select_related('user')
				.filter(email__iexact=email, verified=True, user__is_active=True)
			)
			unique_users = {row.user_id: row.user for row in verified_rows}
			if len(unique_users) != 1:
				continue

			candidate = next(iter(unique_users.values()))
			if candidate.is_staff or candidate.is_superuser:
				continue

			# Убеждаемся, что нет второго активного пользователя с таким же User.email
			duplicate_user = (
				User.objects
				.filter(is_active=True, email__iexact=email)
				.exclude(pk=candidate.pk)
				.exists()
			)
			if duplicate_user:
				continue

			return candidate, email

		return None

	def pre_social_login(self, request, sociallogin):
		super().pre_social_login(request, sociallogin)

		# Уже сматчен по SocialAccount или подтверждённому email — пускаем дальше
		if sociallogin.is_existing:
			return

		# Явная привязка из авторизованного личного кабинета (/accounts/social/connections/)
		if sociallogin.state.get('process') == AuthProcess.CONNECT:
			return

		for email in self._collect_emails(sociallogin):
			active_exists = (
				User.objects.filter(is_active=True, email__iexact=email).exists()
				or EmailAddress.objects.filter(user__is_active=True, email__iexact=email).exists()
			)
			if active_exists:
				messages.warning(
					request,
					f'Аккаунт с адресом {email} уже зарегистрирован. '
					'Для безопасности войдите по логину и паролю (или восстановите пароль), '
					'после чего вы сможете привязать Яндекс ID в личном кабинете.'
				)
				login_url = reverse('account_login')
				next_param = urlencode({'next': reverse('socialaccount_connections')})
				raise ImmediateHttpResponse(redirect(f'{login_url}?{next_param}'))

			inactive_exists = (
				User.objects.filter(is_active=False, email__iexact=email).exists()
				or EmailAddress.objects.filter(user__is_active=False, email__iexact=email).exists()
			)
			if inactive_exists:
				messages.error(
					request,
					f'Аккаунт с адресом {email} деактивирован. '
					'Если вы хотите восстановить доступ, свяжитесь с администратором сайта.'
				)
				raise ImmediateHttpResponse(redirect(reverse('account_login')))
