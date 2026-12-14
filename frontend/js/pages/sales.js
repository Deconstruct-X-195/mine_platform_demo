﻿﻿﻿﻿﻿﻿/* 销售管理（供应商端）：货源发布 / 我的货源 / 认购响应 */
(function () {
  window.Pages = window.Pages || {};

  /* ==================== 货源发布（第 2 步：指标与质检） ==================== */
  /* 三栏布局：左=发布流程步骤条+小贴士；中=两步向导（货源信息→资源与上限，仅中栏切换）；右=货源卡片预览+上架自检。
     草稿仅在手动点「保存草稿」时持久化（localStorage），进入页面自动恢复；未保存则显示空白。 */
  const DRAFT_KEY = 'sale_publish_draft_v1';
  const CUSTOM_KEY = 'sale_publish_custom_opts_v1';
  const DEFAULT_DRAFT = {
    variety: '', origin: '', blend: '否',
    fe: '', sio2: '', al2o3: '', p: '', s: '', moisture: '', otherInd: '',
    resStatus: '港口现货', avail: '', port: '', split: '是', minLot: '', maxLot: '', leadTime: '',
    mode: '挂牌直购', price: '', premium: '',
    files: [],
    savedAt: '',
  };
  let publishDraft = null;   /* 历史货源复用 → 发布表单 的内存交接（一次性消费） */
  function blankDraft() { return Object.assign({}, DEFAULT_DRAFT, { files: DEFAULT_DRAFT.files.slice() }); }
  function loadDraft() {
    let draft = blankDraft();
    try {
      const saved = JSON.parse(localStorage.getItem(DRAFT_KEY) || 'null');
      if (saved && typeof saved === 'object') {
        draft = Object.assign(draft, saved);
        if (!Array.isArray(draft.files)) draft.files = [];
      }
    } catch (e) { /* 忽略 */ }
    return draft;
  }
  /* 自定义下拉选项（品种/产地/港口等）持久化：货源发布与货源修改页共用 */
  function loadCustom() { try { return JSON.parse(localStorage.getItem(CUSTOM_KEY) || '{}') || {}; } catch (e) { return {}; } }
  function saveCustom(map) { try { localStorage.setItem(CUSTOM_KEY, JSON.stringify(map)); } catch (e) { /* 忽略 */ } }

  Pages.sale_publish = function (page) {
    /* 进入发布页：手动保存过的草稿自动恢复，未保存则全新空白；历史货源复用经 publishDraft 交接回填 */
    let draft = publishDraft || loadDraft();
    publishDraft = null;

    /* -------- 控件构建助手 -------- */
    const fmtSize = (bytes) => bytes >= 1024 * 1024 ? (bytes / 1024 / 1024).toFixed(1) + 'MB' : Math.max(1, Math.round(bytes / 1024)) + 'KB';
    function numField(key, label, unit, req, disabled) {
      const input = UI.h('input', { type: 'text', value: draft[key] || '', placeholder: ' ', disabled: !!disabled });
      input.addEventListener('input', () => { draft[key] = input.value.trim(); refresh(); });
      const wrap = UI.h('div', { class: 'suf-wrap' }, input,
        unit ? UI.h('span', { class: 'suf-unit' }, unit) : null);
      return UI.h('div', { class: 'pub-field' },
        UI.h('div', { class: 'pub-flabel' }, req ? UI.h('span', { class: 'req-star' }, '*') : null, label), wrap);
    }
    function textField(key, label, placeholder, req) {
      const input = UI.h('input', { type: 'text', value: draft[key] || '', placeholder: placeholder || '' });
      input.addEventListener('input', () => { draft[key] = input.value.trim(); refresh(); });
      return UI.h('div', { class: 'pub-field' },
        UI.h('div', { class: 'pub-flabel' }, req ? UI.h('span', { class: 'req-star' }, '*') : null, label), input);
    }
    /* 可填写下拉：按钮本身即输入框——点击直接输入，输入过滤选项，回车/失焦确认；
       自由填写的值自动加入选项并经 localStorage 持久化，下次（含下次登录）可直接选择 */
    function ddField(key, label, baseOptions, req, editable, onAfter) {
      const fieldLabel = UI.h('div', { class: 'pub-flabel' }, req ? UI.h('span', { class: 'req-star' }, '*') : null, label);
      if (!editable) {
        const dd = UI.dropdown(baseOptions, draft[key], { onchange: (v) => { draft[key] = v; refresh(); if (onAfter) onAfter(); } });
        return UI.h('div', { class: 'pub-field' }, fieldLabel, dd);
      }
      const stored = loadCustom();
      if (!Array.isArray(stored[key])) stored[key] = [];
      const all = () => baseOptions.concat(stored[key].filter((v) => !baseOptions.some((o) => o[0] === v)).map((v) => [v, v]));
      const dd = UI.h('div', { class: 'dd editable' });
      const btn = UI.h('div', { class: 'dd-btn' });
      const input = UI.h('input', { class: 'dd-edit', type: 'text', value: draft[key] || '', placeholder: '直接填写或选择' });
      btn.appendChild(input);
      btn.appendChild(UI.h('i', { class: 'dd-arrow' }));
      const panel = UI.h('div', { class: 'dd-panel' });
      function commit(v) { draft[key] = v; refresh(); }
      function addCustom(v) {
        if (!stored[key].includes(v)) { stored[key].push(v); saveCustom(stored); }
      }
      function renderPanel(filter) {
        panel.innerHTML = '';
        const kw = (filter || '').trim().toLowerCase();
        const opts = all().filter((o) => !kw || o[1].toLowerCase().includes(kw) || o[0].toLowerCase().includes(kw));
        (opts.length ? opts : all()).forEach(([v, t]) => {
          const opt = UI.h('div', { class: 'dd-opt' + (String(v) === String(input.value.trim()) ? ' active' : '') }, t);
          opt.addEventListener('mousedown', (e) => { e.preventDefault(); input.value = v; addCustom(v); commit(v); close(); });
          panel.appendChild(opt);
        });
        if (!opts.length) panel.appendChild(UI.h('div', { class: 'dd-opt', style: 'color:var(--label-3)' }, '回车保存为自定义选项'));
      }
      function docClose(e) { if (!dd.contains(e.target)) close(); }
      function open() { renderPanel(''); dd.classList.add('open'); document.addEventListener('click', docClose, true); }
      function close() { dd.classList.remove('open'); document.removeEventListener('click', docClose, true); }
      input.addEventListener('focus', () => open());
      input.addEventListener('input', () => { commit(input.value.trim()); renderPanel(input.value); dd.classList.add('open'); });
      input.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter') { ev.preventDefault(); const v = input.value.trim(); if (v) { addCustom(v); commit(v); } close(); input.blur(); }
        if (ev.key === 'Escape') close();
      });
      input.addEventListener('blur', () => { const v = input.value.trim(); if (v) addCustom(v); setTimeout(() => close(), 120); });
      btn.addEventListener('click', (e) => { e.stopPropagation(); input.focus(); if (!dd.classList.contains('open')) open(); });
      dd.appendChild(btn);
      dd.appendChild(panel);
      return UI.h('div', { class: 'pub-field' }, fieldLabel, dd);
    }
    function secTitle(t) { return UI.h('div', { class: 'pub-sec-title' }, t); }

    /* -------- 左栏：发布流程步骤条（按填写状态自动更新） + 换算贴士 -------- */
    const STEP_DEFS = [
      ['基础信息', '品牌 / 产地', () => !!(draft.variety && draft.origin)],
      ['指标与质检', '品位 / 湿度 / 化学成分指标', () => ['fe', 'sio2', 'al2o3', 'p', 's', 'moisture'].every((k) => draft[k] !== '' && draft[k] != null)],
      ['资源与上限', '数量 / 港口，拆单与上限', () => ['resStatus', 'avail', 'port', 'split'].every((k) => draft[k] !== '' && draft[k] != null)
        && (draft.split === '否' || (draft.minLot !== '' && draft.minLot != null))
        && (draft.resStatus === '海运在途' || draft.resStatus === '计划货源' ? !!(draft.leadTime || '').trim() : true)],
      ['价格与发布模式', '挂牌价 / 可隐藏 / 运费', () => !!(draft.mode && draft.price)],
    ];
    const railStepEls = STEP_DEFS.map(([name, cap]) => {
      const el = UI.h('div', { class: 'pub-step todo' },
        UI.h('span', { class: 'pub-step-dot' }, ''),
        UI.h('div', {},
          UI.h('div', { class: 'pub-step-name' }, name),
          UI.h('div', { class: 'pub-step-cap' }, cap)));
      el._cap = cap;
      return el;
    });
    function renderRail() {
      const doneFlags = STEP_DEFS.map((d) => d[2]());
      let activeIdx = doneFlags.findIndex((ok) => !ok);
      if (activeIdx < 0) activeIdx = STEP_DEFS.length - 1;
      railStepEls.forEach((el, i) => {
        const st = doneFlags[i] ? 'done' : (i === activeIdx ? 'active' : 'todo');
        el.className = 'pub-step ' + st;
        el.querySelector('.pub-step-dot').textContent = st === 'done' ? '✓' : String(i + 1);
        el.querySelector('.pub-step-cap').textContent = el._cap;
      });
    }
    const rail = UI.h('div', { class: 'pub-rail' },
      UI.h('div', { class: 'card rail-card' },
        UI.h('div', { class: 'rail-label' }, '发布流程'),
        ...railStepEls,
        UI.h('div', { class: 'pub-step-cap', style: 'margin-top:6px' }, '各步骤保存后随时返回修改；提交后进入平台人工审核。')),
      UI.h('div', { class: 'card rail-card tip-card' },
        UI.h('div', { class: 'rail-label' }, '小贴士'),
        UI.h('div', { class: 'tip-text' },
          '品位与成分按干基口径填写，水分需与检验报告一致；SiO₂、Al₂O₃ 影响高炉消化与成交评级，请如实填写。')));

    let saveInfo, fileRows, fileInput, chkBox, pvBrand, pvTag, pvTitle, kvBox, pvPrice;

    /* 手动保存草稿：持久化到 localStorage，切换菜单/退出后再次进入自动恢复 */
    function saveDraftNow() {
      draft.savedAt = new Date().toTimeString().slice(0, 5);
      try { localStorage.setItem(DRAFT_KEY, JSON.stringify(draft)); } catch (e) { /* 忽略 */ }
      saveInfo.textContent = '已保存草稿 ' + draft.savedAt;
    }
    /* 右栏预览卡：随表单填写实时更新，展示全部填写项（可售总量表单口径为湿吨，展示统一换算为万湿吨） */
    function renderPreview() {
      const availStr = draft.avail !== '' && !isNaN(Number(draft.avail))
        ? (Math.round(Number(draft.avail) / 10000 * 100000) / 100000) + ' 万湿吨' : '—';
      pvBrand.textContent = (draft.variety || '品种') + ' · ' + ((draft.origin || '').split('·')[0] || '矿山');
      pvTag.textContent = (draft.resStatus || '资源状态') + ' · MP 生态';
      pvTitle.textContent = (draft.variety || '—') + ' 可售 ' + availStr;
      const pct = (v) => (v !== '' && v != null) ? v + '%' : '—';
      /* 预览卡仅保留关键指标；全部字段在货源编号详情页展示 */
      const kvs = [
        ['铁', pct(draft.fe)], ['SiO₂', pct(draft.sio2)], ['Al₂O₃', pct(draft.al2o3)],
        ['P', pct(draft.p)], ['S', pct(draft.s)], ['水分', pct(draft.moisture)],
        ['其它指标', draft.otherInd || '—'],
        ['价格', draft.price !== '' ? draft.price + ' 元/湿吨' : '—'],
      ];
      kvBox.replaceChildren(...kvs.map(([k, v]) => UI.h('div', { class: 'src-kv-row' },
        UI.h('span', { class: 'hint' }, k), UI.h('b', {}, v))));
      pvPrice.textContent = draft.price || '-';
    }
    function renderCheck() {
      const n6 = ['fe', 'sio2', 'al2o3', 'p', 's', 'moisture'].filter((k) => draft[k] !== '' && draft[k] != null).length;
      chkBox.replaceChildren(
        UI.h('div', { class: 'chk-item' }, UI.h('span', { class: 'chk-ok' }, '✓'), '基础信息完整'),
        UI.h('div', { class: 'chk-item' },
          UI.h('span', { class: n6 === 6 ? 'chk-ok' : 'chk-warn' }, n6 === 6 ? '✓' : '⚠'),
          '关键指标已填（' + n6 + ' 项）'),
        UI.h('div', { class: 'chk-item' },
          UI.h('span', { class: draft.files.length ? 'chk-ok' : 'chk-warn' }, draft.files.length ? '✓' : '⚠'),
          '检验报告已上传（共 ' + draft.files.length + ' 项）'));
    }
    /* 文件点击预览（演示占位：本地未存储真实文件） */
    function previewFile(f) {
      const isImg = /\.(jpe?g|png)$/i.test(f.name);
      const svg = isImg
        ? '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="2"/><path d="M3 17l5-5 4 4 3-3 6 6"/>'
        : '<path d="M6 2h9l5 5v15H6z"/><path d="M15 2v5h5"/><path d="M9 13h7M9 17h7"/>';
      const box = UI.h('div', { class: 'pv-box' });
      box.innerHTML =
        '<div class="pv-canvas' + (isImg ? ' pv-img' : ' pv-doc') + '">' +
        '<svg viewBox="0 0 24 24" width="48" height="48" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round">' + svg + '</svg>' +
        (isImg
          ? '<div class="pv-note">图片预览占位 · 上传真实文件后展示原图</div>'
          : '<div class="pv-lines"><i></i><i style="width:82%"></i><i style="width:64%"></i><i style="width:74%"></i></div>' +
            '<div class="pv-note">PDF 预览占位 · 上传真实文件后展示原文</div>') +
        '</div>';
      UI.modal('文件预览 · ' + f.name, UI.h('div', {},
        UI.h('div', { class: 'pv-meta' }, f.name + ' · ' + f.size + ' · 平台抽检与指标一致性'),
        box), null);
    }
    function renderFiles() {
      fileRows.innerHTML = '';
      if (!draft.files.length) fileRows.appendChild(UI.h('div', { class: 'pub-file', style: 'color:var(--label-3)' }, '暂未上传检验报告'));
      draft.files.forEach((f, i) => {
        fileRows.appendChild(UI.h('div', { class: 'pub-file' },
          UI.h('span', { class: 'pub-file-name preview', title: '点击预览', onclick: () => previewFile(f) }, f.name),
          UI.h('span', { class: 'pub-file-size' }, f.size),
          UI.h('span', { class: 'upload-del', title: '移除文件',
            onclick: () => { draft.files.splice(i, 1); refresh(); } }, '删 除')));
      });
    }
    function refresh() {
      renderRail();
      renderPreview();
      renderCheck();
      renderFiles();
    }

    function build() {
      /* -------- 中栏：两步向导（货源信息 → 资源与上限），切换时仅中栏变化，两侧卡片不变 -------- */
      saveInfo = UI.h('span', { class: 'pub-saveinfo' }, draft.savedAt ? '已保存草稿 ' + draft.savedAt : '草稿未保存');
      fileRows = UI.h('div', {});
      fileInput = UI.h('input', { type: 'file', accept: '.pdf,.jpg,.jpeg,.png', style: 'display:none' });
      fileInput.addEventListener('change', () => {
        [...fileInput.files].forEach((f) => draft.files.push({ name: f.name, size: fmtSize(f.size) }));
        fileInput.value = '';
        refresh();
        UI.toast('文件已加入清单，平台将抽检与指标一致性', 'ok');
      });
      chkBox = UI.h('div', {});
      pvBrand = UI.h('span', {}, '');
      pvTag = UI.h('span', { class: 'src-tag' }, '');
      pvTitle = UI.h('div', { class: 'src-title' }, '');
      kvBox = UI.h('div', { class: 'src-kv' });
      pvPrice = UI.h('b', {}, '');

      const formCard = UI.h('div', { class: 'card pub-form-card' });
      function footRow(withPrev, nextLabel, nextFn) {
        return UI.h('div', { class: 'pub-foot' }, saveInfo,
          UI.h('div', { class: 'inline-flex', style: 'gap:8px' },
            withPrev ? UI.h('button', { onclick: () => renderForm(0) }, '上 一 步') : null,
            UI.h('button', { class: 'primary', onclick: nextFn }, nextLabel)));
      }
      function metricContent() {
        return [
          UI.h('div', { class: 'pub-form-head' },
            UI.h('h3', {}, '货源信息'),
            UI.h('span', { class: 'pub-req-note' }, '带 * 为必填，指标保持与质检报告一致')),
          secTitle('基础信息'),
          UI.h('div', { class: 'pub-fields' },
            ddField('variety', '品种', [['PB粉', 'PB粉'], ['中华混一号', '中华混一号']], true, true),
            ddField('origin', '产地 / 矿山',
              [['澳大利亚·必和必拓', '澳大利亚·必和必拓'], ['巴西·淡水河谷', '巴西·淡水河谷'],
               ['澳大利亚·力拓', '澳大利亚·力拓'], ['澳大利亚·FMG', '澳大利亚·FMG'], ['几内亚·西芒杜', '几内亚·西芒杜']], true, true),
            ddField('blend', '是否为混配矿', [['否', '否'], ['是', '是']], false, false)),
          secTitle('化学成分（干基）'),
          UI.h('div', { class: 'pub-fields' },
            numField('fe', '铁 Fe', '%', true),
            numField('sio2', '二氧化硅 SiO₂', '%', true),
            numField('al2o3', '三氧化二铝 Al₂O₃', '%', true),
            textField('p', '磷 P', '如 0.085', true),
            textField('s', '硫 S', '如 0.015', true),
            numField('moisture', '水分', '%', true)),
          UI.h('div', { class: 'pub-fields', style: 'margin-top:10px' },
            UI.h('div', { class: 'pub-field', style: 'grid-column:1/-1' },
              UI.h('div', { class: 'pub-flabel' }, '其它指标'),
              UI.h('input', { type: 'text', value: draft.otherInd || '', placeholder: '如 FeO、Zn、Pb 等需注明指标（选填）',
                oninput: (e) => { draft.otherInd = e.target.value.trim(); refresh(); } }))),
          secTitle('物理指标与检验'),
          UI.h('div', { class: 'pub-upload' },
            UI.h('div', { class: 'pub-upload-txt' },
              UI.h('b', {}, '上传第三方检验报告')),
            UI.h('button', { class: 'sm', type: 'button', onclick: () => fileInput.click() }, '选择文件'),
            fileInput),
          fileRows,
          footRow(false, '下一步：资源与上限', () => renderForm(1)),
        ];
      }
      function resourceContent() {
        /* 联动规则：资源状态为海运在途/计划货源时供货时间必填；支持拆单为否时起订/上限禁用灰显 */
        const needLead = draft.resStatus === '海运在途' || draft.resStatus === '计划货源';
        const noSplit = draft.split === '否';
        return [
          UI.h('div', { class: 'pub-form-head' },
            UI.h('h3', {}, '资源与上限'),
            UI.h('span', { class: 'pub-req-note' }, '带 * 为必填，数量与上限影响撮合与拆单')),
          secTitle('资源总量'),
          UI.h('div', { class: 'pub-fields' },
            ddField('resStatus', '资源状态', [['港口现货', '港口现货'], ['海运在途', '海运在途'], ['前置仓', '前置仓'], ['计划货源', '计划货源']], true, false, () => renderForm(1)),
            numField('avail', '可售总量', '湿吨', true),
            ddField('port', '港口',
              [['唐山港·曹妃甸', '唐山港·曹妃甸'], ['日照港', '日照港'], ['青岛港', '青岛港'], ['连云港港', '连云港港'], ['董家口港', '董家口港']], true, true)),
          secTitle('拆单与上限'),
          UI.h('div', { class: 'pub-fields' },
            ddField('split', '支持拆单', [['是', '是'], ['否', '否']], true, false, () => {
              if (draft.split === '否') { draft.minLot = ''; draft.maxLot = ''; }
              renderForm(1);
            }),
            numField('minLot', '单笔最小起订', '湿吨', true, noSplit),
            numField('maxLot', '单笔最大上限', '湿吨', false, noSplit),
            textField('leadTime', '供货时间', '如 5 日内 / 船期 12-18', needLead)),
          secTitle('价格与发布模式'),
          UI.h('div', { class: 'pub-fields' },
            ddField('mode', '销售模式',
              [['挂牌直购', '挂牌直购'], ['预售锁量', '预售锁量'], ['集量拼单', '集量拼单']], true, false),
            numField('price', '价格', '元/湿吨', true),
            textField('premium', '运费', '如 +5（元/湿吨，选填）', false)),
          footRow(true, '提 交', async () => {
            /* 提交进入运营端「货源审核」（后端权威）：可售总量表单口径为湿吨，后端换算为万吨 */
            const payload = Object.assign({}, draft, { avail: Number(draft.avail) || 0 });
            const r = await Store.publish(payload);
            if (r && r.ok === false) { UI.toast(r.msg, 'err'); return; }   /* A4：起订/上限校验失败（后端返回），中止提交 */
            UI.toast('货源已提交平台人工审核（编号 ' + r + '），通过后自动上架采购商城', 'ok');
            /* 提交成功：清空草稿（含 localStorage 持久化），发布流程回到第一步（等同全新发布页） */
            publishDraft = null;
            try { localStorage.removeItem(DRAFT_KEY); } catch (e) { /* 忽略 */ }
            draft = blankDraft();
            build();
          }),
        ];
      }
      function renderForm(step) {
        formCard.replaceChildren(...(step === 0 ? metricContent() : resourceContent()));
      }
      renderForm(0);

      /* -------- 右栏：货源卡片预览 + 自检（数据实时跟随表单填写更新） -------- */
      const previewCard = UI.h('div', { class: 'src-card' },
        UI.h('div', { class: 'src-top' }, pvBrand, pvTag),
        pvTitle,
        kvBox);
      const right = UI.h('div', { class: 'pub-right' },
        UI.h('div', { class: 'card rail-card' },
          UI.h('div', { class: 'pub-form-head', style: 'margin-bottom:12px' },
            UI.h('span', { class: 'rail-label', style: 'margin:0;font-size:13px;color:var(--label)' }, '货源卡片预览')),
          previewCard,
          UI.h('div', { class: 'src-pricebar' },
            UI.h('div', { class: 'src-price' }, pvPrice, UI.h('span', {}, '元/湿吨')),
            UI.h('div', { class: 'inline-flex', style: 'gap:8px;margin-top:10px' },
              UI.h('button', { class: 'primary', style: 'flex:1;margin:0', onclick: () => UI.toast('请先完成发布并经平台审核后上架') }, '立即认购'),
              UI.h('button', { class: 'sm', style: 'flex:1;margin:0', onclick: () => UI.toast('加入拆单暂未开放') }, '加入拆单'))),
          UI.h('div', { class: 'rail-label', style: 'margin:14px 0 4px' }, '上架条件自检'),
          chkBox));

      const grid = UI.h('div', { class: 'pub-grid' }, rail, formCard, right);
      page.innerHTML = '';
      page.appendChild(UI.h('div', { class: 'pub-head' },
        UI.h('div', { class: 'inline-flex', style: 'gap:8px;margin-left:auto' },
          UI.h('button', { class: 'sm', onclick: () => { saveDraftNow(); UI.toast('草稿已保存，切换菜单后返回自动恢复', 'ok'); } }, '保存草稿'),
          UI.h('button', { class: 'sm', onclick: () => { location.hash = '#/sale-history'; } }, '历史货源复用'))));
      page.appendChild(grid);
      refresh();
    }

    build();
  };

  /* ==================== 其余骨架页 ==================== */
  function placeholderPage(title, desc) {
    return function (page) {
      page.appendChild(UI.h('div', { class: 'card' },
        UI.h('h3', {}, title),
        UI.h('div', { class: 'empty' }, desc)));
    };
  }
  /* ==================== 我的货源（列表 + 去化 + 待响应认购） ==================== */
  /* 数据源 Store（三端联动）：页签由 audit + shelf + 余量推导，上下架即时影响采购商城展示 */
  function mySourceRows() {
    const db = Store.get();
    const MD_MAP = { '挂牌直购': 'on', '预售锁量': 'pre', '集量拼单': 'group', '协议配额': 'quota' };   /* B7：销售模式收敛为挂牌/预售/拼单 */
    return db.sources.map((s) => {
      const remain = Store.availOf(s);
      let tab = 'on';
      if (s.audit === 'pending' || s.audit === 'rejected') tab = 'audit';
      else if (s.shelf === 'off') tab = 'off';
      else if (remain <= 0.005) tab = 'sold';
      return { id: s.id, name: s.name, variety: s.name + ' / ' + s.origin, status: s.audit === 'rejected' ? '已驳回' : s.status, st: s.st,
        tab: tab, avail: s.total, remain: remain, price: s.price, mode: s.mode, md: MD_MAP[s.mode] || 'on',
        eff: s.lead, audit: s.audit, port: s.port || '', submittedAt: s.poolAt || s.submittedAt || '' };
    });
  }
  /* 30 分钟倒计时文本与页内计时器（同采购商城逻辑；全部到点后自动刷新当前页） */
  function fmtCd(ms) {
    const s = Math.max(0, Math.floor(ms / 1000));
    return String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0');
  }
  function bindCd(page) {
    const timer = setInterval(() => {
      if (!document.body.contains(page)) { clearInterval(timer); return; } /* D17：页面已卸载即停表，防泄漏 */
      const els = page.querySelectorAll('.js-cd');
      if (!els.length) { clearInterval(timer); return; } /* 当前页签无倒计时（如已确认/已超时），不触发刷新 */
      let live = false;
      els.forEach((el) => {
        const dl = Number(el.getAttribute('data-dl'));
        const ms = dl - Date.now();
        if (ms > 0) { el.textContent = fmtCd(ms); live = true; }
      });
      if (!live) {
        clearInterval(timer);
        if (location.hash.indexOf('#/sale') === 0) window.App.route();
      }
    }, 1000);
  }
  async function actOrder(fn, okMsg, o) {
    const r = await fn(o.id);
    UI.toast(r.ok ? okMsg(o) : r.msg, r.ok ? 'ok' : undefined);
    if (r.ok) window.App.route();
  }
  /* 本月成交客户（Store 统计）：集销形成的订单（已确认/已履约），按下单方（钢厂）聚合认购量 */
  function buyerRows() {
    const byBuyer = {};
    Store.orders().forEach((o) => {
      if (o.state !== 'locked' && o.state !== 'fulfilled') return;
      byBuyer[o.buyer] = (byBuyer[o.buyer] || 0) + o.qty / 10000;
    });
    return Object.keys(byBuyer).sort((a, b) => byBuyer[b] - byBuyer[a]).slice(0, 3)
      .map((b) => UI.h('div', { class: 'cmp-row' }, UI.h('span', {}, b), UI.h('b', {}, Store.fmtWan(byBuyer[b]) + ' 万吨')));
  }
  Pages.sale_source = function (page) {
    const TAB_DEFS = [['all', '全部'], ['on', '在架'], ['audit', '待审核'], ['sold', '已售罄'], ['off', '已下架']];
    let curTab = 'all', sortRemain = false;
    const ALL_ROWS = mySourceRows();

    /* -------- 顶部：操作按钮 -------- */
    const head = UI.h('div', { class: 'my-head' },
      UI.h('div', { class: 'inline-flex', style: 'gap:8px;margin-left:auto' },
        UI.h('button', { class: 'primary', onclick: () => { location.hash = '#/sale-publish'; } }, '发布新货源')));

    /* -------- KPI 三卡（实时计算自 Store） -------- */
    const pendN = Store.orders().filter((o) => o.state === 'pending').length;
    const soonN = Store.orders().filter((o) => o.state === 'pending' && o.deadline - Date.now() < 5 * 60e3).length;
    const onRowsK = ALL_ROWS.filter((r) => r.tab === 'on');
    const lockedSum = Store.get().sources.reduce((acc, s) => acc + (s.audit === 'approved' ? s.locked : 0), 0);
    const kpis = UI.h('div', { class: 'my-kpis' },
      UI.h('div', { class: 'card my-kpi' },
        UI.h('div', { class: 'my-kpi-top' }, '在架货源', UI.h('span', { class: 'badge blue' }, onRowsK.length + ' 条')),
        UI.h('div', { class: 'my-kpi-val' }, Store.fmtWan(onRowsK.reduce((a, r) => a + r.remain, 0)), UI.h('span', { class: 'unit' }, '万吨'))),
      UI.h('div', { class: 'card my-kpi' },
        UI.h('div', { class: 'my-kpi-top' }, '已锁定待履约', UI.h('span', { class: 'badge green' }, '实时')),
        UI.h('div', { class: 'my-kpi-val' }, Store.fmtWan(lockedSum), UI.h('span', { class: 'unit' }, '万吨'))),
      UI.h('div', { class: 'card my-kpi' },
        UI.h('div', { class: 'my-kpi-top' }, '待响应认购', UI.h('span', { class: 'badge orange' }, soonN + ' 单即将超时')),
        UI.h('div', { class: 'my-kpi-val' }, String(pendN), UI.h('span', { class: 'unit' }, '单'))));

    /* -------- 左栏：页签 + 工具栏 + 货源表格 -------- */
    const tabBox = UI.h('div', { class: 'my-tabs' });
    /* 筛选：日期区间（日历选择）+ 品种下拉；替代原「品种/编号」文本框 */
    let varKw = 'all';
    const distinctVars = () => {
      const seen = [];
      ALL_ROWS.forEach((r) => { const v = (r.variety || '').split(' / ')[0]; if (v && seen.indexOf(v) < 0) seen.push(v); });
      return seen;
    };
    let dateFrom = '', dateTo = '';
    /* 日历选择：开始/结束日期（input[type=date]，框宽与品种下拉一致 104px） */
    const dateFromEl = UI.input('date', '', { style: 'min-width:104px;height:35px',
      onchange: () => { dateFrom = dateFromEl.value || ''; curPage = 1; renderTable(); } });
    const dateToEl = UI.input('date', '', { style: 'min-width:104px;height:35px',
      onchange: () => { dateTo = dateToEl.value || ''; curPage = 1; renderTable(); } });
    const varDdEl = UI.dropdown([['all', '全部品种']].concat(distinctVars().map((v) => [v, v])), varKw,
      { onchange: (v) => { varKw = v; curPage = 1; renderTable(); } });
    const sortBtn = UI.h('button', { class: 'sm', onclick: () => { sortRemain = !sortRemain; curPage = 1; renderTable(); } }, '余量排序');
    const tableBox = UI.h('div', { class: 'list-fixed' });
    const pagerBox = UI.h('div');
    const PAGE_SIZE = 10;
    let curPage = 1;

    function renderTabs() {
      tabBox.replaceChildren(...TAB_DEFS.map(([k, label]) => UI.h('button', {
        class: 'my-tab' + (curTab === k ? ' active' : ''),
        onclick: () => { curTab = k; curPage = 1; renderTabs(); renderTable(); },
      }, label, UI.h('span', { class: 'n' }, String(k === 'all' ? ALL_ROWS.length : ALL_ROWS.filter((r) => r.tab === k).length)))));
    }
    /* 下架需运营端审核：填写下架原因后提交申请（审核期间商城锁定无法认购）；上架（恢复展示）即时生效 */
    async function toggleShelf(r) {
      const toOff = r.tab !== 'off';
      if (toOff) {
        const reasonInp = UI.h('textarea', { class: 'xa-textarea', placeholder: '请填写下架原因（必填）' });
        const m = UI.modal('提交下架申请 · ' + r.id, UI.h('div', {},
          UI.h('div', { class: 'hint', style: 'margin-bottom:8px' }, '提交后进入运营端审核，审核通过后商城下架；审核期间该货源锁定无法认购。'),
          reasonInp), [
          UI.h('button', { class: 'primary', onclick: async () => {
            const reason = (reasonInp.value || '').trim();
            if (!reason) { UI.toast('请填写下架原因', 'err'); return; }
            const okk = await Store.reqShelfOff(r.id, reason);
            if (!okk) { UI.toast('下架申请提交失败，请稍后重试', 'err'); return; }
            m.close();
            UI.toast(r.id + ' 下架申请已提交（原因：' + reason + '），等待运营端审核', 'ok');
            window.App.route();
          } }, '提交申请'),
        ]);
      } else {
        const okk = await Store.setShelf(r.id, true);
        UI.toast(okk ? r.id + ' 已重新上架，恢复商城展示' : r.id + ' 上架失败，请稍后重试', okk ? 'ok' : 'err');
        window.App.route();
      }
    }
    function renderTable() {
      let rows = curTab === 'all' ? ALL_ROWS.slice() : ALL_ROWS.filter((r) => r.tab === curTab);
      if (dateFrom) rows = rows.filter((r) => (r.submittedAt || '').slice(0, 5) >= String(dateFrom).slice(5));
      if (dateTo) rows = rows.filter((r) => (r.submittedAt || '').slice(0, 5) <= String(dateTo).slice(5));
      if (varKw !== 'all') rows = rows.filter((r) => (r.variety || '').split(' / ')[0] === varKw);
      if (sortRemain) rows = rows.slice().sort((a, b) => a.remain - b.remain);
      const cols = [
        { key: 'id', label: '货源编号', render: (r) => UI.h('span', { class: 'link-id', onclick: () => { location.hash = '#/sale-hist-detail?id=' + r.id; } }, r.id) },
        { key: 'variety', label: '品种', render: (r) => (r.variety || '').split(' / ')[0] },
        { label: '资源状态', render: (r) => UI.h('span', { class: 'src-tag-pill ' + r.st }, r.status) },
        { key: 'avail', label: '总量(万吨)', num: true, render: (r) => r.avail.toFixed(2) },
        { label: '余量(万吨)', num: true, render: (r) => UI.h('span', { class: (r.avail > 0 && r.remain / r.avail < 0.3) ? 'low-remain' : '' }, r.remain.toFixed(2)) },
        { key: 'price', label: '挂牌价(元/吨)', num: true, render: (r) => UI.fmtMoney(r.price) },
        { label: '模式', render: (r) => UI.h('span', { class: 'mode-pill ' + r.md }, r.mode) },
        /* 全部货源合并展示：港口 / 审核状态 / 提交时间（详细情况） */
        { label: '港口', render: (r) => (r.port || '—') },
        { label: '审核状态', render: (r) => UI.h('span', { class: AUDIT_CLS[r.audit] || 'tag gray' }, AUDIT_TXT[r.audit] || '—') },
        { label: '提交时间', render: (r) => UI.h('span', { class: 'hint' }, r.submittedAt || '—') },
        { label: '操作', render: (r) => UI.h('span', { class: 'inline-flex' },
          r.audit === 'approved'
            ? UI.h('span', { class: 'inline-flex' },
              UI.h('button', { class: 'sm', style: 'margin-right:8px', onclick: () => { location.hash = '#/sale-edit?id=' + r.id; } }, '修改'),
              UI.h('button', { class: 'sm', style: 'margin-right:8px', onclick: () => toggleShelf(r) }, r.tab === 'off' ? '上架' : '下架'))
            : r.audit === 'rejected'
              ? UI.h('button', { class: 'sm', onclick: () => { location.hash = '#/sale-edit?id=' + r.id; } }, '修改')   /* B9：驳回货源可修改重报，过审后自动恢复上架 */
              : UI.h('span', { class: 'hint', style: 'margin-right:8px' }, '审核中')) },
      ];
      const totalPages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
      if (curPage > totalPages) curPage = totalPages;
      const slice = rows.slice((curPage - 1) * PAGE_SIZE, curPage * PAGE_SIZE);
      tableBox.replaceChildren(UI.table(cols, slice, '暂无货源'));
      pagerBox.replaceChildren();
      UI.pager(pagerBox, curPage, PAGE_SIZE, rows.length, (p) => { curPage = p; renderTable(); });
    }
    renderTabs();
    renderTable();

    /* -------- 左栏：页签行（第一行）+ 工具栏行（第二行：搜索/排序 左，全部货源 右下角） -------- */
    /* 默认展示全部货源（页签「全部」），筛选行：日期下拉 + 品种下拉 + 余量排序 */
    const leftCol = UI.h('div', { class: 'my-left' },
      UI.h('div', { class: 'card' },
        UI.h('div', { class: 'my-toolbar', style: 'margin-bottom:10px' }, tabBox),
        UI.h('div', { class: 'my-toolbar' },
          UI.h('div', { class: 'inline-flex', style: 'gap:8px;align-items:center' },
            dateFromEl, UI.h('span', { class: 'hint' }, '至'), dateToEl,
            UI.h('span', { class: 'hint' }, '品种'), varDdEl,
            sortBtn)),
        tableBox, pagerBox));

    page.innerHTML = '';
    page.appendChild(head);
    page.appendChild(kpis);
    page.appendChild(leftCol);
  };

  /* ==================== 认购响应（双向确认工作台） ==================== */
  /* 数据源 Store（三端联动）：认购单按状态分页签；待响应 30 分钟倒计时，确认/拒绝即时联动 */
  function respRows() {
    const rows = { pending: [], confirmed: [], bargain: [], rejected: [], timeout: [] };
    Store.orders().forEach((o) => {
      const s = Store.sourceById(o.srcId) || { name: '—', fe: '—', status: '', port: '—' };
      const srcLine = '货源：' + s.name + ' · ' + s.fe + '% Fe · ' + s.status + ' · 可售 ' + Store.fmtWan(Store.availOf(s)) + ' 万吨';
      const base = { rg: o.id, sid: o.srcId, buyer: o.buyer, credit: '信用 B · 平台准入' };
      if (o.state === 'pending') {
        rows.pending.push(Object.assign(base, {
          dl: o.deadline, urgent: o.deadline - Date.now() < 5 * 60e3,
          src: srcLine,
          deal: '认购量 ' + o.qty.toLocaleString() + ' 湿吨 · 单价 ' + o.price + ' 元/湿吨 · ' + o.delivery + ' · ' + o.settle,
          note: '确认后生成认购订单并锁定库存，额度变更实时同步采购商城与运营端工作台。',
        }));
      } else if (o.state === 'locked') {
        rows.confirmed.push(Object.assign(base, {
          time: String(o.createdAt || '').slice(5, 16),
          src: srcLine,
          deal: '锁定量 ' + o.qty.toLocaleString() + ' 湿吨 · 单价 ' + o.price + ' 元/湿吨 · ' + o.delivery + ' · 已锁定库存',
        }));
      } else if (o.state === 'rejected') {
        rows.rejected.push(Object.assign(base, {
          time: String(o.createdAt || '').slice(5, 16),
          src: srcLine,
          deal: '认购 ' + o.qty.toLocaleString() + ' 湿吨 · 已拒绝',
          reason: '拒绝理由：' + (o.reason || '—'),
        }));
      } else if (o.state === 'timeout') {
        rows.timeout.push(Object.assign(base, {
          time: String(o.createdAt || '').slice(5, 16),
          src: srcLine,
          deal: '超时 30 分钟未响应，额度已自动释放',
          reason: '已计入响应时效指标；连续超时将影响货源排序权重。',
        }));
      }
    });
    return rows;
  }

  Pages.sale_response = function (page) {
    const ROWS = respRows();
    const TABS = [['pending', '待响应', ROWS.pending.length], ['confirmed', '已确认', ROWS.confirmed.length], ['rejected', '已拒绝', ROWS.rejected.length], ['timeout', '已超时', ROWS.timeout.length]];
    const ST_PILL = { confirmed: ['badge green', '已确认'], rejected: ['badge red', '已拒绝'], timeout: ['badge gray', '已超时'] };
    let curTab = 'pending';

    const head = UI.h('div', { class: 'my-head' },
      UI.h('div', {},
        UI.h('h3', {}, '认购响应'),
        UI.h('div', { class: 'my-sub' }, '认购邀请双向确认工作台：30 分钟内未响应将自动释放并计入时效（与采购商城下单实时联动）')));

    const soonN = ROWS.pending.filter((r) => r.urgent).length;
    const todayStr = new Date().getFullYear() + '-' + String(new Date().getMonth() + 1).padStart(2, '0') + '-' + String(new Date().getDate()).padStart(2, '0');
    const todayN = Store.orders().filter((o) => String(o.createdAt || '').slice(0, 10) === todayStr).length;
    const kpis = UI.h('div', { class: 'my-kpis' },
      UI.h('div', { class: 'card my-kpi' },
        UI.h('div', { class: 'my-kpi-top' }, '待响应认购', UI.h('span', { class: 'badge orange' }, soonN + ' 单即将超时')),
        UI.h('div', { class: 'my-kpi-val' }, String(ROWS.pending.length), UI.h('span', { class: 'unit' }, '单'))),
      UI.h('div', { class: 'card my-kpi' },
        UI.h('div', { class: 'my-kpi-top' }, '今日新增认购', UI.h('span', { class: 'badge blue' }, '实时')),
        UI.h('div', { class: 'my-kpi-val' }, String(todayN), UI.h('span', { class: 'unit' }, '单'))));

    /* -------- 左栏：状态页签 + 认购卡列表（同询价列表设置：方框多选 + 一页 10 条 + 固定高度） -------- */
    const tabBox = UI.h('div', { class: 'my-tabs' });
    const listBox = UI.h('div', { class: 'list-fixed' });
    const pagerBox = UI.h('div');
    const LP_SIZE = 10;
    let lpPage = 1;
    const checked = new Set();
    const lineCb = (rg) => {
      const cb = UI.h('input', { type: 'checkbox' });
      if (checked.has(rg)) cb.checked = true;
      cb.addEventListener('change', () => { if (cb.checked) checked.add(rg); else checked.delete(rg); });
      return cb;
    };
    function renderTabs() {
      tabBox.replaceChildren(...TABS.map(([k, label, n]) => UI.h('button', {
        class: 'my-tab' + (curTab === k ? ' active' : ''),
        onclick: () => { curTab = k; lpPage = 1; renderTabs(); renderList(); },
      }, label, UI.h('span', { class: 'n' }, String(n)))));
    }
    function renderList() {
      const rows = ROWS[curTab];
      const totalPages = Math.max(1, Math.ceil(rows.length / LP_SIZE));
      if (lpPage > totalPages) lpPage = totalPages;
      const slice = rows.slice((lpPage - 1) * LP_SIZE, lpPage * LP_SIZE);
      if (!rows.length) {
        /* 固定高度面板：无数据时高度不变 */
        listBox.replaceChildren(UI.h('div', { class: 'empty' }, '暂无认购记录'));
        pagerBox.replaceChildren();
        return;
      }
      listBox.replaceChildren(...slice.map((r) => UI.h('div', { class: 'resp-line' },
        lineCb(r.rg),
        buildRespItem(r))));
      pagerBox.replaceChildren();
      UI.pager(pagerBox, lpPage, LP_SIZE, rows.length, (p) => { lpPage = p; renderList(); });
    }
    function buildRespItem(r) {
        const pill = ST_PILL[curTab];
        const isPend = curTab === 'pending';
        return UI.h('div', { class: 'resp-item' + (r.urgent ? ' urgent' : '') },
          UI.h('div', { class: 'resp-top' },
            UI.h('div', {},
              UI.h('div', { class: 'resp-ids' }, r.rg + ' · ' + r.sid + (r.time ? ' · ' + r.time : '')),
              UI.h('div', { class: 'resp-buyer' }, r.buyer, UI.h('small', {}, r.credit))),
            isPend
              ? UI.h('div', { class: 'resp-timer' },
                  UI.h('b', { class: 'js-cd', 'data-dl': String(r.dl) }, fmtCd(r.dl - Date.now())),
                  UI.h('span', {}, '后自动释放'))
              : UI.h('span', { class: pill[0] }, pill[1])),
          UI.h('div', { class: 'resp-meta' }, r.src),
          UI.h('div', { class: 'resp-meta' }, r.deal),
          isPend ? UI.h('div', { class: 'resp-btns' },
            UI.h('button', { class: 'primary', onclick: () => actOrder(Store.confirmOrder, (x) => x.id + ' 已确认成交，库存锁定并同步钢厂端', { id: r.rg }) }, '确认成交'),
            UI.h('button', { class: 'danger-ghost', onclick: () => actOrder((id) => Store.rejectOrder(id, '供应商拒绝'), (x) => x.id + ' 已拒绝，额度已释放', { id: r.rg }) }, '拒 绝'))
            : UI.h('div', { class: 'resp-btns' },
              UI.h('button', { class: 'sm', onclick: () => { location.hash = '#/order?line=xs'; } }, '查看订单')),
          r.note ? UI.h('div', { class: 'my-sub', style: 'margin-top:8px' }, r.note) : null,
          r.reason ? UI.h('div', { class: 'pub-note', style: 'margin-top:10px' }, r.reason) : null);
    }
    renderTabs();
    renderList();
    bindCd(page, '#/sale');
    const leftCol = UI.h('div', { class: 'my-left' },
      UI.h('div', { class: 'card' },
        UI.h('div', { class: 'my-toolbar' },
          tabBox),
        listBox, pagerBox));

    /* -------- 右栏：响应规则 + 本月成交客户 -------- */
    const ruleCard = UI.h('div', { class: 'card' },
      UI.h('h3', {}, '响应规则说明'),
      UI.h('div', { class: 'side-kv' },
        UI.h('div', { class: 'side-kv-row' }, UI.h('span', { class: 'side-kv-k' }, '双向确认'), UI.h('span', { class: 'side-kv-v' }, '认购需供需双方确认后成单，单方确认不生效')),
        UI.h('div', { class: 'side-kv-row' }, UI.h('span', { class: 'side-kv-k' }, '超时释放'), UI.h('span', { class: 'side-kv-v' }, '30 分钟未响应自动释放放量并计入时效指标')),
        UI.h('div', { class: 'side-kv-row' }, UI.h('span', { class: 'side-kv-k' }, '连续超时'), UI.h('span', { class: 'side-kv-v', style: 'color:#c47f00' }, '影响货源排序权重（降权处理）'))));
    const custCard = UI.h('div', { class: 'card' },
      UI.h('h3', {}, '本月成交客户'),
      ...(buyerRows().length ? buyerRows() : [UI.h('div', { class: 'hint' }, '暂无成交客户（认购确认后计入）')]));
    const rightCol = UI.h('div', { class: 'my-right' }, ruleCard, custCard);

    page.innerHTML = '';
    page.appendChild(head);
    page.appendChild(kpis);
    page.appendChild(UI.h('div', { class: 'my-grid' }, leftCol, rightCol));
    /* 超时释放/跨设备同步后自动刷新（页面停留时倒计时到期即刻生效）
       D17：认购单内容无变化时不触发 route，避免分页/页签被重置回初始状态 */
    const marker = UI.h('div');
    page.appendChild(marker);
    let respSig = JSON.stringify(Store.orders().map((o) => [o.id, o.state, o.qty]));
    Store.watch(marker, () => {
      const ns = JSON.stringify(Store.orders().map((o) => [o.id, o.state, o.qty]));
      if (ns === respSig) return;
      respSig = ns;
      window.App.route();
    });
  };

  /* ==================== 历史货源复用（#/sale-history） ==================== */
  /* 独立页面（非弹窗）：已提交货源以单页只读表单展示（不分两步，两部分信息合并为一张单子），
     点「复 用」将全部信息自动填写到货源发布表单并返回。 */
  const AUDIT_TXT = { pending: '待审核', approved: '已通过', rejected: '已驳回' };
  const AUDIT_CLS = { pending: 'tag orange', approved: 'tag green', rejected: 'tag red' };
  /* Store 货源 → 发布表单字段映射（复用/修改共用；可售总量 Store 口径为万吨，回填为湿吨口径） */
  function mapSource(s) {
      return {
        variety: s.name || '', origin: s.origin || '', blend: s.blend || '否',
        fe: String(s.fe == null ? '' : s.fe), sio2: String(s.sio2 == null ? '' : s.sio2),
        al2o3: String(s.al2o3 == null ? '' : s.al2o3), p: String(s.p == null ? '' : s.p),
        s: String(s.s == null ? '' : s.s), moisture: String(s.moisture == null ? '' : s.moisture),
        otherInd: s.otherInd || '', resStatus: s.status || '港口现货',
        avail: String(Math.round((Number(s.total) || 0) * 10000)), port: s.port || '',
        split: s.split || '是',
        minLot: String(s.minLot == null ? '' : s.minLot), maxLot: String(s.maxLot == null ? '' : s.maxLot),
        leadTime: s.lead || '', mode: s.mode || '挂牌直购',
        price: String(s.price == null ? '' : s.price), premium: '',
        files: s.report ? [{ name: '检验报告（' + (s.reportText || '已上传') + '）', size: '—' }] : [],
        savedAt: '',
  };
  }
  /* 历史货源完整只读表单（单页、不分步；详情页共用） */
  function historyForm(s) {
    const secTitle = (t) => UI.h('div', { class: 'pub-sec-title' }, t);
    const roWrap = (label, control, req) => UI.h('div', { class: 'pub-field' },
      UI.h('div', { class: 'pub-flabel' }, req ? UI.h('span', { class: 'req-star' }, '*') : null, label), control);
    const roDd = (label, value, req) => roWrap(label, UI.h('div', { class: 'dd' },
      UI.h('button', { class: 'dd-btn', type: 'button' },
        UI.h('span', { class: 'dd-text' }, value || '—'), UI.h('i', { class: 'dd-arrow' }))), req);
    const roNum = (label, value, unit, req) => roWrap(label, UI.h('div', { class: 'suf-wrap' },
      UI.h('input', { type: 'text', value: value == null || value === '' ? '' : String(value), disabled: true, placeholder: ' ' }),
      unit ? UI.h('span', { class: 'suf-unit' }, unit) : null), req);
    const roText = (label, value, req) => roWrap(label,
      UI.h('input', { type: 'text', value: value == null || value === '' ? '' : String(value), disabled: true, placeholder: '' }), req);
    return UI.h('div', { class: 'card pub-form-card' },
        UI.h('div', { class: 'pub-form-head' },
          UI.h('h3', {}, s.id + ' · ' + s.name + '（' + (s.origin || '—') + '）'),
          UI.h('button', { class: 'primary', style: 'margin:0', onclick: () => {
            publishDraft = Object.assign(blankDraft(), mapSource(s));
            try { localStorage.setItem(DRAFT_KEY, JSON.stringify(publishDraft)); } catch (e) { /* 忽略 */ }
            UI.toast(s.id + ' 已复用：发布表单已自动填写完成', 'ok');
            location.hash = '#/sale-publish';
          } }, '复 用')),
        secTitle('基础信息'),
        UI.h('div', { class: 'pub-fields' },
          roDd('品种', s.name, true), roDd('产地 / 矿山', s.origin, true), roDd('是否为混配矿', s.blend || '否', false)),
        secTitle('化学成分（干基）'),
        UI.h('div', { class: 'pub-fields' },
          roNum('铁 Fe', s.fe, '%', true), roNum('二氧化硅 SiO₂', s.sio2, '%', true), roNum('三氧化二铝 Al₂O₃', s.al2o3, '%', true),
          roText('磷 P', s.p, true), roText('硫 S', s.s, true), roNum('水分', s.moisture, '%', true)),
        secTitle('资源与上限'),
        UI.h('div', { class: 'pub-fields' },
          roDd('资源状态', s.status, true), roNum('可售总量', s.total, '万湿吨', true), roDd('港口', s.port, true)),
        UI.h('div', { class: 'pub-fields' },
          roDd('支持拆单', s.split || '是', true), roNum('单笔最小起订', s.minLot, '湿吨', true),
          roNum('单笔最大上限', s.maxLot, '湿吨', false), roText('供货时间', s.lead, false)),
        secTitle('价格与发布模式'),
        UI.h('div', { class: 'pub-fields' },
          roDd('销售模式', s.mode, true), roNum('价格', s.price, '元/湿吨', true), roText('运费', s.premium != null ? s.premium : '', false)),
        UI.h('div', { class: 'pub-fields', style: 'margin-top:10px' },
          UI.h('div', { class: 'pub-field', style: 'grid-column:1/-1' },
            UI.h('div', { class: 'pub-flabel' }, '检验报告'),
            UI.h('input', { type: 'text', value: s.report ? (s.reportText || '已上传') : '未上传', disabled: true }))),
    UI.h('div', { class: 'pub-saveinfo', style: 'margin-top:10px' },
      '审核状态：' + (AUDIT_TXT[s.audit] || s.audit || '—') + ' · 提交时间：' + (s.poolAt || s.submittedAt || '—')));
  }

  /* ==================== 历史货源复用（#/sale-history）——列表页：方框多选 + 一页 10 条分页 ==================== */
  Pages.sale_history = function (page) {
    const db = Store.get();
    const rows = db.sources.slice().reverse();
    const PAGE_SIZE = 10;
    let curPage = 1;
    const checked = new Set();
    const head = UI.h('div', { class: 'my-head' },
      UI.h('button', { onclick: () => { location.hash = '#/sale-publish'; } }, '← 返回货源发布'),
      UI.h('span', { class: 'hint', style: 'margin-left:auto' }, '点击货源编号查看完整表单，表单内可一键复用'));
    const tableBox = UI.h('div', { class: 'list-fixed' });
    const pagerBox = UI.h('div');
    const cellCb = (id) => {
      const cb = UI.h('input', { type: 'checkbox', style: 'cursor:pointer' });
      if (checked.has(id)) cb.checked = true;
      cb.addEventListener('change', () => { if (cb.checked) checked.add(id); else checked.delete(id); });
      return cb;
    };
    const headCb = UI.h('input', { type: 'checkbox', style: 'cursor:pointer', title: '全选本页' });
    headCb.addEventListener('change', () => {
      const slice = rows.slice((curPage - 1) * PAGE_SIZE, curPage * PAGE_SIZE);
      slice.forEach((s) => { if (headCb.checked) checked.add(s.id); else checked.delete(s.id); });
      renderPage();
    });
    const cols = [
      { label: headCb, render: (s) => cellCb(s.id) },
      { label: '货源编号', render: (s) => UI.h('span', { class: 'link-id', onclick: () => { location.hash = '#/sale-hist-detail?id=' + s.id; } }, s.id) },
      { label: '品种 · 产地', render: (s) => s.name + '（' + (s.origin || '—') + '）' },
      { label: '资源状态', render: (s) => UI.h('span', { class: 'src-tag-pill ' + s.st }, s.status) },
      { label: '总量(万湿吨)', num: true, render: (s) => Number(s.total).toFixed(2) },
      { label: '价格(元/湿吨)', num: true, render: (s) => UI.fmtMoney(s.price) },
      { label: '审核状态', render: (s) => UI.h('span', { class: AUDIT_CLS[s.audit] || 'tag gray' }, AUDIT_TXT[s.audit] || '—') },
      { label: '提交时间', render: (s) => UI.h('span', { class: 'hint' }, s.poolAt || s.submittedAt || '—') },
    ];
    function renderPage() {
      const totalPages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
      if (curPage > totalPages) curPage = totalPages;
      const slice = rows.slice((curPage - 1) * PAGE_SIZE, curPage * PAGE_SIZE);
      tableBox.replaceChildren(UI.table(cols, slice, '暂无历史货源，请先在「货源发布」提交'));
      pagerBox.replaceChildren();
      UI.pager(pagerBox, curPage, PAGE_SIZE, rows.length, (p) => { curPage = p; renderPage(); });
    }
    page.innerHTML = '';
    page.appendChild(head);
    page.appendChild(UI.h('div', { class: 'card' },
      UI.h('div', { class: 'pub-saveinfo', style: 'margin-bottom:8px' },
        '共 ' + rows.length + ' 条历史货源 · 勾选货源后可进入发布页一键复用 · 点「货源编号」进入完整表单详情'),
      tableBox, pagerBox));
    renderPage();
  };

  /* ==================== 历史货源详情（#/sale-hist-detail?id=）——完整表单（只读） ==================== */
  Pages.sale_hist_detail = function (page, user, query) {
    const s = Store.sourceById(query && query.id);
    if (!s) { location.hash = '#/sale-history'; return; }
    const head = UI.h('div', { class: 'my-head' },
      UI.h('button', { onclick: () => { location.hash = '#/sale-history'; } }, '← 返回历史货源'),
      UI.h('span', { class: 'hint', style: 'margin-left:auto' }, '历史货源完整表单（只读） · 点「复 用」自动填写发布表单'));
    page.innerHTML = '';
    page.appendChild(head);
    page.appendChild(historyForm(s));
  };

  /* ==================== 货源修改（#/sale-edit?id=）——单页可编辑表单，重新提交运营端审核 ==================== */
  Pages.sale_edit = function (page, user, query) {
    const s = Store.sourceById(query && query.id);
    if (!s) { location.hash = '#/sale-source'; return; }
    const st = mapSource(s);   /* Store 货源 → 湿吨口径表单数据（可编辑） */
    const secTitle = (t) => UI.h('div', { class: 'pub-sec-title' }, t);
    const footRow = () => UI.h('div', { class: 'pub-foot' },
      UI.h('span', { class: 'pub-saveinfo' }, '修改将在提交后重新进入平台审核流程'),
      UI.h('div', { class: 'inline-flex', style: 'gap:8px' },
        UI.h('button', { class: 'primary', onclick: async () => {
          const payload = Object.assign({}, st, { avail: Number(st.avail) || 0 });
          const r = await Store.editSource(s.id, payload);
          if (r && r.ok === false) { UI.toast(r.msg, 'err'); return; }   /* A4：起订/上限校验失败（后端返回），中止提交 */
          UI.toast(s.id + ' 修改已提交，等待运营端重新审核（审核通过前商城暂不可见）', 'ok');
          location.hash = '#/sale-source';
        } }, '提交修改')));
    function numField(key, label, unit, req, disabled) {
      const input = UI.h('input', { type: 'text', value: st[key] == null ? '' : String(st[key]), placeholder: ' ', disabled: !!disabled });
      input.addEventListener('input', () => { st[key] = input.value.trim(); });
      return UI.h('div', { class: 'pub-field' },
        UI.h('div', { class: 'pub-flabel' }, req ? UI.h('span', { class: 'req-star' }, '*') : null, label),
        UI.h('div', { class: 'suf-wrap' }, input, unit ? UI.h('span', { class: 'suf-unit' }, unit) : null));
    }
    function textField(key, label, placeholder, req) {
      const input = UI.h('input', { type: 'text', value: st[key] == null ? '' : String(st[key]), placeholder: placeholder || '' });
      input.addEventListener('input', () => { st[key] = input.value.trim(); });
      return UI.h('div', { class: 'pub-field' },
        UI.h('div', { class: 'pub-flabel' }, req ? UI.h('span', { class: 'req-star' }, '*') : null, label), input);
    }
    function ddField(key, label, baseOptions, req, editable, onAfter) {
      const fieldLabel = UI.h('div', { class: 'pub-flabel' }, req ? UI.h('span', { class: 'req-star' }, '*') : null, label);
      if (!editable) {
        const dd = UI.dropdown(baseOptions, st[key], { onchange: (v) => { st[key] = v; if (onAfter) onAfter(); } });
        return UI.h('div', { class: 'pub-field' }, fieldLabel, dd);
      }
      const stored = loadCustom();
      if (!Array.isArray(stored[key])) stored[key] = [];
      const all = () => baseOptions.concat(stored[key].filter((v) => !baseOptions.some((o) => o[0] === v)).map((v) => [v, v]));
      const dd = UI.h('div', { class: 'dd editable' });
      const btn = UI.h('div', { class: 'dd-btn' });
      const input = UI.h('input', { class: 'dd-edit', type: 'text', value: st[key] || '', placeholder: '直接填写或选择' });
      btn.appendChild(input);
      btn.appendChild(UI.h('i', { class: 'dd-arrow' }));
      const panel = UI.h('div', { class: 'dd-panel' });
      function addCustom(v) { if (!stored[key].includes(v)) { stored[key].push(v); saveCustom(stored); } }
      function renderPanel(filter) {
        panel.innerHTML = '';
        const kw = (filter || '').trim().toLowerCase();
        const opts = all().filter((o) => !kw || o[1].toLowerCase().includes(kw) || o[0].toLowerCase().includes(kw));
        (opts.length ? opts : all()).forEach(([v, t]) => {
          const opt = UI.h('div', { class: 'dd-opt' + (String(v) === String(input.value.trim()) ? ' active' : '') }, t);
          opt.addEventListener('mousedown', (e) => { e.preventDefault(); input.value = v; addCustom(v); st[key] = v; close(); });
          panel.appendChild(opt);
        });
        if (!opts.length) panel.appendChild(UI.h('div', { class: 'dd-opt', style: 'color:var(--label-3)' }, '回车保存为自定义选项'));
      }
      function docClose(e) { if (!dd.contains(e.target)) close(); }
      function open() { renderPanel(''); dd.classList.add('open'); document.addEventListener('click', docClose, true); }
      function close() { dd.classList.remove('open'); document.removeEventListener('click', docClose, true); }
      input.addEventListener('focus', () => open());
      input.addEventListener('input', () => { st[key] = input.value.trim(); renderPanel(input.value); dd.classList.add('open'); });
      input.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter') { ev.preventDefault(); const v = input.value.trim(); if (v) { addCustom(v); st[key] = v; } close(); input.blur(); }
        if (ev.key === 'Escape') close();
      });
      input.addEventListener('blur', () => { const v = input.value.trim(); if (v) addCustom(v); setTimeout(() => close(), 120); });
      btn.addEventListener('click', (e) => { e.stopPropagation(); input.focus(); if (!dd.classList.contains('open')) open(); });
      dd.appendChild(btn);
      dd.appendChild(panel);
      return UI.h('div', { class: 'pub-field' }, fieldLabel, dd);
    }
    const formCard = UI.h('div', { class: 'card pub-form-card' });
    function renderFields() {
      const needLead = st.resStatus === '海运在途' || st.resStatus === '计划货源';
      const noSplit = st.split === '否';
      formCard.replaceChildren(
        UI.h('div', { class: 'pub-form-head' },
          UI.h('h3', {}, s.id + ' · 货源修改'),
          UI.h('span', { class: 'pub-req-note' }, '带 * 为必填，修改后重新进入平台审核')),
        secTitle('基础信息'),
        UI.h('div', { class: 'pub-fields' },
          ddField('variety', '品种', [['PB粉', 'PB粉'], ['中华混一号', '中华混一号']], true, true),
          ddField('origin', '产地 / 矿山',
            [['澳大利亚·必和必拓', '澳大利亚·必和必拓'], ['巴西·淡水河谷', '巴西·淡水河谷'],
             ['澳大利亚·力拓', '澳大利亚·力拓'], ['澳大利亚·FMG', '澳大利亚·FMG'], ['几内亚·西芒杜', '几内亚·西芒杜']], true, true),
          ddField('blend', '是否为混配矿', [['否', '否'], ['是', '是']], false, false)),
        secTitle('化学成分（干基）'),
        UI.h('div', { class: 'pub-fields' },
          numField('fe', '铁 Fe', '%', true), numField('sio2', '二氧化硅 SiO₂', '%', true), numField('al2o3', '三氧化二铝 Al₂O₃', '%', true),
          textField('p', '磷 P', '如 0.085', true), textField('s', '硫 S', '如 0.015', true), numField('moisture', '水分', '%', true)),
        secTitle('资源与上限'),
        UI.h('div', { class: 'pub-fields' },
          ddField('resStatus', '资源状态', [['港口现货', '港口现货'], ['海运在途', '海运在途'], ['前置仓', '前置仓'], ['计划货源', '计划货源']], true, false, () => renderFields()),
          numField('avail', '可售总量', '湿吨', true),
          ddField('port', '港口',
            [['唐山港·曹妃甸', '唐山港·曹妃甸'], ['日照港', '日照港'], ['青岛港', '青岛港'], ['连云港港', '连云港港'], ['董家口港', '董家口港']], true, true)),
        UI.h('div', { class: 'pub-fields' },
          ddField('split', '支持拆单', [['是', '是'], ['否', '否']], true, false, () => { if (st.split === '否') { st.minLot = ''; st.maxLot = ''; } renderFields(); }),
          numField('minLot', '单笔最小起订', '湿吨', true, noSplit),
          numField('maxLot', '单笔最大上限', '湿吨', false, noSplit),
          textField('leadTime', '供货时间', '如 5 日内 / 船期 12-18', needLead)),
        secTitle('价格与发布模式'),
        UI.h('div', { class: 'pub-fields' },
          ddField('mode', '销售模式', [['挂牌直购', '挂牌直购'], ['预售锁量', '预售锁量'], ['集量拼单', '集量拼单']], true, false),
          numField('price', '价格', '元/湿吨', true),
          textField('premium', '运费', '如 +5（元/湿吨，选填）', false)),
        UI.h('div', { class: 'pub-fields', style: 'margin-top:10px' },
          UI.h('div', { class: 'pub-field', style: 'grid-column:1/-1' },
            UI.h('div', { class: 'pub-flabel' }, '检验报告'),
            UI.h('input', { type: 'text', value: s.report ? (s.reportText || '已上传') : '未上传', disabled: true }))),
        footRow());
    }
    const head = UI.h('div', { class: 'my-head' },
      UI.h('button', { onclick: () => { location.hash = '#/sale-source'; } }, '← 返回我的货源'),
      UI.h('span', { class: 'hint', style: 'margin-left:auto' }, '修改后需重新提交运营端审核，审核通过前商城暂不可见'));
    renderFields();
    page.innerHTML = '';
    page.appendChild(head);
    page.appendChild(formCard);
  };
})();
