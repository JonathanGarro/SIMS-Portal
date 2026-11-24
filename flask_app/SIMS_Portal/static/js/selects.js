/*
 * Searchable selects (Tom Select), loaded by {{ assets.tomselect() }}.
 *
 * Any <select data-enhance> becomes searchable: type to filter long lists like the
 * National Society dropdown. A <select multiple data-enhance> becomes a tag picker
 * with remove buttons. The form still posts the same field names and values, so
 * server code doesn't change, and without JavaScript the plain select still works.
 */
document.addEventListener('DOMContentLoaded', function () {
	if (!window.TomSelect) return;
	document.querySelectorAll('select[data-enhance]').forEach(function (select) {
		var multiple = select.multiple;
		new TomSelect(select, {
			plugins: multiple ? ['remove_button', 'clear_button'] : ['dropdown_input'],
			maxOptions: null,
			hidePlaceholder: multiple,
			placeholder: select.getAttribute('data-placeholder') || (multiple ? 'Type to search and add…' : 'Type to search…'),
			allowEmptyOption: !multiple,
			closeAfterSelect: !multiple,
			render: {
				no_results: function () { return '<div class="no-results">No matches</div>'; },
			},
			// clear the search text after each pick, so the next search starts fresh
			// (Tom Select keeps it by default, so 'pyth' + 'tabl' became 'pythtabl')
			onItemAdd: function () {
				if (multiple) {
					this.setTextboxValue('');
					this.refreshOptions(false);
				}
			},
		});
	});
});
