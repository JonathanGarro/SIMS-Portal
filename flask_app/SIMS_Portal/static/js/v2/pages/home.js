/* Home, landing and search pages (no build step; see docs/v2/07-build-contract.md). */
(function () {
	'use strict';

	function ready(fn) {
		if (document.readyState !== 'loading') { fn(); } else { document.addEventListener('DOMContentLoaded', fn); }
	}

	ready(function () {
		/* the date in the eyebrow from the browser clock: the server only knows the profile time zone */
		var eyebrow = document.querySelector('.dash-header .ui-page-header__eyebrow');
		if (eyebrow && window.Intl) {
			eyebrow.textContent = new Date().toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long' });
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
