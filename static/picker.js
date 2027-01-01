(function(){
  function refresh(){
    document.querySelectorAll('label.svc, label.slot').forEach(function(l){
      var i = l.querySelector('input[type=radio]');
      if (!i) return;
      l.classList.toggle('sel', i.checked);
    });
    var out = document.getElementById('pickSummary');
    if (!out) return;
    var parts = [];
    var sv = document.querySelector('input[name=service_id]:checked');
    if (sv) {
      var lab = sv.closest('label');
      var nm = lab ? (lab.querySelector('.tname') || lab) : null;
      if (nm) parts.push('الخدمة: <b>' + nm.textContent.trim().split('\n')[0] + '</b>');
    }
    var dr = document.querySelector('select[name=doctor_id]');
    if (dr && dr.selectedIndex >= 0) parts.push('الطبيبة: <b>' + dr.options[dr.selectedIndex].text.split('—')[0].trim() + '</b>');
    var dd = document.querySelector('select[name=date]');
    if (dd && dd.selectedIndex >= 0) parts.push('اليوم: <b>' + dd.options[dd.selectedIndex].text.trim() + '</b>');
    var tm = document.querySelector('input[name=time]:checked');
    if (tm) {
      var tl = tm.closest('label');
      parts.push('الوقت المختار: <b>' + (tl ? tl.textContent.trim() : tm.value) + '</b>');
    }
    out.innerHTML = parts.length ? parts.join(' · ') : 'اختاري الخدمة والوقت';
  }
  document.addEventListener('change', refresh);
  document.addEventListener('input', refresh);
  document.addEventListener('DOMContentLoaded', refresh);
  setTimeout(refresh, 200);
  setTimeout(refresh, 600);
  setTimeout(refresh, 1500);
  try {
    var t = null;
    new MutationObserver(function(){
      clearTimeout(t); t = setTimeout(refresh, 60);
    }).observe(document.body, {childList: true, subtree: true});
  } catch (e) {}
  window.__pickRefresh = refresh;
})();

/* صف الأقسام: يفلتر الخدمات ويحدد القسم المختار (event delegation) */
document.addEventListener('click', function(e){
  var ch = e.target.closest ? e.target.closest('.dept-chip') : null;
  if (!ch) return;
  e.preventDefault();
  var d = ch.getAttribute('data-dept') || '';
  document.querySelectorAll('.dept-chip').forEach(function(c){ c.classList.toggle('on', c === ch); });
  var shown = [];
  document.querySelectorAll('label.svc').forEach(function(l){
    var ok = (!d || l.getAttribute('data-dept') === d);
    l.style.display = ok ? '' : 'none';
    if (ok) shown.push(l);
  });
  var cur = document.querySelector('input[name=service_id]:checked');
  if (cur && cur.closest('label').style.display === 'none' && shown.length) {
    var r = shown[0].querySelector('input[type=radio]');
    if (r) { r.checked = true; r.dispatchEvent(new Event('change', {bubbles: true})); }
  }
  if (window.__pickRefresh) window.__pickRefresh();
});
