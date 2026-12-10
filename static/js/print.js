/* Printable page helper for the report summary and the purchase order document
   (kept as a static file so the page works under the CSP script-src 'self').
   <body data-autoprint="0"> turns off the automatic print dialog (PO document opened with "View"). */
(function () {
  'use strict';
  var btn = document.getElementById('printBtn');
  if (btn) btn.addEventListener('click', function () { window.print(); });
  var close = document.getElementById('closeBtn');
  if (close) close.addEventListener('click', function () { window.close(); });
  if (document.body.getAttribute('data-autoprint') !== '0') {
    window.addEventListener('load', function () { setTimeout(function () { window.print(); }, 400); });
  }
})();
