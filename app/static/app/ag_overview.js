// AG overview: instant search. A matching group shows all its members, otherwise
// only the matching people. The checkbox adds people without a room, who count for the
// search only while they are shown. Delegated and wired once: the .ca-main swap re-runs this.
(function() {
  if (window.caAgOverviewWired) return;
  window.caAgOverviewWired = true;

  document.addEventListener('input', function(e) {
    if (e.target.id !== 'ag-overview-search' && e.target.id !== 'ag-overview-no-room') return;
    var q = document.getElementById('ag-overview-search').value.trim().toLowerCase();
    var toggle = document.getElementById('ag-overview-no-room');
    var noRoom = document.getElementById('ag-overview-no-room-list');
    if (toggle) noRoom.hidden = !toggle.checked;
    var any = false;
    document.querySelectorAll('.ag-overview-section').forEach(function(section) {
      var inSection = false;
      section.querySelectorAll('.ag-overview-group').forEach(function(group) {
        var whole = !q || group.dataset.group.toLowerCase().indexOf(q) >= 0;
        var hit = whole;
        group.querySelectorAll('li').forEach(function(li) {
          li.hidden = !whole && li.dataset.name.toLowerCase().indexOf(q) < 0;
          if (!li.hidden && !li.parentNode.hidden) hit = true;
        });
        group.hidden = !hit;
        if (hit) inSection = true;
      });
      section.hidden = !inSection;
      if (inSection) any = true;
    });
    document.getElementById('ag-overview-none').hidden = any;
  });
})();
