(function(){
  'use strict';

  /* ---------- 1. 阅读进度 ---------- */
  var pbar = document.getElementById('pbar');
  var ticking = false;
  function updateProgress(){
    var h = document.documentElement;
    var max = h.scrollHeight - h.clientHeight;
    var p = max > 0 ? h.scrollTop / max : 0;
    pbar.style.width = (p * 100).toFixed(2) + '%';
    document.getElementById('rail').classList.toggle('on', h.scrollTop > 400);
    ticking = false;
  }
  window.addEventListener('scroll', function(){
    if(!ticking){ requestAnimationFrame(updateProgress); ticking = true; }
  }, {passive:true});
  updateProgress();

  /* ---------- 2. 进场动画 ---------- */
  var io = new IntersectionObserver(function(entries){
    entries.forEach(function(e){
      if(e.isIntersecting){
        e.target.classList.add('in');
        io.unobserve(e.target);
      }
    });
  }, {threshold:.1, rootMargin:'0px 0px -60px 0px'});
  document.querySelectorAll('.rv,.rv-l,.rv-s').forEach(function(el,i){
    el.style.transitionDelay = (i % 4) * 0.07 + 's';
    io.observe(el);
  });

  /* ---------- 3. 数字滚动 ---------- */
  var numIO = new IntersectionObserver(function(entries){
    entries.forEach(function(e){
      if(!e.isIntersecting) return;
      var el = e.target, target = parseInt(el.dataset.count, 10), t0 = null;
      function step(t){
        if(!t0) t0 = t;
        var k = Math.min(1, (t - t0) / 1100);
        el.textContent = Math.round(target * (1 - Math.pow(1 - k, 3)));
        if(k < 1) requestAnimationFrame(step);
      }
      requestAnimationFrame(step);
      numIO.unobserve(el);
    });
  }, {threshold:.6});
  document.querySelectorAll('[data-count]').forEach(function(el){ numIO.observe(el); });

  /* ---------- 4. 侧栏高亮 ---------- */
  var links = Array.prototype.slice.call(document.querySelectorAll('.rail a'));
  var targets = links.map(function(a){ return document.querySelector(a.getAttribute('href')); });
  var navIO = new IntersectionObserver(function(entries){
    entries.forEach(function(e){
      if(e.isIntersecting){
        var idx = targets.indexOf(e.target);
        if(idx < 0) return;
        links.forEach(function(l){ l.classList.remove('act'); });
        links[idx].classList.add('act');
      }
    });
  }, {rootMargin:'-42% 0px -52% 0px'});
  targets.forEach(function(t){ if(t) navIO.observe(t); });

  /* ---------- 5. SVG 线条绘制 ---------- */
  function prepDraw(el){
    var len;
    try { len = el.getTotalLength(); } catch(err){ return; }
    if(!len) return;
    el.style.strokeDasharray = len;
    el.style.strokeDashoffset = len;
    el.style.transition = 'stroke-dashoffset 2.2s cubic-bezier(.35,.85,.3,1)';
    var o = new IntersectionObserver(function(es){
      es.forEach(function(e){
        if(e.isIntersecting){
          requestAnimationFrame(function(){ el.style.strokeDashoffset = 0; });
          o.unobserve(el);
        }
      });
    }, {threshold:.35});
    o.observe(el);
  }
  document.querySelectorAll('.draw-path').forEach(prepDraw);

  /* ---------- 6. 复制 ---------- */
  document.querySelectorAll('.copy').forEach(function(btn){
    btn.addEventListener('click', function(){
      var pre = btn.parentElement.querySelector('pre');
      var text = pre ? pre.textContent : '';
      var done = function(){
        btn.textContent = '已复制';
        btn.classList.add('ok');
        setTimeout(function(){ btn.textContent = '复制'; btn.classList.remove('ok'); }, 1600);
      };
      if(navigator.clipboard && window.isSecureContext){
        navigator.clipboard.writeText(text).then(done).catch(fallback);
      } else { fallback(); }
      function fallback(){
        var ta = document.createElement('textarea');
        ta.value = text;
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        try { document.execCommand('copy'); done(); } catch(e){ btn.textContent = '请手动选择'; }
        document.body.removeChild(ta);
      }
    });
  });

  /* ---------- 7. HERO 启动 ---------- */
  window.addEventListener('load', function(){
    setTimeout(function(){ document.querySelector('.hero').classList.add('ready'); }, 260);
  });

  /* ---------- 9. 折叠控制（?expand=1 / 打印展开） ---------- */
  if(/(?:\?|&)expand=1/.test(location.search)){
    document.querySelectorAll('details').forEach(function(d){ d.open = true; });
  }
  window.addEventListener('beforeprint', function(){
    document.querySelectorAll('details').forEach(function(d){ d.open = true; });
  });

  /* ---------- 10. 概念浮卡 ---------- */
  (function(){
    var glosses = document.querySelectorAll('.gloss');
    if(!glosses.length) return;
    var pop = document.createElement('div');
    pop.className = 'gloss__pop';
    pop.id = 'glossPop';
    pop.hidden = true;
    document.body.appendChild(pop);
    function open(el){
      pop.textContent = el.dataset.def || el.getAttribute('title') || '';
      pop.hidden = false;
      var r = el.getBoundingClientRect();
      var maxLeft = document.documentElement.clientWidth - pop.offsetWidth - 20;
      pop.style.left = Math.max(12, Math.min(r.left + window.scrollX, maxLeft + window.scrollX)) + 'px';
      pop.style.top = (r.bottom + window.scrollY + 8) + 'px';
    }
    function close(){ pop.hidden = true; }
    glosses.forEach(function(el){
      el.setAttribute('aria-describedby', 'glossPop');
      el.addEventListener('click', function(e){ e.stopPropagation(); pop.hidden ? open(el) : close(); });
      el.addEventListener('focus', function(){ open(el); });
      el.addEventListener('blur', close);
    });
    document.addEventListener('click', close);
    document.addEventListener('keydown', function(e){ if(e.key === 'Escape') close(); });
  })();
})();
