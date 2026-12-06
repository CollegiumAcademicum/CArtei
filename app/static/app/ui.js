// Small UI behaviors declared with data-* attributes instead of inline on*=
// handlers, which the CSP blocks. Listeners sit on document, so they keep
// working on content swapped in by the AJAX form handler in base.html.
(function () {
  "use strict";

  // data-autosubmit on an input/select: submit its form on change (native submit),
  // so filters apply without a button (#209). Dates wait a moment and skip
  // half-typed years (typing "2026" passes 0002, 0020, 0202); text fields submit
  // on change (leaving the field) or Enter.
  var dateTimer;
  document.addEventListener("change", function (e) {
    var f = e.target;
    if (!f.matches("[data-autosubmit]")) return;
    if (f.type !== "date") { f.form.submit(); return; }
    clearTimeout(dateTimer);
    if (f.value && f.value.slice(0, 4) < "1900") return;
    dateTimer = setTimeout(function () { f.form.submit(); }, 800);
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && e.target.matches("input[data-autosubmit]")) {
      e.preventDefault();
      e.target.form.submit();
    }
  });

  // data-dirty-form: .is-dirty while any field differs from the value it loaded with
  // (the browser's own defaultValue/defaultChecked/defaultSelected); a type="reset"
  // button reverts. CSS shows the form's .ca-dirty-actions only while dirty.
  function fieldDirty(f) {
    if (f.type === "checkbox" || f.type === "radio") return f.checked !== f.defaultChecked;
    if (f.tagName === "SELECT") {
      return Array.prototype.some.call(f.options, function (o, i) {
        return o.selected !== (o.defaultSelected || (!f.multiple && i === 0 && !f.querySelector("option[selected]")));
      });
    }
    return f.type !== "hidden" && f.type !== "file" && "defaultValue" in f && f.value !== f.defaultValue;
  }
  function markDirty(form) {
    if (form && form.matches("[data-dirty-form]")) {
      form.classList.toggle("is-dirty", Array.prototype.some.call(form.elements, fieldDirty));
    }
  }
  ["input", "change"].forEach(function (type) {
    document.addEventListener(type, function (e) { markDirty(e.target.form); });
  });
  document.addEventListener("reset", function (e) {
    setTimeout(function () { markDirty(e.target); });  // fields reset after the event
  });

  // data-signer-date="field" on a GmbH signer <select> (_gmbh_signer_select.html, #227):
  // options carry data-terms ("start..end" ISO, open end empty, space-separated).
  // Grey out who couldn't sign on the form's date field, and make an already-picked
  // ineligible signer invalid so the browser blocks submit. The server checks again.
  function eligible(terms, day) {
    return terms.split(" ").some(function (t) {
      var p = t.split("..");
      return p[0] <= day && (!p[1] || day <= p[1]);
    });
  }
  function checkSigner(sel) {
    var day = sel.form.elements[sel.dataset.signerDate].value;
    Array.prototype.forEach.call(sel.options, function (o) {
      if (o.value) o.disabled = !!day && !eligible(o.dataset.terms || "", day);
    });
    var picked = sel.options[sel.selectedIndex];
    sel.setCustomValidity(picked && picked.disabled ? sel.dataset.msgNotSigner : "");
  }
  ["input", "change"].forEach(function (type) {
    document.addEventListener(type, function (e) {
      if (e.target.form) e.target.form.querySelectorAll("select[data-signer-date]").forEach(checkSigner);
    });
  });

  // data-collapse-mobile on a <details open>: start collapsed on phones (long lists).
  if (window.matchMedia("(max-width: 768px)").matches) {
    document.querySelectorAll("details[data-collapse-mobile]").forEach(function (d) { d.open = false; });
  }

  document.addEventListener("click", function (e) {
    var el;
    // data-toggle-hidden="id": show/hide the element with that id.
    if ((el = e.target.closest("[data-toggle-hidden]"))) {
      var target = document.getElementById(el.dataset.toggleHidden);
      target.hidden = !target.hidden;
    }
    // data-edit-toggle: switch the enclosing [data-edit-scope] between view and edit (.is-editing).
    if ((el = e.target.closest("[data-edit-toggle]"))) {
      el.closest("[data-edit-scope]").classList.toggle("is-editing");
    }
    // data-notes="id": open/close that internal-notes panel (_notes.html, #211). Inside a
    // <summary> it must not toggle the section; opening it also opens the section.
    if ((el = e.target.closest("[data-notes]"))) {
      e.preventDefault();
      var panel = document.getElementById(el.dataset.notes);
      var shown = panel.classList.toggle("open");
      el.classList.toggle("open", shown);
      el.setAttribute("aria-expanded", shown);
      if (shown && panel.closest("details")) panel.closest("details").open = true;
    }
    // data-close-details: close the enclosing <details> (e.g. "+ …" add forms).
    if ((el = e.target.closest("[data-close-details]"))) {
      el.closest("details").open = false;
    }
    // data-show-modal="id": open that <dialog>.
    if ((el = e.target.closest("[data-show-modal]"))) {
      document.getElementById(el.dataset.showModal).showModal();
    }
    // data-close-dialog: close the enclosing <dialog>.
    if ((el = e.target.closest("[data-close-dialog]"))) {
      el.closest("dialog").close();
    }
    // data-navbar-burger: open/close the Bulma navbar menu it controls (mobile).
    if ((el = e.target.closest("[data-navbar-burger]"))) {
      var open = el.classList.toggle("is-active");
      document.getElementById(el.getAttribute("aria-controls")).classList.toggle("is-active", open);
      el.setAttribute("aria-expanded", open);
    }
    // data-rail-toggle: open/close the filter rail it sits in (phones only; CSS).
    if ((el = e.target.closest("[data-rail-toggle]"))) {
      var rail = el.closest(".ca-tl-rail");
      el.setAttribute("aria-expanded", rail.classList.toggle("is-open"));
    }
    // data-toggle-password="id": reveal/hide a password input.
    if ((el = e.target.closest("[data-toggle-password]"))) {
      var input = document.getElementById(el.dataset.togglePassword);
      input.type = input.type === "password" ? "text" : "password";
    }
  });
})();
