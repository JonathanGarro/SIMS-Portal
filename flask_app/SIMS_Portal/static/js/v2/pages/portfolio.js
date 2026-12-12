/* SIMS 2.0: portfolio pages. Gallery preview drawer, copy link, confirm dialogs, and the
   upload form (drop zone, auto-filled title and format, live cover preview).
   Everything here is an enhancement: without JS the links, forms and file inputs work. */
(function () {
	'use strict';

	var WIDE = window.matchMedia('(min-width: 768px)');

	/* ---------- gallery: open a card in the preview drawer (full page on phones) ---------- */
	document.addEventListener('click', function (e) {
		var link = e.target.closest && e.target.closest('a[data-pf-preview]');
		if (!link || !WIDE.matches || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) { return; }
		var body = document.getElementById('pf-preview-body');
		if (!body || !window.htmx || !window.SIMS || !SIMS.drawer) { return; }
		e.preventDefault();
		body.innerHTML = '<div class="pf-loading"><span class="ui-spinner" role="status" aria-label="Loading"></span></div>';
		SIMS.drawer.show('pf-preview', link);
		htmx.ajax('GET', link.getAttribute('data-pf-preview'), { target: body, swap: 'innerHTML' });
	});

	/* ---------- copy a product link ---------- */
	document.addEventListener('click', function (e) {
		var btn = e.target.closest && e.target.closest('[data-pf-copy]');
		if (!btn) { return; }
		var url = btn.getAttribute('data-pf-copy');
		var done = function () { if (window.SIMS && SIMS.toast) { SIMS.toast('Link copied', 'success'); } };
		if (navigator.clipboard && navigator.clipboard.writeText) {
			navigator.clipboard.writeText(url).then(done, function () { window.prompt('Copy this link', url); });
		} else {
			window.prompt('Copy this link', url);
		}
	});

	/* ---------- confirm dialogs (<dialog>) ---------- */
	document.addEventListener('click', function (e) {
		var opener = e.target.closest && e.target.closest('[data-pf-dialog]');
		if (opener) {
			var dlg = document.getElementById(opener.getAttribute('data-pf-dialog'));
			if (dlg && dlg.showModal) { e.preventDefault(); dlg.showModal(); }
			return;
		}
		var closer = e.target.closest && e.target.closest('[data-pf-dialog-close]');
		if (closer) { var d = closer.closest('dialog'); if (d) { d.close(); } }
	});

	/* ---------- upload form ---------- */
	var MAX_BYTES = 50 * 1000 * 1000;
	var PREVIEW_MAX_BYTES = 40 * 1000 * 1000;
	var BROWSER_IMAGES = /^image\/(png|jpeg|gif|webp)$/;
	var TONES = { 'Map': 'blue', 'Infographic': 'amber', 'Dashboard': 'green', 'Mobile Data Collection': 'violet', 'Assessment': 'teal', 'Internal Analysis': 'blue', 'External Report': 'teal', 'Code Snippet': 'graphite' };
	var TYPE_FROM_FORMAT = { PBIX: 'Dashboard', PY: 'Code Snippet', JS: 'Code Snippet', SQL: 'Code Snippet', JAVA: 'Code Snippet', PHP: 'Code Snippet', KML: 'Map', KMZ: 'Map', SHP: 'Map', GPKG: 'Map', QGIS: 'Map', APK: 'Mobile Data Collection' };
	var FORMAT_ALIASES = { QGZ: 'QGIS', QGS: 'QGIS', HTM: 'HTML', TIF: 'OTHER', TIFF: 'OTHER' };

	function humanSize(n) {
		var units = ['B', 'KB', 'MB', 'GB'];
		var i = 0;
		while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
		return (i === 0 ? n : n.toFixed(1)) + ' ' + units[i];
	}

	function titleFromFilename(name) {
		var base = name.replace(/\.[^.]+$/, '').replace(/[_]+/g, ' ').replace(/\s*-\s*/g, ' - ').replace(/\s+/g, ' ').trim();
		base = base.replace(/(^|\s)-\s/, '$1').replace(/\s-$/, '');
		return base ? base.charAt(0).toUpperCase() + base.slice(1) : '';
	}

	function readAsDataURL(blob) {
		return new Promise(function (resolve, reject) {
			var r = new FileReader();
			r.onload = function () { resolve(r.result); };
			r.onerror = reject;
			r.readAsDataURL(blob);
		});
	}

	function initUpload(form) {
		var fileInput = form.querySelector('[data-pf-file]');
		var drop = form.querySelector('.pf-drop');
		var title = form.querySelector('[name="title"]');
		var type = form.querySelector('[name="type"]');
		var format = form.querySelector('[name="format"]');
		var own = form.querySelector('[data-pf-own-cover]');
		var frame = form.querySelector('[data-pf-cover-frame]');
		var status = form.querySelector('[data-pf-cover-status]');
		var resetOwn = form.querySelector('[data-pf-cover-reset]');
		var tile = frame && frame.querySelector('.pf-cover');
		var dropName = form.querySelector('[data-pf-drop-name]');
		var dropMeta = form.querySelector('[data-pf-drop-meta]');
		var dropTitle = form.querySelector('[data-pf-drop-title]');
		var tooBig = form.querySelector('[data-pf-too-big]');
		var autoChips = {};
		form.querySelectorAll('[data-pf-auto]').forEach(function (el) { autoChips[el.getAttribute('data-pf-auto')] = el; });
		var csrf = document.querySelector('meta[name="csrf-token"]');
		var previewUrl = form.getAttribute('data-pf-preview-url');
		var pending = 0;

		function setAuto(name, on) { if (autoChips[name]) { autoChips[name].hidden = !on; } }

		function setStatus(text, busy) {
			if (!status) { return; }
			status.innerHTML = (busy ? '<span class="ui-spinner" aria-hidden="true"></span>' : '') + '<span></span>';
			status.lastChild.textContent = text;
		}

		function showImage(src) {
			var img = frame.querySelector('.pf-coverbox__img');
			if (!img) { img = document.createElement('img'); img.className = 'pf-coverbox__img'; img.alt = ''; frame.appendChild(img); }
			img.src = src;
		}
		function clearImage() { var img = frame && frame.querySelector('.pf-coverbox__img'); if (img) { img.remove(); } }

		function refreshTile() {
			if (!tile) { return; }
			var t = type && type.value;
			var f = format && format.value;
			tile.setAttribute('data-tone', TONES[t] || 'graphite');
			tile.querySelector('.pf-cover__over').textContent = (t || 'Product') + (f && f !== 'OTHER' ? ' · ' + f : '');
			tile.querySelector('.pf-cover__title').textContent = (title && title.value.trim()) || 'Your product title';
			var icon = tile.querySelector('.pf-cover__icon use');
			var icons = { 'Map': 'map', 'Infographic': 'chart', 'Dashboard': 'dashboard', 'Mobile Data Collection': 'phone', 'Assessment': 'file', 'Internal Analysis': 'chart', 'External Report': 'book', 'Code Snippet': 'code' };
			if (icon) { icon.setAttribute('href', '#i-' + (icons[t] || 'file')); }
		}

		function currentFile() { return fileInput && fileInput.files && fileInput.files[0]; }
		function ownFile() { return own && own.files && own.files[0]; }

		function refreshCover() {
			if (!frame) { return; }
			refreshTile();
			var mine = ownFile();
			if (resetOwn) { resetOwn.hidden = !mine; }
			if (mine) {
				readAsDataURL(mine).then(showImage);
				setStatus('Your image will be the cover.');
				return;
			}
			var f = currentFile();
			if (!f) {
				clearImage();
				setStatus('Add your file and we’ll make the cover for you.');
				return;
			}
			if (BROWSER_IMAGES.test(f.type)) {
				readAsDataURL(f).then(showImage);
				setStatus('Cover: your image, resized.');
				return;
			}
			var isPdf = f.type === 'application/pdf' || /\.pdf$/i.test(f.name);
			if (isPdf && previewUrl && f.size <= PREVIEW_MAX_BYTES) {
				clearImage();
				setStatus('Making a cover from page 1…', true);
				var mine2 = ++pending;
				var data = new FormData();
				data.append('file', f);
				data.append('title', title ? title.value : '');
				data.append('type', type ? type.value : '');
				data.append('format', format ? format.value : '');
				fetch(previewUrl, { method: 'POST', body: data, credentials: 'same-origin', headers: csrf ? { 'X-CSRFToken': csrf.content } : {} })
					.then(function (r) {
						if (!r.ok) { throw new Error(r.status); }
						var kind = r.headers.get('X-Cover-Kind');
						return r.blob().then(function (b) { return { blob: b, kind: kind }; });
					})
					.then(function (res) {
						if (mine2 !== pending || ownFile()) { return; }
						if (res.kind === 'pdf') {
							return readAsDataURL(res.blob).then(function (src) { showImage(src); setStatus('Cover: page 1 of your PDF.'); });
						}
						clearImage();
						setStatus('We couldn’t read this PDF, so the cover will be a title card.');
					})
					.catch(function () {
						if (mine2 !== pending) { return; }
						clearImage();
						setStatus('Page 1 of your PDF will be the cover.');
					});
				return;
			}
			clearImage();
			setStatus(isPdf ? 'Page 1 of your PDF will be the cover.' : 'Cover: a title card made from the details below.');
		}

		function onFile() {
			var f = currentFile();
			if (!drop) { return; }
			drop.classList.toggle('has-file', !!f);
			drop.classList.remove('is-invalid');
			var dropIcon = drop.querySelector('.pf-drop__icon use');
			if (dropIcon) { dropIcon.setAttribute('href', f ? '#i-checkc' : '#i-upload'); }
			if (!f) { refreshCover(); return; }
			if (dropName) { dropName.textContent = f.name; }
			if (dropMeta) { dropMeta.textContent = humanSize(f.size); }
			if (dropTitle) { dropTitle.hidden = true; }
			var big = f.size > MAX_BYTES;
			if (tooBig) { tooBig.hidden = !big; }
			drop.classList.toggle('is-invalid', big);

			var ext = (f.name.split('.').pop() || '').toUpperCase();
			ext = FORMAT_ALIASES[ext] || ext;
			if (format) {
				var has = Array.prototype.some.call(format.options, function (o) { return o.value === ext; });
				if (!format.value || format.dataset.auto === '1') {
					format.value = has ? ext : 'OTHER';
					format.dataset.auto = '1';
					setAuto('format', true);
				}
			}
			if (title && (!title.value.trim() || title.dataset.auto === '1')) {
				title.value = titleFromFilename(f.name);
				title.dataset.auto = '1';
				setAuto('title', true);
			}
			if (type && !type.value && TYPE_FROM_FORMAT[ext]) {
				type.value = TYPE_FROM_FORMAT[ext];
				type.dataset.auto = '1';
				setAuto('type', true);
			}
			refreshCover();
		}

		if (fileInput) {
			fileInput.addEventListener('change', onFile);
			['dragenter', 'dragover'].forEach(function (ev) { fileInput.addEventListener(ev, function () { drop.classList.add('is-over'); }); });
			['dragleave', 'drop'].forEach(function (ev) { fileInput.addEventListener(ev, function () { drop.classList.remove('is-over'); }); });
		}
		[title, type, format].forEach(function (el) {
			if (!el) { return; }
			el.addEventListener('input', function (e) {
				if (e.isTrusted) { el.dataset.auto = '0'; setAuto(el.name, false); }
				refreshTile();
			});
			el.addEventListener('change', refreshTile);
		});
		if (own) { own.addEventListener('change', refreshCover); }
		if (resetOwn) {
			resetOwn.addEventListener('click', function () { own.value = ''; refreshCover(); });
		}

		form.addEventListener('submit', function (e) {
			var f = currentFile();
			if (f && f.size > MAX_BYTES) {
				e.preventDefault();
				if (tooBig) { tooBig.hidden = false; }
				fileInput.focus();
				return;
			}
			var btn = form.querySelector('[type="submit"]');
			if (btn && f) {
				btn.disabled = true;
				btn.setAttribute('aria-busy', 'true');
				var label = btn.querySelector('span') || btn;
				label.textContent = 'Uploading…';
			}
		});

		// a re-rendered form (validation error) keeps the typed fields; show their tile
		if (currentFile()) { onFile(); } else { refreshCover(); }
	}

	document.addEventListener('DOMContentLoaded', function () {
		document.querySelectorAll('form[data-pf-upload]').forEach(initUpload);
	});
})();
