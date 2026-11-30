// Confidentiality clearance grant (#65): "Prüfen" opens the VE in a popup
// (images: picture-in-picture where supported); the grant dialog only submits once the exact name
// is typed (no paste/drop). Delegated on document and wired once: the AJAX
// .ca-main swap re-runs this script on every in-place form submit. After the
// grant round trip it restores the scroll position (and, after the passkey
// step-up, the open dialog).
(function() {
  if (window.caClearanceWired) return;
  window.caClearanceWired = true;

  function dialog() { return document.getElementById('clearance-dialog'); }

  function reset(dlg) {
    var input = dlg.querySelector('#clearance-confirm');
    input.value = '';
    dlg.querySelector('#clearance-submit').disabled = true;
  }

  function popup(src) {
    window.open(src, 'clearance-review', 'popup,width=520,height=720');
  }

  // PDFs always get a plain popup: the download is served with X-Frame-Options
  // and a sandbox CSP, so it can't render inside a PiP iframe (and we keep it
  // that way). Document PiP is only used for images, with the popup as fallback.
  function review(src, kind) {
    if (kind === 'pdf' || !('documentPictureInPicture' in window)) {
      popup(src);
      return;
    }
    documentPictureInPicture.requestWindow({width: 520, height: 720}).then(function(pip) {
      var el = pip.document.createElement('img');
      el.src = src;
      el.style.cssText = 'width:100%;height:100%;object-fit:contain;display:block;';
      pip.document.body.style.margin = '0';
      pip.document.body.append(el);
    }).catch(function() { popup(src); });
  }

  document.addEventListener('click', function(e) {
    var pipBtn = e.target.closest('[data-pip-src]');
    if (pipBtn) { review(pipBtn.dataset.pipSrc, pipBtn.dataset.pipKind); return; }
    var grantBtn = e.target.closest('[data-clearance-grant]');
    var dlg = dialog();
    if (grantBtn && dlg) {
      reset(dlg);
      dlg.querySelector('form').action = grantBtn.dataset.clearanceGrant;
      dlg.showModal();
      return;
    }
    if (e.target.closest('[data-clearance-cancel]') && dlg) dlg.close();
  });

  document.addEventListener('input', function(e) {
    if (e.target.id !== 'clearance-confirm') return;
    var dlg = dialog();
    dlg.querySelector('#clearance-submit').disabled = e.target.value.trim() !== dlg.dataset.name;
  });

  ['paste', 'drop', 'dragover'].forEach(function(type) {
    document.addEventListener(type, function(e) {
      if (e.target.id === 'clearance-confirm') e.preventDefault();
    });
  });

  // 'close' doesn't bubble — listen in the capture phase.
  document.addEventListener('close', function(e) {
    if (e.target.id === 'clearance-dialog') reset(e.target);
  }, true);

  // Every collapsible card on the page, in document order (ids aren't enough:
  // the nested ones have none).
  function cards() { return document.querySelectorAll('.ca-main details'); }

  // The grant submits natively (maybe via Keycloak's passkey step-up): send the
  // scroll position and which cards are open, so the page comes back as it was.
  document.addEventListener('submit', function(e) {
    var dlg = dialog();
    if (!dlg || !dlg.contains(e.target)) return;
    var all = cards(), open = [];
    all.forEach(function(d, i) { if (d.open) open.push(i); });
    e.target.querySelector('input[name=scroll_y]').value = Math.round(window.scrollY);
    e.target.querySelector('input[name=open_state]').value = all.length + ':' + open.join(',');
  }, true);

  // Back from the grant / step-up: restore the position, and after a successful
  // passkey reopen the dialog with the name already typed — one click left.
  var dlg = dialog();
  if (dlg && dlg.dataset.resumeScroll !== undefined) {
    // Cards first (they change the page height), then the scroll position. Only
    // when the page has the same cards as before, else nothing is reopened.
    var state = (dlg.dataset.resumeOpen || '').split(':'), all = cards();
    if (state.length === 2 && +state[0] === all.length) {
      var open = state[1] ? state[1].split(',').map(Number) : [];
      all.forEach(function(d, i) { d.open = open.indexOf(i) !== -1; });
    }
    window.scrollTo(0, +dlg.dataset.resumeScroll);
    if (dlg.dataset.resumeGrant) {
      dlg.querySelector('form').action = dlg.dataset.resumeGrant;
      dlg.showModal();
      dlg.querySelector('#clearance-confirm').value = dlg.dataset.name;
      var submit = dlg.querySelector('#clearance-submit');
      submit.disabled = false;
      submit.focus();
    }
    delete dlg.dataset.resumeScroll;
    delete dlg.dataset.resumeOpen;
    delete dlg.dataset.resumeGrant;
  }
})();
