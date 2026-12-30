const itemBlobUrls = new WeakMap();
const activeBlobUrls = new Set();

function revokeItemBlob(item) {
	const oldUrl = itemBlobUrls.get(item);
	if (oldUrl) {
		URL.revokeObjectURL(oldUrl);
		itemBlobUrls.delete(item);
		activeBlobUrls.delete(oldUrl);
	}
}

function hasFilesTransfer(event) {
	const types = event.dataTransfer?.types;
	if (!types) return false;
	return Array.from(types).includes('Files');
}

function isImageFile(file) {
	if (!file) return false;
	if (file.type && file.type.startsWith('image/')) return true;
	return /\.(jpe?g|png|gif|webp|avif|svg)$/i.test(file.name || '');
}

function formatShortName(fileName, maxLength = 24) {
	const normalized = (fileName || '').toLowerCase();
	if (normalized.length <= maxLength) return normalized;
	return `${normalized.slice(0, maxLength - 1)}…`;
}

function setupImagesGridGroup(group) {
	const gridContainer = group.querySelector('.images-grid-container');
	if (!gridContainer || gridContainer.dataset.initialized === 'true') return;

	const prefix = group.dataset.formsetPrefix || 'images';
	const totalFormsInput = group.querySelector(`#id_${prefix}-TOTAL_FORMS`);
	const initialFormsInput = group.querySelector(`#id_${prefix}-INITIAL_FORMS`);
	const maxNumInput = group.querySelector(`#id_${prefix}-MAX_NUM_FORMS`);
	const orderInput = group.querySelector('.js-images-order');
	const toggleBtn = group.querySelector('.js-toggle-selection');
	const noticeEl = group.querySelector('.images-grid-notice');
	const emptyTemplate = group.querySelector('template.empty-form-template');

	let noticeTimer = null;
	let dragDepth = 0;
	let lazyObserver = null;

	function showNotice(message, isError = true) {
		if (!noticeEl) return;
		noticeEl.textContent = message || '';
		noticeEl.classList.toggle('is-error', isError);
		noticeEl.hidden = !message;
		clearTimeout(noticeTimer);
		if (message) {
			noticeTimer = setTimeout(() => {
				noticeEl.hidden = true;
			}, 6000);
		}
	}

	function getMaxForms() {
		const raw = parseInt(maxNumInput?.value || '', 10);
		return Number.isFinite(raw) && raw > 0 ? raw : Infinity;
	}

	function getTotalForms() {
		return parseInt(totalFormsInput?.value || '0', 10) || 0;
	}

	function getNextSortValue(excludeInput = null) {
		let maxSort = 0;
		group.querySelectorAll('input[name$="-sort"]').forEach((input) => {
			if (input === excludeInput || input.name.includes('__prefix__')) return;
			const val = parseInt(input.value, 10) || 0;
			if (val > maxSort) maxSort = val;
		});
		return maxSort + 1;
	}

	function updateSortOrder(syncSortInputs = false) {
		const nonEmptyItems = Array.from(
			gridContainer.querySelectorAll('.image-grid-item:not(.empty-item)')
		);

		if (syncSortInputs) {
			nonEmptyItems.forEach((item, idx) => {
				const sortInput = item.querySelector('input[name$="-sort"]');
				if (sortInput && !sortInput.name.includes('__prefix__')) {
					sortInput.value = String(idx + 1);
				}
			});
		}

		if (!orderInput) return;
		const pairs = [];
		nonEmptyItems.forEach((item, idx) => {
			if (item.dataset.imageId) {
				pairs.push(`${item.dataset.imageId}:${idx + 1}`);
			}
		});
		orderInput.value = pairs.join(',');
	}

	function updateToggleButton() {
		if (!toggleBtn) return;

		const checkboxes = Array.from(
			gridContainer.querySelectorAll('.delete-checkbox input[name$="-DELETE"]:not([disabled])')
		);
		const totalCount = checkboxes.length;

		if (totalCount === 0) {
			toggleBtn.hidden = true;
			return;
		}
		toggleBtn.hidden = false;

		const checkedCount = checkboxes.filter((cb) => cb.checked).length;
		const textEl = toggleBtn.querySelector('.btn-text');

		toggleBtn.classList.remove('none-selected', 'some-selected', 'all-selected');

		if (checkedCount === 0) {
			toggleBtn.classList.add('none-selected');
			if (textEl) textEl.textContent = 'Выбрать все';
		} else if (checkedCount === totalCount) {
			toggleBtn.classList.add('all-selected');
			if (textEl) textEl.textContent = 'Снять все';
		} else {
			toggleBtn.classList.add('some-selected');
			if (textEl) textEl.textContent = `Выбрано ${checkedCount}`;
		}
	}

	function toggleAllSelection() {
		const checkboxes = Array.from(
			gridContainer.querySelectorAll('.delete-checkbox input[name$="-DELETE"]:not([disabled])')
		);
		if (!checkboxes.length) return;

		const checkedCount = checkboxes.filter((cb) => cb.checked).length;
		const selectAll = checkedCount !== checkboxes.length;

		checkboxes.forEach((checkbox) => {
			checkbox.checked = selectAll;
			const deleteLabel = checkbox.closest('.delete-checkbox');
			const gridItem = checkbox.closest('.image-grid-item');
			if (deleteLabel) deleteLabel.classList.toggle('checked', selectAll);
			if (gridItem) gridItem.classList.toggle('deleting', selectAll);
		});

		updateToggleButton();
	}

	function replacePrefixInNode(root, index) {
		const suffix = String(index);
		root.querySelectorAll('[name]').forEach((el) => {
			if (el.name.includes('__prefix__')) {
				el.name = el.name.replace(/__prefix__/g, suffix);
			}
		});
		root.querySelectorAll('[id]').forEach((el) => {
			if (el.id.includes('__prefix__')) {
				el.id = el.id.replace(/__prefix__/g, suffix);
			}
		});
		root.querySelectorAll('[for]').forEach((el) => {
			const htmlFor = el.getAttribute('for');
			if (htmlFor && htmlFor.includes('__prefix__')) {
				el.setAttribute('for', htmlFor.replace(/__prefix__/g, suffix));
			}
		});
	}

	function createEmptyItem() {
		if (!emptyTemplate) return null;
		const fragment = emptyTemplate.content.cloneNode(true);
		return fragment.firstElementChild;
	}

	function ensureEmptyItem() {
		const existingEmpty = gridContainer.querySelector('.image-grid-item.empty-item');
		const canAddMore = getTotalForms() < getMaxForms();

		if (!canAddMore) {
			if (existingEmpty) {
				existingEmpty.remove();
			}
			return null;
		}

		if (existingEmpty) {
			if (gridContainer.lastElementChild !== existingEmpty) {
				gridContainer.appendChild(existingEmpty);
			}
			return existingEmpty;
		}

		const fresh = createEmptyItem();
		if (fresh) {
			gridContainer.appendChild(fresh);
		}
		return fresh;
	}

	function renderStagedActions(gridItem, previewUrl) {
		const actions = gridItem.querySelector('.image-actions');
		if (!actions) return;

		// Preserve existing server-side actions for saved items; only update view link
		if (gridItem.classList.contains('has-original')) {
			let viewBtn = actions.querySelector('.view-button');
			if (!viewBtn) {
				viewBtn = document.createElement('a');
				viewBtn.className = 'action-btn view-button';
				viewBtn.target = '_blank';
				viewBtn.rel = 'noopener';
				viewBtn.title = 'Открыть оригинал';
				viewBtn.setAttribute('aria-label', 'Открыть оригинал');
				const icon = document.createElement('i');
				icon.className = 'fas fa-eye';
				icon.setAttribute('aria-hidden', 'true');
				viewBtn.appendChild(icon);
				actions.prepend(viewBtn);
			}
			viewBtn.href = previewUrl;
			return;
		}

		actions.textContent = '';

		const viewBtn = document.createElement('a');
		viewBtn.className = 'action-btn view-button';
		viewBtn.href = previewUrl;
		viewBtn.target = '_blank';
		viewBtn.rel = 'noopener';
		viewBtn.title = 'Открыть предпросмотр';
		viewBtn.setAttribute('aria-label', 'Открыть предпросмотр');
		const eyeIcon = document.createElement('i');
		eyeIcon.className = 'fas fa-eye';
		eyeIcon.setAttribute('aria-hidden', 'true');
		viewBtn.appendChild(eyeIcon);

		const removeBtn = document.createElement('button');
		removeBtn.type = 'button';
		removeBtn.className = 'action-btn remove-staged-btn';
		removeBtn.title = 'Убрать фото';
		removeBtn.setAttribute('aria-label', 'Убрать фото');
		const timesIcon = document.createElement('i');
		timesIcon.className = 'fas fa-times';
		timesIcon.setAttribute('aria-hidden', 'true');
		removeBtn.appendChild(timesIcon);

		actions.append(viewBtn, removeBtn);
	}

	function applyFilePreview(gridItem, file) {
		const previewContainer = gridItem.querySelector('.image-container');
		const thumbnail = gridItem.querySelector('.image-thumbnail');
		const titleElement = gridItem.querySelector('.image-title');

		revokeItemBlob(gridItem);
		const objectUrl = URL.createObjectURL(file);
		itemBlobUrls.set(gridItem, objectUrl);
		activeBlobUrls.add(objectUrl);

		if (thumbnail) {
			thumbnail.classList.remove('empty-thumbnail');
			thumbnail.title = 'Нажмите, чтобы заменить фото';
		}

		if (previewContainer) {
			previewContainer.classList.remove('no-image', 'loading');
			previewContainer.textContent = '';

			const img = document.createElement('img');
			img.src = objectUrl;
			img.className = 'lazyloaded';
			img.alt = file.name || 'Предпросмотр фото';
			previewContainer.appendChild(img);
		}

		if (titleElement) {
			titleElement.textContent = formatShortName(file.name);
			titleElement.title = file.name;
		}

		const titleInput = gridItem.querySelector('input[name$="-title"]');
		if (titleInput && !titleInput.value.trim()) {
			titleInput.value = file.name.replace(/\.[^/.]+$/, '');
		}

		const filenameInput = gridItem.querySelector('input[name$="-filename"]');
		if (filenameInput) {
			filenameInput.value = file.name;
		}

		gridItem.classList.add('has-new-file');
		renderStagedActions(gridItem, objectUrl);
	}

	function activateEmptyItemWithFile(emptyItem, file) {
		if (!totalFormsInput) return null;

		const index = getTotalForms();
		replacePrefixInNode(emptyItem, index);
		emptyItem.id = `${prefix}-${index}`;
		emptyItem.classList.remove('empty-item', 'last-related');
		totalFormsInput.value = String(index + 1);

		const fileInput = emptyItem.querySelector('.image-grid-file-input');
		if (fileInput) {
			fileInput.removeAttribute('multiple');
			const dt = new DataTransfer();
			dt.items.add(file);
			fileInput.files = dt.files;
		}

		const sortInput = emptyItem.querySelector('input[name$="-sort"]');
		if (sortInput) {
			sortInput.value = String(getNextSortValue(sortInput));
		}

		applyFilePreview(emptyItem, file);
		return emptyItem;
	}

	function reindexStagedItems() {
		if (!totalFormsInput) return;
		const initialCount = parseInt(initialFormsInput?.value || '0', 10) || 0;
		const stagedItems = Array.from(
			gridContainer.querySelectorAll('.image-grid-item.new-form:not(.empty-item)')
		);

		const escapedPrefix = prefix.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
		const nameRegex = new RegExp(`^${escapedPrefix}-\\d+-`);
		const idRegex = new RegExp(`^id_${escapedPrefix}-\\d+-`);

		stagedItems.forEach((item, offset) => {
			const idx = initialCount + offset;
			item.id = `${prefix}-${idx}`;
			item.querySelectorAll('[name]').forEach((el) => {
				if (nameRegex.test(el.name)) {
					el.name = el.name.replace(nameRegex, `${prefix}-${idx}-`);
				}
			});
			item.querySelectorAll('[id]').forEach((el) => {
				if (idRegex.test(el.id)) {
					el.id = el.id.replace(idRegex, `id_${prefix}-${idx}-`);
				}
			});
			item.querySelectorAll('[for]').forEach((el) => {
				const htmlFor = el.getAttribute('for');
				if (htmlFor && idRegex.test(htmlFor)) {
					el.setAttribute('for', htmlFor.replace(idRegex, `id_${prefix}-${idx}-`));
				}
			});
		});

		totalFormsInput.value = String(initialCount + stagedItems.length);
		updateSortOrder(true);
	}

	function addFilesToGrid(fileList) {
		const files = Array.from(fileList || []);
		if (!files.length) return;

		const validImages = [];
		let invalidCount = 0;

		files.forEach((file) => {
			if (isImageFile(file)) {
				validImages.push(file);
			} else {
				invalidCount += 1;
			}
		});

		if (!validImages.length) {
			showNotice('Выберите файлы изображений (JPG, PNG, WebP, GIF).', true);
			return;
		}

		const maxForms = getMaxForms();
		const remaining = Number.isFinite(maxForms)
			? Math.max(0, maxForms - getTotalForms())
			: validImages.length;

		if (remaining === 0) {
			showNotice(`Достигнут лимит изображений (${maxForms}).`, true);
			return;
		}

		const toAdd = validImages.slice(0, remaining);
		const overflowCount = validImages.length - toAdd.length;

		toAdd.forEach((file) => {
			let targetItem = gridContainer.querySelector('.image-grid-item.empty-item');
			if (!targetItem) {
				targetItem = createEmptyItem();
				if (!targetItem) return;
				gridContainer.appendChild(targetItem);
			}
			activateEmptyItemWithFile(targetItem, file);
		});

		ensureEmptyItem();
		updateSortOrder();
		updateToggleButton();

		const notices = [];
		if (invalidCount > 0) {
			notices.push(`Пропущено файлов не-изображений: ${invalidCount}`);
		}
		if (overflowCount > 0) {
			notices.push(`Превышен лимит (${maxForms}): не добавлено ${overflowCount}`);
		}
		if (notices.length) {
			showNotice(notices.join('. '), true);
		} else {
			showNotice('', false);
		}
	}

	function loadGridImage(img) {
		if (img.classList.contains('lazyloaded')) return;

		if (img.dataset.src && !img.getAttribute('src')) {
			img.src = img.dataset.src;
		}

		const onLoad = () => {
			img.classList.add('lazyloaded');
			img.classList.remove('lazyload');
			img.removeEventListener('load', onLoad);
			img.removeEventListener('error', onError);
		};

		const onError = () => {
			img.classList.add('lazyerror');
			img.classList.remove('lazyload');
			img.removeEventListener('load', onLoad);
			img.removeEventListener('error', onError);
		};

		if (img.complete) {
			if (img.naturalWidth > 0) {
				onLoad();
			} else {
				onError();
			}
			return;
		}

		img.addEventListener('load', onLoad);
		img.addEventListener('error', onError);
	}

	function refreshLazyImages() {
		const pending = gridContainer.querySelectorAll('img.lazyload:not(.lazyloaded)');
		if (!pending.length) return;

		if (lazyObserver) {
			lazyObserver.disconnect();
		}

		if ('IntersectionObserver' in window) {
			lazyObserver = new IntersectionObserver((entries) => {
				entries.forEach((entry) => {
					if (entry.isIntersecting) {
						loadGridImage(entry.target);
						lazyObserver.unobserve(entry.target);
					}
				});
			}, {
				rootMargin: '80px 0px',
				threshold: 0.01,
			});

			pending.forEach((img) => {
				if (img.complete && img.naturalWidth > 0) {
					loadGridImage(img);
				} else {
					lazyObserver.observe(img);
				}
			});
		} else {
			pending.forEach(loadGridImage);
		}
	}

	// Click handlers inside this grid
	gridContainer.addEventListener('click', (event) => {
		// Remove unsaved staged item
		const removeBtn = event.target.closest('.remove-staged-btn');
		if (removeBtn) {
			event.preventDefault();
			event.stopPropagation();
			const gridItem = removeBtn.closest('.image-grid-item');
			if (gridItem && !gridItem.classList.contains('has-original')) {
				revokeItemBlob(gridItem);
				gridItem.remove();
				reindexStagedItems();
				ensureEmptyItem();
				updateSortOrder();
				updateToggleButton();
			}
			return;
		}

		// Delete checkbox toggle for existing items
		const deleteLabel = event.target.closest('.delete-checkbox');
		if (deleteLabel) {
			const djangoCheckbox = deleteLabel.querySelector('input[name$="-DELETE"]');
			if (!djangoCheckbox) return;

			event.preventDefault();
			event.stopPropagation();

			djangoCheckbox.checked = !djangoCheckbox.checked;
			deleteLabel.classList.toggle('checked', djangoCheckbox.checked);

			const gridItem = deleteLabel.closest('.image-grid-item');
			if (gridItem) {
				gridItem.classList.toggle('deleting', djangoCheckbox.checked);
			}

			updateToggleButton();
			return;
		}

		// Ignore other action links (view/edit) and native file inputs
		if (event.target.closest('.image-actions') || event.target.closest('input[type="file"]')) {
			return;
		}

		// Click thumbnail (existing or empty) to open file picker
		const thumbnail = event.target.closest('.image-thumbnail');
		if (thumbnail) {
			const gridItem = thumbnail.closest('.image-grid-item');
			const fileInput = gridItem?.querySelector('.image-grid-file-input');
			if (fileInput) {
				fileInput.click();
				event.stopPropagation();
			}
		}
	});

	// File input change handler
	gridContainer.addEventListener('change', (event) => {
		const target = event.target;
		if (!target.matches('.image-grid-file-input')) return;

		const files = target.files;
		if (!files || !files.length) return;

		const gridItem = target.closest('.image-grid-item');
		if (!gridItem) return;

		// Adding one or multiple files via empty placeholder
		if (gridItem.classList.contains('empty-item') || target.name.includes('__prefix__')) {
			const selected = Array.from(files);
			target.value = '';
			addFilesToGrid(selected);
			return;
		}

		// Replacing single existing or staged image
		const file = files[0];
		if (!isImageFile(file)) {
			showNotice('Пожалуйста, выберите файл изображения.', true);
			target.value = '';
			return;
		}

		showNotice('', false);
		applyFilePreview(gridItem, file);
		updateSortOrder();
	});

	// Drag & drop files from OS (ignores SortableJS card dragging)
	gridContainer.addEventListener('dragenter', (event) => {
		if (!hasFilesTransfer(event)) return;
		event.preventDefault();
		event.stopPropagation();
		dragDepth += 1;
		gridContainer.classList.add('drag-over');
	});

	gridContainer.addEventListener('dragover', (event) => {
		if (!hasFilesTransfer(event)) return;
		event.preventDefault();
		event.stopPropagation();
		if (event.dataTransfer) {
			event.dataTransfer.dropEffect = 'copy';
		}
		gridContainer.classList.add('drag-over');
	});

	gridContainer.addEventListener('dragleave', (event) => {
		if (!hasFilesTransfer(event)) return;
		event.preventDefault();
		event.stopPropagation();
		dragDepth = Math.max(0, dragDepth - 1);
		if (dragDepth === 0) {
			gridContainer.classList.remove('drag-over');
		}
	});

	gridContainer.addEventListener('drop', (event) => {
		if (!hasFilesTransfer(event)) return;
		event.preventDefault();
		event.stopPropagation();
		dragDepth = 0;
		gridContainer.classList.remove('drag-over');

		if (event.dataTransfer?.files?.length) {
			addFilesToGrid(event.dataTransfer.files);
		}
	});

	document.addEventListener('dragend', () => {
		dragDepth = 0;
		gridContainer.classList.remove('drag-over');
	});

	if (toggleBtn) {
		toggleBtn.addEventListener('click', toggleAllSelection);
	}

	// Ensure sort order is fresh right before form submission
	const parentForm = group.closest('form');
	if (parentForm) {
		parentForm.addEventListener('submit', () => updateSortOrder(false));
	}

	// Initialize SortableJS for drag-and-drop card reordering
	if (typeof Sortable !== 'undefined') {
		new Sortable(gridContainer, {
			animation: 150,
			ghostClass: 'sortable-ghost',
			chosenClass: 'sortable-chosen',
			dragClass: 'sortable-drag',
			draggable: '.image-grid-item:not(.empty-item)',
			filter: '.empty-item, .image-actions, .delete-checkbox, a, button, input',
			preventOnFilter: false,
			onMove(evt) {
				return !evt.related?.classList.contains('empty-item');
			},
			onEnd() {
				ensureEmptyItem();
				updateSortOrder(true);
			},
		});
	}

	// Refresh thumbnails when Bootstrap/Jazzmin tab becomes visible
	document.addEventListener('shown.bs.tab', () => {
		refreshLazyImages();
		updateToggleButton();
	});

	ensureEmptyItem();
	updateSortOrder();
	updateToggleButton();
	refreshLazyImages();

	gridContainer.dataset.initialized = 'true';
}

function initImagesGrid() {
	document.querySelectorAll('.portfolio-images-grid').forEach(setupImagesGridGroup);
}

document.addEventListener('DOMContentLoaded', initImagesGrid);

window.addEventListener('pagehide', () => {
	activeBlobUrls.forEach((url) => URL.revokeObjectURL(url));
	activeBlobUrls.clear();
});

export {initImagesGrid};
