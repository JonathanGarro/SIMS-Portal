/* Flash-message toasts (partials/flash_toasts.html): start each one's timer, so
   success/info toasts fade after a few seconds; warnings and errors stay put. */
document.addEventListener('DOMContentLoaded', function () {
	if (!window.bootstrap) return;
	document.querySelectorAll('.flash-toasts .toast').forEach(function (el) {
		bootstrap.Toast.getOrCreateInstance(el).show();
	});
});
