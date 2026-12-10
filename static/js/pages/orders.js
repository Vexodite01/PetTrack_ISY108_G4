/* Purchase Orders page.
   List data comes from PostgreSQL (embedded page data / GET /api/orders).
   Create -> POST /api/orders (server sets purchase costs and totals), approve/reject/send -> Owner-only endpoints.
   V5.1: searchable supplier and product pickers, "+ Add supplier" shortcut (Owner), official PO document
   (/orders/<PO>/document and .pdf, Owner) and a confirmation dialog before "Mark as sent".
   Status mapping for the list: Pending Approval = "Awaiting", Approved, Awaiting Delivery, Received, Rejected. */
(function () {
  'use strict';
  const { fmt, api, toast, uuid } = window.PetTrack;
  const { esc } = fmt;
  const peso = n => fmt.pesoShort(n);

  const BADGE = {
    'Awaiting': 'bg-brand-soft text-warning', 'Pending Approval': 'bg-brand-soft text-warning', 'Awaiting approval': 'bg-brand-soft text-warning',
    'Awaiting Delivery': 'bg-brand-soft text-warning', 'Approved': 'bg-approved-soft text-approved', 'Received': 'bg-success-soft text-success',
    'Rejected': 'bg-danger-soft text-danger', 'Cancelled': 'bg-danger-soft text-danger', 'Draft': 'bg-line text-muted'
  };
  const LIST_STATUS = { 'Pending Approval': 'Awaiting' };
  const STACK = ['modalSendConfirm', 'modalQuickSupplier', 'modalOwner', 'modalSubmitted', 'modalApproved', 'modalSuppliers', 'modalCreate', 'modalReceived', 'drawerReview', 'drawerDetail'];
  const TABS = {
    all: () => true,
    awaiting: p => p.status === 'Pending Approval',
    approved: p => p.status === 'Approved' || p.status === 'Awaiting Delivery',
    received: p => p.status === 'Received',
    drafts: p => p.status === 'Draft'
  };
  const PAGE_SIZE = 6;

  function badge(status, large) {
    const size = large ? 'h-7 px-3.5 text-xs' : 'h-6 px-3 text-[10px]';
    return `<span class="inline-flex ${size} items-center whitespace-nowrap rounded-full font-semibold ${BADGE[status] || 'bg-line text-muted'}">${esc(status)}</span>`;
  }

  window.PetTrack.page('orders', {
    init(ctx) {
      const $ = id => ctx.root.querySelector('#' + id);
      let orders = ctx.data.orders, suppliers = ctx.data.suppliers;
      let products = null;
      const pdfAvailable = !!ctx.data.pdf_available;
      const docUrl = (po, print) => '/orders/' + encodeURIComponent(po.po_number) + '/document' + (print ? '?print=1' : '');
      const thisMonth = window.PetTrack.session.today.slice(0, 7);
      const state = { tab: TABS[ctx.params.get('tab')] ? ctx.params.get('tab') : 'all', q: ctx.params.get('q') || '', month: ctx.params.get('month') || 'all', page: 1 };
      let highlightNo = null, highlightTimer, current = null;

      /* ---------- layers ---------- */
      function openLayer(id) {
        const el = $(id);
        clearTimeout(el._t);
        el.classList.remove('hidden');
        document.body.classList.add('overflow-hidden');
        requestAnimationFrame(() => requestAnimationFrame(() => el.classList.add('is-open')));
        const f = el.querySelector('[data-autofocus]');
        if (f) ctx.setTimeout(() => f.focus({ preventScroll: true }), 60);
      }
      function closeLayer(id, immediate = false) {
        const el = $(id);
        if (!el || el.classList.contains('hidden')) return;
        el.classList.remove('is-open');
        clearTimeout(el._t);
        const hide = () => {
          el.classList.add('hidden');
          if (!ctx.root.querySelector('.layer:not(.hidden)')) document.body.classList.remove('overflow-hidden');
        };
        if (immediate) hide();
        else el._t = ctx.setTimeout(hide, 220);
      }
      ctx.on(ctx.root, 'click', e => {
        const c = e.target.closest('[data-close]');
        if (!c) return;
        const layer = c.closest('.layer');
        if (layer && layer.id === 'modalQuickSupplier') returnToCreate();
        else if (layer) closeLayer(layer.id);
        if (layer?.id === 'modalApproved') ctx.replaceUrl({ po: null });
      });
      ctx.on(document, 'keydown', e => {
        if (e.key !== 'Escape') return;
        for (const id of STACK) {
          const el = $(id);
          if (el && !el.classList.contains('hidden')) {
            if (id === 'modalQuickSupplier') returnToCreate();
            else closeLayer(id);
            if (id === 'modalApproved') ctx.replaceUrl({ po: null });
            break;
          }
        }
      });

      /* ---------- list ---------- */
      async function reload() {
        try { const d = await api('GET', '/api/orders'); orders = d.orders; suppliers = d.suppliers; renderAll(); }
        catch (e) { toast(e.message, 'error'); }
        if (window.PetTrack.refreshAlerts) window.PetTrack.refreshAlerts();
      }
      function filtered() {
        const q = state.q.trim().toLowerCase();
        return orders.filter(p => TABS[state.tab](p) &&
          (state.month === 'all' || p.order_date.slice(0, 7) === state.month) &&
          (!q || p.po_number.toLowerCase().includes(q) || p.supplier_name.toLowerCase().includes(q)));
      }
      function renderMonthOptions() {
        const set = new Set(orders.map(p => p.order_date.slice(0, 7)));
        if (state.month !== 'all') set.add(state.month);
        $('monthFilter').innerHTML = '<option value="all">All months</option>' +
          [...set].sort().reverse().map(m => `<option value="${m}">${fmt.monthLabel(m)}</option>`).join('');
        $('monthFilter').value = state.month;
      }
      function renderKPIs() {
        $('kpiPending').textContent = orders.filter(TABS.awaiting).length;
        $('kpiApproved').textContent = orders.filter(TABS.approved).length;
        const toSend = orders.filter(p => p.status === 'Approved').length;
        const waiting = orders.filter(p => p.status === 'Awaiting Delivery').length;
        $('kpiApprovedSub').textContent = `${toSend} to send · ${waiting} awaiting delivery`;
        const scope = orders.filter(p => state.month === 'all' ? p.order_date.slice(0, 7) === thisMonth : p.order_date.slice(0, 7) === state.month);
        $('kpiMonthLabel').textContent = state.month === 'all' || state.month === thisMonth ? 'Orders this month' : 'Orders in ' + fmt.monthLabel(state.month);
        $('kpiMonth').textContent = scope.length;
        $('kpiMonthTotal').textContent = peso(scope.filter(p => p.status !== 'Rejected').reduce((s, p) => s + Number(p.total_amount), 0)) + ' total';
      }
      function renderTabs() {
        ctx.root.querySelectorAll('#tabs [data-tab]').forEach(b => {
          const on = b.dataset.tab === state.tab;
          b.classList.toggle('border-frame', on); b.classList.toggle('bg-brand', on);
          b.classList.toggle('border-transparent', !on); b.classList.toggle('bg-surface', !on); b.classList.toggle('hover:bg-line', !on);
          b.setAttribute('aria-selected', on ? 'true' : 'false');
        });
      }
      function renderTable() {
        const list = filtered();
        const pages = Math.max(1, Math.ceil(list.length / PAGE_SIZE));
        if (state.page > pages) state.page = pages;
        const slice = list.slice((state.page - 1) * PAGE_SIZE, state.page * PAGE_SIZE);
        $('poRows').innerHTML = slice.length ? slice.map(p => {
          const label = p.status === 'Pending Approval' ? 'Review PO' : 'View PO';
          const hl = p.po_number === highlightNo ? ' bg-brand-soft' : '';
          return `<div role="row" data-po="${esc(p.po_number)}" class="po-grid min-h-[47px] cursor-pointer border-b border-line px-3 text-xs transition-colors hover:bg-surface/70${hl}">
            <div class="font-black">${esc(p.po_number)}</div>
            <div class="truncate pr-3 font-semibold">${esc(p.supplier_name)}</div>
            <div>${fmt.datePad(p.order_date)}</div>
            <div>${p.item_count}</div>
            <div class="font-extrabold">${peso(p.total_amount)}</div>
            <div>${badge(LIST_STATUS[p.status] || p.status)}</div>
            <div><button type="button" data-action="open" class="whitespace-nowrap text-ink hover:underline">${label}</button></div>
          </div>`;
        }).join('') : `<div class="flex flex-col items-center gap-3 py-14 text-xs text-muted">
            <div>${orders.length ? 'No purchase orders match your filters.' : 'No purchase orders yet.'}</div>
            <button type="button" data-action="clear" class="rounded-[10px] bg-surface px-4 py-2.5 font-semibold text-ink hover:bg-line">Clear filters</button></div>`;
        const label = state.month === 'all' ? 'All months' : fmt.monthLabel(state.month);
        $('tableFooter').textContent = 'Recent purchase orders · ' + label + (list.length ? ' · Page ' + state.page + ' of ' + pages : '');
        const prev = $('prevPage'), next = $('nextPage');
        prev.disabled = state.page <= 1; next.disabled = state.page >= pages;
        [prev, next].forEach(b => { b.classList.toggle('opacity-40', b.disabled); b.classList.toggle('pointer-events-none', b.disabled); });
      }
      function renderAll() { renderMonthOptions(); renderTabs(); renderKPIs(); renderTable(); }
      function flashRow(no) {
        highlightNo = no; clearTimeout(highlightTimer); renderTable();
        highlightTimer = ctx.setTimeout(() => { highlightNo = null; renderTable(); }, 3500);
      }

      /* ---------- open a PO ---------- */
      async function openPO(no) {
        let po;
        try { po = await api('GET', '/api/orders/' + encodeURIComponent(no)); }
        catch (e) { toast(e.message, 'error'); return; }
        current = po;
        ctx.replaceUrl({ po: po.po_number, action: null, sku: null });
        if (po.status === 'Pending Approval') openReview(po);
        else if (po.status === 'Received') openReceived(po);
        else openDetail(po);
      }
      function renderActivity(id, po) {
        const labels = { 'Pending Approval': 'Submitted', Approved: 'Approved', Rejected: 'Rejected',
          'Awaiting Delivery': 'Marked as sent', Received: 'Received' };
        $(id).innerHTML = po.activity.filter(a => labels[a.to_status]).map(a => {
          const actor = [a.full_name, a.role && `(${a.role})`].filter(Boolean).join(' ');
          return `<li><strong>${labels[a.to_status]}</strong> · ${a.changed_at ? esc(fmt.manilaTime(a.changed_at)) : 'Time unavailable'}${actor ? ' · ' + esc(actor) : ''}</li>`;
        }).join('');
      }
      function openDetail(po) {
        $('dtNumber').textContent = po.po_number;
        $('dtBadge').innerHTML = badge(po.status, true);
        $('dtSupplier').textContent = po.supplier_name;
        $('dtOrderDate').textContent = fmt.datePad(po.order_date);
        $('dtExpected').textContent = fmt.datePad(po.expected_delivery_date);
        $('dtItems').innerHTML = po.items.map(i => `<li class="flex items-center justify-between gap-4 py-3">
          <span class="min-w-0 flex-1 truncate">${esc(i.product_name)} <span class="text-muted">· ${esc(i.sku)}</span></span>
          <span class="text-muted whitespace-nowrap">×${i.quantity_ordered} · ${peso(i.unit_cost)}</span>
          <span class="w-24 text-right font-medium">${peso(i.line_total)}</span></li>`).join('');
        $('dtTotal').textContent = peso(po.total_amount);
        renderActivity('dtActivity', po);
        $('dtRejection').textContent = po.rejection_reason || '';
        // Official document: after approval, Owner only (server checks again).
        const showDoc = po.document_available && ctx.can('po.document');
        $('dtDocument').classList.toggle('hidden', !showDoc);
        if (showDoc) {
          $('dtDocView').href = docUrl(po, false);
          $('dtDocPrint').href = docUrl(po, true);
          $('dtDocPdf').classList.toggle('hidden', !pdfAvailable);
        }
        const receivable = po.status === 'Awaiting Delivery';
        $('dtReceive').classList.toggle('hidden', !receivable || !ctx.can('deliveries.receive'));
        $('dtReceive').href = '/inspection?po=' + encodeURIComponent(po.po_number);
        const canSend = po.status === 'Approved' && ctx.can('po.send');
        $('dtSend').classList.toggle('hidden', !canSend); $('dtSend').classList.toggle('flex', canSend);
        $('dtSendNote').classList.toggle('hidden', !canSend);
        $('dtNotSent').classList.toggle('hidden', !(po.status === 'Approved' && !canSend));
        openLayer('drawerDetail');
      }
      let rejectTimer;
      function resetRejectBtn() {
        clearTimeout(rejectTimer);
        const b = $('rvReject');
        b.textContent = 'Reject'; b.classList.remove('bg-danger-soft', 'text-danger'); b.classList.add('bg-surface'); b.dataset.armed = '';
        $('rvRejectReason').classList.add('hidden');
      }
      function openReview(po) {
        resetRejectBtn();
        $('rvError').classList.add('hidden');
        $('rvNumber').textContent = po.po_number;
        $('rvBadge').innerHTML = badge('Awaiting approval', true);
        $('rvSupplier').textContent = po.supplier_name;
        $('rvCreatedBy').textContent = po.created_by_name + ' · ' + po.created_by_role;
        $('rvOrderDate').textContent = fmt.datePad(po.order_date);
        $('rvExpected').textContent = fmt.datePad(po.expected_delivery_date);
        $('rvItems').innerHTML = po.items.map(i => `<div class="review-items-grid py-4"><div class="font-medium">${esc(i.product_name)}</div><div>${i.quantity_ordered}</div><div>${peso(i.line_total)}</div></div>`).join('');
        $('rvTotal').textContent = peso(po.total_amount);
        renderActivity('rvActivity', po);
        openLayer('drawerReview');
      }
      function openReceived(po) {
        const r = po.receipt || { accepted_qty: 0, damaged_qty: 0, missing_qty: 0 };
        $('rcSub').textContent = `${po.po_number} · ${po.supplier_name}${po.receipt_number ? ' · ' + po.receipt_number : ''}${po.received_date ? ' · ' + fmt.dateLong(po.received_date) : ''}`;
        $('rcAccepted').textContent = r.accepted_qty + ' accepted unit' + (r.accepted_qty === 1 ? '' : 's') + ' added to inventory.';
        const issues = [];
        if (r.damaged_qty) issues.push(r.damaged_qty + ' damaged');
        if (r.missing_qty) issues.push(r.missing_qty + ' missing');
        $('rcNote').textContent = issues.length
          ? issues.join(' and ') + ' unit' + (r.damaged_qty + r.missing_qty === 1 ? '' : 's') + ' logged under Defective / Missing. Receipt saved in stock movement history.'
          : 'No discrepancies. Receipt saved in stock movement history.';
        const showDoc = po.document_available && ctx.can('po.document');
        $('rcDocLink').classList.toggle('hidden', !showDoc);
        if (showDoc) $('rcDocLink').href = docUrl(po, false);
        renderActivity('rcActivity', po);
        openLayer('modalReceived');
      }
      const ownerModal = () => openLayer('modalOwner');

      ctx.on($('rvApprove'), 'click', async () => {
        if (!ctx.can('po.approve')) { ownerModal(); return; }
        const btn = $('rvApprove'); btn.disabled = true;
        try {
          const po = await api('POST', `/api/orders/${current.po_id}/approve`);
          closeLayer('drawerReview', true);
          await reload(); flashRow(po.po_number);
          $('apPo').textContent = po.po_number; $('apTotal').textContent = peso(po.total_amount);
          current = po;
          openLayer('modalApproved');
        } catch (e) { $('rvError').textContent = e.message; $('rvError').classList.remove('hidden'); }
        btn.disabled = false;
      });
      ctx.on($('apContinue'), 'click', () => {
        closeLayer('modalApproved', true);
        openDetail(current);
      });
      ctx.on($('rvReject'), 'click', async () => {
        if (!ctx.can('po.reject')) { ownerModal(); return; }
        const b = $('rvReject');
        if (!b.dataset.armed) {
          b.dataset.armed = '1'; b.textContent = 'Confirm reject';
          b.classList.remove('bg-surface'); b.classList.add('bg-danger-soft', 'text-danger');
          $('rvRejectReason').classList.remove('hidden'); $('rvRejectReason').value = ''; $('rvRejectReason').focus();
          rejectTimer = ctx.setTimeout(resetRejectBtn, 15000);
          return;
        }
        const reason = $('rvRejectReason').value;
        resetRejectBtn();
        try {
          const po = await api('POST', `/api/orders/${current.po_id}/reject`, { reason });
          closeLayer('drawerReview');
          await reload();
          toast(po.po_number + ' was rejected. The request is kept in the order history.');
        } catch (e) { $('rvError').textContent = e.message; $('rvError').classList.remove('hidden'); }
      });
      /* Mark as sent: a deliberate confirmation. Printing or downloading the PO never marks it as sent. */
      ctx.on($('dtSend'), 'click', () => {
        if (!ctx.can('po.send')) { ownerModal(); return; }
        $('scPo').textContent = current.po_number;
        $('scError').classList.add('hidden');
        openLayer('modalSendConfirm');
      });
      ctx.on($('scConfirm'), 'click', async () => {
        const b = $('scConfirm'); if (b.disabled) return;
        b.disabled = true;
        try {
          const po = await api('POST', `/api/orders/${current.po_id}/send`);
          closeLayer('modalSendConfirm');
          current = po; await reload(); openDetail(po); flashRow(po.po_number);
          toast(`${po.po_number} recorded as sent. It is now awaiting delivery.`);
        } catch (e) { $('scError').textContent = e.message; $('scError').classList.remove('hidden'); }
        b.disabled = false;
      });
      ctx.on($('dtDocPdf'), 'click', async () => {
        const b = $('dtDocPdf'); if (b.disabled) return;
        b.disabled = true;
        try {
          const res = await window.PetTrack.download('/orders/' + encodeURIComponent(current.po_number) + '/document.pdf', 'application/pdf');
          if (res) toast(`${res.name} downloaded.`);
        } catch (e) { toast(e.message, 'error'); }
        b.disabled = false;
      });

      /* ---------- create PO (searchable supplier + product pickers) ---------- */
      let draft = null, createRequestId = null, creating = false, linePickers = [];
      const productById = id => (products || []).find(p => p.product_id === Number(id));
      const activeSuppliers = () => suppliers.filter(s => s.is_active);
      function setCreateError(msg) { $('createError').textContent = msg || ''; $('createError').classList.toggle('hidden', !msg); }

      const supplierPicker = window.PetTrack.combobox(ctx, {
        root: $('createSupplierPicker'), labelledBy: 'createSupplierLabel', items: activeSuppliers,
        key: x => String(x.supplier_id), label: x => x.supplier_name, name: x => x.supplier_name,
        meta: x => x.contact_person || '', searchText: x => [x.supplier_name, x.contact_person, x.phone].join(' '),
        minWidth: 300,
        emptyText: ctx.can('suppliers.manage') ? 'No supplier found. Use “+ Add supplier”.' : 'No supplier found. Ask the owner to add it.',
        onChange: x => { if (!draft) return; draft.supplier_id = x ? x.supplier_id : null; setCreateError(''); renderCreateRows(); }
      });

      async function openCreate(presetSku) {
        if (!ctx.can('po.create')) { ownerModal(); return; }
        try { products = await api('GET', '/api/products/options'); } catch (e) { toast(e.message, 'error'); return; }
        const active = activeSuppliers();
        if (!active.length && !ctx.can('suppliers.manage')) { toast('There are no active suppliers yet. Ask the owner to add one.', 'error'); return; }
        const preset = presetSku ? products.find(p => p.sku === presetSku.toUpperCase()) : null;
        const today = window.PetTrack.session.today;
        const presetSupplier = preset && active.find(s => s.supplier_id === preset.supplier_id);
        draft = {
          supplier_id: presetSupplier ? presetSupplier.supplier_id : null,
          expected: '',
          items: preset ? [{ product_id: preset.product_id, quantity: 1 }] : [{ product_id: '', quantity: 1 }]
        };
        createRequestId = uuid();
        $('createNumber').textContent = 'New order · PO number is assigned when you submit';
        supplierPicker.select(draft.supplier_id, true);
        $('createExpected').min = today;
        $('createExpected').value = draft.expected;
        setCreateError('');
        renderCreateRows();
        openLayer('modalCreate');
      }

      function orderedProducts() {
        const sid = Number(draft.supplier_id);
        return products.slice().sort((a, b) => ((b.supplier_id === sid) - (a.supplier_id === sid)) || a.product_name.localeCompare(b.product_name));
      }
      function renderCreateRows() {
        linePickers.forEach(p => p.destroy());
        linePickers = [];
        $('createRows').innerHTML = draft.items.map((it, idx) => {
          const prod = productById(it.product_id);
          return `<div class="line-grid py-1.5 text-xs" data-idx="${idx}">
            <div class="pt-combo min-w-0" data-picker>
              <input type="hidden" name="product_id" value="${prod ? prod.product_id : ''}">
              <input type="text" aria-label="Product ${idx + 1}" placeholder="Type a product name or SKU" class="pt-combo-input h-[46px] w-full min-w-0 rounded-xl border border-frame bg-surface px-3.5 text-xs font-semibold outline-none focus:shadow-[0_0_0_2px_#926A08]">
              <button type="button" class="pt-combo-toggle" tabindex="-1" aria-label="Show products"><i data-lucide="chevron-down"></i></button>
            </div>
            <input type="number" name="quantity" min="1" step="1" value="${it.quantity || ''}" aria-label="Quantity" class="h-[46px] w-full rounded-xl border border-frame bg-surface px-3 text-sm font-semibold outline-none focus:shadow-[0_0_0_2px_#926A08]">
            <div data-cost class="whitespace-nowrap">${prod ? peso(prod.unit_cost) : '—'}</div>
            <div data-sub class="whitespace-nowrap font-medium">${prod ? peso((it.quantity || 0) * prod.unit_cost) : '—'}</div>
            <button type="button" data-remove aria-label="Remove item ${idx + 1}" class="flex size-7 items-center justify-center rounded-lg text-muted hover:bg-surface hover:text-ink"><i data-lucide="x" class="h-4 w-4"></i></button>
          </div>`;
        }).join('') || '<div class="py-6 text-xs text-muted">No items yet. Use “+ Add item” to start the order.</div>';
        window.PetTrack.icons($('createRows'));
        $('createRows').querySelectorAll('[data-idx]').forEach(row => {
          const idx = Number(row.dataset.idx);
          const picker = window.PetTrack.combobox(ctx, {
            root: row.querySelector('[data-picker]'), items: orderedProducts, minWidth: 460,
            sku: p => p.sku,
            meta: p => `${p.quantity_in_stock} in stock · ${peso(p.unit_cost)}` + (draft.supplier_id && p.supplier_id !== Number(draft.supplier_id) ? ' · other supplier' : ''),
            searchText: p => p.product_name + ' ' + p.sku,
            // one line per product: products already on another line cannot be picked again
            disabled: p => draft.items.some((it, j) => j !== idx && String(it.product_id) === String(p.product_id)) ? 'Already on this order' : false,
            emptyText: 'No products match. Check the name or SKU.',
            onChange: p => { draft.items[idx].product_id = p ? p.product_id : ''; setCreateError(''); updateRow(row, idx); }
          });
          if (draft.items[idx].product_id) picker.select(draft.items[idx].product_id, true);
          linePickers.push(picker);
        });
        updateCreateTotals();
      }
      function updateRow(row, idx) {
        const it = draft.items[idx], prod = productById(it.product_id);
        row.querySelector('[data-cost]').textContent = prod ? peso(prod.unit_cost) : '—';
        row.querySelector('[data-sub]').textContent = prod ? peso((it.quantity || 0) * prod.unit_cost) : '—';
        updateCreateTotals();
      }
      function updateCreateTotals() {
        const valid = draft.items.filter(i => productById(i.product_id) && i.quantity > 0);
        const units = valid.reduce((s, i) => s + i.quantity, 0);
        const total = valid.reduce((s, i) => s + i.quantity * Number(productById(i.product_id).unit_cost), 0);
        $('createSummary').textContent = `${fmt.plural(valid.length, 'line item')} · ${fmt.plural(units, 'unit')}`;
        $('createTotal').textContent = peso(total);
      }
      ctx.on($('createExpected'), 'change', e => { draft.expected = e.target.value; });
      ctx.on($('createRows'), 'input', e => {
        if (e.target.name !== 'quantity') return;
        const row = e.target.closest('[data-idx]');
        const idx = Number(row.dataset.idx);
        draft.items[idx].quantity = Math.max(0, parseInt(e.target.value, 10) || 0);
        updateRow(row, idx);
      });
      ctx.on($('createRows'), 'click', e => {
        const rm = e.target.closest('[data-remove]'); if (!rm) return;
        draft.items.splice(Number(rm.closest('[data-idx]').dataset.idx), 1); renderCreateRows();
      });
      ctx.on($('addItemBtn'), 'click', () => {
        draft.items.push({ product_id: '', quantity: 1 }); setCreateError(''); renderCreateRows();
        const inputs = $('createRows').querySelectorAll('.pt-combo-input'); if (inputs.length) inputs[inputs.length - 1].focus();
      });
      ctx.on($('createForm'), 'submit', async e => {
        e.preventDefault();
        if (creating) return;
        if (!draft.supplier_id) return setCreateError('Choose a supplier from the list.');
        if (!draft.expected) return setCreateError('Set an expected delivery date.');
        if (draft.expected < window.PetTrack.session.today) return setCreateError('Expected delivery cannot be before the order date.');
        if (!draft.items.length) return setCreateError('Add at least one item.');
        if (draft.items.some(i => !productById(i.product_id))) return setCreateError('Select a product from the list for every line item.');
        if (draft.items.some(i => !(i.quantity > 0))) return setCreateError('Every line item needs a quantity of at least 1.');
        creating = true; $('createSubmit').disabled = true;
        try {
          const po = await api('POST', '/api/orders', {
            supplier_id: draft.supplier_id, expected_delivery_date: draft.expected, request_id: createRequestId,
            items: draft.items.map(i => ({ product_id: Number(i.product_id), quantity: i.quantity }))
          });
          state.tab = 'all'; state.q = ''; state.page = 1; state.month = 'all'; $('poSearch').value = '';
          closeLayer('modalCreate');
          await reload(); flashRow(po.po_number);
          const units = po.items.reduce((s, i) => s + i.quantity_ordered, 0);
          $('sbSub').textContent = po.po_number + ' is ready for the shop owner to review.';
          $('sbSupplier').textContent = `${po.supplier_name} · ${po.po_number}`;
          $('sbLines').textContent = po.items.length + ' / ' + units;
          $('sbTotal').textContent = peso(po.total_amount);
          openLayer('modalSubmitted');
        } catch (err) { setCreateError(err.message); if (err.status === 409) createRequestId = uuid(); }
        creating = false; $('createSubmit').disabled = false;
      });
      const createBtn = $('createPoBtn');
      if (createBtn) ctx.on(createBtn, 'click', () => openCreate());

      /* ---------- "+ Add supplier" from Create PO (Owner only; server checks suppliers.manage) ---------- */
      function returnToCreate(supplier) {
        if (!supplier && $('qsSubmit').disabled) return;
        closeLayer('modalQuickSupplier', true);
        openLayer('modalCreate');
        if (supplier) supplierPicker.select(supplier.supplier_id);
      }

      const quickBtn = $('quickSupplierBtn');
      if (quickBtn && $('modalQuickSupplier')) {
        ctx.on(quickBtn, 'click', () => {
          $('quickSupplierForm').reset(); $('qsError').classList.add('hidden');
          closeLayer('modalCreate', true);
          openLayer('modalQuickSupplier');
          ctx.setTimeout(() => $('quickSupplierForm').elements.supplier_name.focus(), 80);
        });
        ctx.on($('quickSupplierForm'), 'submit', async e => {
          e.preventDefault();
          const f = $('quickSupplierForm').elements, b = $('qsSubmit');
          if (b.disabled) return;
          if (!f.supplier_name.value.trim()) { $('qsError').textContent = 'Enter the supplier name.'; $('qsError').classList.remove('hidden'); return; }
          b.disabled = true;
          try {
            const row = await api('POST', '/api/suppliers', { supplier_name: f.supplier_name.value, contact_person: f.contact_person.value,
              phone: f.phone.value, email: f.email.value, address: f.address.value });
            suppliers = suppliers.concat([row]).sort((a, c) => a.supplier_name.localeCompare(c.supplier_name));
            returnToCreate(row);
            toast(`${row.supplier_name} added and selected.`);
          } catch (err) { $('qsError').textContent = err.fields?.email || err.message; $('qsError').classList.remove('hidden'); }
          b.disabled = false;
        });
      }

      /* ---------- suppliers (Owner) ---------- */
      let savedSupplierId = null;
      function renderSuppliers() {
        $('supplierList').innerHTML = suppliers.map(s => `<button type="button" data-supplier="${s.supplier_id}" class="flex w-full items-center justify-between gap-3 px-4 py-3 text-left hover:bg-surface${s.supplier_id === savedSupplierId ? ' bg-brand-soft' : ''}">
          <span class="min-w-0"><span class="block truncate font-semibold">${esc(s.supplier_name)}</span><span class="block truncate text-muted">${esc([s.contact_person, s.phone, s.email].filter(Boolean).join(' · ') || 'No contact details')}</span></span>
          ${s.is_active ? '<span class="shrink-0 rounded-full bg-success-soft px-2.5 py-1 text-[10px] font-semibold text-success">Active</span>' : '<span class="shrink-0 rounded-full bg-line px-2.5 py-1 text-[10px] font-semibold text-muted">Inactive</span>'}
        </button>`).join('') || '<div class="px-4 py-6 text-muted">No suppliers yet.</div>';
      }
      function fillSupplierForm(s) {
        const f = $('supplierForm').elements;
        f.supplier_id.value = s ? s.supplier_id : '';
        ['supplier_name', 'contact_person', 'phone', 'email', 'address'].forEach(k => { f[k].value = s ? (s[k] || '') : ''; });
        f.is_active.checked = s ? s.is_active : true;
        $('supFormTitle').textContent = s ? 'Edit supplier' : 'Add a supplier';
        $('supError').classList.add('hidden');
      }
      const supBtn = $('suppliersBtn');
      if (supBtn) ctx.on(supBtn, 'click', () => {
        savedSupplierId = null; $('supSaved').textContent = '';
        renderSuppliers(); fillSupplierForm(null); openLayer('modalSuppliers');
      });
      ctx.on($('supplierList'), 'click', e => {
        const b = e.target.closest('[data-supplier]'); if (!b) return;
        fillSupplierForm(suppliers.find(s => s.supplier_id === Number(b.dataset.supplier)));
      });
      ctx.on($('supReset'), 'click', () => fillSupplierForm(null));
      ctx.on($('supplierForm'), 'submit', async e => {
        e.preventDefault();
        const f = $('supplierForm').elements;
        const body = { supplier_name: f.supplier_name.value, contact_person: f.contact_person.value, phone: f.phone.value,
          email: f.email.value, address: f.address.value, is_active: f.is_active.checked };
        const button = $('supSubmit');
        if (button.disabled) return;
        button.disabled = true;
        $('supSaved').textContent = '';
        $('supError').classList.add('hidden');
        try {
          const editing = f.supplier_id.value;
          const row = editing ? await api('PATCH', '/api/suppliers/' + editing, body) : await api('POST', '/api/suppliers', body);
          savedSupplierId = row.supplier_id;
          suppliers = suppliers.filter(s => s.supplier_id !== row.supplier_id).concat(row)
            .sort((a, b) => a.supplier_name.localeCompare(b.supplier_name));
          renderSuppliers(); fillSupplierForm(null);
          $('supSaved').textContent = `${row.supplier_name} ${editing ? 'updated' : 'added'}.`;
          const list = $('supplierList');
          const item = list.querySelector(`[data-supplier="${savedSupplierId}"]`);
          list.scrollTop = item.offsetTop - list.offsetTop;
        } catch (err) { $('supError').textContent = err.fields?.email || err.message; $('supError').classList.remove('hidden'); }
        finally { button.disabled = false; }
      });

      /* ---------- table wiring ---------- */
      ctx.on($('poRows'), 'click', e => {
        if (e.target.closest('[data-action="clear"]')) { state.tab = 'all'; state.q = ''; state.month = 'all'; state.page = 1; $('poSearch').value = ''; renderAll(); return; }
        const row = e.target.closest('[data-po]');
        if (row) openPO(row.dataset.po);
      });
      ctx.on($('tabs'), 'click', e => { const b = e.target.closest('[data-tab]'); if (!b) return; state.tab = b.dataset.tab; state.page = 1; renderTabs(); renderTable(); });
      ctx.on($('poSearch'), 'input', e => { state.q = e.target.value; state.page = 1; renderTable(); });
      ctx.on($('monthFilter'), 'change', e => { state.month = e.target.value; state.page = 1; renderKPIs(); renderTable(); });
      ctx.on($('prevPage'), 'click', () => { if (state.page > 1) { state.page--; renderTable(); } });
      ctx.on($('nextPage'), 'click', () => { state.page++; renderTable(); });
      ['drawerDetail', 'drawerReview', 'modalReceived'].forEach(id => ctx.on($(id), 'click', e => { if (e.target.closest('[data-close]')) ctx.replaceUrl({ po: null }); }));

      $('poSearch').value = state.q;
      renderAll();
      const poParam = ctx.params.get('po');
      if (poParam) openPO(poParam);
      else if (ctx.params.get('action') === 'create') openCreate(ctx.params.get('sku'));
    }
  });
})();
