/* auth.js | Sign-in and request-access pages: show/hide password and the recovery dialog.
   Credentials are checked only by the server; nothing is stored in the browser. */
(function () {
  'use strict';
  function icons() { if (window.lucide) window.lucide.createIcons(); }
  document.addEventListener('DOMContentLoaded', function () {
    icons();
    var pass = document.getElementById('password');
    var toggle = document.getElementById('togglePassword');
    if (toggle && pass) {
      toggle.addEventListener('click', function () {
        var show = pass.type === 'password';
        pass.type = show ? 'text' : 'password';
        toggle.setAttribute('aria-pressed', show ? 'true' : 'false');
        toggle.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
        toggle.innerHTML = '<i data-lucide="' + (show ? 'eye' : 'eye-off') + '" class="size-4"></i>';
        icons();
      });
    }
    var loginForm = document.getElementById('loginForm');
    if (loginForm) {
      loginForm.addEventListener('submit', function (e) {
        var err = document.getElementById('loginError');
        var username = loginForm.elements.username.value.trim();
        if (!username || !loginForm.elements.password.value) {
          e.preventDefault();
          err.textContent = 'Enter your username and password.';
          err.classList.remove('hidden');
        }
      });
      ['input'].forEach(function (t) { loginForm.addEventListener(t, function () { document.getElementById('loginError').classList.add('hidden'); }); });
    }
    document.querySelectorAll('.password-toggle').forEach(function (button) {
      var input = document.getElementById(button.getAttribute('aria-controls'));
      var openEye = button.querySelector('[data-eye]'), closedEye = button.querySelector('[data-eye-off]');
      button.addEventListener('click', function () {
        var visible = input.type === 'password';
        input.type = visible ? 'text' : 'password';
        openEye.toggleAttribute('hidden', !visible);
        closedEye.toggleAttribute('hidden', visible);
      });
    });
    var modal = document.getElementById('recoveryModal');
    if (modal) {
      var openLink = document.getElementById('openRecovery');
      var back = document.getElementById('backToSignIn');
      var open = function () { modal.classList.remove('hidden'); modal.classList.add('flex'); document.body.classList.add('overflow-hidden'); back.focus(); };
      var close = function () { modal.classList.add('hidden'); modal.classList.remove('flex'); document.body.classList.remove('overflow-hidden'); openLink.focus(); };
      openLink.addEventListener('click', function (e) { e.preventDefault(); open(); });
      document.getElementById('closeRecovery').addEventListener('click', close);
      back.addEventListener('click', close);
      modal.addEventListener('click', function (e) { if (e.target === modal) close(); });
      document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !modal.classList.contains('hidden')) close(); });
    }
  });
})();
