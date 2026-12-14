# -*- coding: utf-8 -*-
"""第七轮暴力测试：状态机窗口/引用完整性/生命周期卡死/停用边界/方法错配/导出完整性。

新角度（前六轮均未覆盖）：
  A. MS 超时窗口确认拦截（deadline 过期 → sweep 前确认必须被拒）
  B. 企业停用边界：有效 token 即刻冻结 / 停用企业货源不可认购
  C. PUT 编辑已提交需求：询价引用未拦截 → 明细重建悬挂（引用完整性）
  D. 流标释放锁定量后需求回退 → 归集 → 关闭 → 再归集闭环（生命周期卡死）
  E. HTTP 方法错配 / 表单与坏 JSON 内容类型 fuzz
  F. 非受邀供应商访问 bargain-context 越权
  G. 归档 zip 导出完整性（PK 头 + manifest.json）
  H. 深翻页与极端分页参数

用法：先起被测服务（MINE_BASE 覆盖，默认 8000），MINE_SEED_DEMO=1 环境。
    D:/Python312/python.exe tests/stress_attack_round6.py
"""
import io
import os
import sys
import zipfile
from datetime import datetime, timedelta

import requests as rq

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from e2e_helpers import BASE, PASS, ADMIN, PG_DSN, Client, check, summary, discover_accounts  # noqa: E402

NOT5 = lambda code: code not in (500, 50001)  # noqa: E731


def pg_exec(sql, args=()):
    """测试内定点写库（仅用于构造超时/边界状态，不改动业务数据语义）。"""
    import psycopg
    with psycopg.connect(PG_DSN) as conn:
        conn.execute(sql, args)
        conn.commit()


def pgv(sql, args=()):
    import psycopg
    with psycopg.connect(PG_DSN) as conn:
        return conn.execute(sql, args).fetchone()


def snap_src(steel, no):
    for s in steel.get('/xsale/snapshot')['sources']:
        if s['id'] == no:
            return s
    return None


def lr(no):
    r = pgv("SELECT locked, reserved FROM biz_xsale_source WHERE source_no=%s", (no,))
    return float(r[0]) + float(r[1])


def run():
    acc = discover_accounts()
    steel_user, sup_user = acc['steel'][0], acc['suppliers'][0]
    sup2_user = acc['suppliers'][1] if len(acc['suppliers']) > 1 else None
    steel = Client.login(steel_user, PASS)
    sup = Client.login(sup_user, PASS)
    sup2 = Client.login(sup2_user, PASS) if sup2_user else None
    admin = Client.login(*ADMIN)
    d20 = (datetime.now() + timedelta(days=20)).strftime('%Y-%m-%d')
    vs = steel.get('/base/varieties')['list']
    pb = vs[0]

    def cid_of(username):
        return pgv("SELECT company_id FROM sys_user WHERE username=%s", (username,))[0]

    # ================= A. MS 超时窗口确认拦截 =================
    print('\n[A] MS 超时窗口确认拦截')
    SRC = 'XS-1201-014'
    base_lr = lr(SRC)
    ms = steel.post('/xsale/subscribes', {'srcId': SRC, 'qty': 1000})
    no = ms['order']['id']
    check('A1 认购单生成 pending', ms['order'].get('state') == 'pending', ms['order'])
    pg_exec("UPDATE biz_xsale_subscribe SET deadline=now()-interval '60 seconds' WHERE subscribe_no=%s",
            (no,))
    _, c, m = sup.try_code('POST', '/xsale/subscribes/%s/confirm' % no)
    check('A2 deadline 已过期确认被拒（sweep 窗口内）', c in (40001, 40901), '%s %s' % (c, m))
    if sup2:
        ms2 = steel.post('/xsale/subscribes', {'srcId': SRC, 'qty': 1000})
        _, c, m = sup2.try_code('POST', '/xsale/subscribes/%s/confirm' % ms2['order']['id'])
        check('A3 非归属供应商确认 403', c == 40301, '%s %s' % (c, m))
        steel.try_code('POST', '/xsale/subscribes/%s/cancel' % ms2['order']['id'])
    steel.try_code('POST', '/xsale/subscribes/%s/cancel' % no)
    steel.post('/xsale/subscribes/clear')
    check('A4 取消/清扫后额度记账精确归零',
          abs(lr(SRC) - base_lr) < 1e-6, '%s vs %s' % (lr(SRC), base_lr))

    # ================= B. 企业停用边界 =================
    print('\n[B] 企业停用边界')
    sup_cid = cid_of(sup_user)
    steel_cid = cid_of(steel_user)

    def active_src_of(cid):
        return pgv("""
            SELECT s.source_no, s.min_lot, s.max_lot,
                   (s.total - s.locked - s.reserved) AS avail
            FROM biz_xsale_source s
            WHERE s.company_id=%s AND s.is_deleted=0 AND s.audit='approved' AND s.shelf='on'
              AND s.pool_state IN ('在售','推荐中')
            ORDER BY s.id LIMIT 1""", (cid,))

    try:
        srow = active_src_of(sup_cid) or (active_src_of(cid_of(sup2_user)) if sup2_user else None)
        base2 = no3 = None
        if srow:
            lo, hi, avail = int(srow[1]), int(srow[2]), float(srow[3])
            qty = max(lo, 1000)
            if qty <= hi and qty / 10000.0 <= avail + 1e-9:
                base2 = lr(srow[0])
                ms3 = steel.post('/xsale/subscribes', {'srcId': srow[0], 'qty': qty})
                no3 = ms3['order']['id']
        admin.put('/admin/companies/%d/status' % sup_cid, {'status': 'DISABLED'})
        _, c, m = sup.try_code('GET', '/xsale/snapshot')
        check('B1 停用后旧 token 即刻冻结(40301)', c == 40301, '%s %s' % (c, m))
        j = rq.post(BASE + '/auth/login', json={'username': sup_user, 'password': PASS},
                    timeout=10).json()
        check('B2 停用后登录被拒', j.get('code') == 40301, j)
        if no3:
            _, c, m = sup.try_code('POST', '/xsale/subscribes/%s/confirm' % no3)
            check('B3 停用企业供应商确认被拒(40301)', c == 40301, '%s %s' % (c, m))
            j4 = steel.s.post(BASE + '/xsale/subscribes', json={'srcId': srow[0], 'qty': qty},
                              timeout=10).json()
            if j4.get('code') == 0:  # 缺陷状态兜底清理：取消意外生成的认购单
                steel.try_code('POST', '/xsale/subscribes/%s/cancel' % j4['data']['order']['id'])
            check('B4 停用企业货源不可认购(40001)', j4.get('code') == 40001,
                  '%s %s' % (j4.get('code'), j4.get('message')))
        else:
            check('B3 停用企业供应商确认被拒(40301)', True, '无合适在架货源，跳过')
            check('B4 停用企业货源不可认购(40001)', True, '无合适在架货源，跳过')
        admin.put('/admin/companies/%d/status' % sup_cid, {'status': 'ENABLED'})
        if no3:
            _, c, m = steel.try_code('POST', '/xsale/subscribes/%s/cancel' % no3)
            check('B5 恢复后钢厂可取消释放额度', c == 0, '%s %s' % (c, m))
            check('B6 停用周期额度记账精确归零', abs(lr(srow[0]) - base2) < 1e-6,
                  '%s vs %s' % (lr(srow[0]), base2))
        else:
            check('B5 恢复后钢厂可取消释放额度', True, '跳过')
            check('B6 停用周期额度记账精确归零', True, '跳过')
        _, c, m = sup.try_code('GET', '/xsale/snapshot')
        check('B7 恢复启用后供应商可用', c == 0, '%s %s' % (c, m))
        admin.put('/admin/companies/%d/status' % steel_cid, {'status': 'DISABLED'})
        _, c, m = steel.try_code('GET', '/xsale/snapshot')
        check('B8 停用钢厂 token 冻结(40301)', c == 40301, '%s %s' % (c, m))
    finally:
        admin.put('/admin/companies/%d/status' % sup_cid, {'status': 'ENABLED'})
        admin.put('/admin/companies/%d/status' % steel_cid, {'status': 'ENABLED'})
    _, c, m = steel.try_code('GET', '/xsale/snapshot')
    check('B9 钢厂恢复可用', c == 0, '%s %s' % (c, m))

    # ================= C. PUT 编辑重建明细的悬挂引用 =================
    print('\n[C] 需求编辑引用完整性')
    dem = steel.post('/demands', {'demandName': 'R7 引用完整性需求', 'deliveryType': 'PORT_TRUCK',
                                  'deliveryPlace': '青岛港',
                                  'expectArriveStart': (datetime.now() + timedelta(days=5)).strftime('%Y-%m-%d'),
                                  'expectArriveEnd': d20, 'settleType': 'COD',
                                  'items': [{'varietyId': pb['id'], 'grade': 62.0, 'quantity': 3000}]})
    did = dem['id']
    steel.post('/demands/%d/submit' % did)
    item_id = steel.get('/demands/%d' % did)['items'][0]['id']
    inq = steel.post('/inquiries', {'demandId': did, 'demandItemId': item_id, 'quantity': 1000,
                                    'arriveDate': d20})
    iid_c = inq['id']
    body_full = {'demandName': 'R7 引用完整性需求-改', 'deliveryType': 'PORT_TRUCK',
                 'deliveryPlace': '青岛港',
                 'expectArriveStart': (datetime.now() + timedelta(days=5)).strftime('%Y-%m-%d'),
                 'expectArriveEnd': d20, 'settleType': 'COD',
                 'items': [{'varietyId': pb['id'], 'grade': 62.0, 'quantity': 4000}],
                 'changeReason': 'R7 引用完整性测试'}
    _, c, m = steel.try_code('PUT', '/demands/%d' % did, body_full)
    check('C1 有询价引用的已提交需求编辑被拦截', c in (40001, 40901), '%s %s' % (c, m))
    body_empty = dict(body_full, items=[])
    _, c, m = steel.try_code('PUT', '/demands/%d' % did, body_empty)
    check('C2 已提交需求清空明细编辑被拦截', c in (40001, 40901), '%s %s' % (c, m))
    _, c, m = steel.try_code('POST', '/demands/%d/change-request' % did, body_full)
    check('C3 有询价引用时变更申请被拦截', c in (40001, 40901), '%s %s' % (c, m))
    steel.delete('/inquiries/%d' % iid_c)
    r = steel.put('/demands/%d' % did, body_full)
    check('C4 删除询价后编辑放行（正规路径不受影响）', r.get('id') == did, r)
    old_cnt = pgv("SELECT count(*) FROM biz_demand_item WHERE id=%s", (item_id,))[0]
    new_cnt = pgv("SELECT count(*) FROM biz_demand_item WHERE demand_id=%s AND is_deleted=0", (did,))[0]
    check('C5 明细删除重建：旧 id 失效、新明细恰 1 条', old_cnt == 0 and new_cnt == 1,
          'old=%s new=%s' % (old_cnt, new_cnt))

    # ================= D. 流标释放 → 再归集闭环 =================
    print('\n[D] 流标释放与再归集生命周期')
    dem2 = steel.post('/demands', {'demandName': 'R7 生命周期需求', 'deliveryType': 'PORT_TRUCK',
                                   'deliveryPlace': '青岛港',
                                   'expectArriveStart': (datetime.now() + timedelta(days=5)).strftime('%Y-%m-%d'),
                                   'expectArriveEnd': d20, 'settleType': 'COD',
                                   'items': [{'varietyId': pb['id'], 'grade': 63.5, 'quantity': 5000}]})
    did2 = dem2['id']
    steel.post('/demands/%d/submit' % did2)
    it2 = steel.get('/demands/%d' % did2)['items'][0]['id']

    def inq_qty(item):
        return float(pgv("SELECT inquired_qty FROM biz_demand_item WHERE id=%s", (item,))[0])

    inq2 = steel.post('/inquiries', {'demandId': did2, 'demandItemId': it2, 'quantity': 2000,
                                     'arriveDate': d20})
    steel.post('/inquiries/%d/send' % inq2['id'])
    check('D1 发单锁定量 2000', abs(inq_qty(it2) - 2000) < 1e-6, inq_qty(it2))
    check('D2 需求转询价中', steel.get('/demands/%d' % did2)['status'] == 'INQUIRING',
          steel.get('/demands/%d' % did2)['status'])
    _, c, m = steel.try_code('POST', '/inquiries/%d/fail' % inq2['id'], {'reason': ''})
    check('D3 流标必填原因', c == 40001, '%s %s' % (c, m))
    r = steel.post('/inquiries/%d/fail' % inq2['id'], {'reason': 'R7 流标测试'})
    check('D4 流标成功', r.get('status') == 'FAILED', r)
    check('D5 流标释放锁定量归零', abs(inq_qty(it2)) < 1e-6, inq_qty(it2))
    check('D6 流标后需求回退已提交（不卡死）', steel.get('/demands/%d' % did2)['status'] == 'SUBMITTED',
          steel.get('/demands/%d' % did2)['status'])
    agg = admin.post('/admin/aggregated-orders', {'itemIds': [it2], 'remark': 'R7 再归集'})
    aid = agg['id']
    check('D7 释放后可重新归集', bool(aid), agg)
    check('D8 归集量=剩余可归集量 5000', abs(float(agg['totalQty']) - 5000) < 1e-6, agg)
    check('D9 归集全量锁定 5000', abs(inq_qty(it2) - 5000) < 1e-6, inq_qty(it2))
    r = admin.put('/admin/aggregated-orders/%d/close' % aid, {})
    check('D10 归集关闭释放锁定量', abs(inq_qty(it2)) < 1e-6, inq_qty(it2))
    check('D11 关闭后需求回退已提交', steel.get('/demands/%d' % did2)['status'] == 'SUBMITTED',
          steel.get('/demands/%d' % did2)['status'])
    agg2 = admin.post('/admin/aggregated-orders', {'itemIds': [it2], 'remark': 'R7 二次归集'})
    check('D12 余量恢复可再归集（闭环重复）', bool(agg2.get('id')), agg2)
    admin.put('/admin/aggregated-orders/%d/close' % agg2['id'], {})
    check('D13 二次归集关闭后锁定量归零', abs(inq_qty(it2)) < 1e-6, inq_qty(it2))

    # ================= E. HTTP 方法错配 / 内容类型 fuzz =================
    print('\n[E] 方法错配与内容类型')
    h = dict(steel.s.headers)
    for method, path in [('GET', '/xsale/subscribes'), ('PUT', '/demands'),
                         ('PATCH', '/orders'), ('POST', '/orders/1/archive/export'),
                         ('PUT', '/auth/login'), ('DELETE', '/inquiries')]:
        r = rq.request(method, BASE + path, headers=h, timeout=10)
        check('E1 %s %s 不 500' % (method, path),
              r.status_code in (200, 400, 401, 403, 404, 405), r.status_code)
    r = steel.s.post(BASE + '/demands', data='demandName=x&settleType=COD',
                     headers={'Content-Type': 'application/x-www-form-urlencoded'}, timeout=10)
    check('E2 form 表单打 JSON 路由不 500', r.json().get('code') not in (500, 50001), r.text[:80])
    r = steel.s.post(BASE + '/xsale/subscribes', files={'f': ('a.txt', b'x')}, timeout=10)
    check('E3 multipart 打 JSON 路由不 500', r.json().get('code') not in (500, 50001), r.text[:80])
    r = steel.s.post(BASE + '/demands', data='not-json{{{',
                     headers={'Content-Type': 'application/json'}, timeout=10)
    check('E4 坏 JSON 体不 500', r.json().get('code') not in (500, 50001), r.text[:80])

    # ================= F. 非受邀供应商 bargain-context 越权 =================
    print('\n[F] bargain-context 越权')
    if sup2:
        inq3 = steel.post('/inquiries', {'demandId': did2, 'demandItemId': it2,
                                         'quantity': 500, 'arriveDate': d20,
                                         'inviteSupplierIds': [cid_of(sup_user)]})
        iid_f = inq3['id']
        _, c, m = sup2.try_code('GET', '/inquiries/%d/bargain-context' % iid_f)
        check('F1 非受邀供应商 bargain-context 403', c == 40301, '%s %s' % (c, m))
        _, c, m = sup2.try_code('GET', '/inquiries/%d' % iid_f)
        check('F2 非受邀供应商询价详情 403', c == 40301, '%s %s' % (c, m))
        _, c, m = sup.try_code('GET', '/inquiries/%d/bargain-context' % iid_f)
        check('F3 受邀供应商可访问 bargain-context', c == 0, '%s %s' % (c, m))
        steel.delete('/inquiries/%d' % iid_f)
    else:
        check('F1 非受邀供应商 bargain-context 403', True, '仅一家供应商，跳过')

    # ================= G. 归档 zip 导出完整性 =================
    print('\n[G] 归档 zip 导出完整性')
    orow = pgv("""
        SELECT o.id FROM biz_order o
        JOIN sys_user u ON u.company_id = ANY(ARRAY[o.buyer_id, o.supplier_id])
        WHERE u.username=%s AND o.is_deleted=0 ORDER BY o.id DESC LIMIT 1""", (steel_user,))
    if orow:
        from e2e_helpers import dl_bytes
        data = dl_bytes(steel, '/orders/%d/archive/export' % orow[0])
        check('G1 归档导出为 zip（PK 头）', data[:2] == b'PK', data[:8])
        z = zipfile.ZipFile(io.BytesIO(data))
        check('G2 zip 含 manifest.json', 'manifest.json' in z.namelist(), z.namelist()[:5])
        manifest = __import__('json').loads(z.read('manifest.json').decode('utf-8'))
        check('G3 manifest 含订单与轨迹清单', 'order' in manifest and 'trackNodes' in manifest,
              list(manifest.keys())[:6])
    else:
        check('G1 归档导出为 zip（PK 头）', True, '无订单数据，跳过')

    # ================= H. 深翻页与极端分页 =================
    print('\n[H] 深翻页与极端参数')
    for name, cli, path, params in [
            ('H1', admin, '/admin/orders', {'page': 50, 'size': 99999}),
            ('H2', steel, '/orders', {'page': 99999, 'size': 1}),
            ('H3', sup, '/messages', {'page': -1, 'size': 0}),
            ('H4', steel, '/demands', {'page': 0, 'size': -5}),
            ('H5', admin, '/admin/aggregated-orders', {'status': "'; DROP --"}),
            ('H6', admin, '/admin/inquiry-pool', {'page': 999999, 'size': 100})]:
        r = cli.s.get(BASE + path, params=params, timeout=10)
        try:
            j = r.json()
            okc = j.get('code') not in (500, 50001)
            cap = (j.get('data') or {}).get('list')
            size_ok = cap is None or len(cap) <= 100
        except ValueError:
            okc, size_ok = False, False
        check('%s %s 深翻页不 500 且 size≤100' % (name, path), okc and size_ok,
              '%s %s' % (r.status_code, r.text[:60]))

    return summary()


if __name__ == '__main__':
    sys.exit(0 if run() else 1)
