/* HorizonRadar page behaviour: turns the generated Markdown digest into grouped,
   numbered report items (TrendRadar-style) and adds chips, search, filters, share. */
(function () {
  'use strict';

  var PROFILES = {
    'ai-creator':   { name: 'AI 视频图像', color: '#0ea5e9', icon: 'M4 6h11v12H4zM15 10l5-3v10l-5-3' },
    'x-hot':        { name: 'X 热点',     color: '#8b5cf6', icon: 'M5 4l14 16M19 4L5 20' },
    'casual-games': { name: '小游戏',     color: '#ec4899', icon: 'M3 9a4 4 0 0 1 4-4h10a4 4 0 0 1 4 4v4a4 4 0 0 1-4 4H7a4 4 0 0 1-4-4zM8 9v4M6 11h4M16 10h.01M18 12h.01' },
    'growth-radar': { name: '社媒 · SEO', color: '#10b981', icon: 'M4 18l5-6 4 3 7-9M15 6h5v5' },
    'tech-news':    { name: '科技',       color: '#f59e0b', icon: 'M7 7h10v10H7zM10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4' }
  };
  var FALLBACK = { color: '#64748b', icon: 'M12 3l9 5v8l-9 5-9-5V8z' };
  var CHEV = '<svg class="chev" viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></svg>';
  var SHARE = '<svg viewBox="0 0 24 24"><path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/></svg>';
  var SEARCH = '<svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/></svg>';
  var SRC_LABEL = { twitter: 'X', rss: 'RSS', hackernews: 'HN', reddit: 'Reddit', github: 'GitHub', telegram: 'TG', google_news: 'News', gdelt: 'GDELT' };

  function el(tag, cls, html) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (html != null) e.innerHTML = html;
    return e;
  }
  function svg(path) { return '<svg viewBox="0 0 24 24"><path d="' + path + '"/></svg>'; }
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }

  var toastTimer;
  function toast(msg) {
    var t = document.querySelector('.toast');
    if (!t) return;
    t.textContent = msg;
    t.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.classList.remove('show'); }, 1600);
  }
  function copy(text) {
    var done = function () { toast('链接已复制'); };
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(done, function () { fallbackCopy(text); done(); });
    } else { fallbackCopy(text); done(); }
  }
  function fallbackCopy(text) {
    var ta = el('textarea'); ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
    document.body.appendChild(ta); ta.select();
    try { document.execCommand('copy'); } catch (e) { /* noop */ }
    ta.remove();
  }

  /* ---------- parse generated digest ---------- */
  function parseDigest(root) {
    var stats = null;
    var bq = root.querySelector(':scope > blockquote');
    if (bq) {
      var m = bq.textContent.match(/(\d+)\D+?(\d+)/);
      if (m) stats = { total: +m[1], selected: +m[2] };
    }
    var anchors = root.querySelectorAll('a[id^="item-"]');
    var groups = [], byId = {};
    anchors.forEach(function (a) {
      var id = a.id;
      var profile = id.replace(/^item-/, '').replace(/-\d+$/, '');
      var start = a.closest('p') || a;
      var item = { id: id, profile: profile, summary: [], blocks: [], tags: [], extra: [] };
      // section title: nearest preceding h2
      var prev = start.previousElementSibling, h2 = null;
      while (prev) { if (prev.tagName === 'H2') { h2 = prev; break; } prev = prev.previousElementSibling; }
      var node = start.nextElementSibling;
      while (node && node.tagName !== 'HR' && node.tagName !== 'H2' && !node.querySelector('a[id^="item-"]')) {
        var text = node.textContent.trim();
        if (/^H[3-6]$/.test(node.tagName) && !item.title) {
          var link = node.querySelector('a');
          var sm = node.textContent.match(/(\d+(?:\.\d+)?)\/10/);
          item.score = sm ? parseFloat(sm[1]) : null;
          item.href = link ? link.getAttribute('href') : null;
          item.title = (link ? link.textContent : node.textContent.replace(/⭐️?\s*\d+(?:\.\d+)?\/10/, '')).trim();
        } else if (node.tagName === 'P' && /^(标签|Tags)\s*[:：]/.test(text)) {
          node.querySelectorAll('code').forEach(function (c) { item.tags.push(c.textContent.replace(/^#/, '')); });
        } else if (node.tagName === 'P' && /^[a-z_]+\s+·\s+/i.test(text) && !item.source) {
          var parts = text.split(/\s+·\s+/);
          item.source = { type: parts[0].toLowerCase(), name: parts[1] || '', time: parts[2] || '' };
          var disc = node.querySelectorAll('a');
          if (disc.length) item.source.links = Array.prototype.map.call(disc, function (x) { return { href: x.getAttribute('href'), text: x.textContent }; });
        } else if (node.tagName === 'P' && node.firstElementChild && node.firstElementChild.tagName === 'STRONG' && /^「.+」$/.test(node.firstElementChild.textContent.trim())) {
          var label = node.firstElementChild.textContent.trim().replace(/^「|」$/g, '');
          var clone = node.cloneNode(true);
          clone.removeChild(clone.firstElementChild);
          item.blocks.push({ label: label, html: clone.innerHTML.trim() });
        } else if (node.tagName === 'DETAILS') {
          var s = node.querySelector('summary');
          item.blocks.push({ label: s ? s.textContent.trim() : '参考', html: node.innerHTML.replace(/<summary[\s\S]*?<\/summary>/, '') });
        } else if (text) {
          item.summary.push(node.outerHTML);
        }
        node = node.nextElementSibling;
      }
      if (!item.title) return;
      if (!byId[profile]) {
        byId[profile] = { id: profile, title: h2 ? h2.textContent.trim() : profile, items: [] };
        groups.push(byId[profile]);
      }
      byId[profile].items.push(item);
    });
    return { stats: stats, groups: groups };
  }

  /* ---------- render ---------- */
  function scoreTier(s) { return s == null ? 'mid' : s >= 8 ? 'hot' : s >= 7 ? 'warm' : 'mid'; }

  function renderItem(item, n, meta) {
    var li = el('li', 'item');
    li.id = item.id;
    li.dataset.score = item.score == null ? '' : item.score;
    li.style.setProperty('--acc', meta.color);
    var src = item.source || {};
    var metaHtml =
      (src.name ? '<span class="src-name">' + esc(src.name) + '</span>' : '') +
      (item.score != null ? '<span class="pill" data-tier="' + scoreTier(item.score) + '" title="AI 评分">' + item.score.toFixed(1) + '</span>' : '') +
      (src.time ? '<span class="time">' + esc(src.time) + '</span>' : '') +
      (src.type ? '<span class="pill pill-type" data-type="' + esc(src.type) + '">' + esc(SRC_LABEL[src.type] || src.type) + '</span>' : '');
    var titleHtml = item.href
      ? '<a href="' + esc(item.href) + '" target="_blank" rel="noopener">' + esc(item.title) + '</a>'
      : esc(item.title);

    var body = el('div', 'item-main');
    body.innerHTML = '<div class="meta">' + metaHtml + '</div><h3 class="title">' + titleHtml + '</h3>';

    if (item.summary.length) {
      var sum = el('div', 'summary clamp', item.summary.join(''));
      body.appendChild(sum);
      var more = el('button', 'more hidden', '展开全文');
      more.type = 'button';
      more.addEventListener('click', function () {
        var open = sum.classList.toggle('clamp');
        more.textContent = open ? '展开全文' : '收起';
      });
      body.appendChild(more);
      requestAnimationFrame(function () {
        var p = sum.querySelector('p');
        if (item.summary.length > 1 || (p && p.scrollHeight > p.clientHeight + 4)) more.classList.remove('hidden');
      });
    }

    var blks = el('div', 'blks');
    item.blocks.forEach(function (b) {
      var isAct = /可做|切入|机会|建议/.test(b.label) || /^可做/.test(b.html.replace(/<[^>]+>/g, '').trim());
      if (isAct) {
        var act = el('div', 'act', '<b>可做</b>' + b.html.replace(/^(<p>)?\s*可做(角度)?[:：]\s*/, '$1'));
        body.appendChild(act);
      } else {
        var d = el('details', 'blk');
        d.innerHTML = '<summary>' + esc(b.label) + CHEV + '</summary><div class="blk-body">' + b.html + '</div>';
        blks.appendChild(d);
      }
    });
    if (blks.children.length) body.appendChild(blks);

    var foot = el('div', 'foot');
    item.tags.forEach(function (t) {
      var tag = el('button', 'tag', '#' + esc(t));
      tag.type = 'button';
      tag.dataset.tag = t;
      foot.appendChild(tag);
    });
    (src.links || []).forEach(function (l) {
      foot.appendChild(el('a', 'tag', esc(l.text))).setAttribute('href', l.href);
    });
    var share = el('button', 'share', SHARE + '<span>复制链接</span>');
    share.type = 'button';
    share.addEventListener('click', function () { copy(location.origin + location.pathname + '#' + item.id); });
    foot.appendChild(share);
    body.appendChild(foot);

    li.appendChild(el('span', 'idx', String(n)));
    li.appendChild(body);
    li.dataset.text = (item.title + ' ' + item.summary.join(' ').replace(/<[^>]+>/g, '') + ' ' + item.tags.join(' ') + ' ' + (src.name || '')).toLowerCase();
    return li;
  }

  function buildDigest(root) {
    var data = parseDigest(root);
    if (data.stats) {
      document.querySelectorAll('[data-stat-total]').forEach(function (e) { e.textContent = data.stats.total; });
      document.querySelectorAll('[data-stat-selected]').forEach(function (e) { e.textContent = data.stats.selected; });
    }
    if (!data.groups.length) return;

    var frag = document.createDocumentFragment();
    var chips = el('nav', 'chips');
    chips.setAttribute('aria-label', '栏目');
    var tools = el('div', 'tools');
    tools.innerHTML =
      '<label class="search">' + SEARCH + '<input type="search" placeholder="搜索标题、摘要、标签…" aria-label="搜索"><kbd>/</kbd></label>' +
      '<button class="tbtn" type="button" data-high aria-pressed="false" title="只看 7 分以上">≥7 分</button>' +
      '<button class="tbtn" type="button" data-expand aria-pressed="false">全部展开</button>' +
      '<p class="result-note" aria-live="polite"></p>';
    frag.appendChild(chips);
    frag.appendChild(tools);

    var total = data.groups.length;
    data.groups.forEach(function (g, gi) {
      var meta = PROFILES[g.id] || { name: g.title, color: FALLBACK.color, icon: FALLBACK.icon };
      var sec = el('section', 'group');
      sec.id = 'sec-' + g.id;
      sec.style.setProperty('--acc', meta.color);
      sec.innerHTML =
        '<div class="group-head"><span class="group-icon">' + svg(meta.icon || FALLBACK.icon) + '</span>' +
        '<h2>' + esc(g.title) + '<em><span data-count>' + g.items.length + '</span> 条</em></h2>' +
        '<span class="group-page">' + (gi + 1) + '/' + total + '</span></div>';
      var ol = el('ol', 'items');
      g.items.forEach(function (it, i) { ol.appendChild(renderItem(it, i + 1, meta)); });
      sec.appendChild(ol);
      frag.appendChild(sec);

      var chip = el('button', 'chip', '<span class="dot"></span>' + esc(meta.name || g.title) + '<span class="n">' + g.items.length + '</span>');
      chip.type = 'button';
      chip.style.setProperty('--acc', meta.color);
      chip.dataset.target = sec.id;
      chips.appendChild(chip);
    });
    var none = el('div', 'no-match hidden', '没有匹配的内容，换个关键词试试');
    frag.appendChild(none);

    root.innerHTML = '';
    root.appendChild(frag);
    wireDigest(root, chips, tools, none);
  }

  function wireDigest(root, chips, tools, none) {
    var input = tools.querySelector('input');
    var high = tools.querySelector('[data-high]');
    var expand = tools.querySelector('[data-expand]');
    var note = tools.querySelector('.result-note');

    chips.addEventListener('click', function (e) {
      var c = e.target.closest('.chip');
      if (!c) return;
      var t = document.getElementById(c.dataset.target);
      if (t) t.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });

    function apply() {
      var q = input.value.trim().toLowerCase();
      var onlyHigh = high.getAttribute('aria-pressed') === 'true';
      var shown = 0;
      root.querySelectorAll('.group').forEach(function (sec) {
        var n = 0;
        sec.querySelectorAll('.item').forEach(function (it) {
          var ok = (!q || it.dataset.text.indexOf(q) !== -1) && (!onlyHigh || parseFloat(it.dataset.score || 0) >= 7);
          it.classList.toggle('hidden', !ok);
          if (ok) n++;
        });
        sec.classList.toggle('hidden', n === 0);
        sec.querySelector('[data-count]').textContent = n;
        var chip = chips.querySelector('[data-target="' + sec.id + '"]');
        if (chip) { chip.classList.toggle('hidden', n === 0); chip.querySelector('.n').textContent = n; }
        shown += n;
      });
      none.classList.toggle('hidden', shown > 0);
      note.textContent = (q || onlyHigh) ? '筛选后显示 ' + shown + ' 条' : '';
    }
    var t;
    input.addEventListener('input', function () { clearTimeout(t); t = setTimeout(apply, 120); });
    high.addEventListener('click', function () {
      high.setAttribute('aria-pressed', high.getAttribute('aria-pressed') === 'true' ? 'false' : 'true');
      apply();
    });
    expand.addEventListener('click', function () {
      var open = expand.getAttribute('aria-pressed') !== 'true';
      expand.setAttribute('aria-pressed', open ? 'true' : 'false');
      expand.textContent = open ? '全部收起' : '全部展开';
      root.querySelectorAll('.blk').forEach(function (d) { d.open = open; });
      root.querySelectorAll('.summary').forEach(function (s) { s.classList.toggle('clamp', !open); });
      root.querySelectorAll('.more').forEach(function (m) { m.textContent = open ? '收起' : '展开全文'; });
    });
    root.addEventListener('click', function (e) {
      var tag = e.target.closest('button.tag');
      if (!tag) return;
      input.value = tag.dataset.tag;
      apply();
      tools.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === '/' && document.activeElement !== input && !/INPUT|TEXTAREA/.test(document.activeElement.tagName)) {
        e.preventDefault(); input.focus();
      } else if (e.key === 'Escape' && document.activeElement === input) {
        input.value = ''; apply(); input.blur();
      }
    });

    // scroll-spy for chips
    if ('IntersectionObserver' in window) {
      var io = new IntersectionObserver(function (entries) {
        entries.forEach(function (en) {
          if (!en.isIntersecting) return;
          chips.querySelectorAll('.chip').forEach(function (c) {
            var on = c.dataset.target === en.target.id;
            c.classList.toggle('on', on);
            if (on && c.scrollIntoView) chips.scrollTo({ left: c.offsetLeft - 14, behavior: 'smooth' });
          });
        });
      }, { rootMargin: '-45% 0px -50% 0px' });
      root.querySelectorAll('.group').forEach(function (s) { io.observe(s); });
    }

    // deep link to an item
    var h = decodeURIComponent(location.hash.slice(1));
    if (/^item-/.test(h)) {
      var target = document.getElementById(h);
      if (target) {
        setTimeout(function () {
          target.scrollIntoView({ block: 'start' });
          target.classList.add('flash');
        }, 60);
      }
    }
  }

  /* ---------- page chrome ---------- */
  function chrome() {
    var totop = document.querySelector('.totop');
    var onScroll = function () { if (totop) totop.classList.toggle('show', window.scrollY > 600); };
    window.addEventListener('scroll', onScroll, { passive: true });
    onScroll();
    if (totop) totop.addEventListener('click', function () { window.scrollTo({ top: 0, behavior: 'smooth' }); });

    var themeBtn = document.querySelector('[data-theme-toggle]');
    if (themeBtn) themeBtn.addEventListener('click', function () {
      var dark = document.documentElement.classList.toggle('dark');
      try { localStorage.setItem('hz-theme', dark ? 'dark' : 'light'); } catch (e) { /* noop */ }
      toast(dark ? '已切换到深色' : '已切换到浅色');
    });
    var copyBtn = document.querySelector('[data-copy-page]');
    if (copyBtn) copyBtn.addEventListener('click', function () { copy(location.origin + location.pathname); });

    var WD = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];
    document.querySelectorAll('.weekday[data-date]').forEach(function (e) {
      var p = e.dataset.date.split('-');
      var d = new Date(+p[0], +p[1] - 1, +p[2]);
      if (!isNaN(d)) e.textContent = WD[d.getDay()];
    });
  }

  document.addEventListener('DOMContentLoaded', function () {
    chrome();
    var root = document.querySelector('[data-digest]');
    if (root) {
      try { buildDigest(root); } catch (err) { if (window.console) console.error('radar: digest render failed', err); }
    }
  });
})();
