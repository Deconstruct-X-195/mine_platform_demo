"""集销业务接口（xsale）：货源/认购/集销订单/动态流（R1/R2 后端权威化）。

集销数据存于 biz_xsale_* 四表：写接口原子锁量 + 归属/角色校验；
本模块已替代原 demo-state 整包 jsonb 同步通道（前端内核切换后退役删除，
xsale_demo_state 桶表留存库中不再读写）。
契约对齐 frontend/js/store.js：业务失败 HTTP 200 + ApiError（前端 catch 转 {ok:false,msg}）。
"""
from datetime import datetime, timedelta
import json

from flask import g

from ..common import ApiError, get_params, ok, require_fields
from ..db import execute, q1, qall
from ..security import auth_required, plat_required, roles_required
from . import bp

TTL_MIN = 30          # 认购双向确认时限（分钟）
ST_MAP = {'港口现货': 't-blue', '海运在途': 't-cyan', '前置仓': 't-green', '计划货源': 't-gray'}
FEED_MAX = 20


def _biz_no(conn, prefix):
    """演示单号：前缀-MMDD-3位流水（sys_seq 按日重置，作废不复用，与全站口径一致）。"""
    row = q1(conn, """
        INSERT INTO sys_seq (biz_date, prefix, cur) VALUES (current_date, %s, 1)
        ON CONFLICT (biz_date, prefix) DO UPDATE SET cur = sys_seq.cur + 1
        RETURNING cur
    """, (prefix,))
    return '%s-%s-%03d' % (prefix, datetime.now().strftime('%m%d'), row['cur'])


def ts_label():
    return datetime.now().strftime('%m-%d %H:%M')


def _params():
    return get_params()


def add_feed(conn, content):
    execute(conn, 'INSERT INTO biz_xsale_feed (content, created_by) VALUES (%s, %s)',
            (content[:200], g.ctx.user['id'] if g.ctx and g.ctx.user else None))


def _f(v):
    return float(v) if v is not None else None


def _src_json(r):
    if not r:
        return None
    return {
        'id': r['source_no'], 'owner': r['owner_name'], 'grade': r['grade'],
        'name': r['name'], 'origin': r['origin'], 'status': r['status'], 'st': r['st'],
        'badge': r['badge'] or '',
        'fe': r['fe'], 'sio2': r['sio2'], 'al2o3': r['al2o3'], 'p': r['p'],
        's': r['s'], 'moisture': r['moisture'], 'blend': r['blend'],
        'otherInd': r['other_ind'] or '' if 'other_ind' in r.keys() else '',
        'price': _f(r['price']), 'total': _f(r['total']), 'locked': _f(r['locked']),
        'reserved': _f(r['reserved']),
        'mode': r['mode'], 'port': r['port'], 'lead': r['lead'],
        'pool': bool(r['pool']), 'report': bool(r['report']), 'reportText': r['report_text'],
        'split': r['split'], 'minLot': int(r['min_lot']), 'maxLot': int(r['max_lot']),
        'basis': r['basis'], 'delivery': r['delivery'], 'place': r['place'],
        'audit': r['audit'], 'shelf': r['shelf'], 'pinned': bool(r['pinned']),
        'poolState': r['pool_state'] or '', 'poolAt': r['pool_at'] or '',
        'rejectReason': r['reject_reason'] or '',
        'wasRejected': bool(r['was_rejected']),
        'editReq': bool(r['edit_req']), 'offReq': bool(r['off_req']),
        'pendingEdit': r['pending_edit'], 'offReason': r['off_reason'] or '',
        'submittedAt': r['submitted_at'] or '',
        'refLo': _f(r['ref_lo']), 'refHi': _f(r['ref_hi']), 'median': _f(r['median']),
        'dev': r['dev'] or '', 'devK': r['dev_k'] or '',
        'files': r['files'] or [],
    }


def _ms_json(r):
    return {
        'id': r['subscribe_no'], 'srcId': r['source_no'], 'qty': int(r['qty']),
        'price': _f(r['price']), 'delivery': r['delivery'], 'settle': r['settle'],
        'addr': r['addr'], 'state': r['state'],
        'createdAt': r['created_at'].strftime('%Y-%m-%d %H:%M'),
        'deadline': int(r['deadline'].timestamp() * 1000) if r['deadline'] else 0,
        'buyer': r['buyer_name'], 'supplier': r['supplier_name'],
        'reason': r['reason'] or '', 'soId': r['so_no'] or '',
    }


def _so_json(r):
    return {
        'id': r['order_no'], 'oid': r['subscribe_no'], 'srcId': r['source_no'],
        'name': r['name'], 'port': r['port'], 'qty': int(r['qty']),
        'price': _f(r['price']), 'amount': _f(r['amount']),
        'delivery': r['delivery'], 'settle': r['settle'], 'addr': r['addr'],
        'buyer': r['buyer_name'], 'supplier': r['supplier_name'], 'state': r['state'],
        'at': r['created_at'].strftime('%m-%d %H:%M'),
    }


def _feed_json(r):
    d = r['created_at']
    today = datetime.now().date()
    if d.date() == today:
        t = d.strftime('%H:%M')
    elif d.date() == today - timedelta(days=1):
        t = '昨天 ' + d.strftime('%H:%M')
    else:
        t = d.strftime('%m-%d %H:%M')
    return {'t': t, 'd': r['content']}


def _own_source(no):
    """供应商归属校验：货源存在且 company_id == 当前登录企业。"""
    r = q1(g.conn, 'SELECT * FROM biz_xsale_source WHERE source_no=%s AND is_deleted=0', (no,))
    if not r:
        raise ApiError(40401, '货源不存在')
    comp = g.ctx.company or {}
    if not comp.get('id') or int(r['company_id']) != int(comp['id']):
        raise ApiError(40301, '无权限操作该货源')
    return r


def _get_ms(no):
    r = q1(g.conn, 'SELECT * FROM biz_xsale_subscribe WHERE subscribe_no=%s AND is_deleted=0', (no,))
    if not r:
        raise ApiError(40401, '认购单不存在')
    return r


def _get_so(no):
    r = q1(g.conn, 'SELECT * FROM biz_xsale_order WHERE order_no=%s AND is_deleted=0', (no,))
    if not r:
        raise ApiError(40401, '订单不存在')
    return r


# ==================== 快照（页面渲染数据源） ====================

@bp.get('/xsale/snapshot')
@auth_required
def xsale_snapshot():
    """集销快照：sources + orders(MS) + xsorders(SO) + feed，按登录身份过滤。

    运营=全部；供应商=本公司货源及其收到的认购/订单；钢厂=已过审货源及本公司认购/订单。"""
    ctx = g.ctx
    comp = ctx.company or {}
    cid = comp.get('id')
    is_sup = ctx.has_role('SUPPLIER') and cid
    is_steel = ctx.has_role('STEEL_BUYER') and cid
    src_sql = ('SELECT * FROM biz_xsale_source WHERE is_deleted=0'
               + (' AND company_id=%s' if is_sup else
                  (" AND audit='approved' AND shelf='on'" if is_steel else ''))
               + ' ORDER BY id')
    src_args = (cid,) if is_sup else None
    ms_join = ('SELECT m.*, src.company_id AS src_company_id FROM biz_xsale_subscribe m'
               ' JOIN biz_xsale_source src ON src.id=m.source_id')
    ms_where = ''
    ms_args = None
    if is_steel:
        ms_where = ' WHERE m.is_deleted=0 AND m.buyer_company_id=%s'
        ms_args = (cid,)
    elif is_sup:
        ms_where = ' WHERE m.is_deleted=0 AND src.company_id=%s'
        ms_args = (cid,)
    else:
        ms_where = ' WHERE m.is_deleted=0'
    with_rows = qall(g.conn, ms_join + ms_where + ' ORDER BY m.created_at DESC, m.id DESC', ms_args)
    so_where = ''
    so_args = None
    if is_steel:
        so_where = ' WHERE is_deleted=0 AND buyer_company_id=%s'
        so_args = (cid,)
    elif is_sup:
        so_where = ' WHERE is_deleted=0 AND supplier_company_id=%s'
        so_args = (cid,)
    else:
        so_where = ' WHERE is_deleted=0'
    so_rows = qall(g.conn, 'SELECT * FROM biz_xsale_order' + so_where
                   + ' ORDER BY created_at DESC, id DESC', so_args)
    feed_rows = qall(g.conn, 'SELECT * FROM biz_xsale_feed WHERE is_deleted=0'
                     ' ORDER BY created_at DESC, id DESC LIMIT %s', (FEED_MAX,))
    return ok({
        'sources': [_src_json(r) for r in qall(g.conn, src_sql, src_args)],
        'orders': [_ms_json(r) for r in with_rows],
        'xsorders': [_so_json(r) for r in so_rows],
        'feed': [_feed_json(r) for r in feed_rows],
    })


# ==================== 供应商端 ====================

def _norm_lot(v, dft):
    try:
        n = float(v)
    except (TypeError, ValueError):
        return dft
    if n <= 0:
        return dft
    return round(n)


def _a4_guard(total_wan, min_lot, max_lot, price=None):
    """A4：起订/上限/价格合法性（发布与修改同口径）。"""
    cap = round(total_wan * 10000)
    if min_lot < 1:
        raise ApiError(40001, '单笔最小起订不能小于 1 湿吨')
    if price is not None and (price < 0 or price > 10 ** 16):
        raise ApiError(40001, '挂牌价格超出合法范围（0-1e16 元）')
    if min_lot > max_lot:
        raise ApiError(40001, '单笔最小起订不能大于单笔最大上限')
    if max_lot > cap:
        raise ApiError(40001, '单笔最大上限不能超过可售总量（%s 湿吨）' % format(cap, ','))


# 字符串字段长度上限（payload key → DB 列宽，biz_xsale_source）：防超长入库触发 50001（第六轮暴力测试）
_SRC_LEN = {
    'variety': 100, 'origin': 100, 'grade': 4, 'fe': 16, 'sio2': 16, 'al2o3': 16,
    'p': 16, 's': 16, 'moisture': 16, 'otherInd': 200, 'blend': 4,
    'resStatus': 32, 'mode': 32, 'port': 50, 'leadTime': 32,
    'basis': 100, 'delivery': 100, 'place': 200, 'split': 4, 'premium': 60,
}


def _src_len_guard(p):
    """发布/修改共用的字符串长度校验：超限返回 40001 而非落库报错。"""
    for key, lim in _SRC_LEN.items():
        v = p.get(key)
        if isinstance(v, str) and len(v) > lim:
            raise ApiError(40001, '字段 %s 长度不能超过 %d 字符' % (key, lim))


@bp.post('/xsale/sources')
@roles_required('SUPPLIER')
def xsale_publish():
    """货源发布（POST /xsale/sources）：A4 校验后进入待审核。"""
    p = _params()
    require_fields(p, 'variety', 'origin', 'port')
    price = p.get('price') or 0
    try:
        price = float(price)
    except (TypeError, ValueError):
        price = 0
    avail = p.get('avail') or 0
    try:
        avail = float(avail)
    except (TypeError, ValueError):
        avail = 0
    total = max(0.1, avail / 10000)   # 湿吨 → 万吨
    min_lot = _norm_lot(p.get('minLot'), 1000)
    max_lot = _norm_lot(p.get('maxLot'), round(total * 10000))
    _a4_guard(total, min_lot, max_lot, price)
    _src_len_guard(p)
    res_status = p.get('resStatus') or '港口现货'
    files = p.get('files') if isinstance(p.get('files'), list) else []
    nfiles = len(files)
    comp = g.ctx.company
    no = _biz_no(g.conn, 'XS')
    execute(g.conn, """
        INSERT INTO biz_xsale_source (source_no, company_id, owner_name, grade, name, origin,
            status, st, fe, sio2, al2o3, p, s, moisture, other_ind, blend, price, total, locked,
            reserved, mode, port, lead, pool, report, report_text, split, min_lot, max_lot,
            basis, delivery, place, audit, shelf, pinned, pool_state,
            submitted_at, ref_lo, ref_hi, median, dev, dev_k, files, created_by)
        VALUES (%s,%s,%s,'B',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,0,0,
            %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'pending','off',FALSE,'',
            %s,%s,%s,%s,'待校验','ok',%s,%s)
    """, (no, comp['id'], comp['company_name'], p.get('variety') or '', p.get('origin') or '',
          res_status, ST_MAP.get(res_status, 't-blue'),
          p.get('fe'), p.get('sio2'), p.get('al2o3'), p.get('p'), p.get('s'), p.get('moisture'),
          p.get('otherInd') or None,
          p.get('blend') or '否', price, total, p.get('mode') or '挂牌直购', p.get('port') or '',
          p.get('leadTime') or '7天内',
          True, nfiles > 0,
          ('已上传（%d 项）' % nfiles) if nfiles else '未上传',
          p.get('split') or '是', min_lot, max_lot,
          '挂牌' + ((' ' + p['premium']) if p.get('premium') else ''),
          '车板交货', res_status + ' · ' + (p.get('port') or ''),
          datetime.now().strftime('%H:%M'),
          round(price * 0.945), round(price * 0.97), round(price * 0.96),
          json.dumps(files, ensure_ascii=False) if files else None,
          g.ctx.user['id']))
    add_feed(g.conn, no + ' 供应商提交货源，等待平台审核')
    return ok({'source': _src_json(q1(g.conn, 'SELECT * FROM biz_xsale_source WHERE source_no=%s', (no,)))})


@bp.put('/xsale/sources/<no>')
@roles_required('SUPPLIER')
def xsale_edit_source(no):
    """供应商修改货源（PUT /xsale/sources/{no}）：生成修改申请进入待审核，
    审核期间商城锁定认购（was_rejected 标记驳回后修改，过审自动恢复上架）。"""
    s = _own_source(no)
    p = _params()
    price = p.get('price') or 0
    try:
        price = float(price)
    except (TypeError, ValueError):
        price = 0
    avail = p.get('avail') or 0
    try:
        avail = float(avail)
    except (TypeError, ValueError):
        avail = 0
    total = max(0.1, avail / 10000)
    min_lot = _norm_lot(p.get('minLot'), int(s['min_lot']))
    max_lot = _norm_lot(p.get('maxLot'), int(s['max_lot']))
    _a4_guard(total, min_lot, max_lot, price)
    _src_len_guard(p)
    res_status = p.get('resStatus') or s['status']
    nfiles = len(p['files']) if isinstance(p.get('files'), list) else 0
    pending = {
        'name': p.get('variety') or s['name'], 'origin': p.get('origin') or s['origin'],
        'blend': p.get('blend') or '否', 'status': res_status,
        'st': ST_MAP.get(res_status, s['st']),
        'fe': p.get('fe'), 'sio2': p.get('sio2'), 'al2o3': p.get('al2o3'),
        'p': p.get('p'), 's': p.get('s'), 'moisture': p.get('moisture'),
        'otherInd': p.get('otherInd'),
        'price': price, 'total': total, 'mode': p.get('mode') or s['mode'],
        'port': p.get('port') or s['port'], 'lead': p.get('leadTime') or s['lead'],
        'split': p.get('split') or '是', 'minLot': min_lot, 'maxLot': max_lot,
        'report': nfiles > 0,
        'reportText': ('已上传（%d 项）' % nfiles) if nfiles else '未上传',
    }
    execute(g.conn, """
        UPDATE biz_xsale_source SET was_rejected=(audit='rejected'), pending_edit=%s,
            edit_req=TRUE, audit='pending', dev='修改申请待审核', dev_k='', updated_at=now()
        WHERE id=%s
    """, (json.dumps(pending, ensure_ascii=False), s['id']))
    add_feed(g.conn, no + ' 供应商提交货源修改申请，商城该货源锁定认购，等待平台审核')
    return ok({'source': _src_json(q1(g.conn, 'SELECT * FROM biz_xsale_source WHERE id=%s', (s['id'],)))})


@bp.post('/xsale/sources/<no>/shelf')
@roles_required('SUPPLIER')
def xsale_set_shelf(no):
    """我的货源上下架（POST /xsale/sources/{no}/shelf）：仅已过审货源。"""
    s = _own_source(no)
    if s['audit'] != 'approved':
        raise ApiError(40001, '货源当前状态不可上下架')
    on = bool((_params() or {}).get('on'))
    execute(g.conn, "UPDATE biz_xsale_source SET shelf=%s, updated_at=now() WHERE id=%s",
            ('on' if on else 'off', s['id']))
    add_feed(g.conn, no + (' 供应商重新上架，恢复商城展示' if on else ' 供应商下架，商城同步隐藏'))
    return ok({'source': _src_json(q1(g.conn, 'SELECT * FROM biz_xsale_source WHERE id=%s', (s['id'],)))})


@bp.post('/xsale/sources/<no>/shelf-off')
@roles_required('SUPPLIER')
def xsale_req_shelf_off(no):
    """供应商下架申请（POST /xsale/sources/{no}/shelf-off）：审核期间锁定认购。"""
    s = _own_source(no)
    if s['audit'] != 'approved':
        raise ApiError(40001, '货源当前状态不可提交下架申请')
    reason = (_params() or {}).get('reason') or '供应商申请下架'
    execute(g.conn, """
        UPDATE biz_xsale_source SET off_req=TRUE, audit='pending', dev='下架申请待审核',
            dev_k='', off_reason=%s, updated_at=now() WHERE id=%s
    """, (reason, s['id']))
    add_feed(g.conn, no + ' 供应商提交下架申请，商城该货源锁定认购，等待平台审核')
    return ok({'source': _src_json(q1(g.conn, 'SELECT * FROM biz_xsale_source WHERE id=%s', (s['id'],)))})


# ==================== 运营端 ====================

@bp.post('/xsale/sources/<no>/audit')
@plat_required
def xsale_audit(no):
    """审核动作（POST /xsale/sources/{no}/audit）：action=pass|reject。

    覆盖三类审核：新货源 / 修改申请（edit_req）/ 下架申请（off_req）。
    申请类通过后执行对应内容（信息修改/下架，驳回后修改过审自动恢复上架），驳回维持原状。"""
    r = q1(g.conn, 'SELECT * FROM biz_xsale_source WHERE source_no=%s AND is_deleted=0', (no,))
    if not r:
        raise ApiError(40401, '货源不存在')
    # 原子抢占待审状态（并发双审核仅放行一次：行锁保证第二个请求 WHERE 不命中）
    claimed = execute(g.conn, """UPDATE biz_xsale_source SET audit='claiming', updated_at=now()
        WHERE id=%s AND audit='pending'""", (r['id'],))
    if not claimed:
        raise ApiError(40001, '货源不在待审核状态')
    action = (_params() or {}).get('action')
    reason = (_params() or {}).get('reason')
    if r['edit_req'] or r['off_req']:
        if action == 'pass':
            if r['edit_req'] and r['pending_edit']:
                pe = r['pending_edit']
                execute(g.conn, """
                    UPDATE biz_xsale_source SET name=%s, origin=%s, blend=%s, status=%s, st=%s,
                        fe=%s, sio2=%s, al2o3=%s, p=%s, s=%s, moisture=%s, other_ind=%s,
                        price=%s, total=%s,
                        mode=%s, port=%s, lead=%s, split=%s, min_lot=%s, max_lot=%s,
                        report=%s, report_text=%s, updated_at=now()
                    WHERE id=%s
                """, (pe['name'], pe['origin'], pe['blend'], pe['status'], pe['st'],
                      pe['fe'], pe['sio2'], pe['al2o3'], pe['p'], pe['s'], pe['moisture'],
                      pe.get('otherInd'),
                      pe['price'], pe['total'], pe['mode'], pe['port'], pe['lead'],
                      pe['split'], pe['minLot'], pe['maxLot'], pe['report'], pe['reportText'],
                      r['id']))
            if r['off_req']:
                execute(g.conn, "UPDATE biz_xsale_source SET shelf='off', pool_state='' WHERE id=%s", (r['id'],))
                add_feed(g.conn, no + ' 下架申请审核通过，商城同步隐藏')
            elif r['was_rejected']:
                execute(g.conn, "UPDATE biz_xsale_source SET shelf='on', pool_state='在售', pool_at=%s WHERE id=%s",
                        (ts_label(), r['id']))
                add_feed(g.conn, no + ' 修改申请审核通过，货源恢复上架开放认购')
            else:
                add_feed(g.conn, no + ' 修改申请审核通过，商城信息已更新')
            new_audit = 'approved'
        else:
            add_feed(g.conn, no + (' 下架申请' if r['off_req'] else ' 修改申请') + '审核驳回，维持原状')
            new_audit = 'rejected' if (not r['off_req'] and r['was_rejected']) else 'approved'
        execute(g.conn, """
            UPDATE biz_xsale_source SET audit=%s, edit_req=FALSE, pending_edit=NULL,
                off_req=FALSE, off_reason='', dev='', dev_k='', was_rejected=FALSE, updated_at=now()
            WHERE id=%s
        """, (new_audit, r['id']))
        return ok({'source': _src_json(q1(g.conn, 'SELECT * FROM biz_xsale_source WHERE id=%s', (r['id'],)))})
    # 新货源审核（B9：通过自动上架入池；驳回记录原因，供应商可修改后重新提交）
    if action == 'pass':
        execute(g.conn, """
            UPDATE biz_xsale_source SET audit='approved', shelf='on', pool_state='在售', pool_at=%s,
                updated_at=now() WHERE id=%s
        """, (ts_label(), r['id']))
        add_feed(g.conn, no + ' 通过审核，入池开放认购')
    else:
        rr = reason or '资料/价格需补正'
        execute(g.conn, """
            UPDATE biz_xsale_source SET audit='rejected', reject_reason=%s, updated_at=now() WHERE id=%s
        """, (rr, r['id']))
        add_feed(g.conn, no + ' 审核驳回：' + rr)
    return ok({'source': _src_json(q1(g.conn, 'SELECT * FROM biz_xsale_source WHERE id=%s', (r['id'],)))})


@bp.post('/xsale/sources/<no>/pool')
@plat_required
def xsale_pool_op(no):
    """供给池运营（POST /xsale/sources/{no}/pool）：op=pin|pause|resume|off。"""
    r = q1(g.conn, 'SELECT * FROM biz_xsale_source WHERE source_no=%s AND is_deleted=0', (no,))
    if not r:
        raise ApiError(40401, '货源不存在')
    if r['audit'] != 'approved':
        raise ApiError(40001, '仅已过审货源可操作供给池')
    if not r['pool']:
        raise ApiError(40001, '未入池货源不支持供给池操作')
    op = (_params() or {}).get('op')
    if op == 'pin':
        execute(g.conn, "UPDATE biz_xsale_source SET pinned=TRUE, pool_state='推荐中', updated_at=now() WHERE id=%s",
                (r['id'],))
        add_feed(g.conn, no + ' 运营置顶推荐')
    elif op == 'pause':
        execute(g.conn, "UPDATE biz_xsale_source SET pool_state='已暂停', updated_at=now() WHERE id=%s", (r['id'],))
        add_feed(g.conn, no + ' 运营暂停认购，商城同步不可下单')
    elif op == 'resume':
        execute(g.conn, "UPDATE biz_xsale_source SET pool_state='在售', updated_at=now() WHERE id=%s", (r['id'],))
        add_feed(g.conn, no + ' 恢复认购')
    elif op == 'off':
        execute(g.conn, "UPDATE biz_xsale_source SET shelf='off', pool_state='', updated_at=now() WHERE id=%s", (r['id'],))
        add_feed(g.conn, no + ' 下架并移出供给池')
    else:
        raise ApiError(40001, '未知操作：%s' % op)
    return ok({'source': _src_json(q1(g.conn, 'SELECT * FROM biz_xsale_source WHERE id=%s', (r['id'],)))})


# ==================== 钢厂端（认购） ====================

def _b12_guard(r):
    """B12 拦截（顺序固定）：申请审核锁定 → 撤池 → 暂停 → 上架状态，逐层明确文案。"""
    if r['edit_req'] or r['off_req']:
        raise ApiError(40001, '该货源修改/下架申请审核中，暂锁定无法认购')
    if (r['pool_state'] or '') == '待撤池':
        raise ApiError(40001, '该货源撤池申请审核中，暂无法认购')
    if (r['pool_state'] or '') == '已暂停':
        raise ApiError(40001, '该货源已暂停认购')
    if r['audit'] != 'approved' or r['shelf'] != 'on':
        raise ApiError(40001, '货源不可认购')


@bp.post('/xsale/subscribes')
@roles_required('STEEL_BUYER')
def xsale_subscribe():
    """提交认购（POST /xsale/subscribes）：B12 校验 + 单语句原子预占（防超卖/并发竞态），
    生成 30 分钟待确认单（deadline 由定时 sweep 超时自动释放）。"""
    p = _params()
    src_no = p.get('srcId')
    try:
        qty = int(p.get('qty') or 0)
    except (TypeError, ValueError):
        raise ApiError(40001, '参数格式错误：qty')
    if not isinstance(src_no, str) or not src_no.strip():
        raise ApiError(40001, '参数缺失：srcId')
    if qty <= 0:
        raise ApiError(40001, '参数缺失：qty')
    r = q1(g.conn, """
        SELECT s.* FROM biz_xsale_source s
        JOIN ent_company c ON c.id=s.company_id AND c.status='ENABLED' AND c.is_deleted=0
        WHERE s.source_no=%s AND s.is_deleted=0
        """, (src_no,))
    if not r:
        raise ApiError(40001, '货源不可认购')
    _b12_guard(r)
    if qty < int(r['min_lot']):
        raise ApiError(40001, '低于单笔最小起订 %s 湿吨' % format(int(r['min_lot']), ','))
    if qty > int(r['max_lot']):
        raise ApiError(40001, '超出单笔最大上限 %s 湿吨' % format(int(r['max_lot']), ','))
    q = qty / 10000.0   # 湿吨 → 万湿吨
    n = execute(g.conn, """
        UPDATE biz_xsale_source SET reserved = reserved + %s, updated_at = now()
        WHERE id=%s AND is_deleted=0 AND audit='approved' AND shelf='on'
          AND pool_state IN ('在售','推荐中')
          AND EXISTS (SELECT 1 FROM ent_company c
                      WHERE c.id=biz_xsale_source.company_id AND c.status='ENABLED' AND c.is_deleted=0)
          AND (total - locked - reserved) >= %s
    """, (q, r['id'], q))
    if not n:
        # rowcount=0：区分可售量不足与并发状态变化，按 B12 顺序回查给文案
        r2 = q1(g.conn, 'SELECT * FROM biz_xsale_source WHERE id=%s', (r['id'],))
        if r2:
            _b12_guard(r2)
            avail = float(r2['total']) - float(r2['locked']) - float(r2['reserved'])
            if avail < q:
                raise ApiError(40001, '超出可售量 %.2f 万湿吨' % max(0.0, avail))
        raise ApiError(40001, '货源不可认购')
    comp = g.ctx.company
    no = _biz_no(g.conn, 'MS')
    deadline = datetime.now() + timedelta(minutes=TTL_MIN)
    execute(g.conn, """
        INSERT INTO biz_xsale_subscribe (subscribe_no, source_id, source_no, buyer_company_id,
            buyer_name, supplier_name, qty, price, delivery, settle, addr, state, deadline, created_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'pending',%s,%s)
    """, (no, r['id'], r['source_no'], comp['id'], comp['company_name'], r['owner_name'],
          qty, r['price'], p.get('delivery') or '', p.get('settle') or '',
          p.get('addr') or '港口堆场交货', deadline, g.ctx.user['id']))
    add_feed(g.conn, src_no + ' 钢厂提交认购 ' + format(qty, ',') + ' 湿吨，待供应商确认')
    return ok({'order': _ms_json(_get_ms(no))})


@bp.post('/xsale/subscribes/clear')
@roles_required('STEEL_BUYER')
def xsale_clear_orders():
    """清空本公司认购单列表（POST /xsale/subscribes/clear，演示口径保留，A3 风险已评估）：
    pending 单释放预占后与其他状态一并移出列表（软删）；锁定量不回退（与原演示一致）。"""
    comp = g.ctx.company
    rows = qall(g.conn, """
        SELECT id, source_id, qty FROM biz_xsale_subscribe
        WHERE buyer_company_id=%s AND is_deleted=0 AND state='pending'
    """, (comp['id'],))
    for r in rows:
        execute(g.conn, """
            UPDATE biz_xsale_source SET reserved=GREATEST(reserved-%s,0), updated_at=now() WHERE id=%s
        """, (r['qty'] / 10000.0, r['source_id']))
    execute(g.conn, """
        UPDATE biz_xsale_subscribe SET state='released', is_deleted=1, updated_at=now()
        WHERE buyer_company_id=%s AND is_deleted=0 AND state='pending'
    """, (comp['id'],))
    execute(g.conn, """
        UPDATE biz_xsale_subscribe SET is_deleted=1, updated_at=now()
        WHERE buyer_company_id=%s AND is_deleted=0 AND state <> 'pending'
    """, (comp['id'],))
    if rows:
        add_feed(g.conn, '钢厂清空认购单列表')
    return ok({'cleared': True})


def _ms_src(conn, ms):
    return q1(conn, 'SELECT * FROM biz_xsale_source WHERE id=%s AND is_deleted=0', (ms['source_id'],))


def _supplier_guard(ms, src):
    """供应商归属校验：仅货源归属企业可确认/拒绝（A6/D20 后端化）。"""
    comp = g.ctx.company or {}
    if not src or not comp.get('id') or int(src['company_id']) != int(comp['id']):
        raise ApiError(40301, '无权限操作该认购单')


@bp.post('/xsale/subscribes/<no>/confirm')
@roles_required('SUPPLIER')
def xsale_confirm(no):
    """供应商确认成交：预占转锁定（原子）并自动生成集销订单（SO 正式单据）。"""
    ms = _get_ms(no)
    _supplier_guard(ms, _ms_src(g.conn, ms))
    # R7：过期窗口拦截——sweep 节拍（60s）存在空档，确认必须自行校验 deadline
    n = execute(g.conn, """
        UPDATE biz_xsale_subscribe SET state='locked', deadline=NULL, updated_at=now()
        WHERE id=%s AND state='pending' AND deadline IS NOT NULL AND deadline >= now()
    """, (ms['id'],))
    if not n:
        raise ApiError(40001, '认购单已超时失效或状态已变化')
    qty = int(ms['qty'])
    q = qty / 10000.0
    n2 = execute(g.conn, """
        UPDATE biz_xsale_source SET reserved=GREATEST(reserved-%s,0), locked=locked+%s, updated_at=now()
        WHERE id=%s AND reserved >= %s
    """, (q, q, ms['source_id'], q))
    if not n2:
        raise ApiError(50001, '额度状态异常，请刷新后重试')   # 抛错回滚整个事务，保持一致
    src = _ms_src(g.conn, ms)
    so_no = _biz_no(g.conn, 'SO')
    amount = round(qty * float(ms['price']) / 10000, 2)
    execute(g.conn, """
        INSERT INTO biz_xsale_order (order_no, subscribe_no, source_id, source_no,
            buyer_company_id, buyer_name, supplier_company_id, supplier_name,
            name, port, qty, price, amount, delivery, settle, addr, state, created_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'pending',%s)
    """, (so_no, ms['subscribe_no'], ms['source_id'], ms['source_no'],
          ms['buyer_company_id'], ms['buyer_name'], src['company_id'], src['owner_name'],
          (src['name'] or '') + '（' + (src['origin'] or '') + '）', src['port'],
          qty, ms['price'], amount, ms['delivery'], ms['settle'], ms['addr'], g.ctx.user['id']))
    execute(g.conn, 'UPDATE biz_xsale_subscribe SET so_no=%s, updated_at=now() WHERE id=%s',
            (so_no, ms['id']))
    add_feed(g.conn, so_no + ' 集销订单生成（' + no + ' 成交），进入待履约')
    return ok({'order': _ms_json(_get_ms(no)), 'so': _so_json(_get_so(so_no))})


@bp.post('/xsale/subscribes/<no>/reject')
@roles_required('SUPPLIER')
def xsale_reject(no):
    """供应商拒绝认购：释放预占。"""
    ms = _get_ms(no)
    _supplier_guard(ms, _ms_src(g.conn, ms))
    reason = (_params() or {}).get('reason') or ''
    n = execute(g.conn, """
        UPDATE biz_xsale_subscribe SET state='rejected', reason=%s, deadline=NULL, updated_at=now()
        WHERE id=%s AND state='pending'
    """, (reason, ms['id']))
    if not n:
        raise ApiError(40001, '认购单状态已变化')
    execute(g.conn, """
        UPDATE biz_xsale_source SET reserved=GREATEST(reserved-%s,0), updated_at=now() WHERE id=%s
    """, (int(ms['qty']) / 10000.0, ms['source_id']))
    add_feed(g.conn, ms['source_no'] + ' 认购单 ' + no + ' 供应商拒绝' + (('：' + reason) if reason else ''))
    return ok({'order': _ms_json(_get_ms(no))})


@bp.post('/xsale/subscribes/<no>/cancel')
@roles_required('STEEL_BUYER')
def xsale_cancel(no):
    """钢厂主动取消待确认认购：仅本公司单据，取消后释放预占。"""
    ms = _get_ms(no)
    comp = g.ctx.company or {}
    if not comp.get('id') or int(ms['buyer_company_id']) != int(comp['id']):
        raise ApiError(40301, '无权限操作该认购单')
    n = execute(g.conn, """
        UPDATE biz_xsale_subscribe SET state='released', deadline=NULL, updated_at=now()
        WHERE id=%s AND state='pending'
    """, (ms['id'],))
    if not n:
        raise ApiError(40001, '仅待确认认购单可取消')
    execute(g.conn, """
        UPDATE biz_xsale_source SET reserved=GREATEST(reserved-%s,0), updated_at=now() WHERE id=%s
    """, (int(ms['qty']) / 10000.0, ms['source_id']))
    add_feed(g.conn, ms['source_no'] + ' 认购单 ' + no + ' 钢厂主动取消，额度释放')
    return ok({'order': _ms_json(_get_ms(no))})


# ==================== 集销订单（SO） ====================

@bp.patch('/xsale/orders/<no>/state')
@auth_required
def xsale_advance(no):
    """集销订单推进（PATCH /xsale/orders/{no}/state）：待履约→履约中仅货源供应商、
    履约中→已完成仅买方钢厂（A6/D20 后端化，其余 403）。body.state 选填校验目标态。"""
    so = _get_so(no)
    comp = g.ctx.company or {}
    if not comp.get('id'):
        raise ApiError(40301, '仅供需双方可推进订单')
    cid = int(comp['id'])
    target = (_params() or {}).get('state')
    if so['state'] == 'pending':
        if target and target != 'doing':
            raise ApiError(40001, '待履约订单仅可推进至履约中')
        if int(so['supplier_company_id']) != cid:
            raise ApiError(40301, '仅货源供应商可开始履约')
        nxt = 'doing'
        add_feed(g.conn, so['order_no'] + ' 供应商开始履约')
    elif so['state'] == 'doing':
        if target and target != 'done':
            raise ApiError(40001, '履约中订单仅可确认完成')
        if int(so['buyer_company_id']) != cid:
            raise ApiError(40301, '仅买方钢厂可确认收货')
        nxt = 'done'
        add_feed(g.conn, so['order_no'] + ' 钢厂确认收货，订单完成')
    else:
        raise ApiError(40001, '订单已完成')
    execute(g.conn, 'UPDATE biz_xsale_order SET state=%s, updated_at=now() WHERE id=%s AND state=%s',
            (nxt, so['id'], so['state']))
    return ok({'order': _so_json(_get_so(no))})
