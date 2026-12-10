/* Staff accounts page (Owner only). Every change is made by the server (/api/accounts...),
   which re-checks the Owner role, writes the audit log and invalidates affected sessions. */
(function () {
  'use strict';
  const { fmt, api, toast } = window.PetTrack;
  const { esc } = fmt;
  const BADGE = 'inline-flex items-center h-6 px-[11px] rounded-full text-[10px] font-semibold whitespace-nowrap ';
  const STATUS_CLS = { Active: 'bg-success-soft text-success', Pending: 'bg-brand-soft text-warning', Disabled: 'bg-line text-muted' };
  const MODALS = ['addModal', 'confirmModal', 'tempModal', 'usernameModal'];
  const BTN = 'h-8 rounded-[8px] border border-frame px-2.5 text-[11px] font-semibold whitespace-nowrap ';

  window.PetTrack.page('accounts', {
    init(ctx) {
      const $ = id => ctx.root.querySelector('#' + id);
      let users = ctx.data.users || [];
      const me = ctx.data.me;
      const state = { filter: 'all', q: '', busy: false, pending: null };

      function render() {
        const count = s => users.filter(u => u.account_status === s).length;
        $('countActive').textContent = count('Active');
        $('countPending').textContent = count('Pending');
        $('countDisabled').textContent = count('Disabled');
        $('countmust').textContent = users.filter(u => u.must_change_password && u.account_status === 'Active').length;
        ctx.$$('.tab-btn').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.filter === state.filter)));

        const q = state.q.toLowerCase();
        const rows = users.filter(u => (state.filter === 'all' || u.account_status === state.filter) &&
          (!q || (u.full_name + ' ' + u.username + ' ' + u.email).toLowerCase().includes(q)));
        $('accountRows').innerHTML = rows.map(u => {
          const self = u.user_id === me, owner = u.role === 'Owner';
          let primary = '';
          const actions = [];
          if (!self) {
            if (u.account_status === 'Pending') primary = `<button type="button" data-act="approve" data-id="${u.user_id}" class="${BTN}bg-brand hover:bg-brand-dark">Approve</button>`;
            if (u.account_status === 'Disabled') actions.push(`<button type="button" data-act="enable" data-id="${u.user_id}" class="${BTN}bg-white hover:bg-line">Enable</button>`);
            if (u.account_status !== 'Disabled') actions.push(`<button type="button" data-act="disable" data-id="${u.user_id}" class="${BTN}bg-white hover:bg-line">${u.account_status === 'Pending' ? 'Decline' : 'Disable'}</button>`);
            if (!owner && u.account_status === 'Active') actions.push(`<button type="button" data-act="reset" data-id="${u.user_id}" class="${BTN}bg-white hover:bg-line">Reset password</button>`);
          }
          actions.push(`<button type="button" data-act="username" data-id="${u.user_id}" class="${BTN}bg-white hover:bg-line">Username</button>`);
          const initials = esc(u.full_name.trim().split(/\s+/).slice(0, 2).map(word => Array.from(word)[0]).join('').toUpperCase());
          const avatar = u.has_photo ? `<img class="pt-avatar-photo" alt="" src="/account/photo/${u.user_id}">` : initials;
          const accountMenu = `<details class="text-right">
            <summary aria-label="Actions for ${esc(u.full_name)}" class="account-actions-summary ${BTN}bg-white hover:bg-line">More</summary>
            <div class="mt-2 flex flex-wrap justify-end gap-2">${actions.join('')}</div>
          </details>`;
          return `<div class="grid grid-cols-[minmax(0,5fr)_minmax(0,2fr)_minmax(0,2fr)_minmax(0,3fr)_minmax(0,4fr)] items-center gap-3 border-b border-line px-5 py-3 text-xs">
            <div class="flex min-w-0 items-center gap-3"><span class="pt-avatar" aria-hidden="true">${avatar}</span><div class="min-w-0"><div class="truncate font-semibold text-ink">${esc(u.full_name)} <span class="font-medium text-warning">@${esc(u.username)}</span></div><div class="truncate text-[11px] text-muted">${esc(u.email)}</div></div></div>
            <div>${esc(u.role)}${self ? '<span class="block text-[11px] font-semibold text-warning">You</span>' : ''}</div>
            <div class="flex flex-col items-start gap-1"><span class="${BADGE}${STATUS_CLS[u.account_status] || ''}">${esc(u.account_status)}</span>${u.must_change_password && u.account_status === 'Active' ? '<span class="text-[10px] text-warning whitespace-nowrap">Password change required</span>' : ''}</div>
            <div class="text-[11px] text-muted">${u.last_login_at ? fmt.dateTime(u.last_login_at) : 'Never'}</div>
            <div class="flex flex-wrap justify-end gap-2">${primary}${accountMenu}</div>
          </div>`;
        }).join('');
        $('emptyState').classList.toggle('hidden', rows.length > 0);
      }

      async function reload() {
        try { users = await api('GET', '/api/accounts'); } catch (e) { toast(e.message, 'error'); }
        render();
        if (window.PetTrack.refreshAlerts) window.PetTrack.refreshAlerts();
      }

      /* ---------- modals ---------- */
      const openModal = id => { $(id).classList.remove('hidden'); $(id).classList.add('flex', 'is-open'); document.body.classList.add('overflow-hidden'); };
      const closeModal = id => {
        $(id).classList.add('hidden'); $(id).classList.remove('flex', 'is-open');
        if (id === 'tempModal') $('tempValue').textContent = '';
        if (!MODALS.some(m => $(m).classList.contains('is-open'))) document.body.classList.remove('overflow-hidden');
      };
      MODALS.forEach(id => ctx.on($(id), 'click', e => { if (e.target === $(id) || e.target.closest('[data-close]')) closeModal(id); }));
      ctx.on(document, 'keydown', e => { if (e.key === 'Escape') MODALS.forEach(closeModal); });

      function showTemp(user, temp) {
        $('tempFor').textContent = `For ${user.full_name} · username ${user.username}`;
        $('tempValue').textContent = temp;
        openModal('tempModal');
      }
      ctx.on($('copyBtn'), 'click', async () => {
        try { await navigator.clipboard.writeText($('tempValue').textContent); toast('Copied to clipboard.'); }
        catch (e) { toast('Select the password and copy it manually.', 'error'); }
      });

      /* ---------- add staff ---------- */
      function clearErrors() {
        ctx.$$('#addForm [data-error]').forEach(el => { el.classList.add('hidden'); el.textContent = ''; });
        $('addError').classList.add('hidden');
      }
      let usernameEdited = false, suggestTimer = null;
      ctx.on($('addBtn'), 'click', () => { $('addForm').reset(); usernameEdited = false; clearErrors(); openModal('addModal'); $('newName').focus(); });
      ctx.on($('newUsername'), 'input', () => { usernameEdited = $('newUsername').value.trim() !== ''; });
      ctx.on($('newName'), 'input', () => {             // suggest a username from the name until the Owner types one
        if (usernameEdited) return;
        clearTimeout(suggestTimer);
        suggestTimer = ctx.setTimeout(async () => {
          const name = $('newName').value.trim();
          if (!name) { $('newUsername').value = ''; return; }
          try { const r = await api('GET', '/api/accounts/suggest-username?full_name=' + encodeURIComponent(name)); if (!usernameEdited) $('newUsername').value = r.username; }
          catch (e) { /* the server suggests one when saving anyway */ }
        }, 250);
      });
      ctx.on($('addForm'), 'submit', async e => {
        e.preventDefault();
        if (state.busy) return;
        clearErrors();
        state.busy = true; $('addSubmit').disabled = true;
        try {
          const res = await api('POST', '/api/accounts', { full_name: $('newName').value, username: $('newUsername').value, email: $('newEmail').value });
          closeModal('addModal');
          await reload();
          showTemp(res.user, res.temporary_password);
        } catch (err) {
          const fields = err.fields || {};
          Object.entries(fields).forEach(([k, v]) => { const el = ctx.$(`#addForm [data-error="${k}"]`); if (el) { el.textContent = v; el.classList.remove('hidden'); } });
          if (!Object.keys(fields).length) { $('addError').textContent = err.message; $('addError').classList.remove('hidden'); }
        } finally { state.busy = false; $('addSubmit').disabled = false; }
      });

      /* ---------- row actions ---------- */
      const COPY = {
        approve: ['Approve access?', u => `${u.full_name} will be able to sign in as Staff with the password they chose when requesting access.`, 'Approve'],
        enable: ['Enable account?', u => `${u.full_name} will be able to sign in again.`, 'Enable'],
        disable: ['Disable account?', u => u.account_status === 'Pending'
          ? `${u.full_name}'s access request will be declined. You can enable the account later if needed.`
          : `${u.full_name} will be signed out everywhere and cannot sign in until the account is enabled. Their past records are kept.`, 'Disable'],
        reset: ['Reset password?', u => `PetTrack will create a one-time temporary password for ${u.full_name}. Their current password stops working and they are signed out everywhere.`, 'Reset password']
      };
      ctx.on($('accountRows'), 'click', e => {
        const btn = e.target.closest('[data-act]');
        if (!btn) return;
        if (btn.closest('details')) btn.closest('details').open = false;
        const user = users.find(u => String(u.user_id) === btn.dataset.id);
        if (!user) return;
        if (btn.dataset.act === 'username') {
          state.pending = { act: 'username', user };
          $('unFor').textContent = `${user.full_name} currently signs in as “${user.username}”.`;
          $('unValue').value = user.username; $('unError').classList.add('hidden');
          openModal('usernameModal'); $('unValue').select();
          return;
        }
        const [title, text, label] = COPY[btn.dataset.act];
        state.pending = { act: btn.dataset.act, user };
        $('confirmTitle').textContent = title;
        $('confirmText').textContent = text(user);
        $('confirmBtn').textContent = label;
        openModal('confirmModal');
      });
      ctx.on($('confirmBtn'), 'click', async () => {
        if (state.busy || !state.pending) return;
        const { act, user } = state.pending;
        state.busy = true; $('confirmBtn').disabled = true;
        try {
          if (act === 'reset') {
            const res = await api('POST', `/api/accounts/${user.user_id}/reset-password`, {});
            closeModal('confirmModal');
            await reload();
            showTemp(user, res.temporary_password);
          } else {
            users = await api('POST', `/api/accounts/${user.user_id}/status`, { status: act === 'disable' ? 'Disabled' : 'Active' });
            closeModal('confirmModal');
            render();
            toast({ approve: 'Access approved.', enable: 'Account enabled.', disable: 'Account disabled.' }[act]);
            if (window.PetTrack.refreshAlerts) window.PetTrack.refreshAlerts();
          }
        } catch (err) { toast(err.message, 'error'); }
        finally { state.busy = false; $('confirmBtn').disabled = false; state.pending = null; }
      });

      ctx.on($('usernameForm'), 'submit', async e => {
        e.preventDefault();
        if (state.busy || !state.pending || state.pending.act !== 'username') return;
        const { user } = state.pending;
        state.busy = true; $('unSubmit').disabled = true;
        try {
          users = await api('POST', `/api/accounts/${user.user_id}/username`, { username: $('unValue').value });
          closeModal('usernameModal');
          render();
          const updated = users.find(u => u.user_id === user.user_id);
          toast(`${user.full_name} now signs in as “${updated ? updated.username : $('unValue').value}”.`);
          state.pending = null;
        } catch (err) { $('unError').textContent = err.message; $('unError').classList.remove('hidden'); }
        finally { state.busy = false; $('unSubmit').disabled = false; }
      });

      ctx.$$('.tab-btn').forEach(b => ctx.on(b, 'click', () => { state.filter = b.dataset.filter; render(); }));
      ctx.on($('accountSearch'), 'input', () => { state.q = $('accountSearch').value.trim(); render(); });
      if (['Pending', 'Active', 'Disabled'].includes(ctx.params.get('filter'))) state.filter = ctx.params.get('filter');
      render();
    }
  });
})();
