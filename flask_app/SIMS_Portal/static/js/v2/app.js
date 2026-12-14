/* SIMS 2.0 shell behaviour: theme, density, sidebar, command palette, drawers, menus,
   toasts, keyboard shortcuts and htmx glue. No build step: plain ES2019, loaded with
   `defer` BEFORE Alpine so the components below are registered on alpine:init.

   Public API for page scripts:
     SIMS.toast(message, tone)          tone: success | info | warning | danger
     SIMS.openPalette(scope)            scope: undefined | 'ns'
     SIMS.drawer.show(id) / .hide()
   Page-specific Alpine components go in static/js/v2/pages/<area>.js and register on
   document 'alpine:init' with Alpine.data('areaThing', () => ({...})). See
   docs/v2/07-build-contract.md. */
(function () {
	'use strict';

	var root = document.documentElement;
	var store = {
		get: function (k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
		set: function (k, v) { try { if (v == null) { localStorage.removeItem(k); } else { localStorage.setItem(k, v); } } catch (e) { /* private mode */ } }
	};
	var darkQuery = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : { matches: false, addEventListener: function () {} };

	function applyTheme(pref) {
		var resolved = pref === 'system' || !pref ? (darkQuery.matches ? 'dark' : 'light') : pref;
		root.setAttribute('data-theme', resolved);
		root.setAttribute('data-bs-theme', resolved);
		root.setAttribute('data-theme-pref', pref || 'system');
		return resolved;
	}

	function csrfToken() {
		var m = document.querySelector('meta[name="csrf-token"]');
		return m ? m.getAttribute('content') : '';
	}

	function isTyping(el) {
		el = el || document.activeElement;
		if (!el) { return false; }
		return /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || el.isContentEditable;
	}

	/* ---------------- toasts (JS-created) ---------------- */
	var ICONS = { success: 'checkc', info: 'info', warning: 'alert', danger: 'alert' };
	function svgIcon(name) {
		return '<svg class="ui-icon" aria-hidden="true" focusable="false"><use href="#i-' + name + '"/></svg>';
	}
	function toast(message, tone) {
		tone = ICONS[tone] ? tone : 'success';
		var region = document.getElementById('toasts');
		if (!region) { return; }
		var el = document.createElement('div');
		el.className = 'ui-toast ui-toast--' + tone;
		el.setAttribute('role', tone === 'danger' || tone === 'warning' ? 'alert' : 'status');
		var msg = document.createElement('span');
		msg.className = 'ui-toast__msg';
		msg.textContent = message;
		el.innerHTML = '<span class="ui-toast__icon">' + svgIcon(ICONS[tone]) + '</span>';
		el.appendChild(msg);
		var close = document.createElement('button');
		close.type = 'button';
		close.className = 'ui-btn ui-btn--ghost ui-btn--icon ui-btn--sm';
		close.setAttribute('aria-label', 'Dismiss');
		close.innerHTML = svgIcon('x');
		close.addEventListener('click', function () { el.remove(); });
		el.appendChild(close);
		region.appendChild(el);
		if (tone === 'success' || tone === 'info') {
			var timer = setTimeout(function () { el.remove(); }, 6000);
			el.addEventListener('mouseenter', function () { clearTimeout(timer); });
			el.addEventListener('focusin', function () { clearTimeout(timer); });
		}
	}

	window.SIMS = window.SIMS || {};
	window.SIMS.toast = toast;
	window.SIMS.openPalette = function (scope) {
		window.dispatchEvent(new CustomEvent('palette-open', { detail: { scope: scope || null } }));
	};

	/* ---------------- Alpine registrations ---------------- */
	document.addEventListener('alpine:init', function () {
		var Alpine = window.Alpine;

		Alpine.store('prefs', {
			theme: store.get('sims-theme') || 'system',
			density: store.get('sims-density') || 'comfortable',
			collapsed: store.get('sims-sidebar') === 'collapsed',
			setTheme: function (pref) {
				this.theme = pref;
				store.set('sims-theme', pref === 'system' ? null : pref);
				applyTheme(pref);
			},
			cycleTheme: function () {
				var order = ['light', 'dark', 'system'];
				this.setTheme(order[(order.indexOf(this.theme) + 1) % order.length]);
			},
			setDensity: function (d) {
				this.density = d;
				store.set('sims-density', d === 'compact' ? d : null);
				if (d === 'compact') { root.setAttribute('data-density', 'compact'); } else { root.removeAttribute('data-density'); }
			},
			toggleSidebar: function () {
				this.collapsed = !this.collapsed;
				store.set('sims-sidebar', this.collapsed ? 'collapsed' : null);
				if (this.collapsed) { root.setAttribute('data-sidebar', 'collapsed'); } else { root.removeAttribute('data-sidebar'); }
			}
		});

		Alpine.store('drawer', {
			current: null,
			trigger: null,
			show: function (id, trigger) { this.trigger = trigger || document.activeElement; this.current = id; },
			hide: function () {
				var t = this.trigger;
				this.current = null;
				this.trigger = null;
				if (t && t.focus) { setTimeout(function () { t.focus(); }, 0); }
			}
		});
		window.SIMS.drawer = Alpine.store('drawer');

		/* App shell: phone drawer state */
		Alpine.data('appShell', function () {
			return {
				navOpen: false,
				openNav: function () { this.navOpen = true; },
				closeNav: function () { this.navOpen = false; }
			};
		});

		/* Dropdown menu: c.menu() */
		Alpine.data('uiMenu', function () {
			return {
				open: false,
				/* tabbing out of an open menu closes it, so it never covers what has focus */
				init: function () {
					var self = this;
					this.$el.addEventListener('focusout', function (e) {
						if (self.open && e.relatedTarget && !self.$el.contains(e.relatedTarget)) { self.open = false; }
					});
				},
				toggle: function () {
					this.open = !this.open;
					if (this.open) { var self = this; this.$nextTick(function () { self.move(0); }); }
				},
				close: function (focusButton) { this.open = false; if (focusButton && this.$refs.button) { this.$refs.button.focus(); } },
				move: function (delta) {
					var items = Array.prototype.slice.call(this.$refs.list.querySelectorAll('.ui-menu__item'));
					if (!items.length) { return; }
					var i = items.indexOf(document.activeElement);
					i = delta === 0 ? 0 : (i + delta + items.length) % items.length;
					items[i].focus();
				}
			};
		});

		/* Server-rendered toast: c.toast() */
		Alpine.data('uiToast', function (autoDismiss) {
			return {
				shown: true,
				timer: null,
				init: function () { if (autoDismiss) { this.resume(); } },
				pause: function () { clearTimeout(this.timer); },
				resume: function () { if (!autoDismiss) { return; } var self = this; clearTimeout(this.timer); this.timer = setTimeout(function () { self.dismiss(); }, 6000); },
				dismiss: function () { var el = this.$el; this.shown = false; setTimeout(function () { el.remove(); }, 250); }
			};
		});

		/* Command palette: Ctrl/Cmd+K or "/" */
		Alpine.data('palette', function () {
			return {
				open: false,
				q: '',
				sel: 0,
				scope: null,
				base: { pages: [], actions: [] },
				remote: null,
				loading: false,
				failed: false,
				init: function () {
					var el = document.getElementById('palette-data');
					if (el) { try { this.base = JSON.parse(el.textContent); } catch (e) { /* keep defaults */ } }
				},
				opener: null,
				show: function (scope) {
					// remember who opened us: x-trap's own focus return can latch onto the input
					// instead when the input is focused before the trap switches on
					if (!this.open) { this.opener = document.activeElement; }
					this.scope = scope || null;
					this.q = '';
					this.sel = 0;
					this.open = true;
					this.load();
					var self = this;
					this.$nextTick(function () { if (self.$refs.input) { self.$refs.input.focus(); } });
				},
				hide: function () {
					this.open = false;
					var opener = this.opener;
					this.opener = null;
					if (opener && opener !== document.body && document.contains(opener) && typeof opener.focus === 'function') {
						// after x-trap has let go (next tick), so it can't move focus again
						this.$nextTick(function () { setTimeout(function () { opener.focus(); }, 0); });
					}
				},
				load: function () {
					if (this.remote || this.loading || !this.base.remote) { return; }
					var self = this;
					this.loading = true;
					fetch(this.base.remote, { credentials: 'same-origin', headers: { 'Accept': 'application/json' } })
						.then(function (r) { if (!r.ok) { throw new Error(r.status); } return r.json(); })
						.then(function (data) { self.remote = data; })
						.catch(function () { self.failed = true; })
						.then(function () { self.loading = false; });
				},
				get placeholder() {
					return this.scope === 'ns' ? 'Find a national society' : 'Search emergencies, members, national societies, or type a command';
				},
				get groups() {
					var q = this.q.trim().toLowerCase();
					var terms = q ? q.split(/\s+/) : [];
					function match(text) {
						if (!terms.length) { return true; }
						text = text.toLowerCase();
						for (var i = 0; i < terms.length; i++) { if (text.indexOf(terms[i]) === -1) { return false; } }
						return true;
					}
					function take(list, n, fn) {
						var out = [];
						for (var i = 0; i < list.length && out.length < n; i++) { var it = fn(list[i]); if (it && match(it.label + ' ' + (it.hint || '') + ' ' + (it.kw || ''))) { out.push(it); } }
						return out;
					}
					var r = this.remote || {};
					var groups = [];
					var nsItems = function (n) { return { label: n.name, hint: n.country, icon: 'flag', href: '/national_societies/' + n.id }; };
					if (this.scope === 'ns') {
						groups.push({ name: 'National societies', items: take(r.national_societies || [], 400, nsItems) });
					} else {
						var ems = r.emergencies || [];
						var emItems = function (e) { return { label: e.name, hint: 'Emergency · ' + e.status, icon: 'siren', href: '/emergency/' + e.id }; };
						if (!q) {
							groups.push({ name: 'Jump to', items: take(this.base.pages, 20, function (p) { return p; }) });
							groups.push({ name: 'Active emergencies', items: take(ems.filter(function (e) { return e.status === 'Active'; }), 6, emItems) });
							groups.push({ name: 'Actions', items: take(this.base.actions, 20, function (a) { return a; }) });
						} else {
							groups.push({ name: 'Pages', items: take(this.base.pages, 6, function (p) { return p; }) });
							groups.push({ name: 'Emergencies', items: take(ems, 8, emItems) });
							groups.push({ name: 'Members', items: take(r.members || [], 8, function (m) { return { label: m.name, hint: 'Member', icon: 'user', href: '/profile/view/' + m.id }; }) });
							groups.push({ name: 'National societies', items: take(r.national_societies || [], 6, nsItems) });
							groups.push({ name: 'Actions', items: take(this.base.actions, 6, function (a) { return a; }) });
							groups.push({ name: 'Search', items: [{ label: 'See all results for “' + this.q.trim() + '”', icon: 'search', href: '/search?q=' + encodeURIComponent(this.q.trim()), hint: 'Everything' }, { label: 'Search acronyms for “' + this.q.trim() + '”', icon: 'search', href: '/acronyms/search?search_term=' + encodeURIComponent(this.q.trim()), hint: 'Acronyms' }] });
						}
					}
					var idx = 0;
					return groups.filter(function (g) { return g.items.length; }).map(function (g) {
						return { name: g.name, items: g.items.map(function (it) { return Object.assign({ i: idx++ }, it); }) };
					});
				},
				get flat() {
					var out = [];
					this.groups.forEach(function (g) { out = out.concat(g.items); });
					return out;
				},
				get status() {
					if (this.loading && !this.remote) { return 'Loading…'; }
					var n = this.flat.length;
					return n + ' result' + (n === 1 ? '' : 's');
				},
				move: function (d) {
					var n = this.flat.length;
					if (!n) { return; }
					this.sel = (this.sel + d + n) % n;
					var el = document.getElementById('palette-opt-' + this.sel);
					if (el) { el.scrollIntoView({ block: 'nearest' }); }
				},
				run: function (it) {
					it = it || this.flat[this.sel];
					if (!it) { return; }
					this.hide();
					if (it.href) { window.location.href = it.href; return; }
					var prefs = Alpine.store('prefs');
					switch (it.action) {
						case 'theme-light': prefs.setTheme('light'); break;
						case 'theme-dark': prefs.setTheme('dark'); break;
						case 'theme-system': prefs.setTheme('system'); break;
						case 'density': prefs.setDensity(prefs.density === 'compact' ? 'comfortable' : 'compact'); break;
						case 'sidebar': prefs.toggleSidebar(); break;
						case 'ns': var self = this; setTimeout(function () { self.show('ns'); }, 0); break;
					}
				}
			};
		});
	});

	/* ---------------- global listeners ---------------- */
	document.addEventListener('keydown', function (e) {
		var key = (e.key || '').toLowerCase();
		if ((e.metaKey || e.ctrlKey) && key === 'k') {
			e.preventDefault();
			window.SIMS.openPalette();
			return;
		}
		if (e.metaKey || e.ctrlKey || e.altKey || isTyping(e.target)) { return; }
		if (key === '/' && !document.querySelector('.app-palette[data-open="true"]')) {
			e.preventDefault();
			window.SIMS.openPalette();
		}
	});

	/* "g" then e/p/m/h jumps (WCAG 2.1.4: single keys only outside fields) */
	(function () {
		var pending = false, timer = null;
		var jumps = { h: '/dashboard', e: '/emergencies/all', p: '/all_products', m: '/members/all' };
		document.addEventListener('keydown', function (e) {
			if (e.metaKey || e.ctrlKey || e.altKey || isTyping(e.target) || !document.body.classList.contains('app-body--member')) { return; }
			var key = (e.key || '').toLowerCase();
			if (pending && jumps[key]) { pending = false; window.location.href = jumps[key]; return; }
			pending = key === 'g';
			clearTimeout(timer);
			if (pending) { timer = setTimeout(function () { pending = false; }, 1200); }
		});
	})();

	/* client tabs (c.tabs(alpine=...)): arrow keys, Home and End move between tabs and
	   select them; only the selected tab is in the Tab order (WAI-ARIA tabs pattern) */
	document.addEventListener('keydown', function (e) {
		var tab = e.target.closest ? e.target.closest('[role="tab"]') : null;
		var list = tab && tab.closest('[role="tablist"]');
		if (!list || e.altKey || e.ctrlKey || e.metaKey) { return; }
		var tabs = Array.prototype.slice.call(list.querySelectorAll('[role="tab"]'));
		var i = tabs.indexOf(tab);
		var step = getComputedStyle(list).direction === 'rtl' ? -1 : 1;
		var next;
		switch (e.key) {
			case 'ArrowRight': next = i + step; break;
			case 'ArrowLeft': next = i - step; break;
			case 'Home': next = 0; break;
			case 'End': next = tabs.length - 1; break;
			default: return;
		}
		e.preventDefault();
		next = (next + tabs.length) % tabs.length;
		tabs[next].focus();
		tabs[next].click();
	});

	/* data-drawer-open="ID" on any element opens that drawer (also with hx-get) */
	document.addEventListener('click', function (e) {
		var t = e.target.closest ? e.target.closest('[data-drawer-open]') : null;
		if (t && window.Alpine) {
			Alpine.store('drawer').show(t.getAttribute('data-drawer-open'), t);
		}
	});

	/* top bar shadow once the page scrolls */
	document.addEventListener('DOMContentLoaded', function () {
		var bar = document.querySelector('.app-topbar');
		if (!bar) { return; }
		var onScroll = function () { bar.classList.toggle('is-scrolled', window.scrollY > 4); };
		window.addEventListener('scroll', onScroll, { passive: true });
		onScroll();
	});

	/* follow the OS theme while the preference is "system" */
	if (darkQuery.addEventListener) {
		darkQuery.addEventListener('change', function () {
			if ((store.get('sims-theme') || 'system') === 'system') { applyTheme('system'); }
		});
	}

	/* ---------------- htmx glue ---------------- */
	document.addEventListener('htmx:configRequest', function (e) {
		var token = csrfToken();
		if (token) { e.detail.headers['X-CSRFToken'] = token; }
	});
	/* HX-Trigger: {"toast": {"message": "Saved", "tone": "success"}} */
	document.addEventListener('toast', function (e) {
		var d = e.detail || {};
		if (d.message) { toast(d.message, d.tone || 'success'); }
	});
	document.addEventListener('htmx:responseError', function (e) {
		var xhr = e.detail && e.detail.xhr;
		toast(xhr && xhr.status === 403 ? 'You do not have permission to do that.' : 'Something went wrong. Please try again.', 'danger');
	});
	document.addEventListener('htmx:sendError', function () {
		toast('No connection. Check your network and try again.', 'danger');
	});
})();

/* show the right modifier key in shortcut hints */
document.addEventListener('DOMContentLoaded', function () {
	var mac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
	if (!mac) { return; }
	Array.prototype.forEach.call(document.querySelectorAll('[data-mod-key]'), function (k) { k.textContent = '⌘'; });
});
