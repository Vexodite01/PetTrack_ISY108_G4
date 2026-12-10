/* Reports & Insights page (Owner).
   Every figure comes from GET /api/reports, which calculates it from PostgreSQL on demand
   (stock_movements, sales, defect_logs, purchase_orders). Nothing is generated in the browser.
   CSV exports are produced by /reports/export.csv; the PDF summary is the printable page
   /reports/print, saved through the browser's "Save as PDF". */
(function () {
  'use strict';
  const { fmt, api, toast } = window.PetTrack;
  const { esc } = fmt;
  const RANGE_UNIT = { today: 'Units today', week: 'Units in the last 7 days', month: 'Units this month', all: 'Units all time', custom: 'Units in the selected period' };
  const MODALS = ['exportModal', 'readyModal'];

  function niceStep(v) {
    const steps = [1, 2, 4, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 5000, 10000];
    for (const s of steps) if (s >= v) return s;
    return Math.ceil(v);
  }
  function frame(W, H, L, T, B, yMax, step) {
    const ph = H - T - B; let g = '';
    for (let t = 0; t <= yMax; t += step) {
      const y = T + ph - (t / yMax) * ph;
      g += `<text x="${L - 14}" y="${y + 3.5}" text-anchor="end" font-size="10" class="fill-ink">${t}</text>` +
           `<line x1="${L}" x2="${W - 8}" y1="${y}" y2="${y}" class="stroke-line"/>`;
    }
    return g;
  }
  function barChart(list) {
    const W = 700, H = 224, L = 40, T = 12, B = 30, ph = H - T - B, pw = W - L - 8;
    const max = Math.max(1, ...list.map(x => Math.max(x.stock_in, x.stock_out)));
    const step = niceStep(max / 4), yMax = Math.ceil(max / step) * step;
    let s = `<svg viewBox="0 0 ${W} ${H}" class="w-full h-auto" role="img" aria-label="Stock in and stock out chart">` + frame(W, H, L, T, B, yMax, step);
    const gw = pw / list.length, bw = Math.min(24, gw * 0.3), skip = Math.ceil(list.length / 8);
    list.forEach((x, i) => {
      const cx = L + gw * i + gw / 2, hi = x.stock_in / yMax * ph, ho = x.stock_out / yMax * ph, lbl = fmt.dateShort(x.label);
      s += `<rect x="${cx - bw - 2.5}" y="${T + ph - hi}" width="${bw}" height="${hi}" rx="${Math.min(5, hi / 2)}" class="fill-brand"><title>${lbl} · Stock in: ${x.stock_in}</title></rect>` +
           `<rect x="${cx + 2.5}" y="${T + ph - ho}" width="${bw}" height="${ho}" rx="${Math.min(5, ho / 2)}" class="fill-ink"><title>${lbl} · Stock out: ${x.stock_out}</title></rect>`;
      if (i % skip === 0) s += `<text x="${cx}" y="${H - 10}" text-anchor="middle" font-size="10" class="fill-ink">${lbl}</text>`;
    });
    return s + '</svg>';
  }
  function lineChart(list) {
    const W = 700, H = 198, L = 37, T = 10, B = 34, ph = H - T - B, pw = W - L - 24;
    const max = Math.max(4, ...list.map(x => x.low));
    const step = niceStep(max / 3), yMax = Math.ceil(max / step) * step;
    let s = `<svg viewBox="0 0 ${W} ${H}" class="w-full h-auto" role="img" aria-label="Low-stock trend chart">` + frame(W, H, L, T, B, yMax, step);
    const pts = list.map((x, i) => ({
      x: list.length === 1 ? L + pw / 2 : L + 8 + (pw - 8) * i / (list.length - 1), y: T + ph - x.low / yMax * ph, v: x
    }));
    if (pts.length > 1) s += `<polyline fill="none" class="stroke-brand" stroke-width="4" stroke-linecap="round" stroke-linejoin="round" points="${pts.map(p => p.x + ',' + p.y).join(' ')}"/>`;
    const skip = Math.ceil(list.length / 8);
    pts.forEach((p, i) => {
      const lbl = fmt.dateShort(p.v.label);
      s += `<circle cx="${p.x}" cy="${p.y}" r="4.5" class="fill-ink"><title>${lbl} · ${fmt.plural(p.v.low, 'product')} below the current reorder threshold</title></circle>`;
      if (i % skip === 0) s += `<text x="${p.x}" y="${H - 10}" text-anchor="middle" font-size="10" class="fill-ink">${lbl}</text>`;
    });
    return s + '</svg>';
  }

  window.PetTrack.page('reports', {
    init(ctx) {
      const $ = id => ctx.root.querySelector('#' + id);
      const exportsMap = ctx.data.exports || {};
      const periods = ctx.data.periods;
      const state = { range: ctx.data.report.range, q: ctx.params.get('q') || '', busy: false };
      const pageDates = { from: ctx.params.get('from'), to: ctx.params.get('to') };
      let data = ctx.data.report;
      $('exportType').value = 'movements';
      let seq = 0, debounce = null;
      $('reportSearch').value = state.q;

      function rangeText(d, compact) {
        if (!d) return '';
        if (d.range === 'all') return 'All time · ' + fmt.dateLong(d.start) + ' – ' + fmt.dateLong(d.end);
        if (d.start === d.end) return fmt.dateLong(d.end);
        if (fmt.parts(d.start).y !== fmt.parts(d.end).y) return fmt.dateLong(d.start) + ' – ' + fmt.dateLong(d.end);
        const s = fmt.parts(d.start), e = fmt.parts(d.end);
        const mid = s.m === e.m && s.y === e.y ? String(e.d) : fmt.dateShort(d.end);
        return fmt.dateShort(d.start) + (compact ? '–' : ' – ') + mid + ', ' + e.y;
      }

      function render() {
        if (!data) return;
        const k = data.kpis;
        $('rangeLabel').textContent = rangeText(data, false);
        $('kpiValuation').textContent = fmt.pesoShort(k.inventory_value).replace('₱', '');
        $('kpiValuationSub').textContent = `Current stock · ${fmt.int(k.units_in_stock)} units`;
        $('reportSnapshotAt').textContent = fmt.manilaTime(data.snapshot_at);
        $('kpiIn').textContent = fmt.int(k.stock_in);
        $('kpiOut').textContent = fmt.int(k.stock_out);
        $('kpiDef').textContent = fmt.pesoShort(k.defect_value).replace('₱', '');
        ctx.$$('.kpi-unit').forEach(el => { el.textContent = RANGE_UNIT[data.range]; });
        ctx.$$('.range-opt').forEach(b => b.classList.toggle('bg-surface', b.dataset.range === data.range));

        $('moveSub').textContent = (data.weekly ? 'Weekly' : 'Daily') + ' comparison · ' + rangeText(data, true);
        $('moveChart').innerHTML = barChart(data.buckets);
        $('lowChart').innerHTML = lineChart(data.buckets);
        $('lowNow').textContent = data.low_now;

        const val = data.valuation.filter(v => Number(v.value) > 0);
        const vmax = Math.max(1, ...val.map(v => Number(v.value)));
        $('valuationList').innerHTML = val.length ? val.map((v, i) =>
          `<div><div class="flex justify-between gap-2 xl:pr-7 text-[11px] font-medium text-ink"><span>${esc(v.name)}</span><span>${fmt.pesoShort(v.value)}</span></div>` +
          `<div class="mt-1 h-1.5 rounded-full bg-surface"><div class="h-full rounded-full ${i === 0 ? 'bg-brand' : 'bg-ink'}" style="width:${(Number(v.value) / vmax * 100).toFixed(1)}%"></div></div></div>`
        ).join('') : '<p class="text-[11px] text-muted">No stock on hand matches this view.</p>';

        $('salesSummary').innerHTML = [
          ['Sales revenue', fmt.peso(k.sales_revenue)], ['Cost of goods sold', fmt.peso(k.cost_of_goods)],
          ['Gross profit', fmt.peso(k.gross_profit)], ['Sales recorded', fmt.int(k.sale_count)]
        ].map(([l, v]) => `<div><div class="text-muted">${l}</div><div class="mt-0.5 font-semibold text-ink">${v}</div></div>`).join('');

        const dmax = Math.max(1, ...data.defects.map(d => d.units));
        $('defectSub').textContent = fmt.plural(k.defect_units, 'affected unit') + ' · ' + rangeText(data, true);
        $('defectList').innerHTML = data.defects.map(d =>
          `<div class="grid grid-cols-[minmax(0,7fr)_minmax(0,10fr)_auto] items-center gap-3 text-[11px]"><span class="font-medium text-ink">${esc(d.issue_type)}</span>` +
          `<div class="h-[9px] rounded-full bg-surface"><div class="h-full rounded-full ${d.units === dmax && d.units > 0 ? 'bg-ink' : 'bg-brand'}" style="width:${(d.units / dmax * 100).toFixed(1)}%"></div></div>` +
          `<span class="w-5 text-right font-semibold text-ink">${d.units}</span></div>`
        ).join('');
      }

      async function load() {
        const my = ++seq;
        const custom = state.range === 'custom';
        ctx.replaceUrl({ range: state.range === 'week' ? null : state.range, q: state.q || null,
          from: custom ? pageDates.from : null, to: custom ? pageDates.to : null });
        const params = new URLSearchParams({ range: state.range, q: state.q });
        if (custom) { params.set('from', pageDates.from); params.set('to', pageDates.to); }
        try {
          const d = await api('GET', '/api/reports?' + params);
          if (my !== seq) return;               // a newer request has been sent; ignore this stale answer
          data = d; render();
        } catch (e) { if (my === seq) toast(e.message, 'error'); }
      }

      /* ---------- controls ---------- */
      function toggleRange(open, focusButton = false) {
        $('rangeMenu').classList.toggle('hidden', !open);
        $('rangeBtn').setAttribute('aria-expanded', String(open));
        if (focusButton) $('rangeBtn').focus();
      }
      ctx.on($('rangeBtn'), 'click', e => {
        e.stopPropagation();
        toggleRange($('rangeMenu').classList.contains('hidden'));
      });
      ctx.on(document, 'click', e => { if (!e.target.closest('#rangeMenu')) toggleRange(false); });
      ctx.$$('.range-opt').forEach(b => ctx.on(b, 'click', () => {
        state.range = b.dataset.range; toggleRange(false, true); load();
      }));
      ctx.on($('reportSearch'), 'input', () => {
        clearTimeout(debounce);
        debounce = ctx.setTimeout(() => { state.q = $('reportSearch').value.trim(); load(); }, 250);
      });

      /* ---------- export flow ---------- */
      const openModal = id => { $(id).classList.remove('hidden'); $(id).classList.add('flex', 'is-open'); document.body.classList.add('overflow-hidden'); };
      const closeModal = id => {
        $(id).classList.add('hidden'); $(id).classList.remove('flex', 'is-open');
        if (!MODALS.some(m => $(m).classList.contains('is-open'))) document.body.classList.remove('overflow-hidden');
      };
      MODALS.forEach(id => ctx.on($(id), 'click', e => { if (e.target === $(id) || e.target.closest('[data-close]')) closeModal(id); }));
      ctx.on(document, 'keydown', e => {
        if (e.key !== 'Escape') return;
        toggleRange(false, !$('rangeMenu').classList.contains('hidden'));
        MODALS.forEach(closeModal);
      });
      ctx.on($('doneBtn'), 'click', () => closeModal('readyModal'));

      const exportType = $('exportType'), exportRange = $('exportRange'), exportScope = $('exportScope');
      const exportFormat = $('exportFormat'), exportFrom = $('exportFrom'), exportTo = $('exportTo');
      const exportError = $('exportPurposeError');
      let exportSearch = '';

      function selection() {
        const report = exportType.value, range = exportRange.value;
        const snapshot = ['valuation', 'low_stock'].includes(report);
        const scoped = report === 'movements' && Boolean(exportSearch);
        const custom = !snapshot && range === 'custom';
        const [start, end] = custom ? [exportFrom.value, exportTo.value] : (periods[range] || []);
        const rangeLabel = snapshot ? 'Current Inventory Snapshot at export time'
          : start && end ? rangeText({ range, start, end }, false) : 'Enter a start and end date';
        const q = scoped && exportScope.value === 'view' ? exportSearch : '';
        return { report, range, snapshot, scoped, custom, start, end, q, rangeLabel };
      }
      function updateExportUi() {
        const sel = selection();
        $('exportPeriodGroup').classList.toggle('hidden', sel.snapshot);
        exportRange.disabled = sel.snapshot;
        $('exportDates').classList.toggle('hidden', !sel.custom);
        $('exportDates').classList.toggle('grid', sel.custom);
        exportFrom.disabled = exportTo.disabled = !sel.custom;
        exportFrom.required = exportTo.required = sel.custom;
        $('exportScopeGroup').classList.toggle('hidden', !sel.scoped);
        exportScope.disabled = !sel.scoped;
        const summaryOnly = sel.report === 'summary';
        $('exportFormatHint').classList.toggle('hidden', !summaryOnly);
        exportFormat.options[0].disabled = summaryOnly;
        if (sel.report === 'summary') exportFormat.value = 'pdf';
        const scopeNote = sel.q ? ` · Search filter “${sel.q}”` : '';
        const formatNote = exportFormat.value === 'pdf' ? ' Opens in a new tab for printing or saving as PDF.' : '';
        $('exportNote').textContent = sel.rangeLabel + scopeNote + '.' + formatNote;
      }

      ctx.on($('exportBtn'), 'click', () => {
        exportSearch = $('reportSearch').value.trim();
        exportRange.value = state.range;
        [exportFrom.value, exportTo.value] = state.range === 'custom'
          ? [pageDates.from, pageDates.to] : (periods[state.range] || [data.start, data.end]);
        exportFrom.max = exportTo.max = periods.today[1];
        exportScope.value = 'view';
        $('exportPurpose').value = '';
        exportError.classList.add('hidden');
        updateExportUi(); openModal('exportModal'); exportType.focus();
      });
      ctx.on($('exportForm'), 'change', updateExportUi);
      ctx.on($('exportForm'), 'submit', async e => {
        e.preventDefault();
        if (state.busy) return;
        exportError.classList.add('hidden');
        const sel = selection();
        if (sel.custom && sel.start > sel.end) {
          exportError.textContent = 'The start date must be on or before the end date.';
          exportError.classList.remove('hidden');
          exportFrom.focus();
          return;
        }
        const purpose = $('exportPurpose').value.trim();
        const qs = new URLSearchParams({ report: sel.report });
        if (!sel.snapshot) qs.set('range', sel.range);
        if (sel.custom) { qs.set('from', sel.start); qs.set('to', sel.end); }
        if (sel.q) qs.set('q', sel.q);
        if (sel.scoped) qs.set('scope', exportScope.value);
        if (purpose) qs.set('purpose', purpose);
        const label = `${exportsMap[sel.report]} · ${sel.rangeLabel}${sel.q ? ' · Search: ' + sel.q : ''}`;
        if (exportFormat.value === 'pdf') {
          const win = window.open('/reports/print?' + qs, '_blank');
          if (!win) { toast('Allow pop-ups for PetTrack to open the printable report.', 'error'); return; }
          win.opener = null;
          closeModal('exportModal');
          $('readySub').textContent = label;
          $('readyMsg').textContent = 'Choose “Save as PDF” in the print dialog to keep a copy.';
          openModal('readyModal');
          return;
        }
        state.busy = true; $('prepareBtn').disabled = true;
        try {
          const result = await window.PetTrack.download('/reports/export.csv?' + qs, 'text/csv');
          if (!result) return;
          closeModal('exportModal');
          $('readySub').textContent = label;
          $('readyMsg').textContent = `${fmt.plural(result.rows, 'row')} exported to ${result.name}.`;
          openModal('readyModal');
        } catch (error) {
          exportError.textContent = error.message;
          exportError.classList.remove('hidden');
        } finally {
          state.busy = false; $('prepareBtn').disabled = false;
        }
      });

      render();

    }
  });
})();
