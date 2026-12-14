/* Learn article editor (templates/learn/manage/editor.html; docs/v2/learn/02-editor.md 4.1).
   Alpine components: learnEditor (the page), lrnTags, lrnAuthors. No build step.

   The page works without this file (a plain form with a Save button). This adds:
   the toolbar and shortcuts, list continuation, Save without a reload (Ctrl/Cmd+S) with
   conflict handling, autosave (server + localStorage), image/file upload by button, drag
   and drop or paste, Google Docs / Word paste converted to Markdown on the server, and the
   [[ autocomplete. The preview, checks and outline are refreshed by htmx (POST /learn/render). */
(function () {
	'use strict';

	var SNIPPETS = {
		h2: ['\n## ', 'Section heading', '\n'], h3: ['\n### ', 'Subsection', '\n'],
		bold: ['**', 'bold text', '**'], italic: ['_', 'italic text', '_'], code: ['`', 'code', '`'],
		link: ['[', 'link text', '](https://)'], ul: ['\n- ', 'item', '\n'], ol: ['\n1. ', 'First step', '\n'],
		task: ['\n- [ ] ', 'to do', '\n'], quote: ['\n> ', 'quote', '\n'],
		codeblock: ['\n```python\n', 'print("hello")', '\n```\n'],
		table: ['\n| Column | Column |\n|---|---|\n| ', 'cell', ' | cell |\n'],
		note: ['\n:::note ', 'Title', '\nText of the note.\n:::\n'], tip: ['\n:::tip ', 'Title', '\nText of the tip.\n:::\n'],
		warning: ['\n:::warning ', 'Title', '\nText of the warning.\n:::\n'],
		caution: ['\n:::caution ', 'Title', '\nText of the caution.\n:::\n'],
		steps: ['\n:::steps\n1. ', 'First step', '\n2. Second step\n:::\n'],
		details: ['\n:::details ', 'Show more', '\nHidden content.\n:::\n'],
		embed: ['\n::embed[', 'Video title', '](https://www.youtube.com/watch?v=)\n'],
		ref: ['[[', '', '']
	};
	var LIST_RE = /^(\s*)([-*+]|\d+[.)])(\s+\[[ xX]\])?\s+/;
	var REF_RE = /\[\[([a-z]*:)?([^\]\n|[]{0,40})$/;
	var KINDS = ['article', 'product', 'emergency', 'member', 'badge'];

	function csrf() {
		var m = document.querySelector('meta[name="csrf-token"]');
		return m ? m.getAttribute('content') : '';
	}
	function post(url, data) {
		return fetch(url, { method: 'POST', body: data, credentials: 'same-origin',
			headers: { 'X-CSRFToken': csrf(), 'X-Requested-With': 'fetch', 'Accept': 'application/json' } });
	}
	function toast(msg, tone) { if (window.SIMS && SIMS.toast) { SIMS.toast(msg, tone || 'success'); } }
	function config() {
		var el = document.getElementById('lrn-config');
		return el ? JSON.parse(el.textContent) : {};
	}

	document.addEventListener('alpine:init', function () {
		Alpine.data('learnEditor', function () {
			return {
				cfg: config(), mode: 'split', viewer: 'member', dirty: false, saving: false, dragging: false,
				title: '', summary: '', slug: '', savedLabel: '', conflictMessage: '', uploadStatus: '',
				ac: { open: false, items: [], index: 0, typed: '', hint: '', start: 0, timer: null },
				alt: { open: false, text: '', id: null },
				autosaveTimer: null,

				init: function () {
					this.title = this.cfg.title || '';
					this.summary = this.cfg.summary || '';
					this.slug = this.cfg.slug || '';
					this.savedLabel = this.cfg.savedLabel || '';
					var saved = null;
					try { saved = localStorage.getItem('sims-learn-mode'); } catch (e) { /* private mode */ }
					this.mode = saved || (window.innerWidth >= 1280 ? 'split' : 'write');
					this.initDocLinks();
					window.addEventListener('beforeunload', this.beforeUnload.bind(this));
				},
				initDocLinks: function () {
					var self = this;
					this.$root.addEventListener('click', function (e) {
						var line = e.target.closest('[data-goto-line]');
						var heading = e.target.closest('[data-goto-heading]');
						if (line) { e.preventDefault(); self.gotoLine(parseInt(line.getAttribute('data-goto-line'), 10)); }
						if (heading) { e.preventDefault(); self.gotoHeading(heading.getAttribute('data-goto-heading')); }
					});
				},
				beforeUnload: function (e) {
					if (this.dirty && !this.leaving) { e.preventDefault(); e.returnValue = ''; }
				},
				setMode: function (mode) {
					this.mode = mode;
					try { localStorage.setItem('sims-learn-mode', mode); } catch (e) { /* ignore */ }
					if (mode !== 'write') { document.body.dispatchEvent(new Event('lrn-refresh')); }
				},
				previewAs: function (who) {
					this.viewer = who;
					this.$refs.previewAs.value = who;
					document.body.dispatchEvent(new Event('lrn-refresh'));
				},
				confirmOr: function (e, message) {
					if (!window.confirm(message)) { e.preventDefault(); } else { this.leaving = true; }
				},

				/* ---- inserting text ---- */
				insert: function (key) {
					var snip = SNIPPETS[key];
					if (!snip) { return; }
					var ta = this.$refs.body, s = ta.selectionStart, e = ta.selectionEnd;
					var sel = ta.value.slice(s, e) || snip[1];
					var pre = snip[0];
					if (pre.charAt(0) === '\n' && (s === 0 || ta.value.charAt(s - 1) === '\n')) { pre = pre.slice(1); }
					ta.focus();
					ta.setRangeText(pre + sel + snip[2], s, e, 'end');
					ta.setSelectionRange(s + pre.length, s + pre.length + sel.length);
					this.changed();
					if (key === 'ref') { this.checkAc(); }
				},
				replaceRange: function (start, end, text) {
					var ta = this.$refs.body;
					ta.focus();
					ta.setRangeText(text, start, end, 'end');
					this.changed();
				},
				changed: function () {
					this.dirty = true;
					this.$refs.body.dispatchEvent(new Event('input', { bubbles: true }));
				},
				toolbarClick: function (e) {
					var btn = e.target.closest('[data-ins]');
					if (!btn) { return; }
					var key = btn.getAttribute('data-ins');
					if (key === 'image') { this.$refs.imageInput.click(); return; }
					if (key === 'file') { this.$refs.fileInput.click(); return; }
					this.insert(key);
				},
				toolbarKeys: function (e) {
					if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') { return; }
					var bar = e.currentTarget;
					var btns = Array.prototype.slice.call(bar.querySelectorAll(':scope > .lrn-tb__btn, :scope > .lrn-tb__menu > .lrn-tb__btn'));
					var i = btns.indexOf(document.activeElement);
					if (i < 0) { return; }
					e.preventDefault();
					var rtl = getComputedStyle(bar).direction === 'rtl';
					var step = (e.key === 'ArrowRight') !== rtl ? 1 : -1;
					var next = btns[(i + step + btns.length) % btns.length];
					btns.forEach(function (b) { b.setAttribute('tabindex', b === next ? '0' : '-1'); });
					next.focus();
				},

				/* ---- keys in the textarea ---- */
				bodyKeys: function (e) {
					if (this.ac.open && this.acKeys(e)) { return; }
					var mod = e.ctrlKey || e.metaKey;
					var k = e.key.toLowerCase();
					if (mod && !e.shiftKey && !e.altKey && (k === 'b' || k === 'i' || k === 'e')) {
						e.preventDefault();
						this.insert({ b: 'bold', i: 'italic', e: 'code' }[k]);
					} else if (mod && e.shiftKey && (k === 'k' || e.code === 'Digit7' || e.code === 'Digit8')) {
						e.preventDefault();
						this.insert(k === 'k' ? 'link' : (e.code === 'Digit7' ? 'ol' : 'ul'));
					} else if (e.key === 'Enter' && !mod && !e.shiftKey) {
						this.continueList(e);
					} else if (e.key === 'Tab' && !mod && this.inList()) {
						e.preventDefault();
						this.indent(e.shiftKey);
					} else if (e.key === 'Escape') {
						this.closeAc();
					}
				},
				globalKeys: function (e) {
					if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === 's') {
						e.preventDefault();
						this.save();
					}
				},
				currentLine: function () {
					var ta = this.$refs.body, pos = ta.selectionStart;
					var start = ta.value.lastIndexOf('\n', pos - 1) + 1;
					var end = ta.value.indexOf('\n', pos);
					return { start: start, end: end < 0 ? ta.value.length : end, text: ta.value.slice(start, end < 0 ? undefined : end) };
				},
				inList: function () { return LIST_RE.test(this.currentLine().text); },
				continueList: function (e) {
					var ta = this.$refs.body;
					if (ta.selectionStart !== ta.selectionEnd) { return; }
					var line = this.currentLine(), m = line.text.match(LIST_RE);
					if (!m || ta.selectionStart < line.start + m[0].length) { return; }
					e.preventDefault();
					if (line.text.trim() === m[0].trim()) { this.replaceRange(line.start, line.end, ''); return; }
					var marker = /\d/.test(m[2]) ? (parseInt(m[2], 10) + 1) + m[2].slice(-1) : m[2];
					var task = m[3] ? ' [ ]' : '';
					this.replaceRange(ta.selectionStart, ta.selectionStart, '\n' + m[1] + marker + task + ' ');
				},
				indent: function (outdent) {
					var ta = this.$refs.body, line = this.currentLine(), caret = ta.selectionStart;
					if (outdent) {
						var cut = line.text.match(/^ {1,3}/);
						if (!cut) { return; }
						this.replaceRange(line.start, line.start + cut[0].length, '');
						ta.setSelectionRange(caret - cut[0].length, caret - cut[0].length);
					} else {
						this.replaceRange(line.start, line.start, '   ');
						ta.setSelectionRange(caret + 3, caret + 3);
					}
				},
				gotoLine: function (n) {
					var ta = this.$refs.body, lines = ta.value.split('\n'), pos = 0;
					for (var i = 0; i < n - 1 && i < lines.length; i++) { pos += lines[i].length + 1; }
					if (this.mode === 'preview') { this.setMode('split'); }
					ta.focus();
					ta.setSelectionRange(pos, pos + (lines[n - 1] || '').length);
					var lh = parseFloat(getComputedStyle(ta).lineHeight) || 24;
					ta.scrollTop = Math.max(0, (n - 3) * lh);
				},
				gotoHeading: function (text) {
					var lines = this.$refs.body.value.split('\n');
					for (var i = 0; i < lines.length; i++) {
						var m = lines[i].match(/^\s{0,3}#{1,6}\s+(.*?)\s*#*$/);
						if (m && m[1].replace(/[*_`]/g, '').trim() === text.trim()) { this.gotoLine(i + 1); return; }
					}
				},

				/* ---- saving ---- */
				submit: function (e) {
					var submitter = e.submitter;
					if (submitter && submitter.hasAttribute('formaction')) { this.leaving = true; return; }
					e.preventDefault();
					this.save();
				},
				save: function () {
					if (this.saving) { return; }
					var self = this, form = this.$root.querySelector('#lrn-form');
					this.saving = true;
					post(this.cfg.saveUrl, new FormData(form)).then(function (r) {
						return r.json().then(function (data) { return { status: r.status, data: data }; });
					}).then(function (res) { self.saved(res.status, res.data); })
						.catch(function () { toast('Not saved: no connection. Your text is kept here.', 'danger'); })
						.then(function () { self.saving = false; });
				},
				saved: function (status, data) {
					if (status === 409) { this.conflictMessage = data.message; toast('Not saved: someone else saved first.', 'danger'); return; }
					if (!data.ok) { toast(data.message || 'Not saved.', 'danger'); return; }
					this.$refs.base.value = data.revision_id;
					this.dirty = false;
					this.conflictMessage = '';
					this.savedLabel = 'Revision ' + data.number + ' · saved ' + data.saved_at;
					var count = this.$root.querySelector('[data-revision-count]');
					if (count) { count.textContent = data.revision_count; }
					this.clearLocal();
					toast(data.message, 'success');
				},
				bodyInput: function () {
					this.dirty = true;
					this.checkAc();
					clearTimeout(this.autosaveTimer);
					this.autosaveTimer = setTimeout(this.autosave.bind(this), 3000);
				},
				localKey: function () { return 'sims-learn-draft-' + this.cfg.articleId; },
				clearLocal: function () { try { localStorage.removeItem(this.localKey()); } catch (e) { /* ignore */ } },
				autosave: function () {
					if (!this.dirty || this.saving) { return; }
					var self = this, fields = this.$root.querySelector('#lrn-form').elements, data = new FormData();
					['title', 'summary', 'body_markdown', 'base_revision_id'].forEach(function (k) { data.append(k, fields.namedItem(k).value); });
					try { localStorage.setItem(this.localKey(), JSON.stringify({ body: this.$refs.body.value, at: Date.now() })); } catch (e) { /* full */ }
					post(this.cfg.autosaveUrl, data).then(function (r) { return r.json(); }).then(function (d) {
						if (d.ok) { self.savedLabel = 'Draft kept ' + d.saved_at + ' · not saved as a revision yet'; }
					}).catch(function () { self.savedLabel = 'Offline: your text is kept in this browser'; });
				},

				/* ---- uploads ---- */
				drop: function (e) {
					this.dragging = false;
					if (e.dataTransfer && e.dataTransfer.files.length) { this.uploadFiles(e.dataTransfer.files); }
				},
				uploadFiles: function (files) {
					for (var i = 0; i < files.length && i < 10; i++) { this.upload(files[i]); }
				},
				upload: function (file) {
					var self = this, data = new FormData(), xhr = new XMLHttpRequest();
					data.append('file', file);
					data.append('article_id', this.cfg.articleId);
					xhr.open('POST', this.cfg.uploadUrl);
					xhr.setRequestHeader('X-CSRFToken', csrf());
					xhr.setRequestHeader('X-Requested-With', 'fetch');
					xhr.upload.onprogress = function (ev) {
						if (ev.lengthComputable) { self.uploadStatus = 'Uploading ' + file.name + '… ' + Math.round(ev.loaded / ev.total * 100) + '%'; }
					};
					xhr.onload = function () { self.uploaded(xhr); };
					xhr.onerror = function () { self.uploadStatus = ''; toast('Upload failed: no connection.', 'danger'); };
					this.uploadStatus = 'Uploading ' + file.name + '…';
					xhr.send(data);
				},
				uploaded: function (xhr) {
					var data = {};
					try { data = JSON.parse(xhr.responseText); } catch (e) { data = { message: 'Upload failed.' }; }
					this.uploadStatus = '';
					if (xhr.status !== 200 || !data.ok) { toast(data.message || 'Upload failed.', 'danger'); return; }
					var ta = this.$refs.body, s = ta.selectionStart;
					var before = s > 0 && ta.value.charAt(s - 1) !== '\n' ? '\n\n' : '';
					this.replaceRange(s, ta.selectionEnd, before + data.markdown + '\n');
					this.uploadStatus = 'Uploaded ' + data.filename + ' (' + data.size + ')';
					if (data.kind === 'image' && /^!\[\]/.test(data.markdown)) { this.askAlt(data.id); }
				},
				askAlt: function (id) {
					this.alt = { open: true, text: '', id: id };
					var self = this;
					this.$nextTick(function () { self.$refs.altInput.focus(); });
				},
				applyAlt: function () {
					var ta = this.$refs.body, text = this.alt.text.replace(/[[\]\n]/g, ' ').trim();
					var needle = '![](learn-media:' + this.alt.id + ')';
					var at = ta.value.indexOf(needle);
					if (text && at >= 0) { this.replaceRange(at, at + needle.length, '![' + text + '](learn-media:' + this.alt.id + ')'); }
					this.alt.open = false;
					ta.focus();
				},
				skipAlt: function () {
					this.alt.open = false;
					this.$refs.body.focus();
				},

				/* ---- paste: images upload; rich text becomes Markdown on the server ---- */
				paste: function (e) {
					var cd = e.clipboardData;
					if (!cd) { return; }
					var files = Array.prototype.filter.call(cd.files || [], function (f) { return /^image\//.test(f.type); });
					if (files.length) { e.preventDefault(); this.uploadFiles(files); return; }
					var html = cd.getData('text/html');
					if (!html || !this.looksRich(html)) { return; }
					e.preventDefault();
					this.convertPaste(html, cd.getData('text/plain'));
				},
				looksRich: function (html) {
					return /docs-internal-guid|urn:schemas-microsoft-com|mso-|<(h[1-6]|ul|ol|table|strong|b|em|i|a)[\s>]/i.test(html);
				},
				convertPaste: function (html, plain) {
					var self = this, ta = this.$refs.body, s = ta.selectionStart, e = ta.selectionEnd, data = new FormData();
					data.append('html', html);
					this.uploadStatus = 'Converting the pasted text…';
					post(this.cfg.pasteUrl, data).then(function (r) { return r.json(); }).then(function (d) {
						self.uploadStatus = '';
						self.replaceRange(s, e, d.ok && d.markdown ? d.markdown : plain);
						if (d.ok) { self.uploadStatus = 'Pasted as Markdown: check the preview'; }
					}).catch(function () { self.uploadStatus = ''; self.replaceRange(s, e, plain); });
				},

				/* ---- [[ autocomplete ---- */
				checkAc: function () {
					var ta = this.$refs.body, before = ta.value.slice(Math.max(0, ta.selectionStart - 60), ta.selectionStart);
					var m = before.match(REF_RE);
					if (!m) { this.closeAc(); return; }
					var kind = m[1] ? m[1].slice(0, -1) : '';
					this.ac.open = true;
					this.ac.start = ta.selectionStart - m[0].length;
					this.ac.typed = m[0].slice(2);
					clearTimeout(this.ac.timer);
					this.ac.timer = setTimeout(this.fetchRefs.bind(this, kind, m[2]), 200);
				},
				fetchRefs: function (kind, q) {
					var self = this;
					if (!q.trim()) { this.ac.items = []; this.ac.hint = 'Type a name, or start with ' + KINDS.join(':, ') + ':'; return; }
					var url = this.cfg.refsUrl + '?q=' + encodeURIComponent(q) + (KINDS.indexOf(kind) >= 0 ? '&kind=' + kind : '');
					fetch(url, { credentials: 'same-origin', headers: { 'Accept': 'application/json' } })
						.then(function (r) { return r.json(); }).then(function (d) {
							self.ac.items = d.results || [];
							self.ac.index = 0;
							self.ac.hint = 'Nothing found for "' + q + '".';
						}).catch(function () { self.ac.items = []; });
				},
				acKeys: function (e) {
					var n = this.ac.items.length;
					if (e.key === 'Escape') { e.preventDefault(); this.closeAc(true); return true; }
					if (!n) { return false; }
					if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
						e.preventDefault();
						this.ac.index = (this.ac.index + (e.key === 'ArrowDown' ? 1 : n - 1)) % n;
						return true;
					}
					if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); this.pick(this.ac.index); return true; }
					return false;
				},
				pick: function (i) {
					var item = this.ac.items[i], ta = this.$refs.body;
					if (!item) { return; }
					var end = ta.selectionStart;
					if (ta.value.slice(end, end + 2) === ']]') { end += 2; }
					this.closeAc();
					this.replaceRange(this.ac.start, end, '[[' + item.kind + ':' + item.target + ']]');
				},
				closeAc: function (focus) {
					this.ac.open = false;
					this.ac.items = [];
					if (focus) { this.$refs.body.focus(); }
				}
			};
		});

		Alpine.data('lrnTags', function (initial) {
			return {
				tags: initial || [], draft: '',
				add: function () {
					var self = this;
					this.draft.split(',').forEach(function (t) {
						t = t.trim();
						var exists = self.tags.some(function (x) { return x.toLowerCase() === t.toLowerCase(); });
						if (t && !exists && self.tags.length < 8) { self.tags.push(t); }
					});
					this.draft = '';
					this.$dispatch('input');
				},
				remove: function (t) {
					this.tags = this.tags.filter(function (x) { return x !== t; });
					this.$dispatch('input');
				}
			};
		});

		Alpine.data('lrnAuthors', function (ids) {
			return {
				keep: ids || [], added: [], q: '', results: [],
				search: function () {
					var self = this, cfg = config();
					if (this.q.trim().length < 2) { this.results = []; return; }
					fetch(cfg.refsUrl + '?kind=member&q=' + encodeURIComponent(this.q), { credentials: 'same-origin' })
						.then(function (r) { return r.json(); }).then(function (d) { self.results = d.results || []; });
				},
				add: function (p) {
					if (!this.added.some(function (x) { return x.target === p.target; })) { this.added.push(p); }
					this.q = '';
					this.results = [];
					this.$dispatch('input');
				},
				drop: function (id) {
					this.keep = this.keep.filter(function (x) { return x !== id; });
					this.$dispatch('input');
				}
			};
		});
	});
})();
