/* =====================================================================
   components.js | small shared UI parts (V5.1), loaded once from base.html.

   PetTrack.combobox(ctx, options)
     Searchable picker built on the pattern first used in Defective / Missing:
     type a product name or SKU, use the arrow keys / Enter / Escape, or click the chevron to
     see every eligible item. The real database id is kept in a hidden input; changing the text
     clears a stale selection. The list is positioned with `position: fixed` (appended to <body>)
     so it is never clipped by a modal or a scrolling table, and it is removed with the page
     (ctx.onDestroy) so HTMX navigation leaves nothing behind.

   PetTrack.exportPopover(ctx, options)
     Small "Export purpose (optional)" box shown under an Export button. The download only
     counts as done after the server returns the file (PetTrack.download).
   ===================================================================== */
(function () {
  'use strict';
  if (!window.PetTrack) return;
  const { fmt } = window.PetTrack;
  const esc = fmt.esc;
  let counter = 0;

  function combobox(ctx, opt) {
    const root = opt.root;
    const input = root.querySelector('.pt-combo-input');
    const hidden = root.querySelector('input[type="hidden"]');
    const toggle = root.querySelector('.pt-combo-toggle');
    const uid = 'ptc' + (++counter);
    const pop = document.createElement('div');
    pop.className = 'pt-combo-pop';
    pop.hidden = true;
    pop.innerHTML = `<ul class="pt-combo-list" role="listbox" id="${uid}-list"${opt.labelledBy ? ` aria-labelledby="${opt.labelledBy}"` : ''}></ul>` +
                    `<p class="pt-combo-empty" role="status" hidden></p>`;
    document.body.appendChild(pop);
    // Own listener group, so a picker can be removed on its own (e.g. a deleted purchase-order line)
    // as well as together with the page.
    const abort = new AbortController();
    const on = (target, type, fn, extra) => target.addEventListener(type, fn, Object.assign({ signal: abort.signal }, extra || {}));
    let destroyed = false;
    function destroy() { if (destroyed) return; destroyed = true; abort.abort(); pop.remove(); }
    ctx.onDestroy(destroy);
    const list = pop.querySelector('ul'), empty = pop.querySelector('.pt-combo-empty');

    const key = opt.key || (x => String(x.product_id));
    const label = opt.label || (x => x.product_name + (x.sku ? ' · ' + x.sku : ''));
    const searchText = opt.searchText || (x => label(x));
    const disabledReason = opt.disabled || (() => false);
    let selected = null, shown = [], active = -1;

    input.setAttribute('role', 'combobox');
    input.setAttribute('aria-autocomplete', 'list');
    input.setAttribute('aria-controls', uid + '-list');
    input.setAttribute('aria-expanded', 'false');
    input.setAttribute('autocomplete', 'off');
    if (toggle) { toggle.setAttribute('aria-controls', uid + '-list'); toggle.setAttribute('aria-expanded', 'false'); }

    const isOpen = () => !pop.hidden;
    const findByKey = k => (opt.items() || []).find(x => key(x) === String(k));

    function place() {
      const r = input.getBoundingClientRect();
      const vw = window.innerWidth, vh = window.innerHeight;
      const width = Math.min(Math.max(r.width, opt.minWidth || 280), vw - 16);
      const left = Math.max(8, Math.min(r.left, vw - width - 8));
      const below = vh - r.bottom - 8, above = r.top - 8;
      const up = below < 180 && above > below;
      const room = Math.max(120, Math.min(260, (up ? above : below) - 6));
      pop.style.width = width + 'px';
      pop.style.left = left + 'px';
      pop.style.top = up ? '' : (r.bottom + 4) + 'px';
      pop.style.bottom = up ? (vh - r.top + 4) + 'px' : '';
      list.style.maxHeight = room + 'px';
    }

    function setActive(i, scroll) {
      const items = list.children;
      if (active > -1 && items[active]) items[active].classList.remove('is-active');
      active = i;
      if (i > -1 && items[i]) {
        items[i].classList.add('is-active');
        input.setAttribute('aria-activedescendant', items[i].id);
        if (scroll) items[i].scrollIntoView({ block: 'nearest' });
      } else {
        input.removeAttribute('aria-activedescendant');
      }
    }

    function render(term) {
      const t = (term || '').trim().toLowerCase();
      const all = opt.items() || [];
      shown = all.filter(x => !t || searchText(x).toLowerCase().includes(t)).slice(0, opt.limit || 200);
      list.innerHTML = shown.map((x, i) => {
        const reason = disabledReason(x);
        const isSel = selected && key(selected) === key(x);
        const meta = reason || (opt.meta ? opt.meta(x) : '');
        const warn = reason || (opt.metaWarn && opt.metaWarn(x));
        return `<li id="${uid}-opt-${i}" class="pt-combo-opt" role="option" data-key="${esc(key(x))}" aria-selected="${isSel ? 'true' : 'false'}"${reason ? ' aria-disabled="true"' : ''}>
          <span class="pt-combo-name">${esc(opt.name ? opt.name(x) : x.product_name)}${opt.sku && opt.sku(x) ? ` <span class="pt-combo-sku">· ${esc(opt.sku(x))}</span>` : ''}</span>
          ${meta ? `<span class="pt-combo-meta${warn ? ' is-warn' : ''}">${esc(meta)}</span>` : ''}</li>`;
      }).join('');
      empty.textContent = opt.emptyText || 'No matches found.';
      empty.hidden = shown.length > 0;
      active = -1;
      const selIdx = selected ? shown.findIndex(x => key(x) === key(selected)) : -1;
      setActive(selIdx > -1 ? selIdx : shown.findIndex(x => !disabledReason(x)), true);
    }

    function open(term) {
      if (input.disabled) return;
      render(term);
      pop.hidden = false;
      input.setAttribute('aria-expanded', 'true');
      if (toggle) toggle.setAttribute('aria-expanded', 'true');
      place();
    }
    function close() {
      if (!isOpen()) return;
      pop.hidden = true;
      input.setAttribute('aria-expanded', 'false');
      if (toggle) toggle.setAttribute('aria-expanded', 'false');
      setActive(-1);
    }

    function select(item, silent) {
      selected = item || null;
      hidden.value = item ? key(item) : '';
      input.value = item ? label(item) : '';
      close();
      if (!silent && opt.onChange) opt.onChange(selected);
    }
    function chooseIndex(i) {
      const item = shown[i];
      if (!item || disabledReason(item)) return false;
      select(item);
      return true;
    }
    function move(step) {
      if (!shown.length) return;
      let i = active;
      for (let n = 0; n < shown.length; n++) {
        i = (i + step + shown.length) % shown.length;
        if (!disabledReason(shown[i])) { setActive(i, true); return; }
      }
    }

    on(input, 'input', () => {
      if (selected) {                     // typing changes the text, so the old selection is no longer valid
        selected = null; hidden.value = '';
        if (opt.onChange) opt.onChange(null);
      }
      open(input.value);
    });
    on(input, 'click', () => { if (!isOpen()) open(selected ? '' : input.value); });
    on(input, 'focus', () => { if (selected) input.select(); });
    on(input, 'keydown', e => {
      if (e.isComposing) return;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        if (!isOpen()) open(selected ? '' : input.value);
        else move(e.key === 'ArrowDown' ? 1 : -1);
      } else if (e.key === 'Enter') {
        if (isOpen()) {
          e.preventDefault();
          if (!chooseIndex(active)) {
            const enabled = shown.filter(x => !disabledReason(x));
            if (enabled.length === 1) select(enabled[0]);
          }
        }
      } else if (e.key === 'Escape') {
        if (isOpen()) { e.preventDefault(); e.stopPropagation(); close(); }
      } else if (e.key === 'Tab') {
        close();
      }
    });
    if (toggle) {
      on(toggle, 'mousedown', e => e.preventDefault());        // keep focus in the text field
      on(toggle, 'click', () => {
        if (isOpen()) { close(); input.focus(); return; }
        input.focus();
        open('');                                                    // show every eligible item
      });
    }
    on(list, 'mousedown', e => e.preventDefault());
    on(list, 'click', e => {
      const li = e.target.closest('[data-key]');
      if (li) chooseIndex(Array.prototype.indexOf.call(list.children, li));
    });
    on(document, 'pointerdown', e => {
      if (isOpen() && !root.contains(e.target) && !pop.contains(e.target)) close();
    });
    on(input, 'blur', () => setTimeout(() => {
      if (!destroyed && document.activeElement !== input && !pop.contains(document.activeElement)) close();
    }, 0));
    on(window, 'resize', () => { if (isOpen()) place(); });
    on(window, 'scroll', () => { if (isOpen()) place(); }, { capture: true, passive: true });

    return {
      input,
      get value() { return selected; },
      select(id, silent) { select(id === null || id === undefined || id === '' ? null : findByKey(id), silent); },
      clear(silent) { select(null, silent); },
      close,
      refresh() {                          // items changed (e.g. reloaded stock): keep the selection if still valid
        if (selected) {
          const again = findByKey(key(selected));
          if (again && !disabledReason(again)) { selected = again; input.value = label(again); }
          else select(null);
        }
        if (isOpen()) render(selected ? '' : input.value);
      },
      setDisabled(flag) { input.disabled = !!flag; if (toggle) toggle.disabled = !!flag; if (flag) close(); },
      destroy
    };
  }

  function exportPopover(ctx, opt) {
    const button = opt.button;
    const wrap = button.closest('.pt-export') || button.parentElement;
    const uid = 'pte' + (++counter);
    const pop = document.createElement('div');
    pop.className = 'pt-export-pop';
    pop.hidden = true;
    pop.setAttribute('role', 'dialog');
    pop.setAttribute('aria-label', opt.title || 'Export');
    pop.innerHTML = `<label class="pt-export-label" for="${uid}-purpose">Export purpose <span class="pt-combo-sku">(optional)</span></label>
      <input id="${uid}-purpose" class="pt-export-input" type="text" maxlength="120" autocomplete="off" placeholder="e.g. Monthly inventory review" />
      <p class="pt-export-hint">${esc(opt.hint || 'Saved in the activity log with this export.')}</p>
      <p class="pt-export-error" role="alert" hidden></p>
      <div class="pt-export-actions">
        <button type="button" class="pt-export-btn" data-export-cancel>Cancel</button>
        <button type="button" class="pt-export-btn pt-export-btn-primary" data-export-go>Download CSV</button>
      </div>`;
    wrap.appendChild(pop);
    const field = pop.querySelector('input'), error = pop.querySelector('.pt-export-error'), go = pop.querySelector('[data-export-go]');
    button.setAttribute('aria-haspopup', 'dialog');
    button.setAttribute('aria-expanded', 'false');
    let busy = false;

    function show(flag) {
      pop.hidden = !flag;
      button.setAttribute('aria-expanded', String(flag));
      if (flag) { error.hidden = true; ctx.setTimeout(() => field.focus(), 20); }
    }
    async function run() {
      if (busy) return;
      const purpose = field.value.replace(/\s+/g, ' ').trim();
      if (purpose.length > 120) { error.textContent = 'Keep the purpose under 120 characters.'; error.hidden = false; return; }
      busy = true; go.disabled = true; go.textContent = 'Preparing…';
      try {
        const result = await window.PetTrack.download(opt.buildUrl(purpose), 'text/csv');
        if (result) {
          show(false);
          field.value = '';
          window.PetTrack.toast(`${fmt.plural(result.rows, 'row')} exported to ${result.name}.`);
        }
      } catch (e) {
        error.textContent = e.message; error.hidden = false;      // never a false success message
      } finally {
        busy = false; go.disabled = false; go.textContent = 'Download CSV';
      }
    }
    ctx.on(button, 'click', e => { e.preventDefault(); show(pop.hidden); });
    ctx.on(pop.querySelector('[data-export-cancel]'), 'click', () => { show(false); button.focus(); });
    ctx.on(go, 'click', run);
    ctx.on(field, 'keydown', e => {
      if (e.key === 'Enter') { e.preventDefault(); run(); }
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); show(false); button.focus(); }
    });
    ctx.on(document, 'pointerdown', e => { if (!pop.hidden && !wrap.contains(e.target)) show(false); });
    return { close: () => show(false) };
  }

  window.PetTrack.combobox = combobox;
  window.PetTrack.exportPopover = exportPopover;
})();
