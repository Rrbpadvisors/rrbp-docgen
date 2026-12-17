/* RRBP DocGen - browser test copy loader.  RRBP Advisors | www.rrbp.in
 *
 * Starts Python (Pyodide) in the page, loads the real app code (docgen/ + web/) from app.zip, and answers
 * every /api/ request of the normal screens by calling web/sandbox.py's dispatch() - no server involved.
 * Test data is kept in this browser (IndexedDB) and survives page reloads and new versions.
 * Loaded before app.js and Alpine, so the fetch override is in place before the screens start.
 */
(function () {
  'use strict';
  const BASE = new URL('./', location.href);
  const PY = new URL('py/', BASE).href;
  const MANIFEST = window.SANDBOX_MANIFEST || { packages: [], wheels: [] };
  const TOKEN_KEY = 'rrbp-docgen-test-session';
  let py = null, dispatchPy = null, sb = null, token = null, idbOk = false;
  try { token = localStorage.getItem(TOKEN_KEY) || null; } catch (e) { /* storage unavailable */ }

  /* ---------------------------------------------------------- loading screen */
  let lastStatus = null;
  function status(text, pct, error) {
    lastStatus = [text, pct, error];
    const box = document.getElementById('sb-loading');
    if (!box) return;
    box.querySelector('.sb-msg').textContent = text;
    if (pct != null) box.querySelector('.sb-bar i').style.width = pct + '%';
    box.classList.toggle('sb-error', !!error);
  }
  let started = false;
  function hideLoading() { started = true; const box = document.getElementById('sb-loading'); if (box) box.remove(); }
  document.addEventListener('DOMContentLoaded', () => { if (started) hideLoading(); else if (lastStatus) status(...lastStatus); });

  /* ---------------------------------------------------------- start Python */
  function syncfs(populate) {
    return new Promise(resolve => {
      try { py.FS.syncfs(populate, err => { if (err) console.warn('test data sync:', err); resolve(); }); }
      catch (e) { console.warn('test data sync:', e); resolve(); }
    });
  }
  let syncTimer = null;
  function persistSoon() {
    if (!idbOk) return;
    clearTimeout(syncTimer);
    syncTimer = setTimeout(() => syncfs(false), 250);
  }

  async function boot() {
    status('Starting Python in your browser (about 20 MB the first time; later visits are quicker)…', 5);
    py = await loadPyodide({ indexURL: PY, stdout: s => console.log('[py]', s), stderr: s => console.warn('[py]', s) });
    status('Opening your test data…', 30);
    py.FS.mkdirTree('/data');
    try { py.FS.mount(py.FS.filesystems.IDBFS, {}, '/data'); idbOk = true; await syncfs(true); }
    catch (e) { console.warn('IndexedDB not available - test data will not be kept', e); }
    status('Loading the Word and database libraries…', 40);
    await py.loadPackage(MANIFEST.packages, { messageCallback: () => { } });
    status('Loading document tools…', 65);
    await py.loadPackage(MANIFEST.wheels.map(w => PY + w), { messageCallback: () => { } });
    status('Loading RRBP DocGen…', 80);
    // always the app code of THIS build: never an older copy the browser kept
    const zip = await (await fetch(new URL('app.zip?v=' + (MANIFEST.build || Date.now()), BASE), { cache: 'no-store' })).arrayBuffer();
    py.unpackArchive(zip, 'zip', { extractDir: '/app' });
    py.runPython("import sys, os; sys.path.insert(0, '/app'); os.environ['GIT_SHA'] = " + JSON.stringify(String(MANIFEST.build || 'browser')));
    sb = py.pyimport('web.sandbox');
    status('Preparing templates and the demo client…', 90);
    sb.init();
    dispatchPy = sb.dispatch;
    await syncfs(false);
    hideLoading();
  }
  const ready = boot().catch(e => {
    console.error(e);
    status('The test copy could not start: ' + (e && e.message ? e.message : e) + ' — reload the page to try again.', 100, true);
    throw e;
  });

  /* ---------------------------------------------------------- /api/ calls */
  async function call(method, url, body) {
    await ready;
    const u = new URL(url, location.href);
    let jsonBody = null, form = null, files = null;
    if (body instanceof FormData) {
      form = {}; files = [];
      for (const [k, v] of body.entries()) {
        if (v instanceof Blob) files.push([k, v.name || 'upload', new Uint8Array(await v.arrayBuffer())]);
        else form[k] = String(v);
      }
    } else if (typeof body === 'string') jsonBody = body;
    const pyForm = form ? py.toPy(form) : null;
    const pyFiles = files ? py.toPy(files) : null;
    let r;
    try { r = await dispatchPy(method, u.pathname, u.search.replace(/^\?/, ''), jsonBody, pyForm, pyFiles, token); }
    finally { pyForm && pyForm.destroy(); pyFiles && pyFiles.destroy(); }
    const res = r.toJs({ dict_converter: Object.fromEntries });
    r.destroy();
    if (res.token !== null && res.token !== undefined) {
      token = res.token || null;
      try { token ? localStorage.setItem(TOKEN_KEY, token) : localStorage.removeItem(TOKEN_KEY); } catch (e) { }
    }
    if (method !== 'GET' || u.pathname.startsWith('/api/backup')) persistSoon();
    return new Response(res.body, { status: res.status, headers: res.headers });
  }

  const realFetch = window.fetch.bind(window);
  window.fetch = function (input, init) {
    const url = input instanceof Request ? input.url : String(input);
    if (url.startsWith('/api/')) return call(((init && init.method) || 'GET').toUpperCase(), url, init && init.body);
    return realFetch(input, init);
  };

  /* ---------------------------------------------------------- downloads and the Word viewer */
  let downloads;
  function downloadsApi() {
    if (downloads === undefined) downloads = (window.claude && window.claude.use) ? window.claude.use('downloads') : Promise.resolve(null);
    return downloads;
  }
  function toast(msg, kind) { try { Alpine.store('app').toast(msg, kind || 'info', 5000); } catch (e) { console.log(msg); } }

  async function saveFile(blob, name) {
    const d = await downloadsApi();
    if (!d) {  // an ordinary web page (e.g. GitHub Pages): a normal browser download
      const url = URL.createObjectURL(blob), a = document.createElement('a');
      a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
      return;
    }
    try { await d.save({ filename: name, data: blob }); }
    catch (e) {
      if (e && e.code === 'declined') return;
      toast('The file could not be saved: ' + ((e && e.message) || e), 'error');
    }
  }
  window.docgenSaveBlob = saveFile;

  function filenameOf(res, fallback) {
    const cd = res.headers.get('content-disposition') || '';
    const m = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
    return m ? decodeURIComponent(m[1]) : fallback;
  }

  async function showDocx(blob, name, isPreview) {
    const wrap = document.createElement('div');
    wrap.className = 'backdrop sb-viewer';
    wrap.innerHTML = '<div class="modal wide"><div class="modal-head"><h2></h2>' +
      '<button class="primary sb-save" type="button">Download Word file</button>' +
      '<button class="x" type="button" aria-label="Close">×</button></div>' +
      '<div class="sb-doc"><div class="empty"><span class="spinner dark"></span></div></div></div>';
    wrap.querySelector('h2').textContent = isPreview ? 'Preview (not saved)' : name;
    const close = () => wrap.remove();
    wrap.querySelector('.x').onclick = close;
    wrap.addEventListener('click', e => { if (e.target === wrap) close(); });
    document.addEventListener('keydown', function esc(e) { if (e.key === 'Escape') { close(); document.removeEventListener('keydown', esc); } });
    wrap.querySelector('.sb-save').onclick = () => saveFile(blob, name);
    document.body.appendChild(wrap);
    const target = wrap.querySelector('.sb-doc');
    try {
      target.innerHTML = '';
      await docx.renderAsync(blob, target, null, { className: 'docx', inWrapper: true, ignoreWidth: false,
        breakPages: true, renderHeaders: true, renderFooters: true });
    } catch (e) {
      target.innerHTML = '<div class="err"></div>';
      target.firstChild.textContent = 'Could not show this document here (' + e.message + '). Use Download Word file.';
    }
  }
  window.docgenShowDocx = showDocx;

  // links to /api/... (Word, PDF, template downloads, backups) are answered by the test copy too
  document.addEventListener('click', async ev => {
    const a = ev.target.closest && ev.target.closest('a[href^="/api/"]');
    if (!a) return;
    ev.preventDefault();
    try {
      const res = await call('GET', a.getAttribute('href'));
      if (!res.ok) { let m = res.statusText; try { m = (await res.json()).detail; } catch (e) { } toast(m, 'error'); return; }
      const blob = await res.blob();
      const name = filenameOf(res, 'download');
      if ((res.headers.get('content-type') || '').includes('wordprocessingml') || /\.docx$/i.test(name)) showDocx(blob, name, false);
      else saveFile(blob, name);
    } catch (e) { toast(e.message || String(e), 'error'); }
  }, true);

  // the logo (and any other <img src="/api/...">) comes from the test copy
  const imgCache = new Map();
  async function fixImg(img) {
    const src = img.getAttribute('src');
    if (!src || !src.startsWith('/api/')) return;
    const key = src.replace(/\?.*$/, '') + (src.includes('v=') ? src : '');
    img.removeAttribute('src');
    try {
      let url = imgCache.get(key);
      if (!url) { const res = await call('GET', src); url = URL.createObjectURL(await res.blob()); imgCache.set(key, url); }
      img.src = url;
    } catch (e) { img.dispatchEvent(new Event('error')); }
  }
  new MutationObserver(muts => {
    for (const m of muts) {
      if (m.type === 'attributes' && m.target.tagName === 'IMG') fixImg(m.target);
      for (const n of m.addedNodes || []) {
        if (n.nodeType !== 1) continue;
        if (n.tagName === 'IMG') fixImg(n);
        n.querySelectorAll && n.querySelectorAll('img[src^="/api/"]').forEach(fixImg);
      }
    }
  }).observe(document.documentElement, { subtree: true, childList: true, attributes: true, attributeFilter: ['src'] });

  // "Reset test data" on the orange banner
  window.sandboxReset = async function () {
    const ok = await uiConfirm('Delete all test clients, templates, documents and history in this browser, and start again with the demo data?', 'Reset');
    if (!ok) return;
    await ready;
    sb.reset();
    await syncfs(false);
    try { localStorage.removeItem(TOKEN_KEY); } catch (e) { }
    location.reload();
  };
})();
