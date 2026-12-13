/* The activation wizard (emergencies/activate.html): one part of the form at a time.
   Loaded from {% block v2_scripts %}, so it registers before Alpine starts. */
(function () {
	'use strict';
	var ORDER = ['event', 'details', 'workspace', 'review'];

	document.addEventListener('alpine:init', function () {
		Alpine.data('actWizard', function (initial) {
			return {
				step: initial || 'event',
				submitting: false,
				opts: { slack: false, github: false, dropbox: false, checklist: false },
				init: function () {
					var self = this;
					Object.keys(this.opts).forEach(function (key) {
						var box = document.getElementById('setup_' + key);
						self.opts[key] = !!(box && box.checked);
					});
				},
				done: function (key) { return ORDER.indexOf(key) < ORDER.indexOf(this.step); },
				panel: function () { return this.$root.querySelector('[data-step="' + this.step + '"]'); },
				next: function () {
					var panel = this.panel();
					if (panel) {
						var fields = panel.querySelectorAll('input[required], select[required], textarea[required]');
						for (var i = 0; i < fields.length; i++) {
							if (!fields[i].value.trim()) {
								fields[i].setAttribute('aria-invalid', 'true');
								fields[i].focus();
								if (window.SIMS && SIMS.toast) { SIMS.toast('Fill in ' + (fields[i].labels[0] ? fields[i].labels[0].textContent.replace('(required)', '').trim() : 'this field') + ' first.', 'warning'); }
								return;
							}
							fields[i].removeAttribute('aria-invalid');
						}
					}
					this.go(ORDER[Math.min(ORDER.length - 1, ORDER.indexOf(this.step) + 1)]);
				},
				back: function () { this.go(ORDER[Math.max(1, ORDER.indexOf(this.step) - 1)]); },
				go: function (key) {
					this.step = key;
					var self = this;
					this.$nextTick(function () {
						var p = self.panel();
						var legend = p && p.querySelector('legend');
						if (legend) { legend.setAttribute('tabindex', '-1'); legend.focus(); }
					});
				},
				val: function (id) { var el = document.getElementById(id); return this.step && el ? el.value : ''; },
				label: function (id) {
					var el = document.getElementById(id);
					if (!this.step || !el || el.selectedIndex < 0) { return ''; }
					return el.options[el.selectedIndex].text;
				},
				chosen: function () {
					var names = { slack: 'Slack channel', github: 'GitHub repository', dropbox: 'Dropbox folder', checklist: 'checklist' };
					var picked = Object.keys(this.opts).filter(function (k) { return this.opts[k]; }, this).map(function (k) { return names[k]; });
					return picked.length ? picked.join(', ') : 'Nothing (the emergency record only)';
				}
			};
		});
	});
})();
