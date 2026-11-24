/*
 * Phone-friendly tables: below 768px, a <table class="table-stack"> shows each row as
 * a small card, with each cell labelled by its column header (components.css).
 * This copies the header text into a data-label on every cell, including rows
 * DataTables draws later (paging, search).
 */
(function () {
	'use strict';

	function label(table) {
		var headers = Array.prototype.map.call(table.querySelectorAll('thead th'), function (th) {
			return th.textContent.replace(/\s+/g, ' ').trim();
		});
		table.querySelectorAll('tbody tr').forEach(function (row) {
			Array.prototype.forEach.call(row.children, function (cell, i) {
				if (headers[i] && !cell.hasAttribute('data-label')) cell.setAttribute('data-label', headers[i]);
			});
		});
	}

	document.addEventListener('DOMContentLoaded', function () {
		document.querySelectorAll('table.table-stack').forEach(label);
		if (window.jQuery) {
			jQuery(document).on('draw.dt', function (event) {
				var table = event.target.closest ? event.target.closest('table') : null;
				if (table && table.classList.contains('table-stack')) label(table);
			});
		}
	});
})();
