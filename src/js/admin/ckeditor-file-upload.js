(() => {
	const BUTTON_CLASS = 'ck-file-upload-btn';
	const LOADING_CLASS = 'ck-file-upload-btn--loading';
	const NOTICE_CLASS = 'ck-file-upload-notice';
	const NOTICE_HIDE_DELAY = 6000;

	const PAPERCLIP_SVG = `
		<svg class="ck ck-icon ck-reset_all-excluded ck-icon_inherit-color ck-button__icon"
			viewBox="0 0 20 20" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
			<path d="M13.5 4.5a3 3 0 0 0-4.243 0L4.31 9.448a4.5 4.5 0 0 0 6.364 6.364l5.657-5.657a1 1 0 1 0-1.414-1.414l-5.657 5.657a2.5 2.5 0 1 1-3.536-3.536l4.95-4.948a1 1 0 0 1 1.414 1.414l-4.243 4.243a.5.5 0 0 1-.707-.707l3.536-3.536A1 1 0 0 0 9.257 5.91L5.722 9.448a2.5 2.5 0 0 0 3.535 3.535l4.243-4.242a3 3 0 0 0 0-4.243z"/>
		</svg>`;

	const SPINNER_SVG = `
		<svg class="ck ck-icon ck-reset_all-excluded ck-icon_inherit-color ck-button__icon ck-file-upload-btn__spinner"
			viewBox="0 0 20 20" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
			<circle cx="10" cy="10" r="7" fill="none" stroke="currentColor" stroke-width="2"
				stroke-dasharray="32" stroke-dashoffset="10" stroke-linecap="round"/>
		</svg>`;

	function getCookie(name) {
		if (!name || !document.cookie) return null;
		const prefix = `${name}=`;
		for (const part of document.cookie.split(';')) {
			const cookie = part.trim();
			if (cookie.startsWith(prefix)) {
				return decodeURIComponent(cookie.substring(prefix.length));
			}
		}
		return null;
	}

	function getCSRFToken(cookieName) {
		return getCookie(cookieName)
			|| document.querySelector('input[name="csrfmiddlewaretoken"]')?.value
			|| '';
	}

	function getUploadMeta(textarea) {
		if (!textarea || !textarea.id) return null;
		const metaEl = document.getElementById(`${textarea.id}_script-ck-editor-5-upload-url`);
		if (!metaEl) return null;

		let fileTypes = [];
		try {
			fileTypes = JSON.parse(metaEl.getAttribute('data-upload-file-types') || '[]');
		} catch {
			fileTypes = [];
		}

		return {
			uploadUrl: metaEl.getAttribute('data-upload-url'),
			fileTypes,
			csrfCookieName: metaEl.getAttribute('data-csrf_cookie_name') || 'csrftoken',
		};
	}

	function showNotice(container, message, isError = true) {
		let notice = container.querySelector(`.${NOTICE_CLASS}`);
		if (!notice) {
			notice = document.createElement('div');
			notice.className = NOTICE_CLASS;
			notice.setAttribute('role', 'alert');
			container.appendChild(notice);
		}
		notice.textContent = message;
		notice.classList.toggle(`${NOTICE_CLASS}--error`, isError);
		notice.classList.add(`${NOTICE_CLASS}--visible`);

		clearTimeout(notice._hideTimer);
		notice._hideTimer = setTimeout(() => {
			notice.classList.remove(`${NOTICE_CLASS}--visible`);
		}, NOTICE_HIDE_DELAY);
	}

	function getEditorInstance(container, textarea) {
		const editable = container.querySelector('.ck-editor__editable');
		if (editable?.ckeditorInstance) {
			return editable.ckeditorInstance;
		}
		if (textarea?.id && window.editors?.[textarea.id]) {
			return window.editors[textarea.id];
		}
		return null;
	}

	function insertFileLink(editor, url, fileName) {
		editor.model.change((writer) => {
			const selection = editor.model.document.selection;
			if (!selection.isCollapsed) {
				const ranges = editor.model.schema.getValidRanges(selection.getRanges(), 'linkHref');
				for (const range of ranges) {
					writer.setAttribute('linkHref', url, range);
				}
			} else {
				const linkedText = writer.createText(fileName, {linkHref: url});
				editor.model.insertContent(linkedText, selection.getFirstPosition());
			}
		});
		editor.editing.view.focus();
	}

	function findInsertAnchor(toolbarItems) {
		const candidates = [
			'Вставить медиа',
			'Insert media',
			'Вставить изображение',
			'Insert image',
		];
		const buttons = toolbarItems.querySelectorAll('button.ck-button, .ck-dropdown > button.ck-button');
		for (const label of candidates) {
			for (const btn of buttons) {
				const tooltip = btn.getAttribute('data-cke-tooltip-text') || btn.getAttribute('aria-label') || '';
				if (tooltip.toLowerCase().includes(label.toLowerCase())) {
					const dropdown = btn.closest('.ck-dropdown');
					return dropdown || btn;
				}
			}
		}
		return null;
	}

	function setButtonLoading(button, isLoading) {
		button.disabled = isLoading;
		button.classList.toggle('ck-disabled', isLoading);
		button.classList.toggle(LOADING_CLASS, isLoading);
		button.innerHTML = `${isLoading ? SPINNER_SVG : PAPERCLIP_SVG}<span class="ck ck-button__label">Прикрепить файл</span>`;
	}

	function attachButton(container) {
		const toolbarItems = container.querySelector('.ck-toolbar__items');
		if (!toolbarItems || toolbarItems.querySelector(`.${BUTTON_CLASS}`)) {
			return;
		}

		const textarea = container.querySelector('textarea.django_ckeditor_5');
		const meta = getUploadMeta(textarea);
		if (!meta?.uploadUrl) {
			return;
		}

		const fileInput = document.createElement('input');
		fileInput.type = 'file';
		fileInput.hidden = true;
		if (meta.fileTypes.length) {
			fileInput.accept = meta.fileTypes.map((ext) => `.${ext.replace(/^\./, '')}`).join(',');
		}

		const button = document.createElement('button');
		button.type = 'button';
		button.tabIndex = -1;
		button.className = `ck ck-button ck-off ${BUTTON_CLASS}`;
		button.setAttribute('data-cke-tooltip-text', 'Прикрепить файл');
		button.setAttribute('data-cke-tooltip-position', 's');
		button.setAttribute('aria-label', 'Прикрепить файл');
		setButtonLoading(button, false);

		// Keep editor selection intact when clicking the toolbar button
		button.addEventListener('mousedown', (event) => {
			event.preventDefault();
		});

		button.addEventListener('click', () => {
			if (button.disabled) return;
			fileInput.value = '';
			fileInput.click();
		});

		fileInput.addEventListener('change', async () => {
			const file = fileInput.files?.[0];
			if (!file) return;

			const editor = getEditorInstance(container, textarea);
			if (!editor) {
				showNotice(container, 'Редактор ещё не инициализирован. Попробуйте снова.');
				return;
			}

			const formData = new FormData();
			formData.append('upload', file);

			setButtonLoading(button, true);
			try {
				const response = await fetch(meta.uploadUrl, {
					method: 'POST',
					headers: {
						'X-CSRFToken': getCSRFToken(meta.csrfCookieName),
					},
					body: formData,
					credentials: 'same-origin',
				});

				let payload = null;
				try {
					payload = await response.json();
				} catch {
					payload = null;
				}

				if (!response.ok || !payload?.url) {
					const errorMessage = payload?.error?.message
						|| `Ошибка загрузки файла (HTTP ${response.status})`;
					showNotice(container, errorMessage, true);
					return;
				}

				insertFileLink(editor, payload.url, file.name);
			} catch {
				showNotice(container, 'Не удалось загрузить файл. Проверьте соединение.', true);
			} finally {
				setButtonLoading(button, false);
			}
		});

		const anchor = findInsertAnchor(toolbarItems);
		if (anchor && anchor.parentNode === toolbarItems) {
			anchor.insertAdjacentElement('afterend', button);
		} else {
			toolbarItems.appendChild(button);
		}
		container.appendChild(fileInput);
	}

	function scan(root = document) {
		if (!root.querySelectorAll) return;
		if (root.matches?.('.ck-editor-container')) {
			attachButton(root);
		}
		root.querySelectorAll('.ck-editor-container').forEach(attachButton);
	}

	function allEditorsAttached() {
		const textareas = document.querySelectorAll('textarea.django_ckeditor_5');
		if (!textareas.length) return true;
		for (const textarea of textareas) {
			if (textarea.closest('.empty-form')) continue;
			const container = textarea.closest('.ck-editor-container');
			if (!container || !container.querySelector(`.${BUTTON_CLASS}`)) {
				return false;
			}
		}
		return true;
	}

	document.addEventListener('DOMContentLoaded', () => {
		const hasEditors = Boolean(document.querySelector('textarea.django_ckeditor_5'));
		if (!hasEditors) return;

		scan(document);

		const hasDynamicInlineEditor = Boolean(
			document.querySelector('.empty-form textarea.django_ckeditor_5')
		);
		if (!hasDynamicInlineEditor && allEditorsAttached()) {
			return;
		}

		const observer = new MutationObserver((mutations) => {
			for (const mutation of mutations) {
				for (const node of mutation.addedNodes) {
					if (node.nodeType !== Node.ELEMENT_NODE) continue;
					const container = node.closest?.('.ck-editor-container');
					if (container) {
						attachButton(container);
					} else if (node.matches?.('.ck-editor-container') || node.querySelector?.('.ck-editor-container')) {
						scan(node);
					}
				}
			}

			if (!hasDynamicInlineEditor && allEditorsAttached()) {
				observer.disconnect();
			}
		});

		observer.observe(document.body, {
			childList: true,
			subtree: true,
		});
	});
})();
