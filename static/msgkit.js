/* لوحة أيقونات + معاينة واتساب للرسائل التلقائية */
(function(){
  var GROUPS = [
    ['حجز', ['\u{1F4C5}','\u{1F5D3}','\u{1F552}','\u{1F4CD}']],
    ['تأكيد', ['\u2705','\u2714\uFE0F','\u{1F44D}','\u{1F64C}']],
    ['تذكير', ['\u{1F514}','\u23F3','\u{1F4CC}','\u23F0']],
    ['اعتذار', ['\u{1F64F}','\u{1F614}','\u{1F622}','\u2764\uFE0F']],
    ['تأخير', ['\u23F0','\u{1F697}','\u{1F550}','\u{1F605}']],
    ['شكر', ['\u{1F338}','\u{1F64F}','\u{1F490}','\u2728']],
    ['تقييم', ['\u2B50','\u{1F31F}','\u{1F4AC}','\u{1F48E}']],
    ['عام', ['\u{1F4DE}','\u{1F4AC}','\u{1F381}','\u{1F389}']]
  ];

  function panel(ta){
    var id = ta.id || (ta.id = 'mt-' + Math.random().toString(36).slice(2, 8));
    var w = document.createElement('div');
    w.className = 'emoji-panel';
    var html = '<button type="button" class="eptog">' +
      '<span>\u{1F60A} إيموجي وأيقونات</span><span class="epc">دوسي تفتحي اللوحة</span></button>' +
      '<div class="epbody" hidden>';
    GROUPS.forEach(function(g){
      html += '<div class="eg"><span class="egl">' + g[0] + '</span>';
      g[1].forEach(function(e){
        html += '<button type="button" class="eb" data-ta="' + id + '" data-e="' + e + '">' + e + '</button>';
      });
      html += '</div>';
    });
    html += '</div>';
    w.innerHTML = html;
    ta.parentNode.insertBefore(w, ta.nextSibling);
    var body = w.querySelector('.epbody'), tog = w.querySelector('.eptog');
    tog.addEventListener('click', function(){
      body.hidden = !body.hidden;
      w.classList.toggle('on', !body.hidden);
      tog.querySelector('.epc').textContent = body.hidden ? 'دوسي تفتحي اللوحة' : 'دوسي تقفلي اللوحة';
    });
    return w;
  }

  function insert(btn){
    var ta = document.getElementById(btn.getAttribute('data-ta'));
    if (!ta) return;
    var e = btn.getAttribute('data-e');
    var s = ta.selectionStart, en = ta.selectionEnd, v = ta.value;
    if (s === null || s === undefined) { s = en = v.length; }
    ta.value = v.slice(0, s) + e + v.slice(en);
    var pos = s + e.length;
    ta.focus();
    try { ta.setSelectionRange(pos, pos); } catch (err) {}
    ta.dispatchEvent(new Event('input', {bubbles: true}));
  }

  var ALIAS = {'\u0627\u0644\u0627\u0633\u0645': 'patient_name', '\u0627\u0644\u062e\u062f\u0645\u0629': 'service',
    '\u0627\u0644\u0637\u0628\u064a\u0628\u0629': 'doctor', '\u0627\u0644\u062a\u0627\u0631\u064a\u062e': 'date',
    '\u0627\u0644\u064a\u0648\u0645': 'date', '\u0627\u0644\u0648\u0642\u062a': 'time',
    '\u0627\u0644\u0645\u0631\u0643\u0632': 'center', '\u0627\u0644\u0631\u0627\u0628\u0637': 'link'};

  function fill(txt){
    var S = window.MSG_SAMPLE || {};
    return String(txt || '').replace(/\{([^{}]+)\}/g, function(m, k){
      if (S[k] !== undefined) return S[k];
      var a = ALIAS[k.trim()];
      if (a && S[a] !== undefined) return S[a];
      return m;
    });
  }

  function now(){
    var d = new Date(), h = d.getHours(), mi = d.getMinutes(), ap = h < 12 ? 'ص' : 'م';
    var hh = h % 12; if (hh === 0) hh = 12;
    return hh + ':' + (mi < 10 ? '0' : '') + mi + ' ' + ap;
  }

  var box = null;
  function modal(){
    if (box) return box;
    box = document.createElement('div');
    box.className = 'msgmodal';
    box.innerHTML = '<div class="box">' +
      '<div class="wtop"><div class="av">و</div><div><div class="nm" id="wtitle">واتساب</div>' +
      '<div class="st">متصل · رسالة تجريبية</div></div></div>' +
      '<div class="wbody"><div class="bub"><span id="wtext"></span>' +
      '<span class="t"><span id="wtime"></span><b>\u2713\u2713</b></span></div></div>' +
      '<div class="wfoot"><button type="button" class="pri" id="wcopy">نسخ النص</button>' +
      '<button type="button" id="wclose">إغلاق</button><span class="ok" id="wok"></span></div></div>';
    document.body.appendChild(box);
    box.addEventListener('click', function(ev){ if (ev.target === box) close(); });
    box.querySelector('#wclose').addEventListener('click', close);
    box.querySelector('#wcopy').addEventListener('click', function(){
      var txt = box.querySelector('#wtext').textContent;
      var done = function(){
        var ok = box.querySelector('#wok');
        ok.textContent = 'اتنسخ \u2713';
        setTimeout(function(){ ok.textContent = ''; }, 1800);
      };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(txt).then(done, function(){ legacy(txt, done); });
      } else { legacy(txt, done); }
    });
    document.addEventListener('keydown', function(ev){ if (ev.key === 'Escape') close(); });
    return box;
  }
  function legacy(txt, done){
    var t = document.createElement('textarea');
    t.value = txt; t.style.position = 'fixed'; t.style.opacity = '0';
    document.body.appendChild(t); t.select();
    try { document.execCommand('copy'); done(); } catch (e) {}
    document.body.removeChild(t);
  }
  function close(){ if (box) box.classList.remove('on'); }
  function open(txt, title){
    var b = modal();
    b.querySelector('#wtitle').textContent = title || 'واتساب';
    b.querySelector('#wtext').textContent = fill(txt);
    b.querySelector('#wtime').textContent = now();
    b.querySelector('#wok').textContent = '';
    b.classList.add('on');
  }

  document.addEventListener('click', function(ev){
    var eb = ev.target.closest ? ev.target.closest('.eb') : null;
    if (eb) { ev.preventDefault(); insert(eb); return; }
    var pv = ev.target.closest ? ev.target.closest('[data-msgpreview]') : null;
    if (pv) {
      ev.preventDefault();
      var ta = document.getElementById(pv.getAttribute('data-msgpreview'));
      open(ta ? ta.value : '', pv.getAttribute('data-title') || 'واتساب');
    }
  });

  window.MSGKIT = {panel: panel, open: open, fill: fill};
  document.addEventListener('DOMContentLoaded', function(){
    document.querySelectorAll('textarea[data-emoji]').forEach(function(ta){ panel(ta); });
  });
})();
