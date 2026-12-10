/* Defective / Missing page.
   Incidents come from PostgreSQL. Logging an existing-inventory defect (POST /api/defects) deducts
   stock exactly once on the server. Delivery discrepancies are created by receiving and were never
   stocked. Resolve / Write Off are Owner-only and never deduct stock again.
   V5.1: separate Status / Issue type / Source filters (plus month and search), shared searchable
   product picker, "Other" issue type with a required "Specify issue" text, and an export purpose. */
(function () {
  'use strict';
  const { fmt, api, toast, uuid } = window.PetTrack;
  const { esc } = fmt;
  const STATUSES = ['Open', 'Resolved', 'Written Off'];
  const SOURCES = ['Delivery inspection', 'Existing inventory'];
  const SOURCE_LABEL = { 'Delivery inspection': 'Delivery Inspection', 'Existing inventory': 'Existing Inventory' };
  const PAGE_SIZE = 10;
  const BADGE = 'inline-flex items-center h-6 px-[11px] rounded-full text-[10px] font-semibold whitespace-nowrap ';
  const ALL_MODALS = ['logModal', 'savedModal', 'detailModal', 'approvalModal'];
  const TAB_ON = ['border-frame', 'bg-brand'], TAB_OFF = ['border-transparent', 'bg-surface', 'hover:bg-line'];
  const plural = n => n + ' unit' + (n === 1 ? '' : 's');
  const money = n => Number(n).toLocaleString('en-PH', { maximumFractionDigits: 2 });
  const issueLabel = d => d.issue_type === 'Other' && d.issue_other ? 'Other: ' + d.issue_other : d.issue_type;

  window.PetTrack.page('defects', {
    init(ctx) {
      const $ = id => ctx.root.querySelector('#' + id);
      let defects = ctx.data.defects, products = ctx.data.products;
      const TYPES = ctx.data.issue_types || [];
      const thisMonth = window.PetTrack.session.today.slice(0, 7);
      const p = ctx.params;
      // Deep links: ?status=Open&type=Missing&source=...&month=2026-12&q=... (old ?filter=X links still work)
      const legacy = p.get('filter');
      const state = {
        search: p.get('q') || '',
        status: STATUSES.includes(p.get('status')) ? p.get('status') : (STATUSES.includes(legacy) ? legacy : 'all'),
        type: TYPES.includes(p.get('type')) ? p.get('type') : (TYPES.includes(legacy) ? legacy : 'all'),
        source: SOURCES.includes(p.get('source')) ? p.get('source') : (SOURCES.includes(legacy) ? legacy : 'all'),
        month: p.get('month') || 'all', page: 1, selected: null, busy: false
      };
      let logRequestId = null;

      async function reload() {
        try { const d = await api('GET', '/api/defects'); defects = d.defects; products = d.products; }
        catch (e) { toast(e.message, 'error'); }
        renderAll();
        if (picker) picker.refresh();
        if (window.PetTrack.refreshAlerts) window.PetTrack.refreshAlerts();
      }
      const inMonth = d => state.month === 'all' || fmt.monthKey(d.incident_date) === state.month;
      const matchesSearch = d => {
        const q = state.search.trim().toLowerCase();
        return !q || [d.issue_code, d.sku, d.product_name, d.issue_type, d.issue_other, d.status, d.issue_notes, d.po_number,
          d.delivery_reference].join(' ').toLowerCase().includes(q);
      };
      // every filter except status: used for the status tab counts
      const baseMatch = d => inMonth(d) && (state.type === 'all' || d.issue_type === state.type) &&
        (state.source === 'all' || d.source === state.source) && matchesSearch(d);
      const filtered = () => defects.filter(d => baseMatch(d) && (state.status === 'all' || d.status === state.status));

      const reasonBadge = d => `<span class="${BADGE}bg-danger-soft text-danger"${d.issue_other ? ` title="${esc(d.issue_other)}"` : ''}>${esc(d.issue_type)}</span>`;
      const statusBadge = s => `<span class="${BADGE}${s === 'Open' ? 'bg-brand-soft text-warning' : s === 'Resolved' ? 'bg-success-soft text-success' : 'bg-line text-muted'}">${esc(s)}</span>`;
      const loggedBy = d => `${d.logged_by_name} · ${d.logged_by_role}`;
      const stockEffect = d => d.stock_deducted ? `<span class="text-danger">−${plural(d.quantity)}</span>` : '<span class="text-muted">Not stocked</span>';

      function renderKpis() {
        const list = defects.filter(d => state.month === 'all' ? fmt.monthKey(d.incident_date) === thisMonth : inMonth(d));
        const ids = new Set(list.map(d => d.product_id));
        const deducted = list.filter(d => d.stock_deducted).reduce((s, d) => s + d.quantity, 0);
        const excluded = list.filter(d => !d.stock_deducted).reduce((s, d) => s + d.quantity, 0);
        $('kpiIncidentsLabel').textContent = state.month === 'all' || state.month === thisMonth ? 'Incidents this month' : 'Incidents in ' + fmt.monthLabel(state.month);
        $('kpiIncidents').textContent = list.length;
        $('kpiProducts').textContent = `Across ${ids.size} product${ids.size === 1 ? '' : 's'}`;
        $('kpiUnits').textContent = deducted + excluded;
        $('kpiUnitsNote').textContent = `${deducted} removed · ${excluded} excluded at receipt`;
        $('kpiLoss').textContent = money(list.reduce((s, d) => s + Number(d.loss_value), 0));
      }
      function renderMonthOptions() {
        const keys = new Set(defects.map(d => fmt.monthKey(d.incident_date)));
        keys.add(thisMonth);
        if (state.month !== 'all') keys.add(state.month);
        const sel = $('filterMonth');
        sel.innerHTML = '<option value="all">All months</option>' + [...keys].sort().reverse().map(k => `<option value="${k}">${fmt.monthLabel(k)}</option>`).join('');
        sel.value = state.month;
      }
      function renderFilters() {
        const base = defects.filter(baseMatch);
        ctx.root.querySelectorAll('#statusTabs [data-status]').forEach(b => {
          const on = b.dataset.status === state.status;
          TAB_ON.forEach(c => b.classList.toggle(c, on)); TAB_OFF.forEach(c => b.classList.toggle(c, !on));
          b.setAttribute('aria-selected', on ? 'true' : 'false');
          const n = b.dataset.status === 'all' ? base.length : base.filter(d => d.status === b.dataset.status).length;
          b.querySelector('[data-count]').textContent = `(${n})`;
        });
        $('filterType').value = state.type; $('filterSource').value = state.source;
        $('filterType').classList.toggle('is-filtered', state.type !== 'all');
        $('filterSource').classList.toggle('is-filtered', state.source !== 'all');
        $('filterMonth').classList.toggle('is-filtered', state.month !== 'all');
        ctx.replaceUrl({ status: state.status === 'all' ? null : state.status, type: state.type === 'all' ? null : state.type,
          source: state.source === 'all' ? null : state.source, month: state.month === 'all' ? null : state.month,
          q: state.search || null, filter: null });
      }
      function renderTable() {
        renderFilters();
        const rows = filtered();
        const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
        state.page = Math.min(Math.max(1, state.page), pages);
        const start = (state.page - 1) * PAGE_SIZE, slice = rows.slice(start, start + PAGE_SIZE);
        $('defectRows').innerHTML = slice.map(d => {
          const actions = d.status === 'Open'
            ? `<button type="button" data-action="resolve" data-id="${d.defect_id}" class="h-8 px-3 rounded-lg border border-frame bg-brand text-[11px] font-semibold whitespace-nowrap hover:bg-brand-dark">Resolve</button>
               <button type="button" data-action="writeoff" data-id="${d.defect_id}" class="h-8 px-3 rounded-lg bg-surface text-[11px] font-semibold whitespace-nowrap hover:bg-line">Write Off</button>`
            : `<button type="button" data-action="view" data-id="${d.defect_id}" class="h-8 px-3 rounded-lg bg-surface text-[11px] font-semibold whitespace-nowrap hover:bg-line">View</button>`;
          return `<div class="row-grid min-h-12 border-b border-line text-xs font-semibold cursor-pointer hover:bg-surface/60 focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-warning" data-row="${d.defect_id}" tabindex="0" role="button" aria-label="View ${esc(d.issue_code)}">
            <div class="whitespace-nowrap">${esc(d.issue_code)} · ${fmt.dateShort(d.incident_date)}</div>
            <div class="truncate" title="${esc(d.sku)}">${esc(d.product_name)}</div>
            <div>${d.quantity}</div>
            <div class="min-w-0">${reasonBadge(d)}${d.issue_other ? `<div class="mt-1 truncate text-[10px] font-medium text-muted" title="${esc(d.issue_other)}">${esc(d.issue_other)}</div>` : ''}</div>
            <div>${statusBadge(d.status)}</div>
            <div class="whitespace-nowrap">${stockEffect(d)}</div>
            <div class="whitespace-nowrap truncate">${esc(loggedBy(d))}</div>
            <div class="flex justify-end gap-2">${actions}</div>
          </div>`;
        }).join('');
        $('emptyState').classList.toggle('hidden', rows.length > 0);
        $('tableFooter').textContent = `Recent incidents · Showing ${rows.length ? start + 1 : 0}–${start + slice.length} of ${rows.length}`;
        $('pageLabel').textContent = `Page ${state.page} of ${pages}`;
        $('prevPage').disabled = state.page <= 1;
        $('nextPage').disabled = state.page >= pages;
      }
      function renderAll() { renderKpis(); renderMonthOptions(); renderTable(); }
      function filterLabel() {
        return [state.status !== 'all' && state.status, state.type !== 'all' && state.type, state.source !== 'all' && SOURCE_LABEL[state.source],
          state.month !== 'all' && state.month, state.search && 'search: ' + state.search].filter(Boolean).join(' · ') || 'all incidents';
      }

      /* ---------- export (exactly the incidents shown by the current filters) ---------- */
      window.PetTrack.exportPopover(ctx, {
        button: $('exportBtn'), title: 'Export incidents',
        hint: 'Exports the incidents that match the current filters (all pages).',
        buildUrl: purpose => {
          const qs = new URLSearchParams({ ids: filtered().map(r => r.defect_id).join(','), filters: filterLabel() });
          if (purpose) qs.set('purpose', purpose);
          return '/defects/export.csv?' + qs;
        }
      });

      /* ---------- modals ---------- */
      const openModal = id => { $(id).classList.remove('hidden'); $(id).classList.add('is-open'); document.body.classList.add('overflow-hidden'); };
      const closeModal = id => { $(id).classList.add('hidden'); $(id).classList.remove('is-open'); if (!ALL_MODALS.some(m => $(m).classList.contains('is-open'))) document.body.classList.remove('overflow-hidden'); };
      function closeAll() { $('writeOffDialog').close(); ALL_MODALS.forEach(closeModal); state.selected = null; ctx.replaceUrl({ id: null, issue: null, action: null }); }
      ALL_MODALS.forEach(id => ctx.on($(id), 'click', e => {
        if (e.target === $(id) || e.target.closest('[data-close]')) { if (id === 'approvalModal') closeAll(); else { closeModal(id); if (id === 'detailModal') closeAll(); } }
      }));
      ctx.on(document, 'keydown', e => { if (e.key === 'Escape' && !$('writeOffDialog').open && ALL_MODALS.some(m => $(m).classList.contains('is-open'))) closeAll(); });

      /* ---------- log defect (shared searchable product picker) ---------- */
      const findProduct = id => products.find(x => String(x.product_id) === String(id));
      const picker = window.PetTrack.combobox(ctx, {
        root: $('productPicker'), labelledBy: 'productLabel', items: () => products.filter(x => x.quantity_in_stock > 0),
        sku: x => x.sku, meta: x => `${x.quantity_in_stock} in stock`, searchText: x => x.product_name + ' ' + x.sku,
        emptyText: 'No in-stock products found.',
        onChange: () => { showLogError(''); refreshLogForm(); }
      });
      function refreshLogForm() {
        const prod = picker.value ? findProduct(picker.value.product_id) : null, avail = prod ? prod.quantity_in_stock : 0;
        const qty = parseInt($('quantity').value, 10), n = isNaN(qty) || qty < 1 ? 0 : qty;
        $('availableUnits').textContent = prod ? 'Available units: ' + avail : 'Choose a product in stock.';
        $('effectTitle').textContent = 'Inventory will decrease by ' + plural(n);
        $('effectText').textContent = 'This removes ' + plural(n) + ' from available stock.';
        $('quantity').max = avail;
        const other = $('issue_type').value === 'Other';
        $('otherBox').classList.toggle('hidden', !other);
        $('issue_other').required = other;
      }
      const showLogError = msg => { $('logError').textContent = msg || ''; $('logError').classList.toggle('hidden', !msg); };
      function openLogModal() {
        closeAll();
        picker.clear(true);
        $('issue_type').value = 'Missing';
        $('issue_other').value = '';
        $('quantity').value = 1;
        $('logged_at').value = window.PetTrack.session.today;
        $('logged_at').max = window.PetTrack.session.today;
        $('logged_by').value = `${ctx.user.name} · ${ctx.user.role}`;
        $('issue_notes').value = '';
        logRequestId = uuid();
        showLogError(''); refreshLogForm();
        openModal('logModal');
        $('productSearch').focus();
      }
      ctx.on($('quantity'), 'input', () => { showLogError(''); refreshLogForm(); });
      ctx.on($('issue_type'), 'change', () => {
        showLogError(''); refreshLogForm();
        if ($('issue_type').value === 'Other') $('issue_other').focus();
      });
      ctx.on($('logForm'), 'submit', async e => {
        e.preventDefault();
        if (state.busy) return;
        const prod = picker.value ? findProduct(picker.value.product_id) : null;
        const qty = Number($('quantity').value), date = $('logged_at').value, type = $('issue_type').value;
        const other = $('issue_other').value.trim();
        if (!prod) return showLogError('Please choose a product from the list.');
        if (!Number.isInteger(qty) || qty < 1) return showLogError('Enter at least 1 affected unit.');
        if (qty > prod.quantity_in_stock) return showLogError(`Only ${plural(prod.quantity_in_stock)} available in stock for ${prod.product_name}.`);
        if (!date) return showLogError('Please choose the incident date.');
        if (type === 'Other' && !other) { $('issue_other').focus(); return showLogError('Describe the issue in “Specify issue”.'); }
        state.busy = true; $('logSubmit').disabled = true;
        try {
          const d = await api('POST', '/api/defects', { product_id: prod.product_id, issue_type: type, issue_other: type === 'Other' ? other : null,
            quantity: qty, incident_date: date, issue_notes: $('issue_notes').value, request_id: logRequestId });
          state.search = ''; $('tableSearch').value = ''; state.status = 'all'; state.type = 'all'; state.source = 'all';
          if (state.month !== 'all' && state.month !== fmt.monthKey(date)) state.month = 'all';
          state.page = 1;
          closeModal('logModal');
          await reload();
          $('savedSub').textContent = (d.issue_type === 'Missing' ? 'Missing stock' : 'Defective stock') + ' is recorded and your inventory is up to date.';
          $('savedCode').textContent = d.issue_code; $('savedProduct').textContent = `${d.product_name} · ${d.issue_code}`;
          $('savedIssue').textContent = issueLabel(d); $('savedDeducted').textContent = plural(d.quantity);
          $('savedAfter').textContent = d.available_after;
          openModal('savedModal');
        } catch (err) { showLogError(err.message); if (err.status === 409) logRequestId = uuid(); }
        state.busy = false; $('logSubmit').disabled = false;
      });

      /* ---------- detail / resolve / write off ---------- */
      async function openDetail(id, focusAction) {
        let d;
        try { d = await api('GET', '/api/defects/' + id); } catch (e) { toast(e.message, 'error'); return; }
        $('writeOffDialog').close();
        ALL_MODALS.forEach(closeModal);
        state.selected = d;
        if (focusAction === 'writeoff' && d.status === 'Open') {
          openWriteOff();
          return;
        }
        ctx.replaceUrl({ id: d.defect_id, issue: null });
        $('detailCode').textContent = `${d.issue_code} · ${fmt.dateLong(d.incident_date).toUpperCase()} · ${SOURCE_LABEL[d.source]}`;
        $('detailTitle').textContent = d.product_name;
        $('detailBadges').innerHTML = reasonBadge(d) + statusBadge(d.status);
        const facts = [['SKU', d.sku], ['Affected units', plural(d.quantity)],
          ['Stock effect', d.stock_deducted ? '−' + plural(d.quantity) + ' removed when logged' : 'Excluded at receipt'],
          ['Inventory loss', 'PHP ' + money(d.loss_value)], ['Logged by', loggedBy(d)], ['Logged at', fmt.manilaTime(d.logged_at)], ['Incident date', fmt.dateLong(d.incident_date)]];
        if (d.issue_type === 'Other') facts.splice(1, 0, ['Specified issue', d.issue_other || '—']);
        if (d.delivery_reference) facts.push(['Delivery', [d.po_number, d.delivery_reference, d.receipt_number].filter(Boolean).join(' · ')]);
        if (d.supplier_name) facts.push(['Supplier', d.supplier_name]);
        $('detailFacts').innerHTML = facts.map(f => `<div class="flex justify-between gap-4"><dt class="text-muted">${f[0]}</dt><dd class="font-semibold text-right">${esc(f[1])}</dd></div>`).join('');
        $('detailNotes').textContent = d.issue_notes || 'No notes added.';
        $('detailFollowups').innerHTML = d.followups.map(f => `<li class="flex gap-3"><span class="mt-1.5 size-2 rounded-full bg-brand-dark shrink-0"></span><div><div class="font-medium">${esc(f.action)}</div><div class="text-[10px] text-muted mt-0.5">${fmt.dateLong(f.followed_up_on)} · ${esc(f.full_name)}</div></div></li>`).join('') || '<li class="text-muted">No follow-ups yet.</li>';
        const open = d.status === 'Open';
        $('followupForm').classList.toggle('hidden', !open); $('followupForm').classList.toggle('flex', open);
        $('detailResolution').classList.toggle('hidden', open);
        if (!open) $('detailResolutionText').textContent = (d.resolution_type ? d.resolution_type + ' · ' : '') + (d.resolution_notes || '') + (d.resolved_at ? ` (${fmt.manilaTime(d.resolved_at)}${d.resolved_by_name ? ' · ' + [d.resolved_by_name, d.resolved_by_role].filter(Boolean).join(' · ') : ''})` : '');
        const box = $('detailOpenActions');
        box.classList.toggle('hidden', !open);
        $('detailDecisionButtons').classList.toggle('hidden', !open);
        $('detailDecisionButtons').classList.toggle('flex', open);
        const returnOpt = $('resolution_type').querySelector('option[value="Returned to stock"]');
        returnOpt.disabled = d.source !== 'Existing inventory'; returnOpt.hidden = d.source !== 'Existing inventory';
        $('resolution_type').value = '';
        $('resolution_notes').value = '';
        $('detailError').classList.add('hidden');
        updateEffect();
        openModal('detailModal');
        if (focusAction === 'resolve') $('resolution_type').focus();
      }
      function updateEffect() {
        const d = state.selected; if (!d || d.status !== 'Open') { $('detailEffect').textContent = ''; return; }
        const t = $('resolution_type').value;
        const effects = {
          Replacement: `Adds ${plural(d.quantity)} of replacement stock.`,
          'Returned to stock': `Returns ${plural(d.quantity)} to available stock.`,
          Credit: 'Records supplier credit. Stock stays the same.'
        };
        $('detailEffect').textContent = effects[t] || '';
      }
      ctx.on($('resolution_type'), 'change', updateEffect);
      const showDetailError = msg => { $('detailError').textContent = msg; $('detailError').classList.remove('hidden'); };
      function needOwner(perm) { if (ctx.can(perm)) return false; ALL_MODALS.forEach(closeModal); openModal('approvalModal'); return true; }
      ctx.on($('detailResolve'), 'click', async () => {
        if (!state.selected || state.busy || needOwner('incidents.resolve')) return;
        if (!$('resolution_type').value) {
          showDetailError('Choose a resolution method.');
          $('resolution_type').focus();
          return;
        }
        state.busy = true;
        $('detailResolve').disabled = true;
        try {
          const d = await api('POST', `/api/defects/${state.selected.defect_id}/resolve`, { resolution_type: $('resolution_type').value, resolution_notes: $('resolution_notes').value });
          await reload(); await openDetail(d.defect_id); toast(`${d.issue_code} marked as Resolved (${d.resolution_type}).`);
        } catch (e) { showDetailError(e.message); }
        finally { state.busy = false; $('detailResolve').disabled = false; }
      });

      function openWriteOff() {
        const d = state.selected;
        if (!d || d.status !== 'Open' || state.busy || needOwner('incidents.write_off')) return;
        const facts = [['Product', d.product_name], ['Affected units', plural(d.quantity)],
          ['Recorded loss', fmt.peso(d.loss_value)], ['Additional stock adjustment', 'None']];
        $('writeOffFacts').innerHTML = facts.map(([label, value]) =>
          `<div class="flex justify-between gap-3"><dt class="text-muted">${label}</dt><dd class="text-right font-semibold">${esc(value)}</dd></div>`).join('');
        $('writeOffForm').reset();
        $('writeOffError').classList.add('hidden');
        $('writeOffDialog').showModal();
      }
      ctx.on($('detailWriteOff'), 'click', openWriteOff);
      ctx.on($('writeOffCancel'), 'click', () => { if (!state.busy) $('writeOffDialog').close(); });
      ctx.on($('writeOffDialog'), 'close', () => {
        if (!$('detailModal').classList.contains('is-open') && !$('writeOffDialog').open) state.selected = null;
      });
      ctx.on($('writeOffDialog'), 'cancel', e => { if (state.busy) e.preventDefault(); });
      ctx.on($('writeOffForm'), 'submit', async e => {
        e.preventDefault();
        const selected = state.selected;
        if (!selected || state.busy) return;
        state.busy = $('writeOffConfirm').disabled = $('writeOffCancel').disabled = true;
        try {
          const d = await api('POST', `/api/defects/${selected.defect_id}/write-off`, { resolution_notes: $('writeOffNotes').value });
          closeAll();
          await reload();
          toast(`${d.issue_code} written off.`);
        } catch (err) {
          $('writeOffError').textContent = err.message;
          $('writeOffError').classList.remove('hidden');
        } finally {
          state.busy = $('writeOffConfirm').disabled = $('writeOffCancel').disabled = false;
        }
      });
      ctx.on($('followupForm'), 'submit', async e => {
        e.preventDefault();
        const action = $('followup_action').value.trim(); if (!action) return;
        try { const d = await api('POST', `/api/defects/${state.selected.defect_id}/followups`, { action }); $('followup_action').value = ''; await openDetail(d.defect_id); toast('Follow-up added.'); }
        catch (err) { showDetailError(err.message); }
      });

      /* ---------- table wiring ---------- */
      ctx.on($('defectRows'), 'click', e => {
        const btn = e.target.closest('[data-action]');
        if (btn) {
          e.stopPropagation();
          const act = btn.dataset.action;
          if ((act === 'resolve' && needOwner('incidents.resolve')) || (act === 'writeoff' && needOwner('incidents.write_off'))) return;
          openDetail(btn.dataset.id, act);
          return;
        }
        const row = e.target.closest('[data-row]');
        if (row) openDetail(row.dataset.row);
      });
      ctx.on($('defectRows'), 'keydown', e => {
        if ((e.key === 'Enter' || e.key === ' ') && e.target.hasAttribute('data-row')) { e.preventDefault(); openDetail(e.target.dataset.row); }
      });
      ctx.on($('tableSearch'), 'input', e => { state.search = e.target.value; state.page = 1; renderTable(); });
      ctx.on($('statusTabs'), 'click', e => { const b = e.target.closest('[data-status]'); if (!b) return; state.status = b.dataset.status; state.page = 1; renderTable(); });
      ctx.on($('filterType'), 'change', e => { state.type = e.target.value; state.page = 1; renderTable(); });
      ctx.on($('filterSource'), 'change', e => { state.source = e.target.value; state.page = 1; renderTable(); });
      ctx.on($('filterMonth'), 'change', e => { state.month = e.target.value; state.page = 1; renderAll(); });
      ctx.on($('prevPage'), 'click', () => { state.page--; renderTable(); });
      ctx.on($('nextPage'), 'click', () => { state.page++; renderTable(); });
      ctx.root.querySelectorAll('[data-open-log]').forEach(b => ctx.on(b, 'click', openLogModal));

      $('tableSearch').value = state.search;
      renderAll();
      const id = ctx.params.get('id'), issue = ctx.params.get('issue');
      if (ctx.params.get('action') === 'log') { if (ctx.can('incidents.log')) openLogModal(); }
      else if (id) openDetail(id);
      else if (issue) { const d = defects.find(x => x.issue_code.toLowerCase() === issue.toLowerCase()); if (d) openDetail(d.defect_id); else toast(`${issue} was not found.`, 'info'); }
    }
  });
})();
