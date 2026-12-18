/* RRBP DocGen web - front-end logic (Alpine.js).  RRBP Advisors | www.rrbp.in */
'use strict';

/* ------------------------------------------------------------------ helpers */
async function api(method, url, body, opts = {}) {
  const init = { method, headers: { 'X-DocGen': '1' }, credentials: 'same-origin' };
  if (body instanceof FormData) init.body = body;
  else if (body !== undefined) { init.headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(body); }
  const r = await fetch(url, init);
  if (r.status === 401 && !opts.auth) {
    const s = Alpine.store('app'); if (s.user) { s.user = null; s.toast('Your session has ended. Please sign in again.', 'error'); }
    throw new Error('Please sign in.');
  }
  if (!r.ok) {
    let msg = r.statusText || ('Error ' + r.status);
    try { const j = await r.json(); msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail); } catch (e) { }
    throw new Error(msg);
  }
  if (opts.blob) return r.blob();
  const ct = r.headers.get('content-type') || '';
  return ct.includes('json') ? r.json() : r.text();
}
const GET = (u, o) => api('GET', u, undefined, o);
const POST = (u, b, o) => api('POST', u, b === undefined ? {} : b, o);
const PUT = (u, b) => api('PUT', u, b);
const DEL = (u) => api('DELETE', u);
const qs = (o) => new URLSearchParams(Object.entries(o).filter(([, v]) => v !== '' && v != null)).toString();
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const dlUrl = (path, inline) => '/api/download?' + qs({ path, inline: inline ? 1 : '' });
/* In-page confirm / prompt (native dialogs are blocked inside some embedded viewers). */
function uiConfirm(text, okLabel = 'OK') { return Alpine.store('app').dialogOpen({ text, okLabel, input: false }); }
function uiPrompt(text, okLabel = 'OK') { return Alpine.store('app').dialogOpen({ text, okLabel, input: true }); }
function saveBlob(blob, name) {
  if (window.docgenSaveBlob) return window.docgenSaveBlob(blob, name);
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name;
  document.body.appendChild(a); a.click(); setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 2000);
}
function fmtDate(s) {
  if (!s) return '';
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s); return m ? `${m[3]}/${m[2]}/${m[1]}` + (s.length > 10 ? ' ' + s.slice(11, 16) : '') : s;
}
function debounce(fn, ms) { let t; return function (...a) { clearTimeout(t); t = setTimeout(() => fn.apply(this, a), ms); }; }
const isLong = (k) => /address|office|notes/.test(k);
const isDate = (k) => /date|dob/.test(k);

/* ------------------------------------------------------------------ global store */
document.addEventListener('alpine:init', () => {
  Alpine.store('app', {
    ready: false, user: null, needsSetup: false, meta: null, info: {},
    page: null, params: {}, toasts: [], menuOpen: false, noLogo: false,
    dialog: { open: false, text: '', input: false, value: '', okLabel: 'OK', resolve: null },
    dialogOpen(opts) {
      return new Promise(resolve => { this.dialog = { open: true, value: '', resolve, ...opts }; });
    },
    dialogClose(ok) {
      const d = this.dialog; this.dialog = { ...d, open: false };
      if (d.resolve) d.resolve(d.input ? (ok ? d.value : null) : ok);
    },
    get isAdmin() { return this.user && this.user.role === 'admin'; },
    toast(msg, kind = 'info', ms = 3500) {
      const t = { id: Math.random(), msg, kind }; this.toasts.push(t);
      setTimeout(() => { this.toasts = this.toasts.filter(x => x.id !== t.id); }, ms);
    },
    fail(e) { this.toast(e.message || String(e), 'error', 7000); },
    go(page, params = {}) { location.hash = '#/' + page + (Object.keys(params).length ? '?' + qs(params) : ''); },
    route() {
      const h = location.hash.replace(/^#\/?/, '');
      const [p, q] = h.split('?');
      const page = p || 'dashboard';
      const params = Object.fromEntries(new URLSearchParams(q || ''));
      this.menuOpen = false;
      this.page = null;  // force the page to re-initialise
      setTimeout(() => { this.params = params; this.page = page; window.scrollTo(0, 0); }, 0);
    },
    async loadMeta() { this.meta = await GET('/api/meta'); },
    async logout() { await POST('/api/logout'); this.user = null; this.toasts = []; location.hash = ''; },
  });
});

function shell() {
  return {
    async boot() {
      const s = Alpine.store('app');
      window.addEventListener('hashchange', () => s.route());
      try {
        const r = await GET('/api/session', { auth: true });
        s.user = r.user; s.needsSetup = r.needs_setup; s.info = r.app;
        if (r.app.env && r.app.env !== 'live') document.title = 'RRBP DocGen (' + r.app.env.toUpperCase() + ')';
        if (s.user) await s.loadMeta();
      } catch (e) { s.fail(e); }
      s.ready = true; s.route();
    },
  };
}

/* ------------------------------------------------------------------ sign in / setup */
function authPage() {
  return {
    username: '', password: '', password2: '', full_name: '', email: '', code: '', busy: false, error: '',
    async submit() {
      const s = Alpine.store('app'); this.error = ''; this.busy = true;
      try {
        let r;
        if (s.needsSetup) {
          if (this.password !== this.password2) throw new Error('The two passwords do not match.');
          r = await POST('/api/setup', { code: this.code, username: this.username, full_name: this.full_name,
            email: this.email, password: this.password }, { auth: true });
          s.needsSetup = false;
        } else {
          r = await POST('/api/login', { username: this.username, password: this.password }, { auth: true });
        }
        s.user = r.user; await s.loadMeta(); s.route();
      } catch (e) { this.error = e.message; }
      this.busy = false;
    },
  };
}

function accountModal() {
  return {
    open: false, old: '', nw: '', nw2: '', busy: false,
    show() { this.open = true; this.old = this.nw = this.nw2 = ''; },
    async save() {
      if (this.nw !== this.nw2) return Alpine.store('app').toast('The new passwords do not match.', 'error');
      this.busy = true;
      try {
        const r = await POST('/api/me/password', { old: this.old, new: this.nw });
        Alpine.store('app').toast(r.message, 'success'); this.open = false; Alpine.store('app').user = null;
      } catch (e) { Alpine.store('app').fail(e); }
      this.busy = false;
    },
  };
}

/* ------------------------------------------------------------------ dashboard */
function dashboardPage() {
  return {
    d: null,
    async init() { try { this.d = await GET('/api/dashboard'); } catch (e) { Alpine.store('app').fail(e); } },
    fmtDate,
  };
}

/* ------------------------------------------------------------------ generate */
function generatePage() {
  return {
    mode: 'single', tsearch: '', templates: [], templateId: null, packs: [], packId: null,
    entities: [], entityId: '', meetings: [], meetingId: '', people: [], signatoryId: '',
    directorIds: [], personIds: [], groups: [], lists: [], titles: [], dirCount: 0,
    values: {}, dirty: [], previewText: '', previewBusy: false, pdfUrl: null, pdfBusy: false,
    options: { layout: 'letterhead', docx: true, pdf: true, pdfa: false, draft: false, page_numbers: false },
    saveBack: false, busy: false, result: null, error: '', loading: true,
    async init() {
      const s = Alpine.store('app'), p = s.params;
      try {
        const [t, pk, en] = await Promise.all([GET('/api/templates?status=Approved'), GET('/api/packs'),
          GET('/api/entities')]);
        this.templates = t.templates; this.packs = pk.packs; this.entities = en.entities;
        if (p.pack) { const k = this.packs.find(x => x.name === p.pack || String(x.id) === p.pack); if (k) { this.mode = 'pack'; this.packId = k.id; } }
        this.templateId = p.template ? Number(p.template) : (this.templates[0] || {}).id || null;
        this.entityId = p.entity ? Number(p.entity) : ((this.entities[0] || {}).id || '');
        let preset = null;
        if (p.regen) {
          const h = await GET('/api/history/' + p.regen);
          this.templateId = h.template_id; this.entityId = h.entity_id || ''; this.options.layout = h.layout || 'letterhead';
          preset = h.values; this.dirty = Object.keys(preset);
        }
        await this.loadEntity(p.meeting ? Number(p.meeting) : null);
        await this.loadForm(preset);
        this.applyTemplateLayout();
      } catch (e) { s.fail(e); }
      this.loading = false;
      this.$watch('values', debounce(() => this.refreshPreview(), 500));
    },
    get filteredTemplates() {
      const q = this.tsearch.toLowerCase().trim();
      return this.templates.filter(t => !q || (t.title + ' ' + t.category + ' ' + (t.tags || '') + ' ' + (t.law_ref || '')).toLowerCase().includes(q));
    },
    get templateIds() {
      if (this.mode === 'pack') { const p = this.packs.find(x => x.id === this.packId); return p ? p.template_ids : []; }
      return this.templateId ? [this.templateId] : [];
    },
    get packName() { const p = this.packs.find(x => x.id === this.packId); return p ? p.name : ''; },
    get directors() { return this.people.filter(p => p.is_director); },
    get filledCount() { return this.allFields.filter(f => String(this.values[f.key] ?? '').trim()).length; },
    get allFields() { return this.groups.flatMap(g => g.fields); },
    payload(extra = {}) {
      return Object.assign({ mode: this.mode, template_ids: this.templateIds, entity_id: this.entityId || null,
        meeting_id: this.meetingId || null, signatory_link_id: this.signatoryId || null,
        director_ids: this.directorIds, person_link_ids: this.personIds, pack_name: this.packName }, extra);
    },
    async loadEntity(meetingId) {
      this.meetings = []; this.meetingId = ''; this.signatoryId = '';
      if (!this.entityId) { this.people = []; this.directorIds = []; this.personIds = []; return; }
      const d = await GET('/api/entities/' + this.entityId);
      this.meetings = d.meetings;
      this.meetingId = meetingId || ((this.meetings[0] || {}).id || '');
    },
    async loadForm(preset) {
      if (!this.templateIds.length) { this.groups = []; this.previewText = ''; return; }
      const keep = {};
      for (const k of Object.keys(this.values)) if (this.dirty.includes(k) || k.startsWith('custom.')) keep[k] = this.values[k];
      Object.assign(keep, preset || {});
      const f = await POST('/api/generate/form', this.payload());
      const peopleChanged = JSON.stringify(f.people.map(p => p.link_id)) !== JSON.stringify(this.people.map(p => p.link_id));
      this.people = f.people;
      if (peopleChanged) {
        this.directorIds = this.people.filter(p => p.is_director).map(p => p.link_id);
        this.personIds = [...this.directorIds];
      }
      const vals = {};
      for (const g of f.groups) for (const fl of g.fields) vals[fl.key] = (fl.key in keep) ? keep[fl.key] : fl.value;
      this.groups = f.groups; this.lists = f.lists; this.titles = f.titles; this.dirCount = f.directors;
      this.values = vals;
      this.refreshPreview();
    },
    async contextChanged() { try { await this.loadForm(); } catch (e) { Alpine.store('app').fail(e); } },
    async entityChanged() {
      try { this.dirty = this.dirty.filter(k => !/^(entity|meeting|signatory|person)/.test(k)); await this.loadEntity(); await this.loadForm(); }
      catch (e) { Alpine.store('app').fail(e); }
    },
    async templateChanged(id) {
      this.templateId = id; this.result = null; this.applyTemplateLayout();
      try { await this.loadForm(); } catch (e) { Alpine.store('app').fail(e); }
    },
    async setMode(m) { this.mode = m; this.result = null; if (m === 'pack' && !this.packId && this.packs.length) this.packId = this.packs[0].id; await this.contextChanged(); },
    async applyTemplateLayout() {
      if (this.mode !== 'single' || !this.templateId) return;
      try { const d = await GET('/api/templates/' + this.templateId); if (d.template.default_layout) this.options.layout = d.template.default_layout; } catch (e) { }
    },
    meetingLabel(m) { return fmtDate(m.date) + '  ' + (m.number || '') + ' ' + (m.type || ''); },
    toggle(arr, id) { const i = arr.indexOf(id); if (i >= 0) arr.splice(i, 1); else arr.push(id); },
    toggleDirector(id) { this.toggle(this.directorIds, id); this.contextChanged(); },
    edited(k) { if (!this.dirty.includes(k)) this.dirty.push(k); },
    fieldClass(f) {
      const v = String(this.values[f.key] ?? '').trim();
      if (!v) return 'missing';
      return (f.from_master && !this.dirty.includes(f.key)) ? 'master' : '';
    },
    async refreshPreview() {
      if (!this.templateIds.length) return;
      this.previewBusy = true;
      try { this.previewText = (await POST('/api/generate/preview', this.payload({ values: this.values }))).text; }
      catch (e) { this.previewText = '[' + e.message + ']'; }
      this.previewBusy = false;
    },
    get previewHtml() {
      return esc(this.previewText).split('________________').join('<span class="blank">________________</span>');
    },
    async previewPdf() {
      this.pdfBusy = true;
      try {
        const b = await api('POST', '/api/generate/preview-pdf', this.payload({ values: this.values, options: this.options }), { blob: true });
        if (window.docgenShowDocx && b.type.includes('wordprocessingml')) { window.docgenShowDocx(b, 'Preview.docx', true); this.pdfBusy = false; return; }
        if (this.pdfUrl) URL.revokeObjectURL(this.pdfUrl);
        this.pdfUrl = URL.createObjectURL(b);
      } catch (e) { Alpine.store('app').fail(e); }
      this.pdfBusy = false;
    },
    closePdf() { if (this.pdfUrl) URL.revokeObjectURL(this.pdfUrl); this.pdfUrl = null; },
    async generate() {
      const s = Alpine.store('app');
      if (!this.templateIds.length) return s.toast('Choose a template first.', 'error');
      const missing = this.allFields.filter(f => !String(this.values[f.key] ?? '').trim()).map(f => f.label);
      if (missing.length && !await uiConfirm(`${missing.length} field(s) are empty and will print as a blank line:\n\n${missing.slice(0, 12).join('\n')}${missing.length > 12 ? '\n…' : ''}\n\nGenerate anyway?`)) return;
      this.busy = true; this.result = null; this.error = '';
      try {
        this.result = await POST('/api/generate/run', this.payload({ values: this.values, options: this.options,
          save_back: this.saveBack, dirty: this.dirty }));
        s.toast(`Generated ${this.result.results.length} document(s)`, 'success');
        if (this.result.saved_back.length) s.toast('Updated in the master: ' + this.result.saved_back.join(', '));
      } catch (e) { this.error = e.message; }
      this.busy = false;
    },
    get warnings() { return this.result ? [...new Set(this.result.results.flatMap(r => r.warnings.map(w => r.title + ': ' + w)))] : []; },
    async downloadAll() {
      const paths = this.result.results.flatMap(r => [r.docx, r.pdf]).filter(Boolean);
      if (this.result.combined) paths.push(this.result.combined);
      try { saveBlob(await api('POST', '/api/download-zip', { paths, name: this.titles.join(' + ') || 'documents' }, { blob: true }), 'RRBP DocGen documents.zip'); }
      catch (e) { Alpine.store('app').fail(e); }
    },
    dlUrl,
  };
}

/* ------------------------------------------------------------------ library */
function libraryPage() {
  return {
    search: '', status: '', category: '', templates: [], categories: [], total: 0, sel: null, detail: null,
    modal: null, form: {}, file: null, busy: false,
    async init() { await this.load(); const p = Alpine.store('app').params; if (p.select) this.open(Number(p.select)); },
    async load() {
      try {
        const r = await GET('/api/templates?' + qs({ search: this.search, status: this.status, category: this.category }));
        this.templates = r.templates; this.categories = r.categories; this.total = r.total;
      } catch (e) { Alpine.store('app').fail(e); }
    },
    reload: debounce(function () { this.load(); }, 300),
    async open(id, keepTab) {
      if (this.sel !== id && !keepTab) this.tab = 'details';
      this.sel = id;
      try { this.detail = await GET('/api/templates/' + id); } catch (e) { Alpine.store('app').fail(e); }
    },
    async refresh() { await this.load(); if (this.sel) await this.open(this.sel); },
    use() {
      if (this.detail.template.status !== 'Approved') return Alpine.store('app').toast('Only approved templates can be used. A partner needs to approve it first.', 'error');
      Alpine.store('app').go('generate', { template: this.sel });
    },
    async setStatus(st) {
      try { await POST(`/api/templates/${this.sel}/status`, { status: st }); Alpine.store('app').toast(`${this.detail.template.title}: ${st}`, 'success'); this.refresh(); }
      catch (e) { Alpine.store('app').fail(e); }
    },
    async clearFlag() { try { await POST(`/api/templates/${this.sel}/clear-flag`); this.refresh(); } catch (e) { Alpine.store('app').fail(e); } },
    async duplicate() {
      try { const r = await POST(`/api/templates/${this.sel}/duplicate`); await this.load(); this.open(r.id); Alpine.store('app').toast('Copy created as Draft', 'success'); }
      catch (e) { Alpine.store('app').fail(e); }
    },
    async remove() {
      if (!await uiConfirm(`Delete "${this.detail.template.title}" and all its versions? Generated documents are not affected.`)) return;
      try { await DEL('/api/templates/' + this.sel); this.sel = null; this.detail = null; this.load(); } catch (e) { Alpine.store('app').fail(e); }
    },
    async flagLaw() {
      const t = await uiPrompt('Flag every template whose law reference contains:\n(e.g. s.180, SS-1, Companies Act 2013)');
      if (!t) return;
      try { const r = await POST('/api/templates/flag-law', { text: t }); Alpine.store('app').toast(`${r.flagged} template(s) flagged for review.`, 'success'); this.refresh(); }
      catch (e) { Alpine.store('app').fail(e); }
    },
    showEdit() {
      const t = this.detail.template;
      this.form = { title: t.title, category: t.category, doc_type: t.doc_type, tags: t.tags || '', law_ref: t.law_ref || '',
        applies_to: t.applies_to || '', filename_pattern: t.filename_pattern || '', default_layout: t.default_layout };
      this.modal = 'edit';
    },
    async saveEdit() {
      this.busy = true;
      try { await PUT('/api/templates/' + this.sel, this.form); this.modal = null; this.refresh(); } catch (e) { Alpine.store('app').fail(e); }
      this.busy = false;
    },
    showVersion() { this.form = { notes: '' }; this.file = null; this.modal = 'version'; },
    async saveVersion() {
      if (!this.file) return Alpine.store('app').toast('Choose the edited .docx file.', 'error');
      const fd = new FormData(); fd.append('file', this.file); fd.append('notes', this.form.notes || '');
      this.busy = true;
      try { const r = await POST(`/api/templates/${this.sel}/versions`, fd); Alpine.store('app').toast(r.message, 'success'); this.modal = null; this.refresh(); }
      catch (e) { Alpine.store('app').fail(e); }
      this.busy = false;
    },
    showImport() { this.form = { title: '', category: 'Board Meetings', doc_type: 'Resolution', tags: '', law_ref: '', applies_to: 'All companies' }; this.file = null; this.modal = 'import'; },
    async saveImport() {
      if (!this.file) return Alpine.store('app').toast('Choose a .docx template.', 'error');
      const fd = new FormData(); fd.append('file', this.file); fd.append('meta', JSON.stringify(this.form));
      this.busy = true;
      try { const r = await POST('/api/templates/import', fd); this.modal = null; await this.load(); this.open(r.id); Alpine.store('app').toast('Imported as Draft', 'success'); }
      catch (e) { Alpine.store('app').fail(e); }
      this.busy = false;
    },
    fmtDate,
  };
}

/* ------------------------------------------------------------------ studio */
function studioPage() {
  return {
    session: null, name: '', text: '', cands: [], keys: [], view: 'sample', over: false, busy: false, aiBusy: false,
    modal: false, meta: {}, saved: null, fromPdf: false,
    init() { },
    async analyze(file) {
      const fd = new FormData();
      if (file) fd.append('file', file); else fd.append('use_sample', '1');
      this.busy = true; this.saved = null;
      try {
        const r = await POST('/api/studio/analyze', fd);
        Object.assign(this, { session: r.session, name: r.name, text: r.text, cands: r.candidates, keys: r.keys, fromPdf: r.from_pdf, view: 'sample' });
      } catch (e) { Alpine.store('app').fail(e); }
      this.busy = false;
    },
    drop(ev) { this.over = false; const f = ev.dataTransfer.files[0]; if (f) this.analyze(f); },
    expr(c) { return '{{ ' + c.key + (c.filter ? ' | ' + c.filter : '') + ' }}'; },
    get html() {
      if (!this.text) return '';
      const taken = [], spans = [];
      const acc = this.cands.filter(c => c.accepted && c.text).sort((a, b) => b.text.length - a.text.length);
      for (const c of acc) {
        let start = 0;
        while (true) {
          const i = this.text.indexOf(c.text, start); if (i < 0) break;
          const j = i + c.text.length;
          if (!taken.some(([a, b]) => a < j && i < b)) { taken.push([i, j]); spans.push([i, j, c]); }
          start = j;
        }
      }
      spans.sort((a, b) => a[0] - b[0]);
      let out = '', pos = 0;
      for (const [i, j, c] of spans) {
        out += esc(this.text.slice(pos, i));
        const shown = this.view === 'preview' ? this.expr(c) : this.text.slice(i, j);
        out += `<mark class="${c.source}" title="${esc(c.key)}">${esc(shown)}</mark>`;
        pos = j;
      }
      return out + esc(this.text.slice(pos));
    },
    get acceptedCount() { return this.cands.filter(c => c.accepted).length; },
    setAll(v) { this.cands.forEach(c => c.accepted = v); },
    async addSelection() {
      if (this.view !== 'sample') return Alpine.store('app').toast("Switch to 'Highlighted sample' to select text.", 'error');
      const sel = (window.getSelection().toString() || '').trim();
      if (!sel || !this.text.includes(sel)) return Alpine.store('app').toast('Select some words in the sample first (within one paragraph).', 'error');
      const ex = this.cands.find(c => c.text === sel);
      if (ex) { ex.accepted = true; return; }
      const r = await POST('/api/studio/suggest', { text: sel });
      this.cands.push({ text: sel, key: r.key, kind: 'Added by you', source: 'manual', confidence: 1, filter: '',
        count: this.text.split(sel).length - 1, reason: 'Selected manually', accepted: true, case_insensitive: false, linked_to: '' });
    },
    async ai() {
      this.aiBusy = true;
      try {
        const r = await POST('/api/studio/ai', { session: this.session, candidates: this.cands });
        this.cands.push(...r.candidates);
        Alpine.store('app').toast(`AI proposed ${r.candidates.length} more. They are unticked — review and tick the ones you want.`, 'success', 7000);
      } catch (e) { Alpine.store('app').fail(e); }
      this.aiBusy = false;
    },
    showSave() {
      this.meta = { title: this.name, category: /board/i.test(this.text) ? 'Board Meetings' : 'General Correspondence',
        doc_type: /resolved/i.test(this.text) ? 'Resolution' : 'Letter', tags: '', law_ref: '', applies_to: 'All companies', approve: false };
      this.modal = true;
    },
    async save() {
      this.busy = true;
      try {
        const r = await POST('/api/studio/save', { session: this.session, candidates: this.cands, meta: this.meta });
        this.modal = false; this.saved = r;
        Alpine.store('app').toast(`Template saved (${r.status}) with ${r.replacements} replacements.`, 'success');
      } catch (e) { Alpine.store('app').fail(e); }
      this.busy = false;
    },
  };
}

/* ------------------------------------------------------------------ clients */
function clientsPage() {
  return {
    ...mcaMixin(), ...recordsMixin(),
    search: '', entities: [], sel: null, d: null, tab: 'details', form: {}, busy: false,
    modal: null, pform: {}, persons: [], mform: {}, editId: null, lhChoice: '', showCeased: false,
    async init() {
      await this.load();
      const p = Alpine.store('app').params;
      if (p.new) this.newClient();
      else if (p.import) { await this.openImport(Number(p.import)); if (this.mca && this.mca.entity_id) this.open(this.mca.entity_id, true); }
      else if (p.entity) { this.open(Number(p.entity)); if (p.tab) this.showTab(p.tab); }
      else if (this.entities.length) this.open(this.entities[0].id);
    },
    async load() { try { this.entities = (await GET('/api/entities?' + qs({ search: this.search }))).entities; } catch (e) { Alpine.store('app').fail(e); } },
    reload: debounce(function () { this.load(); }, 300),
    blankEntity() { const m = Alpine.store('app').meta; const o = {}; for (const [k] of m.entity_fields.concat(m.mca_fields || [])) o[k] = ''; o.type = 'Private Limited'; return o; },
    newClient() { this.sel = 'new'; this.d = null; this.form = this.blankEntity(); this.tab = 'details'; },
    async open(id) {
      this.sel = id;
      try {
        this.d = await GET('/api/entities/' + id);
        const f = this.blankEntity(); for (const k in f) f[k] = this.d.entity[k] ?? ''; this.form = f;
        this.lhChoice = this.d.entity.letterhead_id || '';
        if (this.tab === 'records') await this.loadRecords();
      } catch (e) { Alpine.store('app').fail(e); }
    },
    showTab(t) { this.tab = t; if (t === 'records') this.loadRecords(); },
    get pendingImports() { return ((this.d && this.d.imports) || []).filter(i => i.status === 'Pending').length; },
    async save() {
      this.busy = true;
      try {
        if (this.sel === 'new') { const r = await POST('/api/entities', this.form); await this.load(); await this.open(r.id); }
        else { await PUT('/api/entities/' + this.sel, this.form); await this.load(); await this.open(this.sel); }
        Alpine.store('app').toast('Saved ' + this.form.name, 'success');
      } catch (e) { Alpine.store('app').fail(e); }
      this.busy = false;
    },
    async remove() {
      if (!await uiConfirm('Delete this client, its people links and meetings? Generated documents are kept.')) return;
      try { await DEL('/api/entities/' + this.sel); this.sel = null; this.d = null; await this.load(); } catch (e) { Alpine.store('app').fail(e); }
    },
    get people() { return (this.d ? this.d.people : []).filter(p => this.showCeased || !p.cessation_date); },
    blankPerson() { const o = {}; for (const [k] of Alpine.store('app').meta.person_fields) o[k] = ''; return o; },
    async showPerson(row) {
      this.persons = (await GET('/api/persons')).persons;
      this.editId = row ? row.link_id : null;
      const person = this.blankPerson(); if (row) for (const k in person) person[k] = row[k] ?? '';
      this.pform = { existing: row ? row.id : '', person, link: { role: row ? row.role : 'Director', designation: row ? row.designation || '' : '',
        appointment_date: row ? row.appointment_date || '' : '', cessation_date: row ? row.cessation_date || '' : '', shareholding: row ? row.shareholding || '' : '' } };
      this.modal = 'person';
    },
    pickPerson() {
      const p = this.persons.find(x => x.id === Number(this.pform.existing));
      const person = this.blankPerson(); if (p) for (const k in person) person[k] = p[k] ?? '';
      this.pform.person = person;
    },
    async savePerson() {
      const din = (this.pform.person.din || '').trim();
      if (din && !/^\d{8}$/.test(din) && !await uiConfirm('A DIN / DPIN is normally 8 digits. Save anyway?')) return;
      const body = { person: { ...this.pform.person, id: this.pform.existing || null }, link: this.pform.link };
      this.busy = true;
      try {
        if (this.editId) await PUT(`/api/entities/${this.sel}/people/${this.editId}`, body);
        else await POST(`/api/entities/${this.sel}/people`, body);
        this.modal = null; await this.open(this.sel);
      } catch (e) { Alpine.store('app').fail(e); }
      this.busy = false;
    },
    async removePerson(row) {
      if (!await uiConfirm(`Remove ${row.name} from this client? (To record a resignation, edit the person and fill the cessation date instead.)`)) return;
      try { await DEL(`/api/entities/${this.sel}/people/${row.link_id}`); await this.open(this.sel); } catch (e) { Alpine.store('app').fail(e); }
    },
    showMeeting(row) {
      this.editId = row ? row.id : null;
      const o = {}; for (const [k] of Alpine.store('app').meta.meeting_fields) o[k] = row ? (row[k] || '') : '';
      if (!row) { o.type = 'Board Meeting'; o.mode = 'In person'; o.venue = 'the Registered Office of the Company'; }
      this.mform = o; this.modal = 'meeting';
    },
    async saveMeeting() {
      this.busy = true;
      try {
        if (this.editId) await PUT('/api/meetings/' + this.editId, this.mform);
        else await POST(`/api/entities/${this.sel}/meetings`, this.mform);
        this.modal = null; await this.open(this.sel);
      } catch (e) { Alpine.store('app').fail(e); }
      this.busy = false;
    },
    async removeMeeting(row) {
      if (!await uiConfirm('Delete this meeting?')) return;
      try { await DEL('/api/meetings/' + row.id); await this.open(this.sel); } catch (e) { Alpine.store('app').fail(e); }
    },
    async uploadLh(ev) {
      const f = ev.target.files[0]; if (!f) return;
      const fd = new FormData(); fd.append('file', f);
      try { await POST(`/api/entities/${this.sel}/letterhead`, fd); await this.open(this.sel); Alpine.store('app').toast('Letterhead saved. Only its header and footer are used.', 'success'); }
      catch (e) { Alpine.store('app').fail(e); }
      ev.target.value = '';
    },
    async saveLh() {
      try { await PUT(`/api/entities/${this.sel}/letterhead`, { letterhead_id: this.lhChoice || null }); Alpine.store('app').toast('Letterhead choice saved', 'success'); }
      catch (e) { Alpine.store('app').fail(e); }
    },
    isLong, isDate, fmtDate,
  };
}

/* ------------------------------------------------------------------ v2.0: drafting assistant */
const SANDBOX = () => (Alpine.store('app').info.env === 'sandbox');
async function viewDocx(url, pdfUrl) {
  try {
    if (window.docgenShowDocx) { const b = await api('GET', url, undefined, { blob: true }); return window.docgenShowDocx(b); }
    window.open(pdfUrl, '_blank', 'noopener');
  } catch (e) { Alpine.store('app').fail(e); }
}
function markBlanks(text) { return esc(text || '').replace(/_{5,}/g, m => '<mark>' + m + '</mark>'); }
function filesFrom(ev) { return Array.from(ev.target.files || []).filter(f => /\.(pdf|docx|txt|png|jpe?g|webp)$/i.test(f.name)); }

function assistantPage() {
  return {
    instruction: '', entityId: '', templateId: '', layout: 'letterhead', files: [], busy: false, step: 0,
    entities: [], templates: [], recent: [], ai: {},
    steps: ['Reading your instruction', 'Finding the client', 'Filing the supporting files', 'Choosing the template',
      'Filling from the client master and records', 'Checking accuracy', 'Saving the draft'],
    examples: [
      'Board resolution for opening a current account with HDFC Bank, GIFT City branch; any two directors to operate',
      'Notice of the Annual General Meeting for FY 2025-26 to be held on 30 September at the registered office',
      'Consent letter of the director for appointment (DIR-2) and declaration under section 164',
      'Covering letter to IFSCA submitting the quarterly compliance report'],
    async init() {
      const s = Alpine.store('app'); this.ai = s.meta.ai || {};
      if (s.params.entity) this.entityId = String(s.params.entity);
      try {
        const [e, t, d] = await Promise.all([GET('/api/entities'), GET('/api/templates?status=Approved'), GET('/api/drafts')]);
        this.entities = e.entities; this.templates = t.templates; this.recent = d.drafts.slice(0, 12);
      } catch (e) { s.fail(e); }
    },
    addFiles(ev) { this.files = this.files.concat(filesFrom(ev)); ev.target.value = ''; },
    async run() {
      const s = Alpine.store('app');
      if (this.instruction.trim().length < 5) { s.toast('Describe the document you need first.', 'error'); return; }
      const fd = new FormData();
      fd.append('instruction', this.instruction); fd.append('entity_id', this.entityId);
      fd.append('template_id', this.templateId); fd.append('layout', this.layout);
      for (const f of this.files) fd.append('files', f, f.name);
      this.busy = true; this.step = 0;
      const timer = setInterval(() => { if (this.step < this.steps.length - 1) this.step++; }, 1400);
      try {
        const r = await POST('/api/assistant/draft', fd);
        if (r.skipped && r.skipped.length) s.toast('Skipped (type not supported): ' + r.skipped.join(', '), 'info', 6000);
        s.go('draft', { id: r.draft_id });
      } catch (e) { s.fail(e); }
      clearInterval(timer); this.busy = false;
    },
    fmtDate,
  };
}

function draftsPage() {
  return {
    rows: [], counts: {}, search: '', status: '', entityId: '', entities: [],
    async init() {
      const p = Alpine.store('app').params; this.status = p.status || ''; this.entityId = p.entity || '';
      try { this.entities = (await GET('/api/entities')).entities; } catch (e) { }
      await this.load();
    },
    async load() {
      try { const r = await GET('/api/drafts?' + qs({ search: this.search, status: this.status, entity_id: this.entityId })); this.rows = r.drafts; this.counts = r.counts; }
      catch (e) { Alpine.store('app').fail(e); }
    },
    reload: debounce(function () { this.load(); }, 300),
    open(r) { Alpine.store('app').go('draft', { id: r.id }); },
    fmtDate,
  };
}

function draftPage() {
  return {
    d: null, id: null, tab: 'fields', values: {}, busy: false, instruction: '', overrides: {}, entities: [],
    meta: { entity_id: '', meeting_id: '', signatory_link_id: '', layout: 'letterhead' }, uploadNote: '',
    async init() {
      this.id = Number(Alpine.store('app').params.id);
      try { this.entities = (await GET('/api/entities')).entities; } catch (e) { }
      await this.load();
    },
    async load() {
      try {
        this.d = await GET('/api/drafts/' + this.id);
        const v = {}; for (const g of this.d.fields) for (const f of g.fields) v[f.key] = f.value; this.values = v;
        this.meta = { entity_id: this.d.entity_id || '', meeting_id: this.d.meeting_id || '', signatory_link_id: this.d.signatory_link_id || '', layout: this.d.layout || 'letterhead' };
        if (!this.d.fields.length && this.tab === 'fields') this.tab = this.d.ai.enabled ? 'ai' : 'upload';
        const ov = {}; for (const i of (this.d.checks || {}).issues || []) if (i.override) ov[i.id] = i.override; this.overrides = ov;
      } catch (e) { Alpine.store('app').fail(e); }
    },
    get locked() { return this.d && this.d.status === 'Approved'; },
    get errors() { return ((this.d && this.d.checks) || {}).issues ? this.d.checks.issues.filter(i => i.severity === 'error') : []; },
    get openErrors() { return this.errors.filter(i => !(this.overrides[i.id] || '').trim()); },
    async act(fn, okMsg) {
      this.busy = true;
      try { const r = await fn(); if (okMsg) Alpine.store('app').toast(typeof okMsg === 'function' ? okMsg(r) : okMsg, 'success', 5000); await this.load(); return r; }
      catch (e) { Alpine.store('app').fail(e); }
      finally { this.busy = false; }
    },
    saveValues() {
      const changed = {}; for (const g of this.d.fields) for (const f of g.fields) if ((this.values[f.key] ?? '') !== (f.value ?? '') && !f.key.startsWith('entity.')) changed[f.key] = this.values[f.key];
      return this.act(() => PUT('/api/drafts/' + this.id, { values: changed, note: 'Fields edited' }), r => `Saved as revision ${r.rev}` + (r.missing.length ? ` - ${r.missing.length} value(s) still missing` : ''));
    },
    saveMeta() { return this.act(() => PUT('/api/drafts/' + this.id, { ...this.meta, note: 'Client / meeting / signatory / layout changed' }), r => `Saved as revision ${r.rev}`); },
    async rename() {
      const t = await uiPrompt('Title of this draft:', 'Rename'); if (!t) return;
      this.act(() => PUT('/api/drafts/' + this.id, { title: t, note: 'Renamed' }));
    },
    revise() {
      if (this.instruction.trim().length < 3) return;
      return this.act(async () => { const r = await POST(`/api/drafts/${this.id}/revise`, { instruction: this.instruction }); this.instruction = ''; return r; }, r => 'Changed: ' + (r.note || 'done') + ` (revision ${r.rev})`);
    },
    upload(ev) {
      const f = ev.target.files[0]; if (!f) return;
      const fd = new FormData(); fd.append('file', f); fd.append('note', this.uploadNote);
      ev.target.value = '';
      return this.act(() => POST(`/api/drafts/${this.id}/upload`, fd), r => `Your edited file is revision ${r.rev}. Run the checks before approval.`);
    },
    verify(ai) { return this.act(() => POST(`/api/drafts/${this.id}/verify`, ai === undefined ? {} : { ai }), r => `Checks done: ${r.errors} error(s), ${r.warnings} warning(s)` + (r.ai_error ? ' (AI check failed: ' + r.ai_error + ')' : '')); },
    setStatus(st) { return this.act(() => POST(`/api/drafts/${this.id}/status`, { status: st }), st === 'In review' ? 'Sent for partner review' : 'Back to draft'); },
    async approve() {
      if (this.openErrors.length) { Alpine.store('app').toast('Fix the errors, or write the reason for accepting each one, then approve.', 'error', 6000); return; }
      if (!await uiConfirm('Approve this draft? The final Word' + (SANDBOX() ? '' : ' and PDF') + ' will be filed in the client\'s folder and in History, and the draft will be locked.', 'Approve')) return;
      this.act(() => POST(`/api/drafts/${this.id}/approve`, { overrides: this.overrides }), 'Approved - ready to print.');
    },
    reopen() { return this.act(() => POST(`/api/drafts/${this.id}/reopen`), 'Reopened for changes'); },
    restore(rev) { return this.act(() => POST(`/api/drafts/${this.id}/restore`, { rev }), r => `Revision ${rev} restored as revision ${r.rev}`); },
    async remove() {
      if (!await uiConfirm('Delete this draft and all its revisions?', 'Delete')) return;
      try { await DEL('/api/drafts/' + this.id); Alpine.store('app').go('drafts'); } catch (e) { Alpine.store('app').fail(e); }
    },
    view(rev) { viewDocx(`/api/drafts/${this.id}/file?` + qs({ rev: rev || '', inline: 1 }), `/api/drafts/${this.id}/file?` + qs({ kind: 'pdf', rev: rev || '', inline: 1 })); },
    fileUrl(kind, rev) { return `/api/drafts/${this.id}/file?` + qs({ kind, rev: rev || '' }); },
    get sandbox() { return SANDBOX(); },
    markBlanks, fmtDate,
  };
}

/* MCA master-data review (used from the Clients page) */
function mcaMixin() {
  return {
    mca: null, mcaAccept: {}, mcaEdits: {}, mcaBusy: false,
    async uploadMca(ev, entityId) {
      const f = ev.target.files[0]; ev.target.value = ''; if (!f) return;
      const fd = new FormData(); fd.append('file', f); if (entityId) fd.append('entity_id', entityId);
      this.mcaBusy = true;
      try {
        const r = await POST('/api/mca/upload', fd);
        if (!r.changes.length) { Alpine.store('app').toast('The client master already matches this MCA data - nothing to change.', 'success', 6000); if (r.entity_id) this.open(r.entity_id); }
        else await this.openImport(r.import_id);
      } catch (e) { Alpine.store('app').fail(e); }
      this.mcaBusy = false;
    },
    async openImport(id) {
      try {
        this.mca = await GET('/api/mca/imports/' + id);
        this.mcaAccept = {}; this.mcaEdits = {};
        for (const c of this.mca.changes) { this.mcaAccept[c.id] = !!c.accept; if (c.kind === 'field') this.mcaEdits[c.id] = c.new; }
        this.modal = 'mca';
      } catch (e) { Alpine.store('app').fail(e); }
    },
    async approveMca() {
      const accept = Object.keys(this.mcaAccept).filter(k => this.mcaAccept[k]).map(Number);
      const edits = {}; for (const c of this.mca.changes) if (c.kind === 'field' && this.mcaEdits[c.id] !== c.new) edits[c.id] = this.mcaEdits[c.id];
      this.mcaBusy = true;
      try {
        const r = await POST(`/api/mca/imports/${this.mca.id}/approve`, { accept, edits });
        this.modal = null; Alpine.store('app').toast(`${accept.length} change(s) saved to the client master`, 'success');
        await this.load(); await this.open(r.entity_id);
      } catch (e) { Alpine.store('app').fail(e); }
      this.mcaBusy = false;
    },
    async rejectMca() {
      const note = await uiPrompt('Reason for rejecting this upload (optional):', 'Reject'); if (note === null) return;
      try { await POST(`/api/mca/imports/${this.mca.id}/reject`, { note }); this.modal = null; if (this.sel && this.sel !== 'new') this.open(this.sel); }
      catch (e) { Alpine.store('app').fail(e); }
    },
  };
}

/* client records (supporting documents) */
function recordsMixin() {
  return {
    recs: [], recKinds: [], recKind: '', recBusy: false, rec: null,
    async loadRecords() { try { const r = await GET(`/api/entities/${this.sel}/files`); this.recs = r.files; this.recKinds = r.kinds; } catch (e) { Alpine.store('app').fail(e); } },
    async addRecords(ev) {
      const files = filesFrom(ev); const skipped = (ev.target.files || []).length - files.length; ev.target.value = '';
      if (!files.length) { Alpine.store('app').toast('No PDF, Word, text or image files found.', 'error'); return; }
      const fd = new FormData(); for (const f of files) fd.append('files', f, f.name); if (this.recKind) fd.append('kind', this.recKind);
      this.recBusy = true;
      try {
        const r = await POST(`/api/entities/${this.sel}/files`, fd);
        Alpine.store('app').toast(`${r.added.length} file(s) added` + (r.duplicates.length ? `, ${r.duplicates.length} already there` : '') + (skipped + r.skipped.length ? `, ${skipped + r.skipped.length} skipped (type)` : ''), 'success', 6000);
        await this.loadRecords(); await this.open(this.sel, true);
      } catch (e) { Alpine.store('app').fail(e); }
      this.recBusy = false;
    },
    async readAI(f) {
      this.recBusy = true;
      try { const r = await POST(`/api/files/${f.id}/read`, { ai: true }); Alpine.store('app').toast('Read: ' + (r.facts.document_type || r.status), 'success'); await this.loadRecords(); }
      catch (e) { Alpine.store('app').fail(e); }
      this.recBusy = false;
    },
    async setKind(f, kind) { try { await PUT(`/api/files/${f.id}`, { kind }); f.kind = kind; } catch (e) { Alpine.store('app').fail(e); } },
    async delRecord(f) {
      if (!await uiConfirm(`Delete "${f.title}" from this client's records?`, 'Delete')) return;
      try { await DEL('/api/files/' + f.id); await this.loadRecords(); } catch (e) { Alpine.store('app').fail(e); }
    },
    async showRecord(f) { try { this.rec = await GET('/api/files/' + f.id); this.modal = 'rec'; } catch (e) { Alpine.store('app').fail(e); } },
    factsLine(f) {
      const x = f.facts || {}; const bits = [];
      if (x.document_type) bits.push(x.document_type);
      if (x.cin) bits.push('CIN ' + x.cin); if (x.pan) bits.push('PAN ' + x.pan);
      if ((x.people || []).length) bits.push((x.people || []).length + ' person(s)');
      return bits.join(' · ');
    },
  };
}

/* ------------------------------------------------------------------ history */
function historyPage() {
  return {
    tab: 'docs', search: '', rows: [], audit: [], loading: true,
    async init() { await this.load(); this.loading = false; },
    async load() {
      try {
        this.rows = (await GET('/api/history?' + qs({ search: this.search }))).history;
        if (this.tab === 'audit') this.audit = (await GET('/api/audit')).audit;
      } catch (e) { Alpine.store('app').fail(e); }
    },
    reload: debounce(function () { this.load(); }, 300),
    async showAudit() { this.tab = 'audit'; try { this.audit = (await GET('/api/audit')).audit; } catch (e) { Alpine.store('app').fail(e); } },
    async verify(r) {
      try {
        const v = await GET(`/api/history/${r.id}/verify`);
        Alpine.store('app').toast(v.unchanged ? '✓ The file is exactly as issued.' : '⚠ The file has been changed since it was generated.', v.unchanged ? 'success' : 'error', 6000);
      } catch (e) { Alpine.store('app').fail(e); }
    },
    regen(r) { Alpine.store('app').go('generate', { regen: r.id }); },
    fmtDate,
  };
}

/* ------------------------------------------------------------------ settings */
function settingsPage() {
  return {
    s: null, users: [], roles: {}, letterheads: [], packs: [], templates: [], busy: false, logoV: Date.now(),
    modal: null, uform: {}, pform: {}, lhName: '', masters: { category: [], doc_type: [] }, newMaster: { category: '', doc_type: '' },
    usage: null, backups: [], restoreInfo: null, restoreFile: null, mergeForm: {},
    async init() {
      if (!Alpine.store('app').isAdmin) return;
      await this.load();
    },
    async load() {
      try {
        const [s, u, l, p, t] = await Promise.all([GET('/api/settings'), GET('/api/users'), GET('/api/letterheads'),
          GET('/api/packs'), GET('/api/templates?status=Approved')]);
        this.s = Object.assign(s, { ai_key: '' }); this.users = u.users; this.roles = u.roles;
        this.letterheads = l.letterheads; this.packs = p.packs; this.templates = t.templates;
        const [m, u2, b] = await Promise.all([GET('/api/masters'), GET('/api/ai/usage'), GET('/api/backups')]);
        this.masters = m; this.usage = u2; this.backups = b.backups;
      } catch (e) { Alpine.store('app').fail(e); }
    },
    async addMaster(kind) {
      try { await POST('/api/masters/' + kind, { name: this.newMaster[kind] }); this.newMaster[kind] = ''; await this.reloadMasters(); }
      catch (e) { Alpine.store('app').fail(e); }
    },
    async reloadMasters() { this.masters = await GET('/api/masters'); await Alpine.store('app').loadMeta(); },
    async renameMaster(m) {
      const n = await uiPrompt(`New name for "${m.name}" (templates using it are updated too):`, 'Rename'); if (!n) return;
      try { await PUT('/api/masters/item/' + m.id, { name: n }); await this.reloadMasters(); } catch (e) { Alpine.store('app').fail(e); }
    },
    showMerge(kind, m) { this.mergeForm = { kind, item: m, into: '' }; this.modal = 'merge'; },
    async doMerge() {
      try { await POST(`/api/masters/item/${this.mergeForm.item.id}/merge`, { into: Number(this.mergeForm.into) }); this.modal = null; await this.reloadMasters(); Alpine.store('app').toast('Merged', 'success'); }
      catch (e) { Alpine.store('app').fail(e); }
    },
    async delMaster(m) {
      if (!await uiConfirm(`Delete "${m.name}"?`, 'Delete')) return;
      try { await DEL('/api/masters/item/' + m.id); await this.reloadMasters(); } catch (e) { Alpine.store('app').fail(e); }
    },
    async checkRestore(ev) {
      const f = ev.target.files[0]; ev.target.value = ''; if (!f) return;
      const fd = new FormData(); fd.append('file', f);
      try { this.restoreInfo = await POST('/api/restore/check', fd); this.restoreFile = f; this.modal = 'restore'; }
      catch (e) { Alpine.store('app').fail(e); }
    },
    async doRestore() {
      const fd = new FormData(); fd.append('file', this.restoreFile);
      this.busy = true;
      try { const r = await POST('/api/restore', fd); this.modal = null; Alpine.store('app').toast(r.message + ' A safety copy of the replaced data was saved: ' + r.safety_backup, 'success', 9000); Alpine.store('app').user = null; }
      catch (e) { Alpine.store('app').fail(e); }
      this.busy = false;
    },
    async restoreServer(b) {
      if (!await uiConfirm(`Restore "${b.name}"?\n\nThis replaces all current clients, drafts, records, templates and history with that backup. A safety copy of today's data is made first.`, 'Restore')) return;
      this.busy = true;
      try { const r = await POST(`/api/backups/${encodeURIComponent(b.name)}/restore`); Alpine.store('app').toast(r.message, 'success', 8000); Alpine.store('app').user = null; }
      catch (e) { Alpine.store('app').fail(e); }
      this.busy = false;
    },
    fmtSize(n) { return n > 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB'; },
    fmtNum(n) { return (n || 0).toLocaleString('en-IN'); },
    async save() {
      this.busy = true;
      try { await PUT('/api/settings', this.s); Alpine.store('app').toast('Settings saved', 'success'); await this.load(); await Alpine.store('app').loadMeta(); }
      catch (e) { Alpine.store('app').fail(e); }
      this.busy = false;
    },
    async upload(url, ev, extra = {}) {
      const f = ev.target.files[0]; if (!f) return;
      const fd = new FormData(); fd.append('file', f); for (const k in extra) fd.append(k, extra[k]);
      try { const r = await POST(url, fd); await this.load(); this.logoV = Date.now(); Alpine.store('app').toast(r.message || 'Uploaded', 'success'); return r; }
      catch (e) { Alpine.store('app').fail(e); }
      finally { ev.target.value = ''; }
    },
    async restore(ev) {
      if (!await uiConfirm('Restore replaces the current clients, templates, letterheads and history with the backup. Continue?')) { ev.target.value = ''; return; }
      const r = await this.upload('/api/restore', ev);
      if (r) { Alpine.store('app').user = null; }
    },
    async rebuildLh() { try { await POST('/api/settings/rebuild-letterhead'); Alpine.store('app').toast('RRBP letterhead rebuilt with the current logo.', 'success'); } catch (e) { Alpine.store('app').fail(e); } },
    async defaultLh(l) { try { await POST(`/api/letterheads/${l.id}/default`); this.load(); } catch (e) { Alpine.store('app').fail(e); } },
    async deleteLh(l) { if (!await uiConfirm(`Delete letterhead "${l.name}"?`)) return; try { await DEL('/api/letterheads/' + l.id); this.load(); } catch (e) { Alpine.store('app').fail(e); } },
    async backup() {
      this.busy = true;
      try { const r = await POST('/api/backup'); Alpine.store('app').toast('Backup saved: ' + r.file.split(/[\\/]/).pop(), 'success', 7000); await this.load(); }
      catch (e) { Alpine.store('app').fail(e); }
      this.busy = false;
    },
    showUser(u) {
      this.uform = u ? { id: u.id, username: u.username, full_name: u.full_name || '', email: u.email || '', role: u.role, active: !!u.active, password: '' }
        : { id: null, username: '', full_name: '', email: '', role: 'staff', active: true, password: '' };
      this.modal = 'user';
    },
    async saveUser() {
      this.busy = true;
      try {
        if (this.uform.id) await PUT('/api/users/' + this.uform.id, this.uform);
        else await POST('/api/users', this.uform);
        this.modal = null; await this.load(); Alpine.store('app').toast('User saved', 'success');
      } catch (e) { Alpine.store('app').fail(e); }
      this.busy = false;
    },
    showPack(p) { this.pform = p ? { id: p.id, name: p.name, template_ids: [...p.template_ids] } : { id: null, name: '', template_ids: [] }; this.modal = 'pack'; },
    togglePackT(id) { const a = this.pform.template_ids, i = a.indexOf(id); if (i >= 0) a.splice(i, 1); else a.push(id); },
    async savePack() {
      try { await POST('/api/packs', this.pform); this.modal = null; this.load(); } catch (e) { Alpine.store('app').fail(e); }
    },
    async deletePack(p) { if (!await uiConfirm(`Delete pack "${p.name}"? Templates are not affected.`)) return; try { await DEL('/api/packs/' + p.id); this.load(); } catch (e) { Alpine.store('app').fail(e); } },
    packNames(p) { return p.template_ids.map(id => (this.templates.find(t => t.id === id) || {}).title || '?').join(', '); },
    fmtDate,
  };
}
