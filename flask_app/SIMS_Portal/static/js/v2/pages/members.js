/* Members area: profile edit form helpers and the availability week grids. */
(function () {
	'use strict';

	document.addEventListener('alpine:init', function () {
		/* Profile edit: warn before leaving with unsaved changes; focus the first invalid field. */
		Alpine.data('peditForm', function () {
			return {
				dirty: false,
				init: function () {
					var self = this;
					window.addEventListener('beforeunload', function (event) {
						if (self.dirty) { event.preventDefault(); event.returnValue = ''; }
					});
					var invalid = this.$el.querySelector('[aria-invalid="true"]');
					if (invalid) { invalid.focus(); }
				}
			};
		});

		/* Skills and languages chips: text filter and a live count of ticked boxes. */
		Alpine.data('peditPicker', function () {
			return {
				q: '',
				count: 0,
				init: function () { this.recount(); },
				recount: function () { this.count = this.$el.querySelectorAll('input[type="checkbox"]:checked').length; },
				matches: function (name) { return !this.q || name.indexOf(this.q.trim().toLowerCase()) !== -1; },
				groupVisible: function (el) {
					var q = this.q.trim().toLowerCase();
					if (!q) { return true; }
					return Array.prototype.some.call(el.querySelectorAll('[data-name]'), function (chip) {
						return chip.dataset.name.indexOf(q) !== -1;
					});
				}
			};
		});
	});

	/* Availability view: turn the list of ISO dates into this-week / next-week grids. */
	function pad(n) { return (n < 10 ? '0' : '') + n; }
	function iso(d) { return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()); }

	function renderWeeks(root) {
		var on = {};
		(root.dataset.dates || '').split(',').forEach(function (d) { if (d) { on[d.trim()] = true; } });
		var today = new Date();
		today.setHours(0, 0, 0, 0);
		var monday = new Date(today);
		monday.setDate(today.getDate() - ((today.getDay() + 6) % 7));
		var locale = document.documentElement.lang || undefined;
		var wrap = document.createElement('div');
		wrap.className = 'av-weeks';
		['This week', 'Next week'].forEach(function (title, w) {
			var section = document.createElement('section');
			var h = document.createElement('h3');
			h.className = 'u-overline';
			h.textContent = title;
			var grid = document.createElement('ol');
			grid.className = 'av-week';
			grid.setAttribute('aria-label', title);
			for (var i = 0; i < 7; i++) {
				var d = new Date(monday);
				d.setDate(monday.getDate() + w * 7 + i);
				var key = iso(d);
				var li = document.createElement('li');
				li.className = 'av-day' + (on[key] ? ' is-on' : '') + (d.getTime() === today.getTime() ? ' is-today' : '') + (d < today ? ' is-past' : '');
				var dow = document.createElement('span');
				dow.className = 'av-day__dow';
				dow.textContent = d.toLocaleDateString(locale, { weekday: 'short' });
				var num = document.createElement('span');
				num.className = 'av-day__num';
				num.textContent = d.getDate();
				var state = document.createElement('span');
				state.className = on[key] ? '' : 'sr-only';
				state.textContent = on[key] ? 'Available' : 'Not available';
				li.setAttribute('aria-label', d.toLocaleDateString(locale, { weekday: 'long', day: 'numeric', month: 'long' }) + ': ' + (on[key] ? 'available' : 'not available'));
				li.append(dow, num, state);
				grid.appendChild(li);
			}
			section.append(h, grid);
			wrap.appendChild(section);
		});
		root.replaceChildren(wrap);
	}

	/* Directory live search: keep the pushed URL short by leaving out empty filters. */
	document.addEventListener('htmx:configRequest', function (event) {
		if (!event.target.closest || !event.target.closest('#mem-filters')) { return; }
		var params = event.detail.parameters;
		var keys = [];
		if (params && typeof params.forEach === 'function' && typeof params.delete === 'function') {
			params.forEach(function (value, key) { if (value === '' || (key === 'view' && value === 'cards')) { keys.push(key); } });
			keys.forEach(function (key) { params.delete(key); });
		} else if (params) {
			Object.keys(params).forEach(function (key) {
				if (params[key] === '' || (key === 'view' && params[key] === 'cards')) { delete params[key]; }
			});
		}
	});

	function ready() {
		document.querySelectorAll('[data-av-weeks]').forEach(renderWeeks);
	}
	if (document.readyState === 'loading') { document.addEventListener('DOMContentLoaded', ready); } else { ready(); }
})();
