/*
 * Chart.js theming: fonts and colours come from the CSS variables in tokens.css and
 * dark.css, and every chart on the page is re-coloured when the theme changes.
 * Loaded by {{ assets.chartjs() }} right after Chart.js.
 *
 * A dataset can follow the theme by naming a CSS variable instead of a colour:
 *     backgroundColor: simsCharts.themed('--sims-chart-neutral')
 */
(function () {
	'use strict';
	if (!window.Chart) return;

	function css(name, fallback) {
		var value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
		return value || fallback;
	}

	var THEMED = '__simsThemed:';

	function resolveDataset(dataset) {
		['backgroundColor', 'borderColor'].forEach(function (key) {
			var original = dataset['_sims_' + key] || dataset[key];
			if (typeof original === 'string' && original.indexOf(THEMED) === 0) {
				dataset['_sims_' + key] = original;
				dataset[key] = css(original.slice(THEMED.length), '#888');
			}
		});
	}

	function applyDefaults() {
		Chart.defaults.font.family = css('--sims-font-body', 'system-ui, sans-serif');
		Chart.defaults.color = css('--sims-chart-text', '#666');
		Chart.defaults.borderColor = css('--sims-chart-grid', 'rgba(0, 0, 0, 0.1)');
		Chart.defaults.plugins.legend.labels.usePointStyle = true;
		Chart.defaults.plugins.tooltip.backgroundColor = 'rgba(22, 24, 27, 0.92)';
		Chart.defaults.plugins.tooltip.padding = 10;
		Chart.defaults.plugins.tooltip.cornerRadius = 6;
		Chart.defaults.elements.bar.borderRadius = 3;
	}

	function ensure(object, key) {
		if (!object[key] || typeof object[key] !== 'object') object[key] = {};
		return object[key];
	}

	// edit the chart's own config (chart.config.options), not chart.options, which is a
	// resolved proxy that recurses when written to
	function recolour(chart) {
		var text = css('--sims-chart-text', '#666');
		var grid = css('--sims-chart-grid', 'rgba(0, 0, 0, 0.1)');
		var options = chart.config.options;
		options.color = text;
		var scales = ensure(options, 'scales');
		Object.keys(chart.scales).forEach(function (id) {
			var scale = ensure(scales, id);
			ensure(scale, 'ticks').color = text;
			ensure(scale, 'grid').color = grid;
			if (scale.title) scale.title.color = text;
		});
		ensure(ensure(ensure(options, 'plugins'), 'legend'), 'labels').color = text;
		chart.config.data.datasets.forEach(resolveDataset);
		chart.update('none');
	}

	applyDefaults();

	// resolve themed dataset colours as each chart is created
	Chart.register({
		id: 'simsTheme',
		beforeInit: function (chart) { chart.data.datasets.forEach(resolveDataset); },
	});

	document.addEventListener('sims:themechange', function () {
		applyDefaults();
		Object.values(Chart.instances).forEach(recolour);
	});

	window.simsCharts = {
		themed: function (variable) { return THEMED + variable; },
		css: css,
	};
})();
