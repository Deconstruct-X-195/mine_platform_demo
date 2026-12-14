/* 集销共享数据层（三端联动，后端权威版）：
   供应商发布 → 运营审核/供给池 → 钢厂商城下单 → 30min 双向确认 → 锁量/订单。
   R1/R2 落库后数据全部存于后端 biz_xsale_* 表（backend/api/xsale.py）：
   读 = 同步内存镜像（GET /xsale/snapshot，30s 轮询刷新，超时释放由后端 sweep 负责）；
   写 = async API 调用（A4/B12 校验、原子锁量、归属/角色校验都在后端）。
   方法签名与原演示版同构：页面读零改动，写调用点已 await 化（onclick 回调改 async）。 */
(function () {
  window.Store = window.Store || {};

  const TTL_MIN = 30; /* 认购双向确认时限（分钟），与后端一致 */

  /* -------- 内存镜像：/xsale/snapshot 的一等缓存（读同步、写后刷新） -------- */
  let db = { sources: [], orders: [], xsorders: [], feed: [] };
  let curUser = null;   /* 登录身份（App 启动/登录后注入；数据口径由后端按 token 判定） */

  function notify() {
    (Store._subs || []).forEach((fn) => { try { fn(); } catch (e) { /* 忽略 */ } });
  }
  /* 拉取快照填充镜像（silent：未登录/离线时保留现有镜像，不弹错误不跳登录） */
  async function refresh() {
    let d = null;
    try { d = await API.get('/xsale/snapshot', { silent: true }); } catch (e) { return; }
    db = {
      sources: d.sources || [], orders: d.orders || [],
      xsorders: d.xsorders || [], feed: d.feed || [],
    };
    notify();
  }
  function availOf(s) { return Math.max(0, s.total - s.locked - s.reserved); }
  /* A1：统一一口价（不再按量阶梯优惠），保留方法签名以兼容页面层 */
  function ladderPrice(s, qWan) { return s.price; }
  function errMsg(e) { return (e && e.message) || '操作失败，请稍后重试'; }

  /* ==================== 只读查询（页面渲染快照，同步零改动） ==================== */
  Store.get = function () { return db; };
  Store.sourceById = function (id) { return db.sources.find((x) => x.id === id); };
  Store.sourcesOnMall = function () {
    return db.sources.filter((s) => s.audit === 'approved' && s.shelf === 'on');
  };
  Store.orders = function () { return db.orders; };
  /* 集销订单列表（SO 单据，由后端按身份过滤） */
  Store.xorders = function () { return db.xsorders || []; };
  Store.availOf = availOf;
  Store.ladderPrice = ladderPrice;
  Store.fmtWan = (n) => Number(n).toFixed(2);
  Store.TTL_MIN = TTL_MIN;

  /* ==================== 登录身份与订阅 ==================== */
  /* 登录身份（公司）变更：后端按 token 判定口径，重拉快照后 notify 重渲染 */
  Store.setUser = function (u) {
    curUser = u || null;
    refresh();
  };
  Store.onChange = function (fn) {
    (Store._subs = Store._subs || []).push(fn);
    return function () { const i = (Store._subs || []).indexOf(fn); if (i >= 0) Store._subs.splice(i, 1); };
  };
  /* 页面级订阅：marker 离开 DOM（路由切换重建页面）时自动退订，防泄漏 */
  Store.watch = function (marker, fn) {
    const un = Store.onChange(() => {
      if (!document.body.contains(marker)) { un(); return; }
      fn();
    });
    return un;
  };
  Store.reset = function () { refresh(); };

  /* ==================== 供应商端 ==================== */
  /* POST /xsale/sources —— 提交货源（A4 校验在后端）：成功返回新单号，失败 {ok:false,msg} */
  Store.publish = async function (draft) {
    try {
      const d = await API.post('/xsale/sources', draft);
      await refresh();
      return d.source.id;
    } catch (e) {
      await refresh();
      return { ok: false, msg: errMsg(e) };
    }
  };
  /* PUT /xsale/sources/{id} —— 修改货源（修改申请进入待审，商城锁定认购）：成功返回单号 */
  Store.editSource = async function (id, draft) {
    try {
      const d = await API.put('/xsale/sources/' + encodeURIComponent(id), draft);
      await refresh();
      return d.source.id;
    } catch (e) {
      await refresh();
      return { ok: false, msg: errMsg(e) };
    }
  };
  /* POST /xsale/sources/{id}/shelf-off —— 供应商提交下架申请（审核期间锁定认购） */
  Store.reqShelfOff = async function (id, reason) {
    try {
      await API.post('/xsale/sources/' + encodeURIComponent(id) + '/shelf-off', { reason: reason || '' });
      await refresh();
      return true;
    } catch (e) { await refresh(); return false; }
  };
  /* POST /xsale/sources/{id}/shelf —— 我的货源上下架 */
  Store.setShelf = async function (id, on) {
    try {
      await API.post('/xsale/sources/' + encodeURIComponent(id) + '/shelf', { on: !!on });
      await refresh();
      return true;
    } catch (e) { await refresh(); return false; }
  };

  /* ==================== 运营端 ==================== */
  /* POST /xsale/sources/{id}/audit —— 审核动作 action: pass | reject（新货源/修改/下架申请） */
  Store.audit = async function (id, action, reason) {
    try {
      await API.post('/xsale/sources/' + encodeURIComponent(id) + '/audit',
        { action: action, reason: reason || '' });
      await refresh();
      return true;
    } catch (e) { await refresh(); return false; }
  };
  /* POST /xsale/sources/{id}/pool —— 供给池运营 op: pin | pause | resume | off */
  Store.poolOp = async function (id, op) {
    try {
      await API.post('/xsale/sources/' + encodeURIComponent(id) + '/pool', { op: op });
      await refresh();
      return true;
    } catch (e) { await refresh(); return false; }
  };

  /* ==================== 钢厂端 ==================== */
  /* POST /xsale/subscribes —— 提交认购（B12 拦截 + 原子预占在后端） */
  Store.subscribe = async function (srcId, qty, delivery, settle, addr) {
    try {
      const d = await API.post('/xsale/subscribes',
        { srcId: srcId, qty: qty, delivery: delivery, settle: settle, addr: addr });
      await refresh();
      return { ok: true, order: d.order };
    } catch (e) {
      await refresh();
      return { ok: false, msg: errMsg(e) };
    }
  };
  /* POST /xsale/subscribes/{id}/confirm —— 供应商确认成交：预占转锁定并自动生成集销订单（SO） */
  Store.confirmOrder = async function (oid) {
    try {
      const d = await API.post('/xsale/subscribes/' + encodeURIComponent(oid) + '/confirm');
      await refresh();
      return { ok: true, order: d.order, so: d.so };
    } catch (e) {
      await refresh();
      return { ok: false, msg: errMsg(e) };
    }
  };
  /* POST /xsale/subscribes/{id}/reject —— 供应商拒绝：释放预占 */
  Store.rejectOrder = async function (oid, reason) {
    try {
      const d = await API.post('/xsale/subscribes/' + encodeURIComponent(oid) + '/reject',
        { reason: reason || '' });
      await refresh();
      return { ok: true, order: d.order };
    } catch (e) {
      await refresh();
      return { ok: false, msg: errMsg(e) };
    }
  };
  /* POST /xsale/subscribes/{id}/cancel —— 钢厂主动取消：释放预占 */
  Store.cancelOrder = async function (oid) {
    try {
      const d = await API.post('/xsale/subscribes/' + encodeURIComponent(oid) + '/cancel');
      await refresh();
      return { ok: true, order: d.order };
    } catch (e) {
      await refresh();
      return { ok: false, msg: errMsg(e) };
    }
  };
  /* POST /xsale/subscribes/clear —— 清空本公司认购单列表（演示口径，预占由后端释放） */
  Store.clearOrders = async function () {
    try { await API.post('/xsale/subscribes/clear'); } catch (e) { /* 忽略，仍刷新 */ }
    await refresh();
  };

  /* PATCH /xsale/orders/{id}/state —— 集销订单履约推进（后端按归属校验角色） */
  Store.advanceOrder = async function (id) {
    try {
      await API.patch('/xsale/orders/' + encodeURIComponent(id) + '/state');
      await refresh();
      return true;
    } catch (e) { await refresh(); return false; }
  };

  /* ==================== 启动 ==================== */
  /* 启动即拉取快照（页面初次渲染可能为空镜像，快照到达后 notify 触发重渲染）；
     30s 轮询：后端 sweep 超时释放 / 他端操作 / feed 动态经轮询到达。 */
  refresh();
  setInterval(() => refresh(), 30000);
})();
