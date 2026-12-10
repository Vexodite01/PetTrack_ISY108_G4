/* Overview page: the dashboard lists are rendered by the server from PostgreSQL.
   This module only drives the Product details drawer (GET /api/products/<id>). */
(function () {
  'use strict';
  const { fmt, api, toast } = window.PetTrack;

  const STOCK_BADGE = {
    'Out of stock': ['Out of Stock', 'bg-danger-soft text-danger'],
    'Critical': ['Critical', 'bg-danger-soft text-danger'],
    'Low stock': ['Low Stock', 'bg-brand-soft text-warning'],
    'Healthy': ['Healthy', 'bg-success-soft text-success']
  };
  const MOVE_LABEL = {
    'Sale recorded': 'Sale / stock out', 'Delivery received': 'Supplier delivery', 'Direct stock in': 'Direct stock in',
    'Inventory defect': 'Defect / missing', 'Replacement received': 'Supplier replacement', 'Returned to stock': 'Returned to stock',
    'Manual adjustment': 'Manual adjustment', 'Opening balance': 'Opening balance'
  };

  window.PetTrack.page('overview', {
    init(ctx) {
      const $ = ctx.byId;
      const stack = [];

      function openOverlay(id) {
        const el = $(id);
        el.classList.remove('hidden');
        el.setAttribute('aria-hidden', 'false');
        void el.offsetWidth;
        requestAnimationFrame(() => el.classList.add('is-open'));
        if (!stack.includes(id)) stack.push(id);
        document.body.classList.add('overflow-hidden');
      }
      function closeOverlay(id) {
        const el = $(id);
        if (!el) return;
        el.classList.remove('is-open');
        el.setAttribute('aria-hidden', 'true');
        const i = stack.indexOf(id); if (i > -1) stack.splice(i, 1);
        ctx.setTimeout(() => { if (!el.classList.contains('is-open')) el.classList.add('hidden'); }, 260);
        if (!stack.length) document.body.classList.remove('overflow-hidden');
      }

      async function openProduct(id) {
        let p;
        try { p = await api('GET', '/api/products/' + id); }
        catch (e) { toast(e.message, 'error'); return; }
        const [label, cls] = STOCK_BADGE[p.stock_status];
        $('pd_product_name').textContent = p.product_name;
        $('pd_sku_category').textContent = `${p.sku} · ${p.category}`;
        $('pd_status').innerHTML = `<span class="inline-flex h-7 min-w-[118px] items-center justify-center rounded-full px-3.5 text-[11px] font-bold whitespace-nowrap ${cls}">${fmt.esc(label)}</span>`;
        $('pd_quantity_in_stock').textContent = p.quantity_in_stock;
        $('pd_minimum_stock').textContent = `${p.minimum_stock} units`;
        $('pd_unit_price').textContent = fmt.peso(p.unit_price);
        $('pd_unit_cost').textContent = fmt.peso(p.unit_cost);
        $('pd_inventory_value').textContent = fmt.peso(p.inventory_value);
        $('pd_supplier').textContent = p.supplier_name || '—';
        const pend = p.pending_orders.filter(o => o.status !== 'Pending Approval');
        $('pd_notice').innerHTML = pend.length
          ? `<div class="rounded-xl border border-frame bg-brand-soft px-4 py-3"><div class="text-xs font-bold">Replenishment is on the way</div>
             <p class="mt-1.5 text-[11px] leading-4 text-muted">${pend.map(o => `${fmt.plural(o.quantity_ordered, 'unit')} ordered on ${fmt.esc(o.po_number)}.`).join(' ')} Inspect quantities before stocking in.</p></div>`
          : `<div class="rounded-xl border border-frame bg-surface px-4 py-3"><div class="text-xs font-bold">No replenishment on order</div>
             <p class="mt-1.5 text-[11px] leading-4 text-muted">There is no approved purchase order for this item. <a href="/orders?action=create&amp;sku=${encodeURIComponent(p.sku)}" class="font-medium text-warning underline">Create one from Orders</a> to restock.</p></div>`;
        $('pd_movements').innerHTML = p.movements.length ? p.movements.slice(0, 3).map(m => {
          const q = m.quantity_change, a = Math.abs(q);
          return `<div class="flex items-start justify-between gap-4 min-h-[47px] text-xs leading-5">
            <span>${fmt.dateShort(m.moved_at)} · ${fmt.esc(MOVE_LABEL[m.movement_type] || m.movement_type)}</span>
            <span class="font-medium whitespace-nowrap sm:pr-10">${q > 0 ? '+' : '−'}${fmt.plural(a, 'unit')}</span></div>`;
        }).join('') : '<p class="text-xs text-muted">No movements recorded yet.</p>';
        const btn = $('pd_receive_btn');
        btn.classList.remove('bg-brand', 'hover:bg-brand-dark', 'bg-surface', 'hover:bg-line', 'border-frame', 'border-transparent');
        if (pend.length) {
          btn.href = '/inspection?po=' + encodeURIComponent(pend[0].po_number);
          btn.textContent = 'Receive pending delivery';
          btn.classList.add('bg-brand', 'hover:bg-brand-dark', 'border-frame');
        } else {
          btn.href = '/orders?action=create&sku=' + encodeURIComponent(p.sku);
          btn.textContent = ctx.can('po.create') ? 'Create purchase order' : 'No pending delivery';
          btn.classList.add('bg-surface', 'hover:bg-line', 'border-transparent');
        }
        openOverlay('modal-product');
      }

      ctx.on(ctx.root, 'click', e => {
        const t = e.target.closest('[data-action]');
        if (!t) return;
        if (t.dataset.action === 'open-product') openProduct(Number(t.dataset.id));
        if (t.dataset.action === 'close') closeOverlay(t.closest('.ov').id);
        if (t.closest('#pd_receive_btn')) closeOverlay('modal-product');
      });
      ctx.on(ctx.root, 'click', e => { if (e.target.closest('#pd_receive_btn')) closeOverlay('modal-product'); });
      ctx.on(document, 'keydown', e => { if (e.key === 'Escape' && stack.length) closeOverlay(stack[stack.length - 1]); });
    }
  });
})();
