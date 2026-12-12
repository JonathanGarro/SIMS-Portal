/* Home, landing and search pages (no build step; see docs/v2/07-build-contract.md). */
(function () {
	'use strict';

	function ready(fn) {
		if (document.readyState !== 'loading') { fn(); } else { document.addEventListener('DOMContentLoaded', fn); }
	}

	ready(function () {
		/* "Good morning" from the browser clock: the server only knows the profile time zone. */
		var header = document.querySelector('.dash-header');
		if (header) {
			var h = new Date().getHours();
			var part = h >= 5 && h < 12 ? 'morning' : h < 18 && h >= 12 ? 'afternoon' : 'evening';
			var title = header.querySelector('.ui-page-header__title > span');
			if (title) { title.textContent = title.textContent.replace(/^Good (morning|afternoon|evening)/, 'Good ' + part); }
			var eyebrow = header.querySelector('.ui-page-header__eyebrow');
			if (eyebrow && window.Intl) {
				eyebrow.textContent = new Date().toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long' });
			}
		}

		/* buttons that open the command palette */
		document.addEventListener('click', function (e) {
			var t = e.target.closest ? e.target.closest('[data-open-palette]') : null;
			if (t && window.SIMS && window.SIMS.openPalette) {
				e.preventDefault();
				window.SIMS.openPalette();
			}
		});
	});
})();
