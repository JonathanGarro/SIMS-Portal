/* Learn reader (templates/learn/public/*). Progressive enhancement only: every page works
   without it. Plain ES2019, no build step (07-build-contract §6).

   Articles: copy buttons on code, "Copy link" and "Print", heading anchors that copy their
   URL, the "On this page" scrollspy and reading progress, figure zoom (native <dialog>),
   click-to-load video and other embeds (no third-party request until pressed), checklist
   ticks and "read" marks kept in this browser only.
   Home and search: live results (htmx does the requests; this shows and hides the browse
   sections), popular-search chips, Clear and Esc.
   Doesn't bind "/" or Ctrl/Cmd+K: the shell owns them (the command palette). */
(function () {
	'use strict';

	var READ_KEY = 'sims-learn-read';
	var store = {
		get: function (k) { try { return window.localStorage.getItem(k); } catch (e) { return null; } },
		set: function (k, v) { try { if (v == null) { localStorage.removeItem(k); } else { localStorage.setItem(k, v); } } catch (e) { /* private mode */ } }
	};
	function $$(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
	function toast(message) { if (window.SIMS && window.SIMS.toast) { window.SIMS.toast(message, 'success'); } }
	var reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

	function copyText(text) {
		if (navigator.clipboard && window.isSecureContext) {
			return navigator.clipboard.writeText(text).then(function () { return true; }, function () { return fallbackCopy(text); });
		}
		return Promise.resolve(fallbackCopy(text));
	}
	function fallbackCopy(text) {
		var area = document.createElement('textarea');
		area.value = text;
		area.setAttribute('readonly', '');
		area.style.position = 'fixed';
		area.style.insetBlockStart = '-1000px';
		document.body.appendChild(area);
		area.select();
		var ok = false;
		try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
		area.remove();
		return ok;
	}
	function pageUrl() { return location.href.split('#')[0].split('?')[0]; }

	/* ---- code blocks: copy without shell prompts ---- */
	function initCopy(root) {
		$$('button[data-copy]', root).forEach(function (btn) {
			btn.hidden = false;
			btn.addEventListener('click', function () {
				var pre = btn.closest('.learn-code').querySelector('pre');
				var clone = pre.cloneNode(true);
				$$('.gp', clone).forEach(function (n) { n.remove(); });
				var text = clone.textContent.replace(/[ \t]+$/gm, '').replace(/\n+$/, '');
				copyText(text).then(function (ok) {
					var label = btn.querySelector('span');
					if (!ok) {
						var range = document.createRange();
						range.selectNodeContents(pre.querySelector('code') || pre);
						var sel = window.getSelection(); sel.removeAllRanges(); sel.addRange(range);
						if (label) { label.textContent = 'Selected: press Ctrl+C'; }
					} else {
						if (label) { label.textContent = 'Copied'; }
						toast('Code copied');
					}
					setTimeout(function () { if (label) { label.textContent = 'Copy'; } }, 2000);
				});
			});
		});
	}

	/* ---- page actions and heading anchors ---- */
	function initActions() {
		$$('[data-copy-page]').forEach(function (btn) {
			btn.hidden = false;
			btn.addEventListener('click', function () {
				copyText(btn.getAttribute('data-url') || pageUrl()).then(function (ok) { if (ok) { toast('Link copied'); } });
			});
		});
		$$('[data-print]').forEach(function (btn) {
			btn.hidden = false;
			btn.addEventListener('click', function () { window.print(); });
		});
		$$('.learn-prose .learn-anchor').forEach(function (a) {
			a.addEventListener('click', function () {
				copyText(pageUrl() + a.getAttribute('href')).then(function (ok) { if (ok) { toast('Link to this section copied'); } });
			});
		});
		// print: open every disclosure (transcripts, scripts, history), then put them back
		var opened = [];
		window.addEventListener('beforeprint', function () {
			opened = $$('.learn-article details:not([open])');
			opened.forEach(function (d) { d.open = true; });
		});
		window.addEventListener('afterprint', function () { opened.forEach(function (d) { d.open = false; }); opened = []; });
	}

	/* ---- scrollspy for "On this page" and the reading progress bar ---- */
	function initSpy() {
		var article = document.querySelector('[data-learn-article]');
		if (!article) { return; }
		var links = $$('[data-spy] a');
		var heads = links.map(function (a) { return document.getElementById(decodeURIComponent(a.getAttribute('href').slice(1))); })
			.filter(Boolean);
		var bar = document.querySelector('[data-learn-progress]');
		var progressWrap = bar && bar.parentElement;
		var current = null;
		function topLine() {
			var v = getComputedStyle(document.body).getPropertyValue('--learn-sticky-top');
			return (parseInt(v, 10) || 64) + 40;
		}
		function spy() {
			if (!heads.length) { return; }
			var line = topLine(), id = heads[0].id;
			heads.forEach(function (h) { if (h.getBoundingClientRect().top - line <= 0) { id = h.id; } });
			if (id === current) { return; }
			current = id;
			links.forEach(function (a) {
				if (a.getAttribute('href') === '#' + id) { a.setAttribute('aria-current', 'location'); } else { a.removeAttribute('aria-current'); }
			});
		}
		function progress() {
			if (!bar) { return; }
			var r = article.getBoundingClientRect();
			var total = r.height - window.innerHeight;
			progressWrap.hidden = r.height < window.innerHeight * 2;
			var p = Math.min(1, Math.max(0, -r.top / Math.max(total, 1)));
			bar.style.inlineSize = (p * 100) + '%';
		}
		var ticking = false;
		window.addEventListener('scroll', function () {
			if (ticking) { return; }
			ticking = true;
			window.requestAnimationFrame(function () { spy(); progress(); ticking = false; });
		}, { passive: true });
		window.addEventListener('resize', progress);
		spy(); progress();
	}

	/* ---- figures: enlarge in a native modal dialog (focus returns to the figure) ---- */
	function initFigures() {
		var dialog = document.getElementById('learn-lightbox');
		if (!dialog || typeof dialog.showModal !== 'function') { return; }
		var imgBox = dialog.querySelector('[data-lightbox-img]');
		var cap = dialog.querySelector('[data-lightbox-cap]');
		var opener = null, n = 0;
		dialog.querySelector('[data-lightbox-close]').addEventListener('click', function () { dialog.close(); });
		dialog.addEventListener('click', function (e) { if (e.target === dialog) { dialog.close(); } });
		dialog.addEventListener('close', function () { imgBox.textContent = ''; if (opener) { opener.focus(); } });

		$$('.learn-prose figure.learn-fig').forEach(function (fig) {
			var img = fig.querySelector('img');
			if (!img) { return; }
			n += 1;
			var number = n;
			function wrap() {
				// small images (no wider than the column) aren't worth enlarging
				if (img.naturalWidth && img.naturalWidth <= img.clientWidth * 1.1) { return; }
				if (img.parentElement.classList.contains('learn-fig__frame')) { return; }
				var btn = document.createElement('button');
				btn.type = 'button';
				btn.className = 'learn-fig__frame';
				btn.setAttribute('aria-label', 'Enlarge figure ' + number + (img.alt ? ': ' + img.alt : ''));
				img.parentElement.insertBefore(btn, img);
				btn.appendChild(img);
				var ic = document.createElement('span');
				ic.className = 'zoom-ic';
				ic.setAttribute('aria-hidden', 'true');
				ic.innerHTML = '<svg class="ui-icon" aria-hidden="true" focusable="false"><use href="#i-expand"/></svg>';
				btn.appendChild(ic);
				btn.addEventListener('click', function () {
					opener = btn;
					var big = document.createElement('img');
					big.src = img.currentSrc || img.src;
					big.alt = img.alt;
					imgBox.textContent = '';
					imgBox.appendChild(big);
					var fc = fig.querySelector('figcaption');
					cap.textContent = fc ? fc.textContent : img.alt;
					dialog.showModal();
				});
			}
			if (img.complete && img.naturalWidth) { wrap(); } else { img.addEventListener('load', wrap, { once: true }); }
		});
	}

	/* ---- embeds: a link to the video until pressed, then the player ---- */
	function embedSrc(frame) {
		var src = frame.getAttribute('data-embed-src');
		var provider = frame.getAttribute('data-embed-provider');
		var sep = src.indexOf('?') === -1 ? '?' : '&';
		if (provider === 'youtube') { return src + sep + 'autoplay=1&cc_load_policy=1&rel=0&hl=' + encodeURIComponent(document.documentElement.lang || 'en'); }
		if (provider === 'vimeo') { return src + sep + 'autoplay=1'; }
		return src;
	}
	function initEmbeds(root) {
		$$('.learn-embed-frame [data-embed-facade]', root).forEach(function (facade) {
			var frame = facade.closest('.learn-embed-frame');
			facade.setAttribute('role', 'button');
			function load(e) {
				if (e) { e.preventDefault(); }
				var iframe = document.createElement('iframe');
				iframe.src = embedSrc(frame);
				iframe.title = frame.getAttribute('data-embed-title') || 'Embedded content';
				iframe.setAttribute('sandbox', 'allow-scripts allow-same-origin allow-presentation allow-popups');
				iframe.setAttribute('allow', 'autoplay; fullscreen; picture-in-picture; encrypted-media');
				iframe.setAttribute('allowfullscreen', '');
				iframe.setAttribute('loading', 'lazy');
				iframe.setAttribute('referrerpolicy', 'strict-origin-when-cross-origin');
				iframe.tabIndex = 0;
				facade.replaceWith(iframe);
				iframe.focus();
			}
			facade.addEventListener('click', load);
			facade.addEventListener('keydown', function (e) { if (e.key === ' ') { load(e); } });
		});
	}

	/* ---- checklists: ticks stay in this browser ---- */
	function initChecklists() {
		var article = document.querySelector('[data-learn-article]');
		if (!article) { return; }
		var slug = article.getAttribute('data-slug');
		$$('.learn-prose ul.contains-task-list').forEach(function (list, i) {
			var key = 'sims-learn-check:' + slug + ':' + i;
			var boxes = $$(':scope > li > label > input[type="checkbox"], :scope > li > input[type="checkbox"]', list);
			if (!boxes.length) { return; }
			var saved = null;
			try { saved = JSON.parse(store.get(key) || 'null'); } catch (e) { saved = null; }
			var clear = document.createElement('button');
			clear.type = 'button';
			clear.className = 'ui-btn ui-btn--ghost ui-btn--sm learn-checklist-clear';
			clear.textContent = 'Clear ticks';
			list.after(clear);
			function sync() {
				var state = boxes.map(function (b) { return b.checked; });
				clear.hidden = !state.some(Boolean);
				return state;
			}
			boxes.forEach(function (box, j) {
				box.disabled = false;
				box.removeAttribute('disabled');
				if (saved && j < saved.length) { box.checked = !!saved[j]; }
				box.addEventListener('change', function () { store.set(key, JSON.stringify(sync())); });
			});
			clear.addEventListener('click', function () {
				boxes.forEach(function (b) { b.checked = false; });
				store.set(key, null);
				sync();
				boxes[0].focus();
			});
			sync();
		});
	}

	/* ---- "read" marks (this browser only): reached the end of an article ---- */
	function readSet() {
		try { return JSON.parse(store.get(READ_KEY) || '[]'); } catch (e) { return []; }
	}
	function markRead(slug) {
		var list = readSet();
		if (list.indexOf(slug) !== -1) { return; }
		list.push(slug);
		store.set(READ_KEY, JSON.stringify(list.slice(-500)));
		showRead();
	}
	function showRead() {
		var read = readSet();
		$$('[data-read-slug]').forEach(function (el) {
			var isRead = read.indexOf(el.getAttribute('data-read-slug')) !== -1;
			el.classList.toggle('is-read', isRead);
			var sr = el.querySelector('[data-read-sr]');
			if (sr) { sr.textContent = isRead ? ' (read)' : ''; }
			var state = el.querySelector('[data-read-state]');
			if (state) { state.textContent = isRead ? 'Read ✓' : ''; }
			if (el.parentElement && el.parentElement.classList.contains('steps')) {
				var label = el.querySelector('.sr-only');
				if (label && isRead && label.textContent.indexOf(', read') === -1) { label.textContent += ', read'; }
			}
		});
		$$('[data-path-slugs]').forEach(function (card) {
			var slugs = card.getAttribute('data-path-slugs').split(' ').filter(Boolean);
			var done = slugs.filter(function (s) { return read.indexOf(s) !== -1; }).length;
			var bar = card.querySelector('[data-path-bar]');
			if (bar) {
				bar.hidden = done === 0;
				bar.setAttribute('aria-label', 'Guides read on this device: ' + done + ' of ' + slugs.length);
				$$('span[data-slug]', bar).forEach(function (s) { s.classList.toggle('done', read.indexOf(s.getAttribute('data-slug')) !== -1); });
			}
			$$('[data-path-status]', card).forEach(function (status) {
				status.textContent = done === 0 ? '' : (done === slugs.length ? (card.hasAttribute('data-path-page') ? ' · ' : '') + 'All read' : (card.hasAttribute('data-path-page') ? ' · ' : '') + done + ' of ' + slugs.length + ' read');
			});
			if (card.hasAttribute('data-path-page') && done > 0 && done < slugs.length) {
				var next = slugs.filter(function (s) { return read.indexOf(s) === -1; })[0];
				var start = card.querySelector('[data-path-start]');
				var row = card.querySelector('[data-read-slug="' + next + '"] a');
				if (start && row) {
					start.href = row.href;
					start.querySelector('span').textContent = 'Continue with guide ' + (slugs.indexOf(next) + 1);
				}
			}
		});
	}
	function initRead() {
		var end = document.querySelector('[data-learn-end]');
		var article = document.querySelector('[data-learn-article]');
		if (end && article && 'IntersectionObserver' in window) {
			var io = new IntersectionObserver(function (entries) {
				entries.forEach(function (entry) {
					if (entry.isIntersecting) { markRead(article.getAttribute('data-slug')); io.disconnect(); }
				});
			});
			io.observe(end);
		}
		showRead();
	}

	/* ---- home and search: live results ---- */
	function initSearch() {
		var home = document.querySelector('[data-learn-home]');
		var input = document.getElementById('learn-q');
		if (!home || !input) { return; }
		function sync() {
			var inner = document.querySelector('#learn-results [data-q]');
			var q = inner ? inner.getAttribute('data-q') : '';
			home.classList.toggle('is-searching', !!q || home.classList.contains('learn-searchpage'));
		}
		function run(q) {
			input.value = q;
			input.dispatchEvent(new Event('search', { bubbles: true }));
		}
		function clear() {
			input.value = '';
			var topic = document.getElementById('learn-topic');
			if (topic) { topic.value = ''; }
			if (!home.classList.contains('learn-searchpage')) {
				home.classList.remove('is-searching');
				var inner = document.querySelector('#learn-results [data-q]');
				if (inner) { inner.setAttribute('data-q', ''); }
				history.pushState({}, '', home.getAttribute('data-home-url') || location.pathname);
			} else {
				run('');
			}
			input.focus();
		}
		document.body.addEventListener('htmx:afterSwap', function (e) {
			if (e.detail && e.detail.target && e.detail.target.id === 'learn-results') { sync(); }
		});
		document.addEventListener('click', function (e) {
			var chip = e.target.closest('a[data-q]');
			if (chip && home.contains(chip) && window.htmx) { e.preventDefault(); run(chip.getAttribute('data-q')); input.focus(); return; }
			var clearBtn = e.target.closest('[data-learn-clear]');
			if (clearBtn && window.htmx) { e.preventDefault(); clear(); }
		});
		input.addEventListener('keydown', function (e) {
			if (e.key === 'Escape' && input.value) { e.preventDefault(); e.stopPropagation(); clear(); }
		});
		window.addEventListener('popstate', function () { setTimeout(sync, 0); });
	}

	function init() {
		initActions();
		initCopy(document);
		initEmbeds(document);
		initFigures();
		initChecklists();
		initSpy();
		initRead();
		initSearch();
		if (reduceMotion) { document.documentElement.classList.add('learn-reduced-motion'); }
	}
	if (document.readyState === 'loading') { document.addEventListener('DOMContentLoaded', init); } else { init(); }
})();
