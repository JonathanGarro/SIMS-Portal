/* SIMS 2.0: the "made from" picker. A ticked result moves into the chosen list, so a new
   search doesn't drop it; unticked, it stays listed but is not sent. Without JS the first results
   are plain checkboxes and still post. */
(function () {
	'use strict';
	document.addEventListener('change', function (e) {
		var box = e.target;
		if (!box || box.name !== 'derived_from' || box.type !== 'checkbox') { return; }
		var picker = box.closest('[data-lib-picker]');
		if (!picker) { return; }
		var chosen = picker.querySelector('[data-lib-chosen]');
		var item = box.closest('.lib-pick');
		if (box.checked && chosen && item && item.parentNode !== chosen) {
			chosen.appendChild(item);
			box.focus();
		}
	});
})();
