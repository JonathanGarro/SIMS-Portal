/* Admin and resources pages (adm-, res-). Registered before Alpine starts. */
document.addEventListener('alpine:init', () => {
	// Documentation: filter the article cards by category and by a search over title,
	// summary and author. Cards carry data-cat and data-text (lower case).
	Alpine.data('resDocs', () => ({
		q: '',
		cat: '',
		matches(el) {
			const q = this.q.trim().toLowerCase();
			return (!this.cat || el.dataset.cat === this.cat) && (!q || el.dataset.text.includes(q));
		},
		get count() {
			return Array.from(this.$root.querySelectorAll('[data-doc]')).filter((el) => this.matches(el)).length;
		},
		pick(cat) { this.cat = this.cat === cat ? '' : cat; },
		clear() { this.q = ''; this.cat = ''; },
	}));
});
