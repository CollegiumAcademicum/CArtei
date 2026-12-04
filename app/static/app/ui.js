// Small UI behaviors declared with data-* attributes instead of inline on*=
// handlers, which the CSP blocks. Listeners sit on document, so they keep
// working on content swapped in by the AJAX form handler in base.html.
(function () {
  "use strict";

  // data-autosubmit on an input/select: submit its form on change (native submit).
  document.addEventListener("change", function (e) {
    if (e.target.matches("[data-autosubmit]")) e.target.form.submit();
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
