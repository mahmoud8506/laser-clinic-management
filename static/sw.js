/* Service worker: الصفحات والملفات دايمًا من الشبكة الأول، والكاش احتياطي بس.
   كده أي تحديث للبرنامج بيوصل على طول من غير ما المتصفح يفضل معلّق على نسخة قديمة. */
var CACHE = 'candles-v3';
var ASSETS = ['/static/icons/icon-192.png', '/static/icons/icon-512.png'];

self.addEventListener('install', function(e){
  self.skipWaiting();
  e.waitUntil(caches.open(CACHE).then(function(c){ return c.addAll(ASSETS).catch(function(){}); }));
});

self.addEventListener('activate', function(e){
  e.waitUntil(caches.keys().then(function(ks){
    return Promise.all(ks.filter(function(k){ return k !== CACHE; }).map(function(k){ return caches.delete(k); }));
  }).then(function(){ return self.clients.claim(); }));
});

self.addEventListener('fetch', function(e){
  var u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.origin !== location.origin) return;
  // الصفحات دايمًا من الشبكة (بيانات حيّة)
  if (!/\.(css|js|png|jpg|jpeg|svg|woff2?|ttf)$/.test(u.pathname)) return;
  e.respondWith(fetch(e.request).then(function(res){
    var copy = res.clone();
    caches.open(CACHE).then(function(c){ c.put(e.request, copy); }).catch(function(){});
    return res;
  }).catch(function(){
    return caches.match(e.request).then(function(hit){ return hit || Response.error(); });
  }));
});
