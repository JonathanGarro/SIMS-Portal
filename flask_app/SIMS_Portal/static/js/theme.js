/*
 * Colour theme switcher: light, dark, or match the device (the default).
 *
 * The choice is kept in localStorage ('sims-theme'). An inline script at the top of
 * layout.html applies it before the page paints, so there's no flash of the wrong
 * theme; this file wires up the menu, follows the device setting in "auto" mode and
 * tells charts when the theme changes (a 'sims:themechange' event on document).
 */
(function () {
	'use strict';

	var STORAGE_KEY = 'sims-theme';
	var media = window.matchMedia('(prefers-color-scheme: dark)');
	var ICONS = { light: 'bi-sun-fill', dark: 'bi-moon-stars-fill', auto: 'bi-circle-half' };

	function stored() {
		try {
			var value = localStorage.getItem(STORAGE_KEY);
			return value === 'light' || value === 'dark' ? value : 'auto';
		} catch (e) {
			return 'auto';
		}
	}

	function store(choice) {
		try {
			if (choice === 'auto') localStorage.removeItem(STORAGE_KEY);
			else localStorage.setItem(STORAGE_KEY, choice);
		} catch (e) { /* private mode: the choice lasts for this page only */ }
	}

	function resolve(choice) {
		return choice === 'auto' ? (media.matches ? 'dark' : 'light') : choice;
	}

	function apply(choice) {
		var theme = resolve(choice);
		var changed = document.documentElement.getAttribute('data-bs-theme') !== theme;
		document.documentElement.setAttribute('data-bs-theme', theme);
		document.querySelectorAll('[data-theme-value]').forEach(function (item) {
			var active = item.getAttribute('data-theme-value') === choice;
			item.classList.toggle('active', active);
			item.setAttribute('aria-pressed', active ? 'true' : 'false');
		});
		document.querySelectorAll('.theme-icon-active').forEach(function (icon) {
			icon.classList.remove(ICONS.light, ICONS.dark, ICONS.auto);
			icon.classList.add(ICONS[choice]);
		});
		if (changed) {
			document.dispatchEvent(new CustomEvent('sims:themechange', { detail: { theme: theme } }));
		}
	}

	// helpers for charts and maps: read a CSS custom property for the current theme
	window.simsTheme = {
		current: function () { return document.documentElement.getAttribute('data-bs-theme') || 'light'; },
		color: function (name, fallback) {
			var value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
			return value || fallback;
		},
		onChange: function (callback) { document.addEventListener('sims:themechange', callback); },
	};

	document.addEventListener('DOMContentLoaded', function () {
		apply(stored());
		document.querySelectorAll('[data-theme-value]').forEach(function (item) {
			item.addEventListener('click', function () {
				var choice = item.getAttribute('data-theme-value');
				store(choice);
				apply(choice);
			});
		});
	});

	media.addEventListener('change', function () {
		if (stored() === 'auto') apply('auto');
	});
})();
