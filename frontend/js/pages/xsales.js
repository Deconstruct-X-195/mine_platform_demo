/* 运营端 · 集销管理：集销工作台 / 货源审核 / 供给池运营（数据源 Store 三端联动） */
(function () {
  window.Pages = window.Pages || {};

  const KV = (k, v) => UI.h('div', { class: 'side-kv-row' },
    UI.h('span', { class: 'side-kv-k' }, k), UI.h('span', { class: 'side-kv-v' }, v));
  const fmt2 = (n) => Number(n).toFixed(2);
  /* 'MM-DD HH:MM' 时间标签是否落在近 7 天内（无日期标签视为不限） */
  const within7 = (md) => {
    const m = /^(\d{2})-(\d{2})/.exec(md || '');
    if (!m) return true;
    const now = new Date();
    const t = new Date(now.getFullYear(), Number(m[1]) - 1, Number(m[2]));
    return (now - t) / 864e5 <= 7;
  };
  const nowHM = () => { const d = new Date(); return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0'); };
  const dateStr = () => { const d = new Date(); return '' + d.getFullYear() + String(d.getMonth() + 1).padStart(2, '0') + String(d.getDate()).padStart(2, '0'); };
  /* 前端真实导出：生成带 BOM 的 CSV 下载（Excel 可直接打开） */
  function exportCsv(filename, rows) {
    const csv = '\ufeff' + rows.map((r) => r.map((c) => '"' + String(c == null ? '' : c).replace(/"/g, '""') + '"').join(',')).join('\r\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
    const a = UI.h('a', { href: URL.createObjectURL(blob), download: filename });
    document.body.appendChild(a);
    a.click();
    a.remove();
    UI.toast('已导出 ' + filename, 'ok');
  }

  /* 区间口径：今日 / 本月 / 本季度（按 'MM-DD HH:MM' 时间标签判定） */
  const RNG_LBL = { day: '今日', month: '本月', quarter: '本季度' };
  function inRng(md, rng) {
    const m = String(md || '').slice(0, 5);
    if (!/^\d{2}-\d{2}$/.test(m)) return false;
    const now = new Date();
    const mm = String(now.getMonth() + 1).padStart(2, '0');
    if (rng === 'day') return m === mm + '-' + String(now.getDate()).padStart(2, '0');
    if (rng === 'month') return m.slice(0, 2) === mm;
    const q0 = Math.floor(now.getMonth() / 3) * 3; /* 季度起始月（0 基） */
    const mon = Number(m.slice(0, 2));
    return mon >= q0 + 1 && mon <= q0 + 3;
  }
  function dealsCount(rng) {
    return Store.xorders().filter((o) => inRng(o.at || '', rng)).length;
  }

  /* 共享：KPI 三卡（集销工作台 / 供给池运营 通用）；成交订单随区间（今日/本月/本季度）变化 */
  function xkpiRow(onMall, rng, deals) {
    const availSum = onMall.reduce((a, s) => a + Store.availOf(s), 0);
    const lockedSum = onMall.reduce((a, s) => a + s.locked, 0);
    return UI.h('div', { class: 'xw-kpis' },
      UI.h('div', { class: 'card xw-kpi' },
        UI.h('div', { class: 'xw-kpi-top' }, UI.h('span', {}, '供给池可售量')),
        UI.h('div', { class: 'xw-kpi-val' }, fmt2(availSum), UI.h('span', { class: 'xw-kpi-unit' }, '万吨'))),
      UI.h('div', { class: 'card xw-kpi' },
        UI.h('div', { class: 'xw-kpi-top' }, UI.h('span', {}, '已锁待履约')),
        UI.h('div', { class: 'xw-kpi-val' }, fmt2(lockedSum), UI.h('span', { class: 'xw-kpi-unit' }, '万吨'))),
      UI.h('div', { class: 'card xw-kpi' },
        UI.h('div', { class: 'xw-kpi-top' }, UI.h('span', {}, RNG_LBL[rng] + '成交订单')),
        UI.h('div', { class: 'xw-kpi-val' }, String(deals), UI.h('span', { class: 'xw-kpi-unit' }, '单'))));
  }

  /* 共享：供给结构（集销工作台 / 供给池运营 通用）——资源结构与品种占比拆为两张小卡同行展示 */
  function xsSupplyCard(onMall) {
    const sbar = (label, val, max, cls) => UI.h('div', { class: 'xw-sbar' },
      UI.h('span', { class: 'xw-sbar-k' }, label),
      UI.h('span', { class: 'xw-sbar-track' }, UI.h('i', { class: cls || '', style: 'width:' + Math.round(val / max * 100) + '%' })),
      UI.h('b', { class: 'xw-sbar-v' }, fmt2(val) + ' 万湿吨'));
    const byStatus = { '港口现货': 0, '海运在途': 0, '前置仓': 0, '计划货源': 0 };
    onMall.forEach((s) => { byStatus[s.status] = (byStatus[s.status] || 0) + Store.availOf(s); });
    const stMax = Math.max.apply(null, Object.keys(byStatus).map((k) => byStatus[k]).concat([1]));
    const byVar = { PB粉: 0, '中华混一号': 0, other: 0 };
    onMall.forEach((s) => {
      if (s.name === 'PB粉') byVar.PB粉 += Store.availOf(s);
      else if (s.name === '中华混一号') byVar['中华混一号'] += Store.availOf(s);
      else byVar.other += Store.availOf(s);
    });
    const varSum = byVar.PB粉 + byVar['中华混一号'] + byVar.other || 1;
    const pPB = Math.round(byVar.PB粉 / varSum * 1000) / 10;
    const pZH = Math.round(byVar['中华混一号'] / varSum * 1000) / 10;
    const pOT = Math.max(0, Math.round((100 - pPB - pZH) * 10) / 10);
    return UI.h('div', { style: 'display:grid;grid-template-columns:1fr 1fr;gap:14px' },
      /* 左卡：四类资源状态余量横条 */
      UI.h('div', { class: 'card', style: 'min-height:230px' },
        UI.h('h3', { class: 'bar-title' }, '资源结构'),
        sbar('港口现货', byStatus['港口现货'], stMax, 'c-blue'),
        sbar('海运在途', byStatus['海运在途'], stMax, 'c-blue'),
        sbar('前置仓库存', byStatus['前置仓'], stMax, 'c-green'),
        sbar('计划货源', byStatus['计划货源'], stMax, 'c-gray')),
      /* 右卡：品种占比环形饼图（内容在卡内垂直居中） */
      UI.h('div', { class: 'card', style: 'display:flex;flex-direction:column;min-height:230px' },
        UI.h('h3', { class: 'bar-title' }, '品种占比'),
        UI.h('div', { class: 'xw-pie-wrap', style: 'flex:1' },
          UI.h('div', { class: 'xw-pie', style: 'background:conic-gradient(#2f6fed 0 ' + pPB + '%, #22b8cf ' + pPB + '% ' + (pPB + pZH) + '%, #9aa3af ' + (pPB + pZH) + '% 100%)' }),
          UI.h('div', { class: 'xw-pie-legend' },
            UI.h('div', {}, UI.h('i', { class: 'dot d-blue' }), 'PB 粉', UI.h('b', {}, pPB + '%')),
            UI.h('div', {}, UI.h('i', { class: 'dot d-cyan' }), '中华混一号', UI.h('b', {}, pZH + '%')),
            UI.h('div', {}, UI.h('i', { class: 'dot d-gray' }), '其他品种', UI.h('b', {}, pOT + '%'))))));
  }

  /* 共享：今日待办卡（唯一待办：货源待审核，位于供给池运营页；固定高度 + 点击跳转货源审核页） */
  function xsTodoCard(db) {
    const pendAudit = db.sources.filter((s) => s.audit === 'pending');
    return UI.h('div', { class: 'card' },
      UI.h('h3', { class: 'bar-title' }, '今日待办'),
      UI.h('div', { style: 'height:300px;overflow-y:auto' },
        UI.h('div', {
          class: 'xw-todo link',
          style: 'cursor:pointer',
          onclick: () => { location.hash = '#/xsale-audit'; },
        },
          UI.h('span', { class: 'xw-tico t-blue' }, '审'),
          UI.h('div', { class: 'xw-todo-main' },
            UI.h('b', {}, '货源待审核'),
            UI.h('span', { class: 'hint' }, pendAudit.length
              ? pendAudit[0].name + ' ' + fmt2(pendAudit[0].total) + ' 万吨 · ' + (pendAudit[0].dev || '价格待校验')
              : '暂无待审核货源，点击进入货源审核页')),
          UI.h('b', { class: 'xw-todo-n' }, String(pendAudit.length)))));
  }

  /* -------- 集销工作台（#/xsale-workbench） -------- */
  Pages.xsale_workbench = function (page) {
    const db = Store.get();
    const onMall = db.sources.filter((s) => s.audit === 'approved' && s.shelf === 'on');
    const pendAudit = db.sources.filter((s) => s.audit === 'pending');
    const pendOrder = db.orders.filter((o) => o.state === 'pending');
    const availSum = onMall.reduce((a, s) => a + Store.availOf(s), 0);
    const lockedSum = onMall.reduce((a, s) => a + s.locked, 0);
    const head = UI.h('div', { class: 'xw-head' },
      UI.h('div', {},
        UI.h('h2', { class: 'xw-title' }, '集销工作台'),
        UI.h('div', { class: 'xw-sub' }, '供给池实时快照（Store 三端联动） · 单位: 万吨 / 元/湿吨')),
      UI.h('div', { class: 'xw-head-ctl' },
        UI.h('div', { class: 'xw-range' },
          ['day', 'month', 'quarter'].map((k) => UI.h('button', {
            class: 'xw-rng' + (poolRng === k ? ' active' : ''),
            onclick: () => { poolRng = k; location.hash = '#/xsale-pool'; },
          }, RNG_LBL[k]))),
        UI.h('button', { class: 'primary', onclick: () => {
          const rows = [
            ['指标', '数值'],
            ['供给池可售量（万吨）', fmt2(availSum)],
            ['已锁待履约（万吨）', fmt2(lockedSum)],
            ['在架货源（条）', String(onMall.length)],
            ['待审核货源（条）', String(pendAudit.length)],
            ['待确认认购（单）', String(pendOrder.length)],
            [],
            ['货源编号', '品种', '资源状态', '总量', '已锁', '余量', '模式', '供应商'],
          ].concat(onMall.map((s) => [s.id, s.name, s.status, fmt2(s.total), fmt2(s.locked), fmt2(Store.availOf(s)), s.mode, s.owner]));
          exportCsv('集销日报_' + dateStr() + '.csv', rows);
        } }, '导出日报')));

    const kpis = xkpiRow(onMall, poolRng, dealsCount(poolRng));

    /* 中排：供给结构 | 今日待办（数据源 Store：状态/品种分布实时计算） */
    const supply = xsSupplyCard(onMall);

    page.innerHTML = '';
    page.appendChild(head);
    page.appendChild(kpis);
    /* 供给结构独占整行（今日待办移至供给池运营页） */
    page.appendChild(UI.h('div', { style: 'margin-top:14px' }, supply));
    /* 实时刷新：Store 任何变更（含跨设备同步/超时释放）自动重建工作台 */
    const marker = UI.h('div');
    page.appendChild(marker);
    Store.watch(marker, () => window.App.route());
  };
  /* -------- 货源审核（#/xsale-audit） -------- */
  /* 数据源 Store：待审核货源由供应商端「货源发布」实时推送，审核动作即时联动供给池与采购商城 */
  const DEV_CLS = { ok: 'tag green', warn: 'tag orange', bad: 'tag red' };
  const ST_CLS = { '港口现货': 'src-tag-pill t-blue', '海运在途': 'src-tag-pill t-cyan', '前置仓': 'src-tag-pill t-green', '计划货源': 'src-tag-pill t-gray' };

  Pages.xsale_audit = function (page) {
    const db = Store.get();
    const pend = db.sources.filter((s) => s.audit === 'pending');
    const apvd = db.sources.filter((s) => s.audit === 'approved');
    const rej = db.sources.filter((s) => s.audit === 'rejected');
    const off = db.sources.filter((s) => s.audit === 'approved' && s.shelf === 'off');

    const TABS = [['pending', '待审核', pend.length], ['approved', '已通过', apvd.length], ['rejected', '已驳回', rej.length], ['off', '已下架', off.length]];
    let curTab = 'pending';
    let curPage = 1;
    const PAGE_SIZE = 10;   /* 每页 10 条，与其他列表页一致 */
    let kw = '';
    const detailLink = (id) => UI.h('a', { href: 'javascript:;', class: 'xa-review', onclick: () => { location.hash = '#/xsale-audit-detail?id=' + id; } }, '详情');
    function colsFor() {
      if (curTab === 'pending') return {
        head: ['选择', '货源编号', '供应商', '品种', '可售量', '资源状态', '报价', '资料', '提交', '操作'],
        row: (s) => [
          UI.h('td', {}, UI.h('input', { type: 'checkbox' })),
          UI.h('td', {}, s.id), UI.h('td', {}, s.owner), UI.h('td', {}, s.name),
          UI.h('td', {}, fmt2(s.total)),
          UI.h('td', {}, UI.h('span', { class: ST_CLS[s.status] }, s.status)),
          UI.h('td', {}, String(s.price)),
          UI.h('td', {}, UI.h('span', { class: DEV_CLS[s.report ? 'ok' : 'warn'] }, s.report ? '齐全' : (s.reportText || '缺项'))),
          UI.h('td', { class: 'hint' }, s.submittedAt || '—'),
          UI.h('td', {}, UI.h('a', { href: 'javascript:;', class: 'xa-review', onclick: () => { location.hash = '#/xsale-audit-detail?id=' + s.id; } }, '审核')),
        ],
      };
      if (curTab === 'approved') return {
        head: ['货源编号', '供应商', '品种', '资源状态', '可售量', '报价', '模式', '状态', '入池时间', '操作'],
        row: (s) => [
          UI.h('td', {}, s.id), UI.h('td', {}, s.owner), UI.h('td', {}, s.name),
          UI.h('td', {}, UI.h('span', { class: ST_CLS[s.status] }, s.status)),
          UI.h('td', {}, fmt2(Store.availOf(s))),
          UI.h('td', {}, String(s.price)),
          UI.h('td', {}, UI.h('span', { class: 'tag blue' }, s.mode)),
          UI.h('td', {}, UI.h('span', { class: s.shelf === 'on' ? 'tag green' : 'tag gray' }, s.shelf === 'on' ? '在池' : '已下架')),
          UI.h('td', { class: 'hint' }, s.poolAt || '—'),
          UI.h('td', {}, detailLink(s.id)),
        ],
      };
      if (curTab === 'rejected') return {
        head: ['货源编号', '供应商', '品种', '报价', '驳回理由', '提交时间', '操作'],
        row: (s) => [
          UI.h('td', {}, s.id), UI.h('td', {}, s.owner), UI.h('td', {}, s.name),
          UI.h('td', {}, String(s.price)),
          UI.h('td', { class: 'hint' }, s.rejectReason || '—'),
          UI.h('td', { class: 'hint' }, s.submittedAt || '—'),
          UI.h('td', {}, detailLink(s.id)),
        ],
      };
      return {
        head: ['货源编号', '供应商', '品种', '资源状态', '可售量', '报价', '入池时间', '操作'],
        row: (s) => [
          UI.h('td', {}, s.id), UI.h('td', {}, s.owner), UI.h('td', {}, s.name),
          UI.h('td', {}, UI.h('span', { class: ST_CLS[s.status] }, s.status)),
          UI.h('td', {}, fmt2(Store.availOf(s))),
          UI.h('td', {}, String(s.price)),
          UI.h('td', { class: 'hint' }, s.poolAt || '—'),
          UI.h('td', {}, detailLink(s.id)),
        ],
      };
    }
    const tb = UI.h('div', { class: 'list-fixed' });   /* 定高列表区（同其他页面）：表头 39px + 10 行，超出滚动 */
    const countBox = UI.h('span', { class: 'hint' });
    const pagerBox = UI.h('div', { class: 'inline-flex', style: 'gap:6px' });
    function renderPager(total, totalPages) {
      countBox.textContent = '共 ' + total + ' 条';
      pagerBox.replaceChildren(
        UI.h('button', { class: 'sm', onclick: () => { if (curPage > 1) { curPage--; renderTable(); } } }, '上一页'),
        UI.h('span', { class: 'xa-page-on', style: 'padding:4px 10px;border:1px solid var(--gray-4);border-radius:7px' }, curPage + ' / ' + totalPages),
        UI.h('button', { class: 'sm', onclick: () => { if (curPage < totalPages) { curPage++; renderTable(); } } }, '下一页'));
    }
    function renderTable() {
      const list = { pending: pend, approved: apvd, rejected: rej, off: off }[curTab];
      const rows = list.filter((s) =>
        (!kw || (s.id + s.owner).indexOf(kw) >= 0)
        && (variety === '全部' || s.name === variety)
        && (!recent7 || !s.submittedAt || within7(s.submittedAt)));
      const totalPages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
      if (curPage > totalPages) curPage = totalPages;
      const pageRows = rows.slice((curPage - 1) * PAGE_SIZE, curPage * PAGE_SIZE);
      const cfg = colsFor();
      const colspan = cfg.head.length;
      tb.replaceChildren(UI.h('table', { class: 'grid' },
        UI.h('thead', {}, UI.h('tr', {}, cfg.head.map((t) => UI.h('th', {}, t)))),
        UI.h('tbody', {}, pageRows.length ? pageRows.map((s) => UI.h('tr', {}, cfg.row(s)))
          : [UI.h('tr', {}, UI.h('td', { colspan: colspan, class: 'hint', style: 'text-align:center' },
            curTab === 'pending' ? '暂无待审核货源，供应商提交后将实时出现在这里' : '暂无记录'))])));
      renderPager(rows.length, totalPages);
    }
    function renderTabs() {
      tabBox.replaceChildren(...TABS.map(([k, label, n]) => UI.h('button', {
        class: 'xa-tab' + (curTab === k ? ' active' : ''),
        onclick: () => { curTab = k; curPage = 1; renderTabs(); renderTable(); },
      }, label + ' ' + n)));
    }
    const tabBox = UI.h('div', { class: 'xa-tabs' });
    let variety = '全部';
    let recent7 = false;
    const kwInp = UI.h('input', { type: 'text', placeholder: '货源编号 / 供应商', style: 'width:170px' });
    const doSearch = () => { kw = kwInp.value.trim(); curPage = 1; renderTable(); };
    kwInp.addEventListener('keydown', (e) => { if (e.key === 'Enter') doSearch(); });
    /* 品种下拉筛选（自定义下拉，兼容内嵌浏览器；选项变化后整体重建以刷新选中态） */
    function varietyDd() {
      const btn = UI.h('button', { class: 'xw-dd' }, '品种: ' + variety + ' ', UI.h('span', { class: 'hint' }, '▾'));
      const panel = UI.h('div', { class: 'xa-dd-panel' },
        ['全部', 'PB粉', '中华混一号', '卡粉', '超特粉'].map((v) => UI.h('button', {
          class: 'xa-dd-item' + (variety === v ? ' on' : ''),
          onclick: (e) => {
            e.stopPropagation();
            variety = v; curPage = 1;
            dd.replaceChildren(varietyDd());
            renderTable();
          },
        }, v)));
      const dd = UI.h('div', { class: 'xa-dd' }, btn, panel);
      btn.addEventListener('click', (e) => { e.stopPropagation(); dd.classList.toggle('open'); });
      return dd;
    }
    const listCard = UI.h('div', { class: 'card' },
      /* 第一行：四个页签 */
      UI.h('div', { class: 'my-toolbar' }, tabBox),
      /* 第二行：品种下拉 + 搜索框/搜索按钮同行 */
      UI.h('div', { class: 'my-toolbar' },
        varietyDd(),
        kwInp,
        UI.h('button', { class: 'sm primary', onclick: doSearch }, '搜索'),
        UI.h('button', { class: 'sm' + (recent7 ? ' primary' : ''), style: 'margin-left:auto', onclick: () => { recent7 = !recent7; curPage = 1; renderTable(); } }, recent7 ? '近 7 天' : '全部时间')),
      tb,
      UI.h('div', { class: 'xa-foot' },
        countBox,
        pagerBox));
    renderTabs();
    renderTable();
    /* 点击空白处收起下拉（D20：挂 page 元素，防 document 级监听跨页累积） */
    if (!page.__xaDdBound) {
      page.__xaDdBound = true;
      page.addEventListener('click', () => page.querySelectorAll('.xa-dd.open').forEach((d) => d.classList.remove('open')));
    }
    page.innerHTML = '';
    page.appendChild(listCard);
  };

  /* 货源审核详情（#/xsale-audit-detail?id=）：点击列表「审核」进入，含自动校验规则与审核操作 */
  Pages.xsale_audit_detail = function (page, user, query) {
    const db = Store.get();
    const s = db.sources.find((x) => x.id === (query && query.id))
      || db.sources.find((x) => x.audit === 'pending') || db.sources[0];
    /* 修改申请对比（审核详情）：原信息 vs 修改后，变更项高亮 */
  function editDiffBlock(s) {
    const pe = s.pendingEdit || {};
    const rows = [
      ['品种', s.name, pe.name], ['产地 / 矿山', s.origin, pe.origin], ['混配矿', s.blend, pe.blend],
      ['资源状态', s.status, pe.status], ['可售总量', fmt2(s.total) + ' 万吨', pe.total != null ? fmt2(pe.total) + ' 万吨' : null],
      ['港口', s.port, pe.port],
      ['铁 Fe (%)', s.fe, pe.fe], ['SiO₂ (%)', s.sio2, pe.sio2], ['Al₂O₃ (%)', s.al2o3, pe.al2o3],
      ['P (%)', s.p, pe.p], ['S (%)', s.s, pe.s], ['水分 (%)', s.moisture, pe.moisture],
      ['销售模式', s.mode, pe.mode], ['价格（元/湿吨）', s.price, pe.price],
      ['供货时间', s.lead || '—', pe.lead], ['支持拆单', s.split, pe.split],
      ['最小起订（湿吨）', s.minLot, pe.minLot], ['最大上限（湿吨）', s.maxLot, pe.maxLot],
      ['检验报告', s.report ? '已上传' : '未上传', pe.report == null ? null : (pe.report ? '已上传' : '未上传')],
    ];
    return UI.h('div', { style: 'margin-top:12px' },
      UI.h('div', { class: 'xa-check-head' }, '修改申请对比（原信息 → 修改后）',
        UI.h('span', { class: 'badge blue', style: 'margin-left:auto' }, '审核通过后应用新信息')),
      UI.h('table', { class: 'grid' },
        UI.h('thead', {}, UI.h('tr', {}, ['字段', '原信息', '修改后'].map((t) => UI.h('th', {}, t)))),
        UI.h('tbody', {}, rows.map(([k, a, b]) => UI.h('tr', {},
          UI.h('td', { class: 'hint' }, k),
          UI.h('td', {}, String(a == null ? '—' : a)),
          UI.h('td', { style: b != null && String(b) !== String(a) ? 'color:var(--primary);font-weight:600' : '' }, String(b == null ? '—' : b)))))));
  }

  const id = s.id, sup = s.owner, name = s.name;
    const avail = fmt2(s.total), st = s.status, price = String(s.price);
    const docs = s.report ? '齐全' : (s.reportText || '缺项');
    const docsK = s.report ? 'ok' : 'warn';
    const time = s.submittedAt || '—';
    const lo = s.refLo || Math.round(s.price * 0.945), hi = s.refHi || Math.round(s.price * 0.97);
    const median = s.median || Math.round(s.price * 0.96);
    const dev = s.dev || ('-' + Math.round(Math.abs(1 - s.price / median) * 1000) / 10 + '% 合理');
    const devK = s.devK || 'ok';
    const ruleCard = UI.h('div', { class: 'card' },
      UI.h('h3', { class: 'bar-title' }, '自动校验规则（审核通过即写入供给池）'),
      UI.h('div', { class: 'mall-chips' },
        ['R1 权属资质', 'R2 指标口径', 'R3 价格偏离 ±3%', 'R4 可售量 ≤库存', 'R5 船期逻辑', 'R6 黑名单拦截'].map((t) => UI.h('span', { class: 'mall-chip' }, t))));
    const checks = [
      ['ok', 'R1 权属与资质', '营业执照、矿权/长协证明已核验，供应商处于有效准入期。'],
      ['ok', 'R2 指标口径', 'Fe、SiO₂、Al₂O₃、水分已按平台口径统一，单位一致。'],
      devK === 'bad'
        ? ['bad', 'R3 价格偏离', dev + '：超出 ±3% 阈值，同品种近 7 日成交中位价 ' + median + ' 元/吨，需说明成本构成或改为区间报价。']
        : devK === 'warn'
          ? ['warn', 'R3 价格偏离', dev + '：接近阈值，需补充说明定价依据。']
          : ['ok', 'R3 价格偏离', '申报价在平台参考区间 ' + lo + ' - ' + hi + ' 元/吨内，偏离可控。'],
      ['ok', 'R4 可售量与库存匹配', '堆场实盘充足，可售 ' + avail + ' 万吨未超限，船期逻辑无误。'],
      docsK === 'ok'
        ? ['ok', 'R6 质检报告', '已上传最近一期第三方检验报告，口径与平台一致。']
        : ['warn', 'R6 质检报告缺失', '未上传最近一期第三方检验报告，建议要求补正后放行。'],
    ];
    const pass = checks.filter((c) => c[0] === 'ok').length;
    const hits = checks.filter((c) => c[0] !== 'ok').map((c) => c[1].split(' ')[0]);
    const devBadge = devK === 'bad' ? UI.h('span', { class: 'badge red' }, '价格偏离预警')
      : devK === 'warn' ? UI.h('span', { class: 'badge orange' }, '价格需说明') : null;
    const noteInp = UI.h('textarea', { class: 'xa-textarea',
      placeholder: devK === 'ok' ? '可填写通过说明或附加条件；通过后上架至供给池，开放挂牌直购并可参与拼单。' : '请补充报价成本依据及第三方质检报告；通过后上架至供给池，开放挂牌直购并可参与拼单。' });
    const panel = UI.h('div', { class: 'card' },
      UI.h('div', { class: 'hint' }, id + ' · 提交于 ' + time + ' · 供应商 ' + sup),
      UI.h('div', { class: 'xa-name' }, name, devBadge),
      UI.h('div', { class: 'xa-steps' },
        [['供应商提交', 'on'], ['平台校验', 'on'], ['上架供给池', s.audit === 'approved' ? 'on' : ''], ['开放认购', s.audit === 'approved' ? 'on' : '']].map(([t, on]) =>
          UI.h('span', { class: 'xa-step' + (on ? ' on' : '') }, t))),
      /* 修改申请：原信息 vs 修改后 字段级对比；下架申请：仅展示下架原因 */
      s.editReq ? editDiffBlock(s) : null,
      s.offReq ? UI.h('div', { class: 'pub-note', style: 'margin-top:10px' }, '下架申请 · 下架原因：' + (s.offReason || '未填写') + '。审核通过后商城下架，驳回维持原状（审核期间商城锁定无法认购）。') : null,
      UI.h('div', { class: 'side-kv', style: 'margin-top:12px' },
        KV('资源状态', st + ' · 平台认证堆场'),
        KV('可售量 / 已锁量', avail + ' 万吨 / ' + fmt2(s.locked)),
        KV('计价 / 履约方式', s.basis + ' · ' + s.delivery)),
      UI.h('div', { class: 'xa-price' },
        UI.h('div', { class: 'xa-price-box' }, UI.h('span', { class: 'hint' }, '申报价（元/湿吨）'), UI.h('b', {}, price)),
        UI.h('div', { class: 'xa-price-box' }, UI.h('span', { class: 'hint' }, '平台参考区间'), UI.h('b', {}, lo + ' - ' + hi)),
        UI.h('div', { class: 'xa-price-box' }, UI.h('span', { class: 'hint' }, '偏离度'),
          UI.h('b', { style: 'color:' + (devK === 'ok' ? 'var(--text-green)' : 'var(--text-red)') }, dev.split(' ')[0])),
        UI.h('span', { class: 'badge ' + (devK === 'ok' ? 'green' : 'orange') }, devK === 'bad' ? '需成本依据' : devK === 'warn' ? '需说明' : '无异常')),
      UI.h('div', { class: 'xa-check-head' }, '自动校验清单',
        UI.h('span', { class: 'badge ' + (pass === checks.length ? 'green' : 'orange'), style: 'margin-left:auto' }, '通过 ' + pass + '/' + checks.length)),
      ...checks.map(([k, t, d]) => UI.h('div', { class: 'xa-check ' + k },
        UI.h('span', { class: 'xa-check-mark' }, k === 'ok' ? '✓' : '!'),
        UI.h('div', { class: 'xa-check-body' }, UI.h('b', {}, t), UI.h('span', { class: 'hint' }, ' ' + d)))),
      UI.h('div', { class: 'mall-flabel', style: 'margin-top:12px' }, '审核意见'),
      noteInp,
      UI.h('div', { class: 'mall-flabel', style: 'margin-top:12px' }, '操作留痕（全流程可审计）'),
      ...[
        [time, '供应商 ' + sup + ' 提交货源，版本 V1'],
        ['系统校验', hits.length ? '系统自动校验完成，命中 ' + hits.join('、') + ' 风险项' : '系统自动校验完成，未命中风险'],
        [nowHM(), '运营（工号 OP-018）打开审核详情，待执行审核动作'],
      ].map(([t, d]) => UI.h('div', { class: 'xa-log' }, UI.h('b', {}, t), UI.h('span', { class: 'hint' }, d))),
      UI.h('div', { class: 'inline-flex', style: 'gap:8px;margin-top:12px' },
        UI.h('button', { class: 'primary', style: 'flex:1.6;margin:0', onclick: async () => {
          if (s.audit !== 'pending') { UI.toast('该货源已完成审核'); return; }
          const okk = await Store.audit(id, 'pass');
          UI.toast(okk ? id + ' 已通过并上架供给池，采购商城同步开放认购' : '审核操作失败，请稍后重试', okk ? 'ok' : 'err');
          if (okk) location.hash = '#/xsale-audit';
        } }, '通过并上架'),
        UI.h('button', { style: 'flex:1;margin:0;color:var(--text-red);border-color:rgba(255,59,48,.4)', onclick: async () => {
          if (s.audit !== 'pending') { UI.toast('该货源已完成审核'); return; }
          const reason = (noteInp.value || '').trim() || '资料/价格需补正';
          const okk = await Store.audit(id, 'reject', reason);
          UI.toast(okk ? (id + ' 已驳回：' + reason) : '审核操作失败，请稍后重试', okk ? undefined : 'err');
          if (okk) location.hash = '#/xsale-audit';
        } }, '驳回并说明')));
    page.innerHTML = '';
    page.appendChild(UI.h('div', { class: 'my-head' },
      UI.h('button', { onclick: () => { location.hash = '#/xsale-audit'; } }, '← 返回货源审核')));
    page.appendChild(ruleCard);
    page.appendChild(UI.h('div', { style: 'margin-top:14px' }, panel));
  };
  /* -------- 供给池运营（#/xsale-pool） -------- */
  /* 数据源 Store：池内货源 = 审核通过货源；置顶/暂停/下架即时联动采购商城与供应商端 */
  const POOL_ST = { '在售': 'tag green', '推荐中': 'tag blue', '已暂停': 'tag orange', '待撤池': 'tag gray', '已下架': 'tag gray' };

  const poolStOf = (s) => s.shelf === 'off' ? '已下架' : (s.poolState || '在售');
  /* 池内货源表行（单行操作：置顶/暂停-恢复/下架，均先确认；withSel=true 时含前置勾选框） */
  function poolRowHtml(s, stOf, rowOp, withSel) {
    const cells = [];
    if (withSel) cells.push(UI.h('td', {}, UI.h('input', { type: 'checkbox' })));
    cells.push(
      UI.h('td', {}, s.id), UI.h('td', {}, s.name), UI.h('td', {}, s.port),
      UI.h('td', {}, fmt2(s.total)),
      UI.h('td', {}, fmt2(s.locked) + ' / ' + fmt2(Store.availOf(s))),
      UI.h('td', {}, UI.h('span', { class: POOL_ST[stOf(s)] || 'tag gray' }, stOf(s))),
      UI.h('td', { class: 'hint' }, s.poolAt || '—'),
      UI.h('td', {}, UI.h('span', { class: 'inline-flex', style: 'gap:8px' },
        UI.h('a', { href: 'javascript:;', class: 'xa-review', onclick: () => rowOp(s, 'pin') }, '置顶'),
        stOf(s) === '已暂停'
          ? UI.h('a', { href: 'javascript:;', class: 'xa-review', onclick: () => rowOp(s, 'resume') }, '恢复')
          : UI.h('a', { href: 'javascript:;', class: 'xa-review', onclick: () => rowOp(s, 'pause') }, '暂停'),
        UI.h('a', { href: 'javascript:;', class: 'xa-review', onclick: () => rowOp(s, 'off') }, '下架'))));
    return UI.h('tr', {}, ...cells);
  }
  /* 单行操作（Store 联动）：置顶 / 暂停-恢复 / 下架，均先弹确认，即时影响采购商城与供应商端 */
  function poolRowOp() {
    const OP_LABEL = { pin: '置顶推荐', pause: '暂停认购', resume: '恢复认购', off: '下架' };
    return async (s, op) => {
      const extra = op === 'pause' ? '暂停后采购商城同步不可下单。' : op === 'off' ? '下架后将移出供给池。' : '';
      if (!await UI.confirmBox('确认对货源 ' + s.id + ' 执行「' + OP_LABEL[op] + '」？' + extra)) return;
      const okk = await Store.poolOp(s.id, op);
      UI.toast(okk ? s.id + '：' + (op === 'pin' ? '已置顶推荐' : op === 'pause' ? '已暂停认购，商城同步不可下单' : op === 'resume' ? '已恢复认购' : '已下架并移出供给池')
        : s.id + '：操作失败，请稍后重试', okk ? 'ok' : 'err');
      if (okk) window.App.route();
    };
  }

  /* 区间选择持久化在模块级：自动刷新（App.route）后保持所选区间 */
  let poolRng = 'day';

  Pages.xsale_pool = function (page) {
    const db = Store.get();
    const poolRows = db.sources.filter((s) => s.audit === 'approved');
    const stOf = poolStOf;
    const rowOp = poolRowOp();
    /* 池内动态：固定高度滚动，仅展示今日动态；「详细」进入池内动态详情页 */
    const feedList = (items) => UI.h('div', { style: 'height:300px;overflow-y:auto' },
      items.length ? items.map((f) => UI.h('div', { class: 'xa-log' }, UI.h('b', {}, f.t), UI.h('span', { class: 'hint' }, f.d)))
        : [UI.h('div', { class: 'empty' }, '暂无动态')]);
    const isToday = (t) => /^\d{2}:\d{2}/.test(t || '');
    function render() {
      /* 区间过滤：KPI 三卡与两张结构小卡随 今日/本月/本季度 联动 */
      const onRng = poolRows.filter((s) => s.shelf === 'on' && inRng(s.poolAt || s.submittedAt, poolRng));
      const head = UI.h('div', { class: 'xw-head' },
        UI.h('div', { class: 'xw-head-ctl', style: 'margin-left:auto' },
          UI.h('div', { class: 'xw-range' },
            ['day', 'month', 'quarter'].map((k) => UI.h('button', {
              class: 'xw-rng' + (poolRng === k ? ' active' : ''),
              /* route 渲染进游离 holder 后再换入 #page，闭包内的 render() 写不到真实 DOM——统一走 App.route() 重建 */
              onclick: () => { poolRng = k; window.App.route(); },
            }, RNG_LBL[k])))));
      const kpis = xkpiRow(onRng, poolRng, dealsCount(poolRng));
      const feed = UI.h('div', { class: 'card' },
        UI.h('h3', { class: 'bar-title' }, '池内动态',
          UI.h('button', { class: 'sm', style: 'margin-left:auto', onclick: () => { location.hash = '#/xsale-feed'; } }, '详细')),
        feedList(db.feed.filter((f) => isToday(f.t))));
      /* 池内货源明细（总览）：仅展示前 5 条；批量操作与全部数据在「全部货源」页 */
      const viewRows = poolRows.slice(0, 5);
      const detail = UI.h('div', { class: 'card' },
        UI.h('h3', { class: 'bar-title' }, '池内货源明细',
          UI.h('button', { class: 'sm', style: 'margin-left:auto', onclick: () => { location.hash = '#/xsale-pool-all'; } }, '全部货源 ›')),
        UI.h('table', { class: 'grid' },
          UI.h('thead', {}, UI.h('tr', {},
            ['货源编号', '品种', '港口', '总量（万湿吨）', '已锁 / 余量（万湿吨）', '状态', '入池时间', '单行操作'].map((t) => UI.h('th', {}, t)))),
          UI.h('tbody', {}, viewRows.length ? viewRows.map((s) => poolRowHtml(s, stOf, rowOp))
            : [UI.h('tr', {}, UI.h('td', { colspan: 8, class: 'hint', style: 'text-align:center' }, '供给池为空，请在「货源审核」中通过货源后入池'))])));
      page.innerHTML = '';
      page.appendChild(head);
      page.appendChild(kpis);
      page.appendChild(UI.h('div', { class: 'xw-grid2' }, xsTodoCard(db), feed));
      /* 资源结构 / 品种占比 两张小卡同行，置于池内货源明细上方 */
      page.appendChild(UI.h('div', { style: 'margin-top:14px' }, xsSupplyCard(onRng)));
      page.appendChild(UI.h('div', { style: 'margin-top:14px' }, detail));
      /* 实时刷新：Store 任何变更（含跨设备同步/超时释放）自动重建页面；watch 随重建自动重挂 */
      const marker = UI.h('div');
      page.appendChild(marker);
      Store.watch(marker, () => window.App.route());
    }
    render();
  };

  /* -------- 全部货源（#/xsale-pool-all）：供给池全部货源 + 批量操作（总览卡不显示批量按钮） -------- */
  Pages.xsale_pool_all = function (page) {
    const db = Store.get();
    const poolRows = db.sources.filter((s) => s.audit === 'approved');
    const stOf = poolStOf;
    const rowOp = poolRowOp();
    const detail = UI.h('div', { class: 'card' },
      UI.h('h3', { class: 'bar-title' }, '池内货源明细',
        UI.h('span', { class: 'inline-flex', style: 'gap:8px;margin-left:auto' },
          UI.h('button', { class: 'sm', onclick: async () => {
            if (!poolRows.length) { UI.toast('池内暂无货源'); return; }
            if (!await UI.confirmBox('确认将全部 ' + poolRows.length + ' 条池内货源置顶推荐？')) return;
            for (const s of poolRows) await Store.poolOp(s.id, 'pin');
            UI.toast('已置顶推荐全部池内货源', 'ok');
            window.App.route();
          } }, '置顶推荐'),
          UI.h('button', { class: 'sm', onclick: async () => {
            const paused = poolRows.filter((s) => stOf(s) === '在售');
            if (!paused.length) { UI.toast('没有在售货源可暂停'); return; }
            if (!await UI.confirmBox('确认暂停 ' + paused.length + ' 条在售货源的认购？暂停后商城同步不可下单。')) return;
            for (const s of paused) await Store.poolOp(s.id, 'pause');
            UI.toast('已暂停 ' + paused.length + ' 条在售货源认购');
            window.App.route();
          } }, '暂停认购'),
          UI.h('button', { class: 'sm', onclick: async () => {
            if (!await UI.confirmBox('确认下架？请使用单行操作选择具体货源（演示环境）。')) return;
            UI.toast('请使用单行操作选择具体货源（演示环境）');
          } }, '下架'))),
      UI.h('table', { class: 'grid' },
        UI.h('thead', {}, UI.h('tr', {},
          ['选择', '货源编号', '品种', '港口', '总量（万湿吨）', '已锁 / 余量（万湿吨）', '状态', '入池时间', '单行操作'].map((t) => UI.h('th', {}, t)))),
        UI.h('tbody', {}, poolRows.length ? poolRows.map((s) => poolRowHtml(s, stOf, rowOp, true))
          : [UI.h('tr', {}, UI.h('td', { colspan: 9, class: 'hint', style: 'text-align:center' }, '供给池为空，请在「货源审核」中通过货源后入池'))])));
    page.innerHTML = '';
    page.appendChild(UI.h('div', { class: 'my-head' },
      UI.h('button', { onclick: () => { location.hash = '#/xsale-pool'; } }, '← 返回供给池运营')));
    page.appendChild(detail);
  };

  /* 池内动态详情（#/xsale-feed）：全部池内动态 + 日期筛选（供给池「池内动态·详细」跳转进入） */
  Pages.xsale_feed = function (page) {
    const db = Store.get();
    const dateOf = (t) => /^\d{2}:\d{2}/.test(t || '') ? '今日' : (/^昨天/.test(t || '') ? '昨天' : String(t || '').slice(0, 5));
    const dates = [];
    db.feed.forEach((f) => { const d = dateOf(f.t); if (dates.indexOf(d) < 0) dates.push(d); });
    let curDate = '';
    let curPage = 1;
    const PAGE_SIZE = 10;
    const rows = () => db.feed.filter((f) => !curDate || dateOf(f.t) === curDate);
    const listBox = UI.h('div', { class: 'list-fixed' });
    const countBox = UI.h('span', { class: 'hint' });
    const pagerBox = UI.h('div', { class: 'inline-flex', style: 'gap:6px' });
    function renderList() {
      const items = rows();
      const totalPages = Math.max(1, Math.ceil(items.length / PAGE_SIZE));
      if (curPage > totalPages) curPage = totalPages;
      const pageRows = items.slice((curPage - 1) * PAGE_SIZE, curPage * PAGE_SIZE);
      countBox.textContent = '共 ' + items.length + ' 条';
      pagerBox.replaceChildren(
        UI.h('button', { class: 'sm', onclick: () => { if (curPage > 1) { curPage--; renderList(); } } }, '上一页'),
        UI.h('span', { class: 'xa-page-on', style: 'padding:4px 10px;border:1px solid var(--gray-4);border-radius:7px' }, curPage + ' / ' + totalPages),
        UI.h('button', { class: 'sm', onclick: () => { if (curPage < totalPages) { curPage++; renderList(); } } }, '下一页'));
      listBox.replaceChildren(...(pageRows.length
        ? pageRows.map((f) => UI.h('div', { class: 'xa-log' }, UI.h('b', {}, f.t), UI.h('span', { class: 'hint' }, f.d)))
        : [UI.h('div', { class: 'empty' }, '该日期暂无动态')]));
    }
    /* 日期筛选下拉（自定义下拉，同货源审核页筛选样式） */
    function dateDd() {
      const btn = UI.h('button', { class: 'xw-dd' }, '日期: ' + (curDate || '全部') + ' ', UI.h('span', { class: 'hint' }, '▾'));
      const panel = UI.h('div', { class: 'xa-dd-panel' },
        [''].concat(dates).map((v) => UI.h('button', {
          class: 'xa-dd-item' + (curDate === v ? ' on' : ''),
          onclick: (e) => {
            e.stopPropagation();
            curDate = v; curPage = 1;
            dd.replaceChildren(dateDd());
            renderList();
          },
        }, v || '全部日期')));
      const dd = UI.h('div', { class: 'xa-dd' }, btn, panel);
      btn.addEventListener('click', (e) => { e.stopPropagation(); dd.classList.toggle('open'); });
      return dd;
    }
    const listCard = UI.h('div', { class: 'card' },
      UI.h('h3', { class: 'bar-title' }, '池内动态'),
      UI.h('div', { class: 'my-toolbar' }, dateDd()),
      listBox,
      UI.h('div', { class: 'xa-foot' },
        countBox,
        pagerBox));
    renderList();
    /* 点击空白处收起下拉（D20：挂 page 元素，防 document 级监听跨页累积） */
    if (!page.__xaDdBound) {
      page.__xaDdBound = true;
      page.addEventListener('click', () => page.querySelectorAll('.xa-dd.open').forEach((d) => d.classList.remove('open')));
    }
    page.innerHTML = '';
    page.appendChild(UI.h('div', { class: 'my-head' },
      UI.h('button', { onclick: () => { location.hash = '#/xsale-pool'; } }, '← 返回供给池运营')));
    page.appendChild(listCard);
  };
})();
