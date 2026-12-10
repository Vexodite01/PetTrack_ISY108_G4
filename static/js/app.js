/* =====================================================================
   app.js | PetTrack shared shell
   - Page lifecycle for HTMX navigation (init / destroy, no duplicate listeners)
   - api(): fetch wrapper with CSRF header, JSON errors and session-expiry handling
   - Small helpers shared by the page modules (formatting, escaping, toasts)
   Loaded once from base.html. Page modules register with PetTrack.page(name, def).
   ===================================================================== */
(function () {
  'use strict';
  if (window.PetTrack) return;

  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const MONTHS_FULL = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
  const APP_PAGES = ['/overview', '/products', '/orders', '/inspection', '/defects', '/reports', '/accounts', '/account/profile', '/account/password'];
  const registry = {};
  let current = null;            // { name, def, ctx }

  function readJson(id, root) {
    const el = (root || document).querySelector('#' + id);
    if (!el) return null;
    try { return JSON.parse(el.textContent); } catch (e) { return null; }
  }
  const session = readJson('session-data') || { user: {}, permissions: {}, csrf: '' };

  /* ---------------------------------------------------------------- helpers */
  const fmt = {
    esc: s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])),
    peso: (n, digits = 2) => '₱' + Number(n || 0).toLocaleString('en-PH', { minimumFractionDigits: digits, maximumFractionDigits: 2 }),
    pesoShort: n => '₱' + Number(n || 0).toLocaleString('en-PH', { maximumFractionDigits: 2 }),
    int: n => Number(n || 0).toLocaleString('en-US'),
    plural: (n, word, many) => `${n} ${n === 1 ? word : (many || word + 's')}`,
    parts: iso => { const [y, m, d] = String(iso).slice(0, 10).split('-').map(Number); return { y, m, d }; },
    dateShort: iso => { if (!iso) return '—'; const p = fmt.parts(iso); return `${MONTHS[p.m - 1]} ${p.d}`; },
    dateLong: iso => { if (!iso) return '—'; const p = fmt.parts(iso); return `${MONTHS[p.m - 1]} ${p.d}, ${p.y}`; },
    datePad: iso => { if (!iso) return '—'; const p = fmt.parts(iso); return `${MONTHS[p.m - 1]} ${String(p.d).padStart(2, '0')}, ${p.y}`; },
    dateTime: iso => {
      if (!iso) return '—';
      const p = fmt.parts(iso); const t = String(iso).slice(11, 16).split(':').map(Number);
      const h12 = (t[0] % 12) || 12;
      return `${MONTHS[p.m - 1]} ${p.d}, ${h12}:${String(t[1] || 0).padStart(2, '0')} ${t[0] >= 12 ? 'PM' : 'AM'}`;
    },
    manilaTime: iso => new Intl.DateTimeFormat('en-PH', {
      timeZone: 'Asia/Manila', year: 'numeric', month: 'short', day: 'numeric',
      hour: 'numeric', minute: '2-digit', hour12: true
    }).format(new Date(iso)) + ' (Manila)',
    monthLabel: ym => { const [y, m] = ym.split('-').map(Number); return `${MONTHS_FULL[m - 1]} ${y}`; },
    monthKey: iso => String(iso).slice(0, 7),
    MONTHS, MONTHS_FULL
  };

  function uuid() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, c => {
      const r = (crypto.getRandomValues(new Uint8Array(1))[0] & 15);
      return (c === 'x' ? r : (r & 3) | 8).toString(16);
    });
  }

  function icons(root) { if (window.lucide) window.lucide.createIcons({ root: root || document }); }

  function toast(message, type) {
    const box = document.getElementById('toasts');
    if (!box) return;
    const el = document.createElement('div');
    const color = type === 'error' ? 'bg-danger' : type === 'info' ? 'bg-navy' : 'bg-ink';
    el.className = `pointer-events-auto ${color} text-white text-xs font-medium rounded-xl px-4 py-3 shadow-lg max-w-xs opacity-0 translate-y-2 transition-all duration-200`;
    el.setAttribute('role', type === 'error' ? 'alert' : 'status');
    el.textContent = message;
    box.appendChild(el);
    requestAnimationFrame(() => el.classList.remove('opacity-0', 'translate-y-2'));
    setTimeout(() => { el.classList.add('opacity-0'); setTimeout(() => el.remove(), 250); }, 3800);
  }

  /* ---------------------------------------------------------------- api */
  class ApiError extends Error {
    constructor(message, status, fields) { super(message); this.status = status; this.fields = fields || {}; }
  }

  async function api(method, url, body) {
    const opts = { method, headers: { Accept: 'application/json' }, credentials: 'same-origin' };
    if (method !== 'GET') {
      opts.headers['X-CSRFToken'] = session.csrf;
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body || {});
    }
    let res;
    try { res = await fetch(url, opts); }
    catch (e) { throw new ApiError('Cannot reach PetTrack. Check that the server is running.', 0); }
    let data = null;
    try { data = await res.json(); } catch (e) { data = null; }
    if (res.status === 401) {
      const target = (data && data.login_url) || ('/login?expired=1&next=' + encodeURIComponent(location.pathname + location.search));
      window.location.assign(target);
      throw new ApiError('Your session has ended. Please sign in again.', 401);
    }
    if (data && data.code === 'password_change_required') { window.location.assign('/account/password'); }
    if (!res.ok || !data || data.ok === false) {
      throw new ApiError((data && data.error) || 'Something went wrong and nothing was saved. Please try again.', res.status, data && data.fields);
    }
    return data.data;
  }

  /* ---------------------------------------------------------------- navigation */
  function isAppPage(pathname) { return APP_PAGES.includes(pathname); }

  function navigate(url) {
    const u = new URL(url, location.href);
    if (window.htmx && isAppPage(u.pathname)) {
      closeShellMenus();
      window.htmx.ajax('GET', u.pathname + u.search, { target: '#page-root', swap: 'innerHTML show:window:top' });
    } else {
      window.location.assign(u.href);
    }
  }

  // Internal links (including ones rendered by page scripts) navigate with HTMX.
  document.addEventListener('click', e => {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const a = e.target.closest('a[href]');
    if (!a || a.hasAttribute('download') || (a.target && a.target !== '_self') || a.hasAttribute('data-full-load')) return;
    const u = new URL(a.href, location.href);
    if (u.origin !== location.origin || !isAppPage(u.pathname) || !window.htmx) return;
    e.preventDefault();
    navigate(u.href);
  });

  /* ---------------------------------------------------------------- page lifecycle */
  function setActiveNav(name) {
    document.querySelectorAll('#sidebar [data-nav]').forEach(a => {
      if (a.dataset.nav === name) a.setAttribute('aria-current', 'page');
      else a.removeAttribute('aria-current');
    });
  }

  function destroyPage() {
    if (!current) return;
    try { if (current.def.destroy) current.def.destroy(current.ctx); } catch (e) { console.error(e); }
    current.ctx._abort.abort();                       // removes every listener added with ctx.on()
    current.ctx._timers.forEach(t => clearTimeout(t));
    current.ctx._intervals.forEach(t => clearInterval(t));
    current.ctx._cleanups.forEach(fn => { try { fn(); } catch (e) { console.error(e); } });   // e.g. picker popups
    document.body.classList.remove('overflow-hidden');
    current = null;
  }

  function initPage() {
    destroyPage();
    const rootEl = document.getElementById('page-root');
    const wrap = rootEl && rootEl.querySelector('[data-page]');
    if (!wrap) return;
    const name = wrap.dataset.page;
    if (wrap.dataset.title) document.title = wrap.dataset.title;
    setActiveNav(name);
    closeShellMenus();
    icons(rootEl);
    const def = registry[name];
    if (!def) return;
    const abort = new AbortController();
    const ctx = {
      name, root: wrap, data: readJson('page-data', wrap) || {},
      params: new URLSearchParams(location.search),
      user: session.user, can: perm => !!session.permissions[perm],
      _abort: abort, _timers: [], _intervals: [], _cleanups: [],
      signal: abort.signal,
      onDestroy(fn) { this._cleanups.push(fn); },
      on(target, type, handler, opts) { (target || document).addEventListener(type, handler, Object.assign({ signal: abort.signal }, opts || {})); },
      $: sel => wrap.querySelector(sel),
      $$: sel => Array.from(wrap.querySelectorAll(sel)),
      byId: id => wrap.querySelector('#' + CSS.escape(id)),
      setTimeout(fn, ms) { const t = setTimeout(fn, ms); this._timers.push(t); return t; },
      setInterval(fn, ms) { const t = setInterval(fn, ms); this._intervals.push(t); return t; },
      replaceUrl(params) {
        const u = new URL(location.href);
        Object.entries(params).forEach(([k, v]) => { if (v === null || v === undefined || v === '') u.searchParams.delete(k); else u.searchParams.set(k, v); });
        history.replaceState(history.state, '', u.pathname + u.search);
      }
    };
    current = { name, def, ctx };
    try { def.init(ctx); } catch (e) { console.error(e); toast('This page could not finish loading. Please refresh.', 'error'); }
    icons(rootEl);
  }

  function isPageRoot(evt) { return evt.detail && evt.detail.target && evt.detail.target.id === 'page-root'; }

  document.addEventListener('htmx:beforeSwap', e => { if (isPageRoot(e)) destroyPage(); });
  document.addEventListener('htmx:afterSwap', e => { if (isPageRoot(e)) initPage(); });
  document.addEventListener('htmx:historyRestore', () => initPage());
  document.addEventListener('htmx:responseError', e => {
    const xhr = e.detail && e.detail.xhr;
    if (xhr && xhr.status === 401) { window.location.assign('/login?expired=1&next=' + encodeURIComponent(location.pathname + location.search)); return; }
    toast('That page could not be loaded. Please try again.', 'error');
  });
  document.addEventListener('htmx:sendError', () => toast('Cannot reach PetTrack. Check that the server is running.', 'error'));

  /* ---------------------------------------------------------------- shell controls */
  function closeShellMenus() {
    ['bellPanel', 'profilePanel'].forEach(id => { const p = document.getElementById(id); if (p) p.classList.add('hidden'); });
    document.querySelectorAll('[data-action="toggle-bell"],[data-action="toggle-profile"]').forEach(b => b.setAttribute('aria-expanded', 'false'));
    if (window.innerWidth < 1024) setSidebar(false);
  }
  function setSidebar(open) {
    const sb = document.getElementById('sidebar'), bd = document.getElementById('sidebarBackdrop');
    if (!sb) return;
    sb.classList.toggle('-translate-x-full', !open);
    if (bd) bd.classList.toggle('hidden', !open);
  }
  function togglePanel(id, btn) {
    const panel = document.getElementById(id);
    const open = panel.classList.contains('hidden');
    closeShellMenus();
    panel.classList.toggle('hidden', !open);
    btn.setAttribute('aria-expanded', String(open));
    if (open && id === 'bellPanel' && window.PetTrack.refreshAlerts) window.PetTrack.refreshAlerts();
  }

  document.addEventListener('click', e => {
    const t = e.target.closest('[data-action]');
    if (!e.target.closest('#bellPanel, [data-action="toggle-bell"], #profilePanel, [data-action="toggle-profile"]')) {
      ['bellPanel', 'profilePanel'].forEach(id => { const p = document.getElementById(id); if (p) p.classList.add('hidden'); });
    }
    if (!t) return;
    if (t.dataset.action === 'toggle-sidebar') {
      const sb = document.getElementById('sidebar');
      setSidebar(sb.classList.contains('-translate-x-full'));
    } else if (t.dataset.action === 'toggle-bell') {
      togglePanel('bellPanel', t);
    } else if (t.dataset.action === 'toggle-profile') {
      togglePanel('profilePanel', t);
    }
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') ['bellPanel', 'profilePanel'].forEach(id => { const p = document.getElementById(id); if (p) p.classList.add('hidden'); });
  });

  /* ---------------------------------------------------------------- date fields (V5.1)
     Clicking anywhere in a date field opens the browser's own calendar (showPicker), not only the small icon.
     One listener for the whole app, so fields added later or after HTMX navigation work too.
     Keyboard entry is unchanged; browsers without showPicker() keep their normal behaviour. */
  document.addEventListener('click', e => {
    const input = e.target.closest && e.target.closest('input[type="date"]');
    if (!input || input.disabled || input.readOnly || typeof input.showPicker !== 'function') return;
    try { input.showPicker(); } catch (err) { /* not allowed here (e.g. already open): keep the default */ }
  });

  /* ---------------------------------------------------------------- file downloads (V5.1)
     Downloads a CSV/PDF with fetch so PetTrack only reports success after the server has produced the file.
     Returns { rows, name } or null when the session ended; throws an Error with the server's message otherwise. */
  async function download(url, expectedType) {
    let res;
    try { res = await fetch(url, { credentials: 'same-origin', headers: { Accept: expectedType || 'text/csv' } }); }
    catch (e) { throw new Error('Cannot reach PetTrack. Check that the server is running.'); }
    if (res.status === 401 || (res.redirected && new URL(res.url).pathname === '/login')) {
      window.location.assign('/login?expired=1&next=' + encodeURIComponent(location.pathname + location.search));
      return null;
    }
    if (!res.ok) {
      let msg = 'The file could not be prepared.';
      try { msg = (await res.json()).error || msg; } catch (e) { /* not JSON */ }
      throw new Error(msg);
    }
    const type = res.headers.get('Content-Type') || '';
    if (expectedType && !type.includes(expectedType.split(';')[0])) throw new Error('The file could not be prepared.');
    const blob = await res.blob();
    const cd = res.headers.get('Content-Disposition') || '';
    const name = (cd.match(/filename="([^"]+)"/) || [])[1] || 'pettrack_export';
    const href = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = href; a.download = name; document.body.appendChild(a); a.click();
    setTimeout(() => { URL.revokeObjectURL(href); a.remove(); }, 1000);
    return { rows: Number(res.headers.get('X-Row-Count') || 0), name };
  }

  window.PetTrack = {
    page(name, def) { registry[name] = def; },
    api, ApiError, toast, fmt, icons, uuid, navigate, session, readJson, download,
    reload() { navigate(location.pathname + location.search); },
    refreshAlerts: null
  };

  if (!window.htmx) console.info('PetTrack: HTMX not installed (run scripts/fetch_vendor.py). Using normal page navigation.');
  document.addEventListener('DOMContentLoaded', () => { icons(document); initPage(); });
})();
