(function () {
  var listEl = document.getElementById('blogList');
  if (!listEl) return;

  var lang = listEl.getAttribute('data-lang') || 'zh';
  var resultsEl = document.getElementById('searchResults');
  var statusEl = document.getElementById('searchStatus');
  var input = document.getElementById('blogSearch');
  var loadMoreBtn = document.getElementById('loadMore');
  var indexUrl = listEl.getAttribute('data-index-url');
  var chips = Array.prototype.slice.call(document.querySelectorAll('.tag-chip'));
  var PAGE_SIZE = 6;

  var STR = lang === 'en'
    ? {
      count: function (n) { return n === 1 ? '1 post found' : n + ' posts found'; },
      empty: 'No matching posts.'
    }
    : {
      count: function (n) { return '共找到 ' + n + ' 篇文章'; },
      empty: '没有匹配的文章。'
    };

  var visibleCount = PAGE_SIZE;
  var activeTag = '';
  var query = '';
  var indexData = null;
  var indexPromise = null;

  // 按年折叠
  Array.prototype.slice.call(document.querySelectorAll('.year-toggle')).forEach(function (btn) {
    btn.addEventListener('click', function () {
      var group = btn.closest('.year-group');
      var collapsed = group.classList.toggle('collapsed');
      btn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
    });
  });

  // 分页：只显示前 visibleCount 篇文章
  function applyPagination() {
    var cards = Array.prototype.slice.call(listEl.querySelectorAll('.post-card'));
    var shown = 0;
    cards.forEach(function (card) {
      var visible = shown < visibleCount;
      card.hidden = !visible;
      if (visible) shown++;
    });
    Array.prototype.slice.call(listEl.querySelectorAll('.year-group')).forEach(function (group) {
      var hasVisible = !!group.querySelector('.post-card:not([hidden])');
      group.hidden = !hasVisible;
    });
    if (loadMoreBtn) {
      loadMoreBtn.parentNode.hidden = cards.length <= visibleCount;
    }
  }

  function isFiltering() {
    return query !== '' || activeTag !== '';
  }

  function showDefault() {
    resultsEl.hidden = true;
    resultsEl.innerHTML = '';
    statusEl.hidden = true;
    listEl.hidden = false;
    applyPagination();
  }

  function buildCard(item) {
    var card = document.createElement('a');
    card.className = 'post-card';
    card.href = item.url;

    var meta = document.createElement('div');
    meta.className = 'post-card-meta';
    var date = document.createElement('span');
    date.className = 'post-card-date';
    date.textContent = item.date;
    meta.appendChild(date);

    if (item.tags && item.tags.length) {
      var tagsWrap = document.createElement('span');
      tagsWrap.className = 'post-card-tags';
      item.tags.forEach(function (tag) {
        var tagEl = document.createElement('span');
        tagEl.className = 'post-tag';
        tagEl.textContent = tag;
        tagsWrap.appendChild(tagEl);
      });
      meta.appendChild(tagsWrap);
    }
    card.appendChild(meta);

    var title = document.createElement('h3');
    title.textContent = item.title;
    card.appendChild(title);

    var summary = document.createElement('p');
    summary.textContent = item.summary || '';
    card.appendChild(summary);
    return card;
  }

  function match(item) {
    var tags = item.tags || [];
    if (activeTag && tags.indexOf(activeTag) === -1) return false;
    if (!query) return true;
    var haystack = [item.title, item.summary, tags.join(' ')].join(' ').toLowerCase();
    return query.toLowerCase().split(/\s+/).filter(Boolean).every(function (word) {
      return haystack.indexOf(word) !== -1;
    });
  }

  function renderResults() {
    if (!isFiltering()) {
      showDefault();
      return;
    }
    listEl.hidden = true;
    resultsEl.hidden = false;
    statusEl.hidden = false;
    resultsEl.innerHTML = '';

    var items = indexData.filter(function (item) {
      return item.lang === lang && match(item);
    });
    statusEl.textContent = items.length ? STR.count(items.length) : STR.empty;
    items.forEach(function (item) {
      resultsEl.appendChild(buildCard(item));
    });
  }

  // 索引加载失败时退化为按 DOM 内容筛选
  function indexFromDom() {
    return Array.prototype.slice.call(listEl.querySelectorAll('.post-card')).map(function (card) {
      return {
        title: card.querySelector('h3').textContent,
        summary: card.querySelector('p').textContent,
        url: card.getAttribute('href'),
        date: card.querySelector('.post-card-date').textContent,
        tags: (card.getAttribute('data-tags') || '').split(',').filter(Boolean),
        lang: lang
      };
    });
  }

  function loadIndex() {
    if (indexData) return Promise.resolve(indexData);
    if (!indexPromise) {
      indexPromise = fetch(indexUrl)
        .then(function (res) {
          if (!res.ok) throw new Error('index fetch failed');
          return res.json();
        })
        .then(function (data) {
          indexData = data;
          return data;
        })
        .catch(function () {
          indexData = indexFromDom();
          return indexData;
        });
    }
    return indexPromise;
  }

  function update() {
    if (!isFiltering()) {
      showDefault();
      return;
    }
    loadIndex().then(renderResults);
  }

  var timer = null;
  if (input) {
    input.addEventListener('input', function () {
      clearTimeout(timer);
      timer = setTimeout(function () {
        query = input.value.trim();
        update();
      }, 150);
    });
  }

  chips.forEach(function (chip) {
    chip.addEventListener('click', function () {
      activeTag = chip.getAttribute('data-tag') || '';
      chips.forEach(function (c) {
        var on = c === chip;
        c.classList.toggle('active', on);
        c.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
      update();
    });
  });

  if (loadMoreBtn) {
    loadMoreBtn.addEventListener('click', function () {
      visibleCount += PAGE_SIZE;
      applyPagination();
    });
  }

  applyPagination();
})();
