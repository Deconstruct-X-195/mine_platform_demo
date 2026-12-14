/* 采购商城（钢厂端，#/mall）：集销货源大厅 —— 数据源 Store（三端联动）：
   仅展示审核通过且在架的货源；卡片/详情读取实时可售量；下单写入认购单进入双向确认流程 */
(function () {
  window.Pages = window.Pages || {};

  const fmtWan = (n) => Store.fmtWan(n);
  function srcById(id) {
    return Store.sourceById(id);   /* D15：不再回退第一条货源，查不到时由详情页渲染空态 */
  }
  /* 30 分钟倒计时文本 */
  function fmtCd(ms) {
    const s = Math.max(0, Math.floor(ms / 1000));
    return String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0');
  }
  /* 页面内倒计时：仅更新 .js-cd 文本；全部到点后刷新当前页 */
  function bindCountdown(page) {
    const timer = setInterval(() => {
      if (!document.body.contains(page)) { clearInterval(timer); return; }   /* D17：页面已卸载即停表，防泄漏 */
      let live = false;
      page.querySelectorAll('.js-cd').forEach((el) => {
        const dl = Number(el.getAttribute('data-dl'));
        const ms = dl - Date.now();
        if (ms > 0) { el.textContent = fmtCd(ms); live = true; }
      });
      if (!live) { clearInterval(timer); if (location.hash.indexOf('#/mall') === 0) window.App.route(); }
    }, 1000);
  }

  Pages.mall = function (page, user) {
    const ALL = Store.sourcesOnMall();
    /* -------- 状态 -------- */
    const FILTERS = [
      { key: 'resType', label: '资源类型', opts: ['现货', '在途', '计划货源'] },
      { key: 'sale', label: '销售方式', opts: ['挂牌直购', '预售', '拼单'] },
      { key: 'variety', label: '品种', opts: ['PB粉', '中华混一号'] },
    ];
    /* 筛选口径映射：现货=港口现货/前置仓，在途=海运在途 */
    const RES_MAP = { '现货': ['港口现货', '前置仓'], '在途': ['海运在途'], '计划货源': ['计划货源'] };
    const SALE_MAP = { '挂牌直购': '挂牌直购', '预售': '预售锁量', '拼单': '集量拼单' };
    const state = { on: {}, feMin: '', feMax: '', qtyMin: '', qtyMax: '', sort: '综合' };
    FILTERS.forEach((f) => { state.on[f.key] = []; });

    function numIn(v) { return v !== '' && !isNaN(Number(v)) ? Number(v) : null; }
    function matchFilter(s) {
      const on = state.on;
      if (on.resType.length && !on.resType.some((t) => RES_MAP[t].indexOf(s.status) >= 0)) return false;
      if (on.sale.length && on.sale.indexOf(SALE_MAP[s.mode] || '') < 0) return false;
      if (on.variety.length && on.variety.indexOf(s.name) < 0) return false;
      const fe = Number(s.fe), q = Store.availOf(s);
      const feLo = numIn(state.feMin), feHi = numIn(state.feMax);
      if (feLo != null && fe < feLo) return false;
      if (feHi != null && fe > feHi) return false;
      const qLo = numIn(state.qtyMin), qHi = numIn(state.qtyMax);
      if (qLo != null && q < qLo) return false;
      if (qHi != null && q > qHi) return false;
      return true;
    }
    function sortedRows() {
      let rows = ALL.filter(matchFilter);
      if (state.sort === '单价最低') rows = rows.slice().sort((a, b) => a.price - b.price);
      if (state.sort === '最快提货') rows = rows.slice().sort((a, b) => ['7天内', '15天内', '30天内'].indexOf(a.lead) - ['7天内', '15天内', '30天内'].indexOf(b.lead));
      if (state.sort === '可拼单') rows = rows.slice().sort((a, b) => (b.pool ? 1 : 0) - (a.pool ? 1 : 0));
      if (state.sort === '综合') {
        /* D20：置顶货源优先，其后按供应商历史超时未确认单数升序（履约可靠性加权） */
        const tmo = {};
        Store.orders().forEach((o) => { if (o.state === 'timeout') tmo[o.supplier] = (tmo[o.supplier] || 0) + 1; });
        rows = rows.slice().sort((a, b) => ((b.pinned ? 1 : 0) - (a.pinned ? 1 : 0)) || ((tmo[a.owner] || 0) - (tmo[b.owner] || 0)));
      }
      return rows;
    }
    /* -------- 筛选栏：第一行「您已选择」+ 三组标签 + 品位/数量区间 -------- */
    function chipGroup(f) {
      return UI.h('div', { class: 'mall-fgroup' },
        UI.h('div', { class: 'mall-flabel' }, f.label),
        UI.h('div', { class: 'mall-chips' }, f.opts.map((t) => {
          const act = state.on[f.key].indexOf(t) >= 0;
          return UI.h('button', {
            class: 'mall-chip' + (act ? ' active' : ''),
            onclick: (e) => {
              const arr = state.on[f.key];
              const i = arr.indexOf(t);
              if (i >= 0) arr.splice(i, 1); else arr.push(t);
              e.currentTarget.classList.toggle('active');
              renderGrid(); renderSel();
            },
          }, t);
        })));
    }
    const feMinInp = UI.h('input', { type: 'text', placeholder: '最低' });
    const feMaxInp = UI.h('input', { type: 'text', placeholder: '最高' });
    const qtyMinInp = UI.h('input', { type: 'text', placeholder: '最低' });
    const qtyMaxInp = UI.h('input', { type: 'text', placeholder: '最高' });
    const bindRange = (inp, key) => inp.addEventListener('input', () => {
      state[key] = inp.value.trim(); renderGrid(); renderSel();
    });
    bindRange(feMinInp, 'feMin'); bindRange(feMaxInp, 'feMax');
    bindRange(qtyMinInp, 'qtyMin'); bindRange(qtyMaxInp, 'qtyMax');
    function rangeRow(label, minInp, maxInp, unit) {
      return UI.h('div', { class: 'mall-fgroup' },
        UI.h('div', { class: 'mall-flabel' }, label),
        UI.h('div', { class: 'mall-price-range' }, minInp, UI.h('span', {}, ' - '), maxInp,
          unit ? UI.h('span', { class: 'hint' }, unit) : null));
    }
    const selTags = UI.h('div', { class: 'mall-sel-tags' });
    /* 已选标签与筛选条件联动：× 移除对应条件（品位/数量清空输入框），chip 高亮同步 */
    function syncChips() {
      const on = new Set();
      FILTERS.forEach((f) => { state.on[f.key].forEach((v) => on.add(v)); });
      rail.querySelectorAll('.mall-chip').forEach((c) => c.classList.toggle('active', on.has(c.textContent)));
    }
    function renderSel() {
      const tags = [];
      FILTERS.forEach((f) => {
        state.on[f.key].slice().forEach((v) => tags.push({
          label: v,
          remove: () => { const arr = state.on[f.key]; arr.splice(arr.indexOf(v), 1); renderGrid(); renderSel(); syncChips(); },
        }));
      });
      if (state.feMin !== '' || state.feMax !== '') tags.push({
        label: '品位 ' + (state.feMin || '0') + '-' + (state.feMax || '∞') + '%',
        remove: () => { state.feMin = ''; state.feMax = ''; feMinInp.value = ''; feMaxInp.value = ''; renderGrid(); renderSel(); },
      });
      if (state.qtyMin !== '' || state.qtyMax !== '') tags.push({
        label: '数量 ' + (state.qtyMin || '0') + '-' + (state.qtyMax || '∞') + ' 万湿吨',
        remove: () => { state.qtyMin = ''; state.qtyMax = ''; qtyMinInp.value = ''; qtyMaxInp.value = ''; renderGrid(); renderSel(); },
      });
      selTags.replaceChildren(...(tags.length ? tags.map((t) => UI.h('span', { class: 'mall-sel-tag' },
        t.label,
        UI.h('span', { class: 'mall-sel-x', title: '移除该条件', onclick: (e) => { e.stopPropagation(); t.remove(); } }, '×'))) : [UI.h('span', { class: 'hint' }, '暂未选择条件')]));
    }
    function resetAll() {
      FILTERS.forEach((f) => { state.on[f.key] = []; });
      state.feMin = ''; state.feMax = ''; state.qtyMin = ''; state.qtyMax = '';
      feMinInp.value = ''; feMaxInp.value = ''; qtyMinInp.value = ''; qtyMaxInp.value = '';
      rail.querySelectorAll('.mall-chip.active').forEach((c) => c.classList.remove('active'));
      renderGrid(); renderSel();
    }
    const rail = UI.h('div', { class: 'mall-rail' },
      UI.h('div', { class: 'card mall-filterbar' },
        UI.h('div', { class: 'mall-fgroup' },
          UI.h('div', { class: 'mall-flabel' }, '您已选择：'),
          selTags,
          UI.h('button', { class: 'sm', style: 'margin:0;margin-left:auto', onclick: resetAll }, '重置')),
        ...FILTERS.map(chipGroup),
        UI.h('div', { class: 'mall-fgroup' },
          UI.h('div', { class: 'mall-flabel' }, '品位'),
          UI.h('div', { class: 'mall-price-range' },
            UI.h('span', { class: 'hint' }, 'Fe含量'), feMinInp, UI.h('span', {}, ' - '), feMaxInp)),
        rangeRow('数量', qtyMinInp, qtyMaxInp, '万湿吨')));
    /* -------- 中栏：排序页签 + 货源卡片网格 -------- */
    const SORTS = ['综合', '单价最低', '最快提货', '可拼单'];
    const gridBox = UI.h('div', { class: 'mall-grid' });
    const cardBtn = (s) => {
      const map = { 挂牌直购: '认购', 预售锁量: '预售锁量', 集量拼单: '参单' };   /* B7：销售模式收敛为挂牌/预售/拼单 */
      const paused = s.poolState === '已暂停';
      const reqLock = s.audit === 'pending' && (s.editReq || s.offReq); /* 修改/下架申请审核中：锁定无法认购 */
      const pendingOff = s.poolState === '待撤池';   /* B8：撤池申请审核中同样锁定 */
      const locked = paused || reqLock || pendingOff;
      return UI.h('button', {
        class: 'primary mall-act', style: 'margin:0' + (locked ? ';opacity:.5' : ''),
        onclick: (e) => {
          if (reqLock) { e.stopPropagation(); UI.toast('该货源修改/下架申请审核中，暂锁定无法认购'); return; }
          if (pendingOff) { e.stopPropagation(); UI.toast('该货源撤池申请审核中，暂无法认购'); return; }
          if (paused) { e.stopPropagation(); UI.toast('该货源已被运营端暂停认购'); return; }
          location.hash = '#/mall-detail?id=' + s.id;
        },
      }, reqLock ? '已锁定' : paused ? '已暂停' : pendingOff ? '撤池中' : map[s.mode]);
    };
    function srcCard(s) {
      return UI.h('div', { class: 'card mall-src', onclick: () => { location.hash = '#/mall-detail?id=' + s.id; } },
        UI.h('div', { class: 'mall-src-top' },
          UI.h('b', {}, s.name),
          UI.h('span', { class: 'hint' }, ' / ' + s.origin),
          UI.h('span', { class: 'src-tag-pill ' + s.st }, s.status)),
        UI.h('div', { class: 'mall-src-metrics' },
          UI.h('div', {}, UI.h('span', { class: 'hint' }, 'Fe'), UI.h('b', {}, s.fe + '%')),
          UI.h('div', {}, UI.h('span', { class: 'hint' }, 'SiO₂'), UI.h('b', {}, s.sio2 + '%')),
          UI.h('div', {}, UI.h('span', { class: 'hint' }, 'Al₂O₃'), UI.h('b', {}, s.al2o3 + '%'))),
        UI.h('div', { class: 'mall-src-foot' },
          UI.h('div', { class: 'mall-src-price' }, UI.h('b', {}, String(s.price)), UI.h('span', { class: 'hint' }, ' 元/湿吨'),
            UI.h('div', { class: 'hint' }, '可售 ' + fmtWan(Store.availOf(s)) + ' / 总 ' + fmtWan(s.total) + ' 万湿吨')),
          cardBtn(s)));
    }
    function renderGrid() {
      const rows = sortedRows();
      gridBox.replaceChildren(...(rows.length ? rows.map(srcCard) : [UI.h('div', { class: 'empty' }, '没有符合条件的货源，请调整筛选')] ));
    }
    /* -------- 页面组装：筛选栏置顶横向排布，下方排序页签 + 卡片网格；点卡片进入详情下单页 -------- */
    const myCount = Store.orders().filter((o) => o.state === 'pending' || o.state === 'locked').length;
    const isSteel = (user && (user.roles || []) || []).indexOf('STEEL_BUYER') >= 0;
    const head = UI.h('div', { class: 'my-head' },
      UI.h('div', { class: 'inline-flex', style: 'gap:8px;margin-left:auto' },
        UI.h('button', { onclick: () => { location.hash = '#/mall-orders'; } }, '我的认购 ' + myCount),
        isSteel ? UI.h('button', { class: 'primary', onclick: () => { location.hash = '#/demand'; } }, '发布采购需求') : null));
    page.innerHTML = '';
    page.appendChild(head);
    page.appendChild(rail);
    page.appendChild(UI.h('div', { class: 'card' },
      UI.h('div', { class: 'my-toolbar', style: 'margin-bottom:10px' },
        UI.h('div', { class: 'mall-sorts' }, SORTS.map((t) => UI.h('button', {
          class: 'mall-sort' + (state.sort === t ? ' active' : ''),
          onclick: () => { state.sort = t; renderGrid(); }
        }, t)))),
      gridBox));
    renderGrid();
    renderSel();
  };

  /* 货源详情 + 下单页（#/mall-detail?id=）：类电商详情页，左侧资源明细 / 右侧认购下单 */
  Pages.mall_detail = function (page, user, query) {
    const s = srcById(query && query.id);
    /* D15：id 无效/货源不存在或已下架时渲染空态，不再回退第一条货源 */
    if (!s) {
      page.innerHTML = '';
      page.appendChild(UI.h('div', { class: 'my-head' },
        UI.h('button', { onclick: () => { location.hash = '#/mall'; } }, '← 返回采购商城')));
      page.appendChild(UI.h('div', { class: 'card' },
        UI.h('div', { class: 'empty', style: 'padding:48px 0;text-align:center' }, '货源不存在或已下架')));
      return;
    }
    const st = { qty: s.minLot, delivery: '港口自提', settle: '现货现款', addr: '' };
    const row = (k, v) => UI.h('div', { class: 'side-kv-row' },
      UI.h('span', { class: 'side-kv-k' }, k), UI.h('span', { class: 'side-kv-v' }, v));
    const qtyInp = UI.h('input', { type: 'text', value: String(st.qty), style: 'width:100%',
      oninput: (e) => { const v = Number(String(e.target.value).replace(/,/g, '')); if (v > 0) { st.qty = Math.round(v); renderCalc(); } } });
    const addrInp = UI.h('input', { type: 'text', placeholder: '请填写提货地址（港口自提默认堆场交货）', style: 'width:100%',
      oninput: (e) => { st.addr = e.target.value.trim(); } });
    const priceBox = UI.h('div', { class: 'mall-dprice' });
    const calcBox = UI.h('div', { class: 'mall-calc' });
    function renderCalc() {
      const price = Store.ladderPrice(s, st.qty / 10000);
      const goods = Math.round(st.qty * price) / 10000;
      priceBox.replaceChildren('¥ ' + price, UI.h('span', { class: 'hint' }, ' 元/湿吨'));
      calcBox.replaceChildren(
        row('货款（' + st.qty.toLocaleString() + ' 湿吨 × ' + price + '）', fmtWan(goods) + ' 万元'),
        UI.h('div', { class: 'mall-calc-total' }, UI.h('span', {}, '货款合计'),
          UI.h('b', {}, fmtWan(goods) + ' 万元')));
    }

    /* 左：资源明细（字段口径与供应商端「货源发布」一致） */
    const left = UI.h('div', { class: 'card mall-detail' },
      UI.h('div', { class: 'mall-detail-top' },
        UI.h('span', { class: 'mall-detail-id' }, s.id)),
      UI.h('div', { class: 'mall-detail-name' }, s.name + '（' + s.origin + '）'),
      priceBox,
      UI.h('div', { class: 'mall-src-metrics' },
        UI.h('div', {}, UI.h('span', { class: 'hint' }, '铁品位 Fe'), UI.h('b', {}, s.fe + '%')),
        UI.h('div', {}, UI.h('span', { class: 'hint' }, '二氧化硅 SiO₂'), UI.h('b', {}, s.sio2 + '%')),
        UI.h('div', {}, UI.h('span', { class: 'hint' }, '三氧化二铝 Al₂O₃'), UI.h('b', {}, s.al2o3 + '%'))),
      UI.h('div', { class: 'side-kv', style: 'margin-top:12px' },
        row('品种', s.name), row('产地 / 矿山', s.origin), row('是否为混配矿', s.blend),
        row('磷 P', s.p), row('硫 S', s.s), row('水分', s.moisture + '%'),
        row('其它指标', s.otherInd || '—'),
        row('资源状态', s.status), row('可售总量', Math.round(Store.availOf(s) * 10000).toLocaleString() + ' 湿吨'),
        row('港口', s.port), row('支持拆单', s.split), row('单笔最小起订', s.minLot.toLocaleString() + ' 湿吨'),
        row('供货时间', s.lead), row('销售模式', s.mode), row('检验报告', s.reportText)));

    /* 右：认购下单（认购数量 / 提货方式 / 结算方式 / 提货地址） */
    const chipRow = (label, opts, key) => UI.h('div', { class: 'mall-fgroup' },
      UI.h('div', { class: 'mall-flabel' }, label),
      UI.h('div', { class: 'mall-chips' }, opts.map((t) => UI.h('button', {
        class: 'mall-chip' + (st[key] === t ? ' active' : ''),
        onclick: (e) => {
          st[key] = t;
          e.currentTarget.parentElement.querySelectorAll('.mall-chip').forEach((c) => c.classList.remove('active'));
          e.currentTarget.classList.add('active');
        },
      }, t))));
    const right = UI.h('div', { class: 'card mall-detail' },
      UI.h('div', { class: 'mall-qty-head' }, '认购下单',
        UI.h('span', { class: 'hint', style: 'margin-left:auto' }, '提交后 ' + Store.TTL_MIN + ' 分钟内供应商确认生效')),
      UI.h('div', { class: 'mall-fgroup' },
        UI.h('div', { class: 'mall-flabel' }, '认购数量（湿吨）'),
        qtyInp),
      chipRow('交货方式', ['到场', '到站自提', '港口自提'], 'delivery'),
      chipRow('结算方式', ['现货现款', '货到付款', '账期结算', '分期付款'], 'settle'),
      UI.h('div', { class: 'mall-fgroup' },
        UI.h('div', { class: 'mall-flabel' }, '提货地址'),
        addrInp),
      calcBox,
      UI.h('div', { class: 'inline-flex', style: 'gap:8px;margin-top:12px' },
        UI.h('button', { class: 'primary', style: 'flex:1;margin:0',
          onclick: async () => {
            const r = await Store.subscribe(s.id, st.qty, st.delivery, st.settle, st.addr);
            if (!r.ok) { UI.toast(r.msg); return; }
            UI.toast('认购已提交：' + s.id + ' × ' + st.qty.toLocaleString() + ' 湿吨 @ ' + r.order.price + ' 元/湿吨，等待供应商 ' + Store.TTL_MIN + ' 分钟内确认', 'ok');
            location.hash = '#/mall-orders';
          } }, '提交认购 · 锁量')));

    page.innerHTML = '';
    page.appendChild(UI.h('div', { class: 'my-head' },
      UI.h('button', { onclick: () => { location.hash = '#/mall'; } }, '← 返回采购商城')));
    page.appendChild(UI.h('div', { class: 'mall-detail-wrap' }, left, right));
    renderCalc();
  };

  /* 我的认购（#/mall-orders）：钢厂认购单列表（联动 Store：待确认倒计时/取消，锁定/履约状态） */
  const ST_TXT = { pending: ['待供应商确认', 'tag orange'], locked: ['已锁定', 'tag green'],
    fulfilled: ['已履约', 'tag blue'], rejected: ['已拒绝', 'tag red'], timeout: ['已超时释放', 'tag gray'], released: ['已取消', 'tag gray'] };
  Pages.mall_orders = function (page) {
    const PAGE_SIZE = 10;
    let curPage = 1;
    const orders = Store.orders();
    const listBox = UI.h('div', { class: 'list-fixed' });   /* 定高 + 横向滚动（同其他列表页） */
    const countBox = UI.h('span', { class: 'hint' });
    const pagerBox = UI.h('div', { class: 'inline-flex', style: 'gap:6px' });
    function renderList() {
      const totalPages = Math.max(1, Math.ceil(orders.length / PAGE_SIZE));
      if (curPage > totalPages) curPage = totalPages;
      const pageRows = orders.slice((curPage - 1) * PAGE_SIZE, curPage * PAGE_SIZE);
      listBox.replaceChildren(UI.h('table', { class: 'grid' },
        UI.h('thead', {}, UI.h('tr', {},
          ['认购单号', '货源编号', '品种 · 产地', '港口', '数量（湿吨）', '成交单价', '总金额（万元）', '状态', '下单时间', '操作'].map((t) => UI.h('th', {}, t)))),
        UI.h('tbody', {}, pageRows.length ? pageRows.map((o) => {
          const s = Store.sourceById(o.srcId) || { name: '—', origin: '', port: '—' };
          return UI.h('tr', {},
            UI.h('td', {}, o.id), UI.h('td', {}, o.srcId),
            UI.h('td', {}, s.name + ' · ' + s.origin), UI.h('td', {}, s.port),
            UI.h('td', {}, o.qty.toLocaleString()), UI.h('td', {}, o.price + ' 元/湿吨'),
            UI.h('td', {}, fmtWan(o.qty * o.price / 10000)),
            UI.h('td', {}, o.state === 'pending'
              ? UI.h('span', { class: 'tag orange' }, '待供应商确认 ', UI.h('span', { class: 'js-cd', 'data-dl': String(o.deadline) }, ''))
              : UI.h('span', { class: ST_TXT[o.state] ? ST_TXT[o.state][1] : 'tag gray' }, ST_TXT[o.state] ? ST_TXT[o.state][0] : o.state)),
            UI.h('td', { class: 'hint' }, String(o.createdAt || '').slice(5, 16)),   /* D16：时间列带日期 MM-DD HH:MM */
            UI.h('td', {}, o.state === 'pending'
              ? UI.h('a', { href: 'javascript:;', class: 'xa-review', onclick: async () => { const r = await Store.cancelOrder(o.id); if (!r.ok) UI.toast(r.msg, 'err'); window.App.route(); } }, '取消')
              : (o.state === 'locked' && o.soId
                ? UI.h('a', { href: 'javascript:;', class: 'xa-review', onclick: () => { location.hash = '#/order?line=xs'; } }, '查看集销订单')
                : '—')));
        })
          : [UI.h('tr', {}, UI.h('td', { colspan: 10, class: 'hint', style: 'text-align:center' }, '暂无认购单，去采购商城看看货源吧'))])));
      countBox.textContent = '共 ' + orders.length + ' 条';
      pagerBox.replaceChildren(
        UI.h('button', { class: 'sm', onclick: () => { if (curPage > 1) { curPage--; renderList(); } } }, '上一页'),
        UI.h('span', { class: 'xa-page-on', style: 'padding:4px 10px;border:1px solid var(--gray-4);border-radius:7px' }, curPage + ' / ' + totalPages),
        UI.h('button', { class: 'sm', onclick: () => { if (curPage < totalPages) { curPage++; renderList(); } } }, '下一页'));
    }
    page.innerHTML = '';
    page.appendChild(UI.h('div', { class: 'card' },
      UI.h('div', { class: 'pub-form-head' },
        UI.h('h3', {}, '我的认购'),
        UI.h('span', { class: 'hint' }, '认购需供应商 ' + Store.TTL_MIN + ' 分钟内确认；超时未确认自动释放额度')),
      listBox,
      UI.h('div', { class: 'xa-foot' }, countBox, pagerBox),
      UI.h('div', { class: 'inline-flex', style: 'gap:8px;margin-top:12px' },
        UI.h('button', { onclick: () => { location.hash = '#/mall'; } }, '继续选购'),
        UI.h('button', { style: 'margin-left:auto', onclick: async () => { await Store.clearOrders(); window.App.route(); } }, '清空'))));
    renderList();
    bindCountdown(page);
    /* 超时释放/跨设备同步后自动刷新列表（D17：订单内容无变化时不触发 route，避免分页被重置回第 1 页） */
    const marker = UI.h('div');
    page.appendChild(marker);
    let sig = JSON.stringify(orders.map((o) => [o.id, o.state, o.qty]));
    Store.watch(marker, () => {
      const ns = JSON.stringify(Store.orders().map((o) => [o.id, o.state, o.qty]));
      if (ns === sig) return;
      sig = ns;
      window.App.route();
    });
  };
})();
