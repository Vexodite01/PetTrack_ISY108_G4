/* Deliveries page: list of approved/sent purchase orders and received deliveries, and the
   Receive delivery inspection form. Every line must satisfy accepted + damaged + missing = ordered.
   V5.1: only orders marked as sent ("Awaiting Delivery") can be received; the table shows current stock
   (read fresh from the database when a delivery is opened) and a projected "stock after" preview. The real
   balance is calculated by the server inside the receiving transaction and shown in the confirmation.
   Confirm -> POST /api/orders/<po_id>/receive (one database transaction on the server);
   Direct stock in (no PO, Owner only, provisional rule) -> POST /api/deliveries/direct.
   The "Stock received" dialog opens only after the server has committed the receipt. */
(function () {
  'use strict';
  const { fmt, api, toast, uuid } = window.PetTrack;
  const { esc } = fmt;
  const DIRECT_KEY = '__direct__';
  const QTY_CLS = 'h-[42px] w-[76px] rounded-[9px] border border-transparent bg-surface text-center text-sm font-semibold text-ink focus:outline-none focus:shadow-[0_0_0_2px_#926A08]';
  const SELECT_CLS = 'bg-surface rounded-xl px-4 py-2.5 text-sm font-medium w-full min-w-0 text-ink focus:outline-none focus:shadow-[0_0_0_2px_#926A08]';

  function badge(text, cls) {
    return `<span class="inline-flex items-center whitespace-nowrap rounded-full px-[18px] py-1.5 text-[10px] font-bold ${cls}">${text}</span>`;
  }

  window.PetTrack.page('inspection', {
    init(ctx) {
      const $ = id => ctx.root.querySelector('#' + id);
      let data = ctx.data;
      let catalog = null;                          // product options for direct stock in
      const state = {
        tab: ['awaiting', 'overdue', 'received', 'all'].includes(ctx.params.get('tab')) ? ctx.params.get('tab') : 'awaiting',
        search: ctx.params.get('q') || '', view: 'list', activeKey: null, drafts: {}, pending: null, busy: false
      };
      const canDirect = ctx.can('stock.direct_in');
      const findPO = n => data.awaiting.find(p => p.po_number === n);
      const receivable = () => data.awaiting.filter(p => p.receivable);
      const userLabel = `${ctx.user.name} · ${ctx.user.role}`;

      async function reload() {
        try { data = await api('GET', '/api/deliveries'); } catch (e) { toast(e.message, 'error'); }
        if (window.PetTrack.refreshAlerts) window.PetTrack.refreshAlerts();
      }

      /* ---------- list ---------- */
      function renderKPIs() {
        $('kpiAwaiting').textContent = data.kpis.awaiting;
        $('kpiAwaitingSub').textContent = data.kpis.not_sent ? `${data.kpis.not_sent} approved, not yet sent` : 'Sent to suppliers';
        $('kpiReceived').textContent = data.kpis.received_month;
        $('kpiDiscrepancies').textContent = data.kpis.open_discrepancies;
      }
      function renderTabs() {
        ctx.root.querySelectorAll('#tabs [data-tab]').forEach(b => {
          const on = b.dataset.tab === state.tab;
          b.classList.toggle('border-frame', on); b.classList.toggle('bg-brand', on);
          b.classList.toggle('border-transparent', !on); b.classList.toggle('bg-surface', !on); b.classList.toggle('hover:bg-line', !on);
          b.setAttribute('aria-selected', on ? 'true' : 'false');
        });
      }
      const isOverdue = po => po.expected_delivery_date && po.expected_delivery_date < data.today;
      function awaitingCard(po) {
        const summary = po.items.map(i => `${esc(i.product_name)} ×${i.ordered_qty}`).join(' · ') || 'No line items listed';
        const statusBadge = po.status === 'Approved' ? badge('Approved · not yet sent', 'bg-approved-soft text-approved') : badge('Awaiting Delivery', 'bg-brand-soft text-warning');
        return `<article class="flex flex-col gap-3 rounded-[15px] border border-frame bg-surface p-4 shadow-card sm:min-h-[147px] sm:flex-row sm:gap-[18px] sm:p-[19px] lg:pr-6" data-po="${esc(po.po_number)}">
          <div class="grid size-[42px] shrink-0 place-items-center rounded-[14px] bg-brand"><i data-lucide="truck" class="dashboard-icon size-5 text-navy"></i></div>
          <div class="flex min-w-0 flex-1 flex-col justify-between gap-4">
            <div>
              <h3 class="text-[15px] font-extrabold leading-tight text-ink">${esc(po.po_number)} · ${esc(po.supplier_name)}</h3>
              <p class="mt-2 text-xs text-ink">${summary}</p>
              <p class="mt-3 text-[11px] text-muted">Ordered ${fmt.dateLong(po.order_date)} &nbsp;•&nbsp; Expected ${fmt.dateLong(po.expected_delivery_date)}${po.delivery_reference ? ' &nbsp;•&nbsp; ' + esc(po.delivery_reference) : ''}</p>
            </div>
            <a href="/orders?po=${encodeURIComponent(po.po_number)}" class="w-fit text-xs font-medium text-ink hover:underline">View PO</a>
          </div>
          <div class="flex flex-wrap items-center justify-between gap-3 sm:flex-col sm:flex-nowrap sm:items-end sm:pb-2">
            <div class="flex flex-wrap gap-2">${statusBadge}${isOverdue(po) ? badge('Overdue', 'bg-danger-soft text-danger') : ''}</div>
            ${!po.receivable
              ? `<p class="max-w-[190px] text-right text-[11px] text-muted">Waiting for the owner to send the order and mark it as sent.</p>`
              : (ctx.can('deliveries.receive') ? `<button type="button" data-action="receive" data-po="${esc(po.po_number)}" class="h-10 shrink-0 whitespace-nowrap rounded-[11px] border border-frame bg-brand px-4 text-xs font-semibold text-ink transition-colors hover:bg-brand-dark lg:w-[150px]">Receive Items</button>` : '')}
          </div>
        </article>`;
      }
      function receivedCard(r) {
        const disc = r.damaged_qty + r.missing_qty > 0;
        const direct = r.source === 'Direct stock in';
        const title = direct ? `Direct Stock In · ${esc(r.supplier_name)}` : `${esc(r.po_number)} · ${esc(r.supplier_name)}`;
        const dates = direct ? `Received ${fmt.dateLong(r.received_date)} &nbsp;•&nbsp; No purchase order${r.direct_reason ? ' &nbsp;•&nbsp; ' + esc(r.direct_reason) : ''}`
          : `Ordered ${fmt.dateLong(r.order_date)} &nbsp;•&nbsp; Expected ${fmt.dateLong(r.expected_delivery_date)}`;
        return `<article class="flex flex-col gap-3 rounded-[15px] border border-frame bg-surface p-4 shadow-card sm:min-h-[147px] sm:flex-row sm:gap-[18px] sm:p-[19px] lg:pr-6">
          <div class="grid size-[42px] shrink-0 place-items-center rounded-[14px] bg-brand"><i data-lucide="truck" class="dashboard-icon size-5 text-navy"></i></div>
          <div class="flex min-w-0 flex-1 flex-col justify-between gap-4">
            <div>
              <h3 class="text-[15px] font-extrabold leading-tight text-ink">${title}</h3>
              <p class="mt-2 text-xs text-ink">${esc(r.item_summary) || 'No line items listed'}</p>
              <p class="mt-3 text-[11px] text-muted">${dates}</p>
              ${r.received_by_name ? `<p class="mt-1 text-[11px] text-muted">Received by ${esc(r.received_by_name)} · ${esc(r.received_by_role)}${r.received_at ? ' · ' + fmt.manilaTime(r.received_at) : ''}</p>` : ''}
              <p class="mt-1 text-[11px] text-muted">${r.accepted_qty} accepted${r.damaged_qty ? ' · ' + r.damaged_qty + ' damaged' : ''}${r.missing_qty ? ' · ' + r.missing_qty + ' missing' : ''}</p>
            </div>
            ${direct ? '' : `<a href="/orders?po=${encodeURIComponent(r.po_number)}" class="w-fit text-xs font-medium text-ink hover:underline">View PO</a>`}
          </div>
          <div class="flex flex-wrap items-center justify-between gap-3 sm:flex-col sm:flex-nowrap sm:items-end sm:pb-2">
            <div class="flex flex-wrap justify-end gap-2">${badge('Received', 'bg-success-soft text-success')}${disc ? badge('Discrepancy', 'bg-danger-soft text-danger') : ''}</div>
            <div class="text-right text-xs text-muted whitespace-nowrap">${esc(r.receipt_number)} · ${fmt.dateLong(r.received_date)}</div>
          </div>
        </article>`;
      }
      function renderList() {
        renderKPIs(); renderTabs();
        const q = state.search.trim().toLowerCase();
        const hay = (...parts) => !q || parts.join(' ').toLowerCase().includes(q);
        const aw = state.tab === 'received' ? [] : data.awaiting.filter(p => (state.tab !== 'overdue' || isOverdue(p)) && hay(p.po_number, p.supplier_name, p.delivery_reference, p.items.map(i => i.product_name + ' ' + i.sku).join(' ')));
        const rc = ['awaiting', 'overdue'].includes(state.tab) ? [] : data.received.filter(r => hay(r.po_number, r.supplier_name, r.delivery_reference, r.receipt_number, r.item_summary, r.source));
        const html = aw.map(awaitingCard).join('') + rc.map(receivedCard).join('');
        $('deliveriesList').innerHTML = html || `<div class="rounded-2xl bg-surface p-10 text-center text-sm text-muted">No deliveries ${q ? 'match “' + esc(state.search) + '”' : 'in this view'}.</div>`;
        window.PetTrack.icons($('deliveriesList'));
      }
      ctx.on($('tabs'), 'click', e => { const b = e.target.closest('[data-tab]'); if (!b) return; state.tab = b.dataset.tab; ctx.replaceUrl({ tab: state.tab }); renderList(); });
      ctx.on($('deliveriesList'), 'click', e => { const b = e.target.closest('[data-action="receive"]'); if (b) openReceive(b.dataset.po); });
      ctx.on(ctx.root, 'click', e => { if (e.target.closest('[data-action="stock-in"]')) openStockIn(); });

      function showList() {
        state.view = 'list'; state.activeKey = null;
        $('view-receive').classList.add('hidden'); $('view-list').classList.remove('hidden');
        ctx.replaceUrl({ po: null, action: null });
        renderList();
        window.scrollTo({ top: 0 });
      }
      function openStockIn() {
        const first = receivable()[0];
        if (first) openReceive(first.po_number);
        else if (canDirect) openReceive(DIRECT_KEY);
        else toast('There are no sent purchase orders to receive right now. Orders must be approved and marked as sent first.', 'info');
      }

      /* ---------- receive view ---------- */
      const blankItem = () => ({ po_item_id: null, product_id: null, sku: '', product_name: '', ordered_qty: 0, quantity_in_stock: 0 });
      const newDirectLine = () => ({ item: blankItem(), accepted_qty: 0, damaged_qty: 0, missing_qty: 0 });
      const isDirect = () => state.activeKey === DIRECT_KEY;
      function getDraft(key) {
        if (!state.drafts[key]) {
          const po = key === DIRECT_KEY ? null : findPO(key);
          state.drafts[key] = {
            received_date: data.today, supplier_id: po ? po.supplier_id : '', inspection_notes: '', direct_reason: '',
            inspection_confirmed: false, request_id: uuid(),
            lines: po ? po.items.map(it => ({ item: { ...it }, accepted_qty: it.ordered_qty, damaged_qty: 0, missing_qty: 0 })) : [newDirectLine()]
          };
        }
        return state.drafts[key];
      }
      const clamp = (v, max) => Math.max(0, Math.min(max, isNaN(v) ? 0 : v));
      function applyQty(line, field, raw) {            // keeps accepted + damaged + missing = ordered
        const ord = line.item.ordered_qty, v = clamp(raw, ord);
        if (field === 'accepted_qty') {
          line.accepted_qty = v; const rest = ord - v;
          if (line.damaged_qty > rest) line.damaged_qty = rest;
          line.missing_qty = rest - line.damaged_qty;
        } else if (field === 'damaged_qty') {
          line.damaged_qty = v; if (line.missing_qty + v > ord) line.missing_qty = ord - v;
          line.accepted_qty = ord - line.damaged_qty - line.missing_qty;
        } else {
          line.missing_qty = v; if (line.damaged_qty + v > ord) line.damaged_qty = ord - v;
          line.accepted_qty = ord - line.damaged_qty - line.missing_qty;
        }
      }
      function setOrdered(line, raw) {
        const ord = Math.max(0, isNaN(raw) ? 0 : raw);
        line.item.ordered_qty = ord;
        line.damaged_qty = Math.min(line.damaged_qty, ord);
        line.missing_qty = Math.min(line.missing_qty, ord - line.damaged_qty);
        line.accepted_qty = ord - line.damaged_qty - line.missing_qty;
      }
      const totals = d => d.lines.reduce((t, l) => { t.ordered += l.item.ordered_qty; t.accepted += l.accepted_qty; t.damaged += l.damaged_qty; t.missing += l.missing_qty; return t; }, { ordered: 0, accepted: 0, damaged: 0, missing: 0 });
      const qtyInput = (field, val, max) => `<input type="number" min="0" max="${max}" step="1" inputmode="numeric" name="${field}" data-field="${field}" value="${val}" class="${QTY_CLS}" aria-label="${field.replace('_qty', '')} quantity" />`;

      function buildRows(d) {
        $('lineRows').innerHTML = d.lines.map((l, i) => {
          const it = l.item;
          let productCell, orderedCell;
          if (isDirect()) {
            productCell = `<div class="flex items-center gap-2">
              <select name="product_id" data-field="product_id" aria-label="Product" class="${SELECT_CLS}"><option value="">Select product…</option>
                ${(catalog || []).map(c => `<option value="${c.product_id}"${c.product_id === it.product_id ? ' selected' : ''}>${esc(c.product_name)} · ${esc(c.sku)}</option>`).join('')}
              </select>
              <button type="button" data-remove class="grid size-8 shrink-0 place-items-center rounded-lg bg-surface hover:bg-line" aria-label="Remove item"><i data-lucide="x" class="size-4 text-navy"></i></button></div>`;
            orderedCell = `<input type="number" min="0" step="1" inputmode="numeric" name="ordered_qty" data-field="ordered_qty" value="${it.ordered_qty}" class="${QTY_CLS}" aria-label="delivered quantity" />`;
          } else {
            productCell = `<div class="text-xs font-bold text-ink">${esc(it.product_name)}${it.sku ? `<span class="mt-0.5 block text-[11px] font-normal text-muted">${esc(it.sku)}</span>` : ''}</div>`;
            orderedCell = `<div class="text-xs font-semibold text-ink">${it.ordered_qty}</div>`;
          }
          return `<div class="rv-grid min-h-[74px] border-b border-line py-3" data-line="${i}">
            <div class="min-w-0">${productCell}</div>
            <div class="text-xs font-semibold text-ink tabular-nums" data-cell="current"></div>
            <div>${orderedCell}</div>
            <div>${qtyInput('accepted_qty', l.accepted_qty, it.ordered_qty)}</div>
            <div>${qtyInput('damaged_qty', l.damaged_qty, it.ordered_qty)}</div>
            <div>${qtyInput('missing_qty', l.missing_qty, it.ordered_qty)}</div>
            <div class="whitespace-nowrap text-xs text-ink tabular-nums" data-cell="after"></div></div>`;
        }).join('');
        window.PetTrack.icons($('lineRows'));
      }
      function setInput(el, val) {
        if (document.activeElement === el && ((el.value === '' && val === 0) || (el.value !== '' && Number(el.value) === val))) return;
        el.value = val;
      }
      function renderSteps(step) {
        ctx.root.querySelectorAll('#rvSteps [data-step]').forEach(s => {
          const on = Number(s.dataset.step) === step;
          s.className = on ? 'font-semibold text-ink' : 'text-ink';
          if (on) s.setAttribute('aria-current', 'step'); else s.removeAttribute('aria-current');
        });
      }
      function updateReceiveUI() {
        const d = getDraft(state.activeKey), t = totals(d);
        d.lines.forEach((l, i) => {
          const row = $('lineRows').querySelector(`[data-line="${i}"]`); if (!row) return;
          if (isDirect()) setInput(row.querySelector('[data-field="ordered_qty"]'), l.item.ordered_qty);
          ['accepted_qty', 'damaged_qty', 'missing_qty'].forEach(f => {
            const el = row.querySelector(`[data-field="${f}"]`);
            el.max = l.item.ordered_qty; setInput(el, l[f]);
            const color = f === 'accepted_qty' ? 'bg-success-soft' : f === 'damaged_qty' && l[f] > 0 ? 'bg-danger-soft' : f === 'missing_qty' && l[f] > 0 ? 'bg-brand-soft' : 'bg-surface';
            el.classList.remove('bg-surface', 'bg-success-soft', 'bg-danger-soft', 'bg-brand-soft');
            el.classList.add(color);
            el.classList.toggle('border-frame', color !== 'bg-surface'); el.classList.toggle('border-transparent', color === 'bg-surface');
          });
          const cur = l.item.quantity_in_stock || 0, known = !!l.item.product_id;
          row.querySelector('[data-cell="current"]').textContent = known ? `${cur} units` : '—';
          // projected only: damaged and missing units never increase available stock
          row.querySelector('[data-cell="after"]').innerHTML = known
            ? `<span class="font-bold">${cur + l.accepted_qty}</span> units${l.accepted_qty ? ` <span class="text-success">(+${l.accepted_qty})</span>` : ''}`
            : '—';
        });
        const banner = $('rvBanner');
        if (t.damaged || t.missing) {
          const parts = []; if (t.damaged) parts.push(t.damaged + ' damaged'); if (t.missing) parts.push(t.missing + ' missing');
          banner.innerHTML = `<div class="flex items-center gap-3 rounded-xl border border-frame bg-danger-soft px-4 py-2.5 text-ink">
            <i data-lucide="triangle-alert" class="dashboard-icon size-5 text-navy" aria-hidden="true"></i>
            <div><p class="text-xs font-bold">${parts.join(' and ')} ${t.damaged + t.missing === 1 ? 'unit' : 'units'} will not be added to available stock.</p>
            <p class="mt-0.5 text-[11px] text-warning">A delivery discrepancy will be linked to ${isDirect() ? 'this direct stock in' : esc(state.activeKey)}. No active stock will be deducted.</p></div></div>`;
        } else {
          banner.innerHTML = `<div class="flex items-center gap-3 rounded-xl border border-frame bg-success-soft px-4 py-2.5 text-success">
            <i data-lucide="triangle-alert" class="dashboard-icon size-5 text-navy" aria-hidden="true"></i>
            <div><p class="text-xs font-bold">All ${t.accepted} ${t.accepted === 1 ? 'unit' : 'units'} accepted. No damaged or missing items.</p>
            <p class="mt-0.5 text-[11px]">Accepted quantities will be added to available inventory.</p></div></div>`;
        }
        $('rvSummaryMeta').textContent = `${t.ordered} ordered · ${t.damaged} damaged${t.missing ? ' · ' + t.missing + ' missing' : ''}`;
        $('rvUnitsToAdd').textContent = `${t.accepted} units to add`;
        renderSteps(d.inspection_confirmed ? 3 : (t.damaged || t.missing) ? 2 : 1);
        $('confirmBtn').classList.toggle('opacity-60', !d.inspection_confirmed || state.busy);
        $('confirmBtn').setAttribute('aria-disabled', d.inspection_confirmed && !state.busy ? 'false' : 'true');
        window.PetTrack.icons($('rvBanner'));
      }
      function fillPoSelect(key) {
        let opts = receivable().map(p => `<option value="${esc(p.po_number)}">${esc(p.po_number)}</option>`).join('');
        if (canDirect) opts += `<option value="${DIRECT_KEY}">Direct Stock In (No PO)</option>`;
        $('rvPo').innerHTML = opts;
        $('rvPo').value = key;
      }
      async function openReceive(key) {
        if (key !== DIRECT_KEY) {
          await reload();                       // fresh current stock and status from the database
          const po = findPO(key);
          if (!po) { toast(`${key} is not waiting for delivery (it may already be received or not yet approved).`, 'info'); showList(); return; }
          if (!po.receivable) { toast(`${key} is approved but not yet marked as sent to the supplier. The owner marks it as sent first.`, 'info'); showList(); return; }
          const d = state.drafts[key];          // keep typed quantities, refresh the stock figures
          if (d) d.lines.forEach(l => { const it = po.items.find(x => x.product_id === l.item.product_id); if (it) l.item.quantity_in_stock = it.quantity_in_stock; });
        }
        if (key === DIRECT_KEY) {               // fresh product list (and current stock) every time
          try { catalog = await api('GET', '/api/products/options'); } catch (e) { toast(e.message, 'error'); return; }
        }
        const prev = state.view === 'receive' && state.activeKey ? getDraft(state.activeKey) : null;
        state.view = 'receive'; state.activeKey = key;
        const d = getDraft(key);
        if (prev && prev !== d) d.received_date = prev.received_date;
        fillPoSelect(key);
        const po = findPO(key);
        if (key === DIRECT_KEY) {
          $('rvSupplier').classList.add('hidden'); $('rvSupplier').disabled = true;
          $('rvSupplierSelect').classList.remove('hidden'); $('rvSupplierSelect').disabled = false;
          $('rvSupplierSelect').innerHTML = '<option value="">Select supplier…</option>' + data.suppliers.map(s => `<option value="${s.supplier_id}">${esc(s.supplier_name)}</option>`).join('');
          $('rvSupplierSelect').value = d.supplier_id || '';
        } else {
          $('rvSupplierSelect').classList.add('hidden'); $('rvSupplierSelect').disabled = true;
          $('rvSupplier').classList.remove('hidden'); $('rvSupplier').disabled = false;
          $('rvSupplier').value = po.supplier_name;
        }
        $('rvDirectBox').classList.toggle('hidden', key !== DIRECT_KEY);
        $('rvDirectReason').value = d.direct_reason;
        $('rvDate').value = d.received_date; $('rvDate').max = data.today;
        $('rvBy').value = userLabel;
        $('rvNotes').value = d.inspection_notes;
        $('rvChecked').checked = d.inspection_confirmed;
        $('rvCheckError').classList.add('hidden'); $('rvFormError').classList.add('hidden');
        $('rvStatusBadge').textContent = key === DIRECT_KEY ? 'Direct Stock In' : 'Awaiting Delivery';
        $('addLineBtn').classList.toggle('hidden', key !== DIRECT_KEY); $('addLineBtn').classList.toggle('inline-flex', key === DIRECT_KEY);
        buildRows(d);
        $('view-list').classList.add('hidden'); $('view-receive').classList.remove('hidden');
        ctx.replaceUrl(key === DIRECT_KEY ? { action: 'stockin', po: null } : { po: key, action: null });
        updateReceiveUI();
        window.scrollTo({ top: 0 });
      }
      ctx.on($('backBtn'), 'click', showList);
      ctx.on($('rvPo'), 'change', e => openReceive(e.target.value));
      ctx.on($('rvSupplierSelect'), 'change', e => { getDraft(state.activeKey).supplier_id = e.target.value; });
      ctx.on($('rvDate'), 'change', e => { getDraft(state.activeKey).received_date = e.target.value; });
      ctx.on($('rvNotes'), 'input', e => { getDraft(state.activeKey).inspection_notes = e.target.value; });
      ctx.on($('rvDirectReason'), 'input', e => { getDraft(state.activeKey).direct_reason = e.target.value; });
      ctx.on($('receiveForm'), 'input', () => $('rvFormError').classList.add('hidden'));
      ctx.on($('rvChecked'), 'change', e => {
        getDraft(state.activeKey).inspection_confirmed = e.target.checked;
        if (e.target.checked) $('rvCheckError').classList.add('hidden');
        updateReceiveUI();
      });
      function onLineEvent(e) {
        const el = e.target.closest('[data-field]'); if (!el || !state.activeKey) return;
        const d = getDraft(state.activeKey);
        const line = d.lines[Number(el.closest('[data-line]').dataset.line)];
        const f = el.dataset.field;
        if (f === 'product_id') {
          const p = (catalog || []).find(c => c.product_id === Number(el.value));
          const qty = line.item.ordered_qty;
          line.item = p ? { po_item_id: null, product_id: p.product_id, sku: p.sku, product_name: p.product_name, ordered_qty: qty, quantity_in_stock: p.quantity_in_stock } : blankItem();
          line.item.ordered_qty = qty;
        } else {
          const n = el.value === '' ? 0 : parseInt(el.value, 10);
          if (f === 'ordered_qty') setOrdered(line, n); else applyQty(line, f, n);
          if (e.type === 'change') el.value = f === 'ordered_qty' ? line.item.ordered_qty : line[f];
        }
        updateReceiveUI();
      }
      ctx.on($('lineRows'), 'input', onLineEvent);
      ctx.on($('lineRows'), 'change', onLineEvent);
      ctx.on($('lineRows'), 'click', e => {
        const btn = e.target.closest('[data-remove]'); if (!btn || !isDirect()) return;
        const d = getDraft(DIRECT_KEY); const idx = Number(btn.closest('[data-line]').dataset.line);
        if (d.lines.length === 1) d.lines[0] = newDirectLine(); else d.lines.splice(idx, 1);
        buildRows(d); updateReceiveUI();
      });
      ctx.on($('addLineBtn'), 'click', () => { if (!isDirect()) return; const d = getDraft(DIRECT_KEY); d.lines.push(newDirectLine()); buildRows(d); updateReceiveUI(); });

      function showFormError(msg, focusId) {
        $('rvFormError').textContent = msg; $('rvFormError').classList.remove('hidden');
        if (focusId && $(focusId)) $(focusId).focus();
      }

      ctx.on($('receiveForm'), 'submit', async e => {
        e.preventDefault();
        if (state.busy) return;
        const key = state.activeKey, d = getDraft(key);
        if (!d.received_date) return showFormError('Please choose the date this shipment was received.', 'rvDate');
        if (d.received_date > data.today) return showFormError('Received date cannot be in the future.', 'rvDate');
        if (key === DIRECT_KEY) {
          if (!d.supplier_id) return showFormError('Please select a supplier.', 'rvSupplierSelect');
          if (!d.direct_reason.trim()) return showFormError('Enter the reason for receiving stock without a purchase order.', 'rvDirectReason');
          if (d.lines.some(l => !l.item.product_id || l.item.ordered_qty <= 0)) return showFormError('Choose a product and a quantity for every item.', 'addLineBtn');
        }
        if (!d.inspection_confirmed) { $('rvCheckError').classList.remove('hidden'); $('rvChecked').focus(); return; }
        state.busy = true; $('confirmBtn').disabled = true; $('confirmBtn').textContent = 'Saving…';
        const lines = d.lines.map(l => ({ product_id: l.item.product_id, ordered_qty: l.item.ordered_qty, accepted_qty: l.accepted_qty, damaged_qty: l.damaged_qty, missing_qty: l.missing_qty }));
        try {
          const body = { received_date: d.received_date, inspection_notes: d.inspection_notes, inspection_confirmed: true, lines, request_id: d.request_id };
          const result = key === DIRECT_KEY
            ? await api('POST', '/api/deliveries/direct', { ...body, supplier_id: Number(d.supplier_id), direct_reason: d.direct_reason })
            : await api('POST', `/api/orders/${findPO(key).po_id}/receive`, body);
          delete state.drafts[key];
          state.pending = result;
          openModal(result);
          reload();
        } catch (err) {
          showFormError(err.message);
          if (err.status === 409) { await reload(); }
        }
        state.busy = false; $('confirmBtn').disabled = false; $('confirmBtn').textContent = 'Confirm stock in';
        if (state.activeKey && state.view === 'receive' && state.drafts[state.activeKey]) updateReceiveUI();
      });

      /* ---------- confirmation modal ---------- */
      const modalRow = (label, value) => `<div class="grid grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)] items-start gap-3 text-[13px] leading-[18px]"><span class="text-muted">${label}</span><span class="font-semibold text-ink">${value}</span></div>`;
      function openModal(r) {
        const disc = r.damaged_qty + r.missing_qty > 0;
        const dialog = $('modalTitle').closest('[role="dialog"]');
        dialog.dataset.receipt = disc ? 'discrepancy' : 'clean';
        const units = n => n + (n === 1 ? ' unit' : ' units');
        if (disc) {
          $('modalTitle').textContent = 'Stock received. Shelves updated.';
          $('modalSub').textContent = r.is_direct ? `Receipt ${r.receipt_number} has been saved as a direct stock in (no purchase order).` : `Receipt ${r.receipt_number} has been saved against ${r.po_number}.`;
          let rows = modalRow('Accepted into inventory', units(r.accepted_qty)) + modalRow('Damaged / excluded', units(r.damaged_qty));
          if (r.missing_qty) rows += modalRow('Missing from delivery', units(r.missing_qty));
          rows += modalRow('Available ' + esc(r.lines.map(l => l.product_name).join(' / ')), r.lines.map(l => l.stock_after).join(' / ') + ' units');
          $('modalRows').innerHTML = rows;
        } else {
          $('modalTitle').textContent = 'Delivery received';
          $('modalSub').innerHTML = `<strong class="font-extrabold">${esc(r.is_direct ? 'Direct Stock In' : r.po_number)}</strong> · ${esc(r.supplier_name)} · ${esc(r.receipt_number)}`;
          $('modalAcceptedUnits').textContent = r.accepted_qty + (r.accepted_qty === 1 ? ' accepted unit added to inventory.' : ' accepted units added to inventory.');
        }
        const m = $('stockInModal');
        m.classList.remove('hidden'); m.classList.add('flex'); m.setAttribute('aria-hidden', 'false');
        document.body.classList.add('overflow-hidden');
        window.PetTrack.icons(m);
        $(disc ? 'modalClose' : 'modalTitle').focus();
      }
      function closeModal() {
        const m = $('stockInModal');
        m.classList.add('hidden'); m.classList.remove('flex'); m.setAttribute('aria-hidden', 'true');
        document.body.classList.remove('overflow-hidden');
        if (state.pending) {
          const p = state.pending; state.pending = null;
          state.tab = 'received'; showList();
          toast(`${p.is_direct ? 'Direct stock in' : p.po_number} marked as Received · ${p.receipt_number}`);
        }
      }
      ctx.on($('modalClose'), 'click', closeModal);
      ctx.on($('stockInModal'), 'click', e => { if (e.target === $('stockInModal')) closeModal(); });
      ctx.on(document, 'keydown', e => { if (e.key === 'Escape' && !$('stockInModal').classList.contains('hidden')) closeModal(); });

      /* ---------- init ---------- */
      renderList();
      const qpo = ctx.params.get('po');
      if (ctx.params.get('action') === 'stockin') { if (qpo) openReceive(qpo.toUpperCase()); else openStockIn(); }
      else if (qpo) openReceive(qpo.toUpperCase());
    }
  });
})();
