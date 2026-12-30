from django.contrib.admin.widgets import AdminFileWidget
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from exhibition.logic import get_image_url


class MediaWidget(AdminFileWidget):
	"""Адаптивный виджет загрузки, предпросмотра и замены изображений в админке."""

	def __init__(self, attrs=None, field=None):
		super().__init__(attrs)
		self.field = field

	def _resolve_accept(self, attrs=None) -> str:
		if attrs and attrs.get('accept'):
			return str(attrs['accept'])
		if self.attrs.get('accept'):
			return str(self.attrs['accept'])
		accept_value = getattr(self.field, 'accept', None) if self.field else None
		if isinstance(accept_value, (list, tuple)):
			return ','.join(accept_value) or 'image/*'
		if isinstance(accept_value, str) and accept_value.strip():
			return accept_value
		return 'image/*'

	def render(self, name, value, attrs=None, renderer=None):
		merged_attrs = {**self.attrs, **(attrs or {})}
		widget_id = merged_attrs.get('id', f'id_{name}')
		clear_id = f'{name}-clear_id'
		accept = self._resolve_accept(merged_attrs)
		is_disabled = bool(merged_attrs.get('disabled'))

		is_cleared = value is False
		file_url = ''
		file_label = ''
		if value and value is not False and getattr(value, 'url', None):
			file_url = get_image_url(value) or value.url
			file_label = str(value).rsplit('/', 1)[-1]

		has_file = bool(file_url)
		is_optional = not self.is_required

		zoom_html = ''
		if has_file:
			preview_inner = format_html(
				'<img class="media-widget__img" src="{url}" alt="{alt}" loading="lazy">',
				url=file_url,
				alt=file_label or name,
			)
			zoom_html = format_html(
				'<a class="media-widget__zoom" href="{url}" target="_blank" rel="noopener" '
				'title="Открыть оригинал" aria-label="Открыть оригинал">'
				'<i class="fas fa-external-link-alt" aria-hidden="true"></i></a>',
				url=file_url,
			)
		elif is_cleared:
			preview_inner = mark_safe(
				'<div class="media-widget__placeholder">'
				'<i class="fas fa-trash-alt" aria-hidden="true"></i>'
				'<span>Файл будет удалён при сохранении</span>'
				'</div>'
			)
		else:
			preview_inner = mark_safe(
				'<div class="media-widget__placeholder">'
				'<i class="fas fa-cloud-upload-alt" aria-hidden="true"></i>'
				'<span>Нажмите или перетащите фото</span>'
				'</div>'
			)

		disabled_attr = mark_safe(' disabled') if is_disabled else ''
		clear_html = ''
		if is_optional:
			clear_hidden = '' if (has_file or is_cleared) else ' hidden'
			clear_checked = ' checked' if is_cleared else ''
			clear_html = format_html(
				'<label class="media-widget__clear" for="{clear_id}"{hidden}>'
				'<input type="checkbox" name="{name}-clear" id="{clear_id}" '
				'class="media-widget__clear-input"{checked}{disabled}>'
				'<span>Очистить</span>'
				'</label>',
				clear_id=clear_id,
				name=name,
				hidden=mark_safe(clear_hidden),
				checked=mark_safe(clear_checked),
				disabled=disabled_attr,
			)

		btn_label = 'Заменить файл' if has_file else 'Выбрать файл'
		meta_hidden = '' if file_label else ' hidden'

		state_classes = ['media-widget']
		state_classes.append('is-filled' if has_file else 'is-empty')
		if is_cleared:
			state_classes.append('is-cleared')
		if is_disabled:
			state_classes.append('is-disabled')

		preview_tabindex = '-1' if is_disabled else '0'
		aria_disabled = 'true' if is_disabled else 'false'

		return format_html(
			'<div class="{classes}" data-media-widget data-optional="{optional}">'
			'<div class="media-widget__stage">'
			'<div class="media-widget__preview" role="button" tabindex="{tabindex}" '
			'aria-disabled="{aria_disabled}" aria-label="Выбрать или заменить изображение">'
			'{preview}'
			'</div>'
			'{zoom_html}'
			'</div>'
			'<div class="media-widget__meta"{meta_hidden}>{file_label}</div>'
			'<div class="media-widget__error" role="alert" hidden></div>'
			'<div class="media-widget__controls">'
			'<button type="button" class="btn btn-primary btn-sm media-widget__trigger"{disabled}>'
			'<i class="fas fa-upload" aria-hidden="true"></i>'
			'<span class="media-widget__btn-text">{btn_label}</span>'
			'</button>'
			'{clear_html}'
			'</div>'
			'<input type="file" name="{name}" id="{widget_id}" accept="{accept}" '
			'class="media-widget__input"{disabled} hidden>'
			'</div>',
			classes=' '.join(state_classes),
			optional='true' if is_optional else 'false',
			tabindex=preview_tabindex,
			aria_disabled=aria_disabled,
			preview=preview_inner,
			zoom_html=zoom_html,
			meta_hidden=mark_safe(meta_hidden),
			file_label=file_label,
			disabled=disabled_attr,
			btn_label=btn_label,
			clear_html=clear_html,
			name=name,
			widget_id=widget_id,
			accept=accept,
		)
