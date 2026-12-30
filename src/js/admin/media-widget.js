(() => {
	const IMAGE_EXT_RE = /\.(jpe?g|png|gif|webp|avif|svg|bmp|ico)$/i;
	const previewUrls = new WeakMap();
	const dragCounters = new WeakMap();
	const initialSnapshots = new WeakMap();
	const activeUrls = new Set();

	function hasFilesTransfer(event) {
		const types = event.dataTransfer?.types;
		if (!types) return false;
		return Array.from(types).includes('Files');
	}

	function isWidgetDisabled(widget) {
		const input = widget?.querySelector('.media-widget__input');
		return !widget || widget.classList.contains('is-disabled') || Boolean(input?.disabled);
	}

	function formatSize(bytes) {
		if (!Number.isFinite(bytes) || bytes < 0) return '';
		if (bytes < 1024) return `${bytes} Б`;
		if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} КБ`;
		return `${(bytes / (1024 * 1024)).toFixed(1)} МБ`;
	}

	function matchesAccept(file, acceptAttr) {
		const raw = (acceptAttr || 'image/*').trim();
		if (!raw || raw === '*' || raw === '*/*') return true;

		const tokens = raw.split(',').map((t) => t.trim().toLowerCase()).filter(Boolean);
		const mime = (file.type || '').toLowerCase();
		const name = (file.name || '').toLowerCase();

		return tokens.some((token) => {
			if (token.startsWith('.')) {
				return name.endsWith(token);
			}
			if (token === 'image/*') {
				return mime ? mime.startsWith('image/') : IMAGE_EXT_RE.test(name);
			}
			if (token.endsWith('/*')) {
				const prefix = token.slice(0, -1);
				return mime.startsWith(prefix);
			}
			return mime === token;
		});
	}

	function revokeWidgetUrl(widget) {
		const oldUrl = previewUrls.get(widget);
		if (oldUrl) {
			URL.revokeObjectURL(oldUrl);
			previewUrls.delete(widget);
			activeUrls.delete(oldUrl);
		}
	}

	function ensureSnapshot(widget) {
		if (initialSnapshots.has(widget)) return;
		const previewEl = widget.querySelector('.media-widget__preview');
		const zoomEl = widget.querySelector('.media-widget__zoom');
		const metaEl = widget.querySelector('.media-widget__meta');
		const btnText = widget.querySelector('.media-widget__btn-text');
		const clearLabel = widget.querySelector('.media-widget__clear');
		const clearInput = widget.querySelector('.media-widget__clear-input');

		initialSnapshots.set(widget, {
			previewNodes: previewEl ? Array.from(previewEl.childNodes).map((n) => n.cloneNode(true)) : [],
			zoomNode: zoomEl ? zoomEl.cloneNode(true) : null,
			metaText: metaEl ? metaEl.textContent : '',
			metaHidden: metaEl ? metaEl.hidden : true,
			btnText: btnText ? btnText.textContent : 'Выбрать файл',
			clearHidden: clearLabel ? clearLabel.hidden : true,
			clearChecked: clearInput ? clearInput.checked : false,
			isFilled: widget.classList.contains('is-filled'),
			isCleared: widget.classList.contains('is-cleared'),
		});
	}

	function restoreInitialPreview(widget) {
		const snap = initialSnapshots.get(widget);
		revokeWidgetUrl(widget);
		if (!snap) return;

		const stageEl = widget.querySelector('.media-widget__stage') || widget;
		const previewEl = widget.querySelector('.media-widget__preview');
		const existingZoom = widget.querySelector('.media-widget__zoom');
		const metaEl = widget.querySelector('.media-widget__meta');
		const btnText = widget.querySelector('.media-widget__btn-text');
		const clearLabel = widget.querySelector('.media-widget__clear');
		const clearInput = widget.querySelector('.media-widget__clear-input');

		if (previewEl) {
			previewEl.textContent = '';
			snap.previewNodes.forEach((node) => previewEl.appendChild(node.cloneNode(true)));
		}

		if (existingZoom) existingZoom.remove();
		if (snap.zoomNode) {
			stageEl.appendChild(snap.zoomNode.cloneNode(true));
		}

		if (metaEl) {
			metaEl.textContent = snap.metaText;
			metaEl.hidden = snap.metaHidden;
		}
		if (btnText) {
			btnText.textContent = snap.btnText;
		}
		if (clearLabel) {
			clearLabel.hidden = snap.clearHidden;
		}
		if (clearInput) {
			clearInput.checked = snap.clearChecked;
		}

		widget.classList.toggle('is-filled', snap.isFilled);
		widget.classList.toggle('is-empty', !snap.isFilled);
		widget.classList.toggle('is-cleared', snap.isCleared);
	}

	function showError(widget, message) {
		const errorEl = widget.querySelector('.media-widget__error');
		if (!errorEl) return;
		errorEl.textContent = message || '';
		errorEl.hidden = !message;
	}

	function renderFilePreview(widget, file) {
		ensureSnapshot(widget);

		const stageEl = widget.querySelector('.media-widget__stage') || widget;
		const previewEl = widget.querySelector('.media-widget__preview');
		const metaEl = widget.querySelector('.media-widget__meta');
		const btnText = widget.querySelector('.media-widget__btn-text');
		const clearLabel = widget.querySelector('.media-widget__clear');
		const clearInput = widget.querySelector('.media-widget__clear-input');

		revokeWidgetUrl(widget);
		showError(widget, '');

		const objectUrl = URL.createObjectURL(file);
		previewUrls.set(widget, objectUrl);
		activeUrls.add(objectUrl);

		if (previewEl) {
			previewEl.textContent = '';

			const img = document.createElement('img');
			img.className = 'media-widget__img';
			img.src = objectUrl;
			img.alt = file.name || 'Предпросмотр';
			previewEl.appendChild(img);
		}

		let zoom = stageEl.querySelector('.media-widget__zoom');
		if (!zoom) {
			zoom = document.createElement('a');
			zoom.className = 'media-widget__zoom';
			zoom.target = '_blank';
			zoom.rel = 'noopener';
			zoom.title = 'Открыть оригинал';
			zoom.setAttribute('aria-label', 'Открыть оригинал');

			const icon = document.createElement('i');
			icon.className = 'fas fa-external-link-alt';
			icon.setAttribute('aria-hidden', 'true');
			zoom.appendChild(icon);

			stageEl.appendChild(zoom);
		}
		zoom.href = objectUrl;

		if (metaEl) {
			const sizeLabel = formatSize(file.size);
			metaEl.textContent = sizeLabel ? `${file.name} (${sizeLabel})` : file.name;
			metaEl.hidden = false;
		}

		if (btnText) {
			btnText.textContent = 'Заменить файл';
		}

		if (clearInput) {
			clearInput.checked = false;
		}

		if (clearLabel && widget.dataset.optional === 'true') {
			clearLabel.hidden = false;
		}

		widget.classList.add('is-filled');
		widget.classList.remove('is-empty', 'is-cleared');
	}

	function handleSelectedFile(widget, input, file) {
		if (!file) {
			restoreInitialPreview(widget);
			showError(widget, '');
			return;
		}

		if (!matchesAccept(file, input.accept)) {
			const expected = input.accept && input.accept !== 'image/*'
				? `Поддерживаемые форматы: ${input.accept}`
				: 'Выберите файл изображения';
			input.value = '';
			restoreInitialPreview(widget);
			showError(widget, expected);
			return;
		}

		renderFilePreview(widget, file);
	}

	function clearAllDragStates() {
		document.querySelectorAll('[data-media-widget].is-dragover').forEach((widget) => {
			dragCounters.set(widget, 0);
			widget.classList.remove('is-dragover');
		});
	}

	document.addEventListener('click', (event) => {
		const trigger = event.target.closest('.media-widget__trigger');
		if (trigger) {
			const widget = trigger.closest('[data-media-widget]');
			if (isWidgetDisabled(widget)) return;
			widget.querySelector('.media-widget__input')?.click();
			return;
		}

		const preview = event.target.closest('.media-widget__preview');
		if (preview) {
			const widget = preview.closest('[data-media-widget]');
			if (isWidgetDisabled(widget)) return;
			widget.querySelector('.media-widget__input')?.click();
		}
	});

	document.addEventListener('keydown', (event) => {
		if (event.key !== 'Enter' && event.key !== ' ') return;
		const preview = event.target.closest('.media-widget__preview');
		if (!preview) return;

		const widget = preview.closest('[data-media-widget]');
		if (isWidgetDisabled(widget)) return;

		event.preventDefault();
		widget.querySelector('.media-widget__input')?.click();
	});

	document.addEventListener('change', (event) => {
		const target = event.target;

		if (target.matches('.media-widget__input')) {
			const widget = target.closest('[data-media-widget]');
			if (!widget) return;
			handleSelectedFile(widget, target, target.files?.[0] || null);
			return;
		}

		if (target.matches('.media-widget__clear-input')) {
			const widget = target.closest('[data-media-widget]');
			if (!widget) return;
			widget.classList.toggle('is-cleared', target.checked);
		}
	});

	document.addEventListener('dragenter', (event) => {
		if (!hasFilesTransfer(event)) return;
		const widget = event.target.closest('[data-media-widget]');
		if (!widget || isWidgetDisabled(widget)) return;

		event.preventDefault();
		const count = (dragCounters.get(widget) || 0) + 1;
		dragCounters.set(widget, count);
		widget.classList.add('is-dragover');
	});

	document.addEventListener('dragover', (event) => {
		if (!hasFilesTransfer(event)) return;
		const widget = event.target.closest('[data-media-widget]');
		if (!widget || isWidgetDisabled(widget)) return;

		event.preventDefault();
		if (event.dataTransfer) {
			event.dataTransfer.dropEffect = 'copy';
		}
		widget.classList.add('is-dragover');
	});

	document.addEventListener('dragleave', (event) => {
		if (!hasFilesTransfer(event)) return;
		const widget = event.target.closest('[data-media-widget]');
		if (!widget) return;

		const count = Math.max(0, (dragCounters.get(widget) || 1) - 1);
		dragCounters.set(widget, count);
		if (count === 0) {
			widget.classList.remove('is-dragover');
		}
	});

	document.addEventListener('drop', (event) => {
		if (!hasFilesTransfer(event)) return;
		const widget = event.target.closest('[data-media-widget]');
		if (!widget || isWidgetDisabled(widget)) {
			clearAllDragStates();
			return;
		}

		event.preventDefault();
		dragCounters.set(widget, 0);
		widget.classList.remove('is-dragover');

		const file = event.dataTransfer?.files?.[0];
		const input = widget.querySelector('.media-widget__input');
		if (!file || !input) return;

		if (!matchesAccept(file, input.accept)) {
			const expected = input.accept && input.accept !== 'image/*'
				? `Поддерживаемые форматы: ${input.accept}`
				: 'Пожалуйста, перетащите файл изображения';
			showError(widget, expected);
			return;
		}

		try {
			const dt = new DataTransfer();
			dt.items.add(file);
			input.files = dt.files;
			input.dispatchEvent(new Event('change', {bubbles: true}));
		} catch {
			showError(widget, 'Не удалось прикрепить файл. Нажмите «Выбрать файл».');
		}
	});

	document.addEventListener('dragend', clearAllDragStates);

	window.addEventListener('pagehide', () => {
		activeUrls.forEach((url) => URL.revokeObjectURL(url));
		activeUrls.clear();
	});
})();
