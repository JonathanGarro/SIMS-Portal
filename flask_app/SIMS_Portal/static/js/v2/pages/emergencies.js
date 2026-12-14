/* Emergency pages (emergency.html, emergencies_all.html). Loaded from {% block v2_scripts %},
   so the Alpine components register before Alpine starts. */
(function () {
	'use strict';

	document.addEventListener('alpine:init', function () {
		/* The operations room: client tabs kept in the URL hash (#people, #products...), so a
		   KPI tile or a shared link opens the right tab and Back works. */
		Alpine.data('emRoom', function (initial) {
			return {
				tab: initial,
				tabs: [],
				init: function () {
					var self = this;
					this.tabs = Array.prototype.map.call(this.$el.querySelectorAll('[role="tabpanel"]'), function (p) {
						return p.id.replace(/^panel-/, '');
					});
					this.fromHash(false);
					window.addEventListener('hashchange', function () { self.fromHash(true); });
					this.$watch('tab', function (t) {
						var hash = t === initial ? '' : '#' + t;
						if (window.location.hash !== hash) {
							history.replaceState(null, '', hash || window.location.pathname + window.location.search);
						}
					});
				},
				fromHash: function (scroll) {
					var key = window.location.hash.replace('#', '');
					if (this.tabs.indexOf(key) === -1) { return; }
					this.tab = key;
					if (scroll) {
						var bar = this.$el.querySelector('.em-tabs');
						if (bar && bar.getBoundingClientRect().top < 0) { bar.scrollIntoView({ block: 'start' }); }
					}
				}
			};
		});

		/* New emergency: a recent IFRC GO event fills in the GO ID, and the name if it is empty. */
		Alpine.data('emGoPicker', function () {
			return {
				pick: function (id, name) {
					var go = document.getElementById('emergency_go_id');
					var title = document.getElementById('emergency_name');
					if (go) { go.value = id; }
					var filled = 'GO ID ' + id;
					if (title && !title.value.trim()) { title.value = name; filled += ' and the name'; }
					if (window.SIMS && SIMS.toast) { SIMS.toast('Filled in ' + filled + '.', 'info'); }
					if (title) { title.focus(); }
				}
			};
		});
	});

	/* Activity timeline: mark what is new since this browser last opened the page. The newest
	   item's timestamp is remembered per emergency (nothing is sent to the server). */
	function markNewActivity() {
		var box = document.querySelector('[data-em-activity]');
		if (!box) { return; }
		var key = 'sims-em-seen-' + box.getAttribute('data-em-activity');
		var items = Array.prototype.slice.call(box.querySelectorAll('.ui-timeline__item'));
		var stamps = items.map(function (li) {
			var t = li.querySelector('time[datetime]');
			return t ? t.getAttribute('datetime') : '';
		});
		var newest = stamps.filter(Boolean).sort().pop();
		var seen = null;
		try { seen = window.localStorage.getItem(key); } catch (e) { return; }
		if (seen && newest && newest > seen) {
			var firstOld = -1;
			for (var i = 0; i < stamps.length; i++) { if (stamps[i] && stamps[i] <= seen) { firstOld = i; break; } }
			if (firstOld > 0) {
				var divider = document.createElement('li');
				divider.className = 'ui-timeline__divider';
				divider.textContent = 'Earlier: seen on your last visit';
				items[firstOld].parentNode.insertBefore(divider, items[firstOld]);
				var count = document.createElement('p');
				count.className = 'em-activity__new u-text-xs';
				count.textContent = firstOld + (firstOld === 1 ? ' new item' : ' new items') + ' since your last visit';
				box.insertBefore(count, box.firstChild);
			}
		}
		if (newest) { try { window.localStorage.setItem(key, newest); } catch (e) { /* private mode */ } }
	}

	if (document.readyState === 'loading') {
		document.addEventListener('DOMContentLoaded', markNewActivity);
	} else {
		markNewActivity();
	}
})();
