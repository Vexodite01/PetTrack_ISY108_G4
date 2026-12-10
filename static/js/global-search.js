/* =====================================================================
   global-search.js | PetTrack header search (Cmd/Ctrl+K) and alert bell
   - Results come from PostgreSQL through GET /api/search (debounced; stale
     responses are ignored so an older search never replaces a newer one).
   - Pages and quick actions come from the server-side permission list.
   - The bell shows ACTIVE operational alerts from GET /api/notifications
     (current conditions such as low stock). There is no unread counter.
   Loaded once; the header stays mounted during HTMX navigation.
   ===================================================================== */
(function () {
  'use strict';
  if (window.__pettrackGlobalSearchLoaded) return;
  window.__pettrackGlobalSearchLoaded = true;

  const DROPDOWN_ID = 'pettrack-global-search-dropdown';
  const GROUP_ORDER = ['Products', 'Purchase Orders', 'Deliveries', 'Defects / Incidents', 'Quick Actions', 'Pages'];
  let input, anchor, dropdown;
  let isOpen = false, activeIndex = -1, matches = [], requestSeq = 0, debounceTimer = null, lastGroups = [];

  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const norm = s => String(s || '').toLowerCase().replace(/[^a-z0-9]/g, '');

  function shortcuts() { return (window.PetTrack && window.PetTrack.session.shortcuts) || { pages: [], actions: [] }; }

  function badgeStyle(label) {
    const s = norm(label); let bg = '#F7F8FA', fg = '#7A7F8A';
    if (['critical', 'cancelled', 'rejected', 'open'].includes(s)) { bg = '#FFE8E8'; fg = '#D9383A'; }
    else if (s === 'outofstock' || s === 'writtenoff') { bg = '#ECEEF1'; fg = '#7A7F8A'; }
    else if (['lowstock', 'pending', 'pendingapproval', 'awaitingdelivery', 'action', 'current'].includes(s)) { bg = '#FFF6D9'; fg = '#926A08'; }
    else if (['healthy', 'received', 'resolved'].includes(s)) { bg = '#E5F6EC'; fg = '#1F8E52'; }
    else if (s === 'approved') { bg = '#D1E2FF'; fg = '#005DF4'; }
    return `background:${bg};color:${fg};`;
  }

  function localMatches(q) {
    const here = location.pathname;
    const sc = shortcuts();
    const pages = sc.pages.map(p => ({ ...p, badge: p.url === here ? 'Current' : 'Page', group: 'Pages' }));
    const actions = sc.actions.map(a => ({ ...a, badge: 'Action', group: 'Quick Actions' }));
    if (!q) return [{ name: 'Quick Navigation', items: pages }, { name: 'Quick Actions', items: actions }];
    const tokens = q.toLowerCase().split(/\s+/).filter(Boolean);
    const hit = i => tokens.every(t => [i.title, i.sub, i.keywords].join(' ').toLowerCase().includes(t));
    return [{ name: 'Quick Actions', items: actions.filter(hit).slice(0, 3) }, { name: 'Pages', items: pages.filter(hit).slice(0, 6) }];
  }

  function groupsFor(q, serverGroups) {
    const local = localMatches(q);
    if (!q) return local;
    const all = (serverGroups || []).concat(local);
    return GROUP_ORDER.map(name => all.find(g => g.name === name)).filter(g => g && g.items.length);
  }

  function render(q, serverGroups, loading) {
    if (!dropdown || !isOpen) return;
    const groups = groupsFor(q, serverGroups);
    let html = '';
    matches = [];
    groups.forEach((g, gi) => {
      if (!g.items.length) return;
      html += `<div class="pt-gs-section" role="group" aria-labelledby="${DROPDOWN_ID}-group-${gi}"><div class="pt-gs-group" id="${DROPDOWN_ID}-group-${gi}">${esc(g.name)}</div>`;
      g.items.forEach(item => {
        const idx = matches.length;
        matches.push(item);
        html += `<div id="${DROPDOWN_ID}-option-${idx}" class="pt-gs-row" role="option" aria-selected="false" data-idx="${idx}">` +
          `<div class="pt-gs-text"><div class="pt-gs-title">${esc(item.title)}</div>${item.sub ? `<div class="pt-gs-sub">${esc(item.sub)}</div>` : ''}</div>` +
          (item.badge ? `<span class="pt-gs-badge" style="${badgeStyle(item.badge)}">${esc(item.badge)}</span>` : '') + '</div>';
      });
      html += '</div>';
    });
    if (!matches.length) {
      html = loading ? '<div class="pt-gs-empty" role="status">Searching…</div>'
        : `<div class="pt-gs-empty" role="status">No matching products, purchase orders, deliveries, incidents or pages for “${esc(q)}”.</div>`;
    } else {
      html += '<div class="pt-gs-foot" aria-hidden="true"><span>↑↓ navigate</span><span>↵ open</span><span>Esc close</span></div>';
    }
    dropdown.innerHTML = html;
    activeIndex = q && matches.length ? 0 : -1;
    applyActive(false);
    position();
  }

  function search() {
    const q = input.value.trim();
    clearTimeout(debounceTimer);
    if (!q) { lastGroups = []; render('', [], false); return; }
    render(q, lastGroups, true);
    const seq = ++requestSeq;
    debounceTimer = setTimeout(async () => {
      try {
        const data = await window.PetTrack.api('GET', '/api/search?q=' + encodeURIComponent(q));
        if (seq !== requestSeq) return;                 // a newer search has started
        lastGroups = data.groups || [];
        render(q, lastGroups, false);
      } catch (e) {
        if (seq !== requestSeq) return;
        lastGroups = [];
        dropdown.innerHTML = `<div class="pt-gs-empty" role="alert">${esc(e.message)}</div>`;
      }
    }, 180);
  }

  function applyActive(scroll) {
    let selected = null;
    dropdown.querySelectorAll('.pt-gs-row').forEach(row => {
      const on = Number(row.dataset.idx) === activeIndex;
      row.classList.toggle('is-active', on);
      row.setAttribute('aria-selected', on ? 'true' : 'false');
      if (on) selected = row;
    });
    if (selected) {
      input.setAttribute('aria-activedescendant', selected.id);
      if (scroll) selected.scrollIntoView({ block: 'nearest' });
    } else input.removeAttribute('aria-activedescendant');
  }

  function position() {
    if (!isOpen || !anchor) return;
    const r = anchor.getBoundingClientRect();
    const vw = document.documentElement.clientWidth, vh = window.innerHeight;
    const width = Math.min(Math.max(r.width, 380), vw - 16);
    dropdown.style.width = width + 'px';
    dropdown.style.left = Math.min(Math.max(8, r.left), Math.max(8, vw - width - 8)) + 'px';
    dropdown.style.top = (r.bottom + 8) + 'px';
    dropdown.style.maxHeight = Math.max(160, Math.min(420, vh - r.bottom - 16)) + 'px';
  }

  function open() {
    if (isOpen) return;
    isOpen = true;
    dropdown.style.display = 'block';
    input.setAttribute('aria-expanded', 'true');
    search();
  }
  function close() {
    isOpen = false; activeIndex = -1;
    if (dropdown) dropdown.style.display = 'none';
    if (input) { input.setAttribute('aria-expanded', 'false'); input.removeAttribute('aria-activedescendant'); }
  }
  function go(item) {
    if (!item || !item.url) return;
    close();
    input.value = '';
    input.blur();
    window.PetTrack.navigate(item.url);
  }

  /* ---------------------------------------------------------------- alerts (bell) */
  async function refreshAlerts() {
    const dot = document.getElementById('bellDot'), panel = document.getElementById('bellPanel');
    if (!dot || !panel) return;
    try {
      const data = await window.PetTrack.api('GET', '/api/notifications');
      dot.classList.toggle('is-on', data.has_alerts);
      const item = a => `
        <a href="${esc(a.href)}" class="flex items-start gap-3 rounded-xl px-3 py-2.5 hover:bg-surface" role="menuitem">
          <i data-lucide="${esc(a.icon)}" class="!w-4 !h-4 mt-0.5 text-navy shrink-0"></i>
          <span class="text-xs"><span class="block font-semibold">${esc(a.title)}</span><span class="block text-muted mt-0.5">${esc(a.sub)}</span></span>
        </a>`;
      panel.innerHTML = '<div class="px-3 pt-2 pb-1 text-[10px] font-medium tracking-wide text-muted">ACTIVE ALERTS</div>' +
        (data.alerts.length ? data.alerts.map(item).join('')
          : '<div class="px-3 py-4 text-xs text-muted">No active alerts. Stock levels, deliveries and incidents are all clear.</div>');
      window.PetTrack.icons(panel);
    } catch (e) { /* the bell simply keeps its last state */ }
  }

  function init() {
    input = document.getElementById('globalSearch');
    if (!input || !window.PetTrack) return;
    anchor = input.closest('label');
    dropdown = document.createElement('div');
    dropdown.id = DROPDOWN_ID;
    dropdown.setAttribute('role', 'listbox');
    dropdown.setAttribute('aria-label', 'PetTrack global search results');
    document.body.appendChild(dropdown);

    window.addEventListener('keydown', e => {
      const key = String(e.key || '');
      if ((e.metaKey || e.ctrlKey) && !e.altKey && key.toLowerCase() === 'k') {
        e.preventDefault();
        input.focus({ preventScroll: true });
        input.select();
        open();
        return;
      }
      if (key === 'Escape' && isOpen) { e.preventDefault(); e.stopImmediatePropagation(); close(); return; }
      if (e.target !== input || e.isComposing) return;
      if (key === 'Tab') { close(); return; }
      if (key === 'ArrowDown' || key === 'ArrowUp') {
        e.preventDefault();
        if (!isOpen) open();
        if (!matches.length) return;
        activeIndex = key === 'ArrowDown' ? (activeIndex + 1) % matches.length
          : (activeIndex <= 0 ? matches.length - 1 : activeIndex - 1);
        applyActive(true);
      } else if (key === 'Enter') {
        e.preventDefault();
        if (!isOpen) { open(); return; }
        if (activeIndex >= 0) go(matches[activeIndex]);
      }
    }, true);
    input.addEventListener('input', () => { if (!isOpen) open(); else search(); });
    input.addEventListener('focus', open);
    document.addEventListener('pointerdown', e => {
      if (!isOpen) return;
      if (dropdown.contains(e.target)) { if (e.pointerType === 'mouse') e.preventDefault(); return; }
      if (!anchor.contains(e.target)) close();
    }, true);
    dropdown.addEventListener('click', e => {
      const row = e.target.closest('.pt-gs-row');
      if (row) go(matches[Number(row.dataset.idx)]);
    });
    dropdown.addEventListener('pointermove', e => {
      const row = e.target.closest('.pt-gs-row');
      if (!row || e.pointerType === 'touch') return;
      const i = Number(row.dataset.idx);
      if (i !== activeIndex) { activeIndex = i; applyActive(false); }
    });
    window.addEventListener('resize', position);
    window.addEventListener('scroll', position, true);
    document.addEventListener('htmx:beforeRequest', close);

    window.PetTrack.refreshAlerts = refreshAlerts;
    refreshAlerts();
    setInterval(() => { if (!document.hidden) refreshAlerts(); }, 60000);
    document.addEventListener('visibilitychange', () => { if (!document.hidden) refreshAlerts(); });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, { once: true });
  else init();
})();
