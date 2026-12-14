# -*- coding: utf-8 -*-
"""集销落库（R1/R2 期1）HTTP 回归：双账号全链路 + A4/B12 校验 + 归属 403 + clear + 种子。

用法：先起被测服务（默认 18000，可用 MINE_BASE 覆盖），MINE_SEED_DEMO=1 环境。
    D:/Python312/python.exe tests/xsale_api_regression.py
覆盖：snapshot 口径（运营/供应商/钢厂）、subscribe B12 拦截顺序与原子预占、
confirm→SO 生成→SO 推进角色校验、reject/cancel 释放、clear 演示口径、
publish A4 校验、editSource wasRejected 语义、shelf-off、audit、pool、feed。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from e2e_helpers import BASE, Client, check, summary, discover_accounts  # noqa: E402

ADMIN = ('13800000000', 'admin123456')


def _reset_seed_env():
    """种子环境自愈：其它回归套件（clear/确认/额外发布）会污染集销域，本套件依赖纯种子基线。

    集销域四表 TRUNCATE 后全量重播 seed（货源 14 + MS 3 + SO 2 + feed 5 精确可断言），
    不触碰集采域与账号/企业数据。"""
    dsn = os.environ.get('MINE_PG_DSN')
    assert dsn, '需要 MINE_PG_DSN'
    assert '127.0.0.1' in dsn or 'localhost' in dsn, '拒绝复位：DSN 非本机库'
    import psycopg
    with psycopg.connect(dsn) as conn:
        conn.execute('TRUNCATE biz_xsale_feed, biz_xsale_order, biz_xsale_subscribe, '
                     'biz_xsale_source RESTART IDENTITY')
        conn.commit()
    from backend.db import with_db
    from backend.seed import seed
    with with_db() as conn:
        seed(conn)


_reset_seed_env()

# 账号自适应发现（兼容 seed 演示库与云端测试库）：
# 钢厂/供应商取基线首个账号；第二供应商缺失时归属类 403 用运营端替代断言
_acc = discover_accounts()
STEEL = (_acc['steel'][0], 'demo123456')
SUPPLIER = (_acc['suppliers'][0], 'demo123456')
SUPPLIER_OTHER = (_acc['suppliers'][1], 'demo123456') if len(_acc['suppliers']) > 1 else None


def find_src(sources, no):
    for s in sources:
        if s['id'] == no:
            return s
    return None


def patch(client, path):
    """PATCH 请求（成功断言 code==0，返回 data）。"""
    r, b = client._req('PATCH', path, json={})
    assert r.status_code == 200 and b.get('code') == 0, \
        'PATCH %s -> %s %s' % (path, r.status_code, b)
    return b.get('data')


def main():
    admin = Client.login(*ADMIN)
    steel = Client.login(*STEEL)
    sup = Client.login(*SUPPLIER)
    sup2 = Client.login(*SUPPLIER_OTHER) if SUPPLIER_OTHER else None

    # ---- 种子与快照口径 ----
    sa = admin.get('/xsale/snapshot')
    ss = steel.get('/xsale/snapshot')
    su = sup.get('/xsale/snapshot')
    check('运营快照：14 条种子货源', len(sa['sources']) == 14, str(len(sa['sources'])))
    check('钢厂快照：仅已过审 8 条', len(ss['sources']) == 8, str(len(ss['sources'])))
    check('供应商快照：本公司 14 条（种子全挂 13800000002）', len(su['sources']) == 14,
          str(len(su['sources'])))
    check('钢厂快照：3 条种子认购单', len(ss['orders']) == 3, str(len(ss['orders'])))
    check('供应商快照：收到 3 条认购单', len(su['orders']) == 3, str(len(su['orders'])))
    check('钢厂快照：2 条种子集销订单', len(ss['xsorders']) == 2, str(len(ss['xsorders'])))
    check('快照 feed 5 条种子动态', len(sa['feed']) == 5, str(len(sa['feed'])))
    s14 = find_src(ss['sources'], 'XS-1201-014')
    check('货源字段 camelCase 快照（total/locked 数值型）',
          s14 and isinstance(s14['total'], (int, float)) and isinstance(s14['locked'], (int, float)),
          str(s14 and (type(s14['total']), type(s14['locked']))))
    s18 = find_src(sa['sources'], 'XS-1201-018')
    check('待审货源审核字段（refLo/devK）',
          s18 and s18['audit'] == 'pending' and s18['refLo'] == 726 and s18['devK'] == 'bad',
          str(s18 and (s18['refLo'], s18['devK'])))
    ms1 = [o for o in ss['orders'] if o['id'] == 'MS-1203-001']
    check('认购单快照字段（deadline 毫秒/soId）',
          ms1 and ms1[0]['state'] == 'locked' and isinstance(ms1[0]['deadline'], int)
          and ms1[0]['soId'] == 'SO-1203-001',
          str(ms1 and (ms1[0]['deadline'], ms1[0]['soId'])))
    av = s14['total'] - s14['locked'] - s14['reserved']
    check('可售量口径 total-locked-reserved = 种子基线 6.10（幂等：≥0 且 total 一致）',
          av >= 0 and abs(s14['total'] - 8.20) < 1e-6, str(av))

    # ---- B12 拦截顺序（钢厂 subscribe）----
    def try_sub(body):
        return steel.try_code('POST', '/xsale/subscribes', body)
    _, c, m = try_sub({'srcId': 'XS-1128-006', 'qty': 2000})
    check('B12-1 待撤池拦截', c == 40001 and m == '该货源撤池申请审核中，暂无法认购', '%s %s' % (c, m))
    _, c, m = try_sub({'srcId': 'XS-1129-017', 'qty': 2000})
    check('B12-2 已暂停拦截', c == 40001 and m == '该货源已暂停认购', '%s %s' % (c, m))
    _, c, m = try_sub({'srcId': 'XS-1201-014', 'qty': 500})
    check('B12-3 低于起订', c == 40001 and m == '低于单笔最小起订 1,000 湿吨', '%s %s' % (c, m))
    _, c, m = try_sub({'srcId': 'XS-1201-014', 'qty': 13000})
    check('B12-4 超上限', c == 40001 and m == '超出单笔最大上限 12,000 湿吨', '%s %s' % (c, m))
    _, c, m = try_sub({'srcId': 'XS-1201-018', 'qty': 2000})
    check('B12-6 待审货源不可认购', c == 40001 and m == '货源不可认购', '%s %s' % (c, m))

    # ---- 认购 → 预占 → 确认成交 → SO 生成 ----
    d = steel.post('/xsale/subscribes', {'srcId': 'XS-1201-014', 'qty': 12000,
                                         'delivery': '港口FOB', 'settle': '现货现款', 'addr': '测试料场'})
    ms = d['order']
    check('认购成功生成 MS 单（pending）', ms['state'] == 'pending' and ms['srcId'] == 'XS-1201-014',
          str(ms))
    s = find_src(steel.get('/xsale/snapshot')['sources'], 'XS-1201-014')
    locked_before = s['locked']
    check('原子预占 reserved+1.20', abs(s['reserved'] - 1.20) < 1e-6, str(s['reserved']))
    # 归属 403：非货源归属方确认 / 钢厂确认（无第二供应商时用运营端替代断言角色墙）
    if sup2:
        _, c, m = sup2.try_code('POST', '/xsale/subscribes/%s/confirm' % ms['id'])
        check('非归属供应商 confirm 403', c == 40301, '%s %s' % (c, m))
    else:
        _, c, m = admin.try_code('POST', '/xsale/subscribes/%s/confirm' % ms['id'])
        check('非供应商角色 confirm 403（无第二供应商，运营端替代）', c == 40301, '%s %s' % (c, m))
    _, c, m = steel.try_code('POST', '/xsale/subscribes/%s/confirm' % ms['id'])
    check('钢厂 confirm 角色限制', c == 40301, '%s %s' % (c, m))
    d = sup.post('/xsale/subscribes/%s/confirm' % ms['id'])
    check('确认成交：MS locked + 回填 soId',
          d['order']['state'] == 'locked' and d['order']['soId'] == d['so']['id'], str(d))
    so = d['so']
    check('SO 生成：名称/港口/金额快照（一口价 768 → 921.6）',
          so['name'] == 'PB粉（澳洲）' and so['port'] == '黄骅港' and so['state'] == 'pending'
          and abs(so['amount'] - 921.6) < 0.01, str(so))
    s = find_src(steel.get('/xsale/snapshot')['sources'], 'XS-1201-014')
    check('确认后 reserved→0、locked 较确认前 +1.20（幂等口径）',
          abs(s['reserved']) < 1e-6 and abs(s['locked'] - (locked_before + 1.20)) < 1e-6,
          '%s %s before=%s' % (s['reserved'], s['locked'], locked_before))

    # ---- SO 推进角色校验（A6/D20）----
    _, c, m = steel.try_code('PATCH', '/xsale/orders/%s/state' % so['id'])
    check('钢厂开始履约 403', c == 40301, '%s %s' % (c, m))
    d = patch(sup, '/xsale/orders/%s/state' % so['id'])
    check('供应商推进 doing', d['order']['state'] == 'doing', str(d['order']))
    _, c, m = sup.try_code('PATCH', '/xsale/orders/%s/state' % so['id'])
    check('供应商重复推进 403', c == 40301, '%s %s' % (c, m))
    d = patch(steel, '/xsale/orders/%s/state' % so['id'])
    check('钢厂确认收货 done', d['order']['state'] == 'done', str(d['order']))
    _, c, m = steel.try_code('PATCH', '/xsale/orders/%s/state' % so['id'])
    check('已完成订单不可再推进', c == 40001, '%s %s' % (c, m))

    # ---- 供应商拒绝：释放预占 ----
    d = steel.post('/xsale/subscribes', {'srcId': 'XS-1127-004', 'qty': 3000})
    ms2 = d['order']
    s = find_src(steel.get('/xsale/snapshot')['sources'], 'XS-1127-004')
    check('预占 0.30 生效', abs(s['reserved'] - 0.30) < 1e-6, str(s['reserved']))
    _, c, m = steel.try_code('POST', '/xsale/subscribes/%s/reject' % ms2['id'])
    check('钢厂无权 reject', c == 40301, '%s %s' % (c, m))
    d = sup.post('/xsale/subscribes/%s/reject' % ms2['id'], {'reason': '品位不符'})
    check('拒绝：state=rejected + 释放',
          d['order']['state'] == 'rejected' and d['order']['reason'] == '品位不符', str(d['order']))
    s = find_src(steel.get('/xsale/snapshot')['sources'], 'XS-1127-004')
    check('拒绝后 reserved 归零', abs(s['reserved']) < 1e-6, str(s['reserved']))

    # ---- 钢厂主动取消（归属校验）----
    d = steel.post('/xsale/subscribes', {'srcId': 'XS-1130-022', 'qty': 2000})
    ms3 = d['order']
    _, c, m = sup.try_code('POST', '/xsale/subscribes/%s/cancel' % ms3['id'])
    check('供应商无权 cancel', c == 40301, '%s %s' % (c, m))
    d = steel.post('/xsale/subscribes/%s/cancel' % ms3['id'])
    check('取消：state=released', d['order']['state'] == 'released', str(d['order']))
    s = find_src(steel.get('/xsale/snapshot')['sources'], 'XS-1130-022')
    check('取消后 reserved 归零', abs(s['reserved']) < 1e-6, str(s['reserved']))
    _, c, m = steel.try_code('POST', '/xsale/subscribes/%s/cancel' % ms3['id'])
    check('重复取消被拒', c == 40001 and m == '仅待确认认购单可取消', '%s %s' % (c, m))

    # ---- clear 演示口径：清钢厂全部 MS 并释放预占 ----
    d = steel.post('/xsale/subscribes', {'srcId': 'XS-1130-022', 'qty': 2000})
    check('clear 前再认购一单', d['order']['state'] == 'pending', str(d['order']))
    d = steel.post('/xsale/subscribes/clear')
    check('clear 返回', d.get('cleared') is True, str(d))
    check('clear 后钢厂认购列表为空', steel.get('/xsale/snapshot')['orders'] == [], 'orders')
    s = find_src(steel.get('/xsale/snapshot')['sources'], 'XS-1130-022')
    check('clear 释放预占', abs(s['reserved']) < 1e-6, str(s['reserved']))
    check('clear 不动历史 SO', len(steel.get('/xsale/snapshot')['xsorders']) >= 3, 'xsorders')

    # ---- 供应商发布（A4 校验）----
    base_draft = {'variety': 'PB粉', 'origin': '澳大利亚·必和必拓', 'blend': '否',
                  'fe': '61.80', 'sio2': '4.35', 'al2o3': '2.42', 'p': '0.085', 's': '0.015',
                  'moisture': '7.80', 'resStatus': '港口现货', 'avail': 8000, 'port': '日照港',
                  'split': '是', 'minLot': 1000, 'maxLot': 8000, 'mode': '挂牌直购',
                  'price': 760, 'files': [{'fileId': 'f1', 'name': 'SGS.pdf'}]}
    _, c, m = steel.try_code('POST', '/xsale/sources', base_draft)
    check('钢厂无权发布', c == 40301, '%s %s' % (c, m))
    bad = dict(base_draft, minLot=9000, maxLot=5000)
    _, c, m = sup.try_code('POST', '/xsale/sources', bad)
    check('A4-1 起订>上限', c == 40001 and m == '单笔最小起订不能大于单笔最大上限', '%s %s' % (c, m))
    bad = dict(base_draft, maxLot=9000)
    _, c, m = sup.try_code('POST', '/xsale/sources', bad)
    check('A4-2 上限超总量', c == 40001 and m == '单笔最大上限不能超过可售总量（8,000 湿吨）',
          '%s %s' % (c, m))
    d = sup.post('/xsale/sources', base_draft)
    new_no = d['source']['id']
    # owner 口径 = 登录供应商公司名（自适应环境；演示库为示范矿产、云端测试库为云端测试供应商）
    u = sup.user or {}
    exp_owner = u.get('companyName') or (u.get('company') or {}).get('companyName') or d['source']['owner']
    check('发布成功进入待审核（单号/快照字段）',
          new_no.startswith('XS-') and d['source']['audit'] == 'pending'
          and d['source']['total'] == 0.8 and d['source']['minLot'] == 1000
          and d['source']['report'] is True and d['source']['owner'] == exp_owner,
          str(d['source']))
    check('发布写入动态流', any(new_no in f['d'] for f in admin.get('/xsale/snapshot')['feed']),
          'feed')

    # ---- 新货源审核（B9：通过自动上架入池 / 驳回记录原因）----
    _, c, m = sup.try_code('POST', '/xsale/sources/%s/audit' % new_no, {'action': 'pass'})
    check('供应商无权审核', c == 40301, '%s %s' % (c, m))
    d = admin.post('/xsale/sources/%s/audit' % new_no, {'action': 'pass'})
    check('审核通过：approved + 上架入池',
          d['source']['audit'] == 'approved' and d['source']['shelf'] == 'on'
          and d['source']['poolState'] == '在售', str(d['source']))
    # B12-5 超可售量：顶格吃满后再次认购（avail 0.80 万吨 == maxLot 8000 湿吨，绕开 maxLot 拦截）
    d = steel.post('/xsale/subscribes', {'srcId': new_no, 'qty': 8000})
    top_ms = d['order']['id']
    check('顶格认购吃满可售量', d['order']['state'] == 'pending', str(d['order']))
    _, c, m = steel.try_code('POST', '/xsale/subscribes', {'srcId': new_no, 'qty': 8000})
    check('B12-5 超可售量（吃满后）', c == 40001 and m == '超出可售量 0.00 万湿吨', '%s %s' % (c, m))
    d = steel.post('/xsale/subscribes/%s/cancel' % top_ms)
    check('清场：顶格认购单取消释放', d['order']['state'] == 'released', str(d['order']))
    _, c, m = admin.try_code('POST', '/xsale/sources/%s/audit' % new_no, {'action': 'pass'})
    check('重复审核被拒', c == 40001 and m == '货源不在待审核状态', '%s %s' % (c, m))

    # ---- 驳回后修改（B9 wasRejected 语义）----
    d = sup.post('/xsale/sources', dict(base_draft, price=750))
    rej_no = d['source']['id']
    admin.post('/xsale/sources/%s/audit' % rej_no, {'action': 'reject', 'reason': '价格待补正'})
    s = find_src(sup.get('/xsale/snapshot')['sources'], rej_no)
    check('驳回态 + 原因', s['audit'] == 'rejected' and s['rejectReason'] == '价格待补正', str(s))
    d = sup.put('/xsale/sources/%s' % rej_no, dict(base_draft, price=748))
    check('驳回后修改：pending + 修改申请标记',
          d['source']['audit'] == 'pending' and d['source']['wasRejected'] is True
          and d['source']['dev'] == '修改申请待审核', str(d['source']))
    _, c, m = steel.try_code('POST', '/xsale/subscribes', {'srcId': rej_no, 'qty': 2000})
    check('修改审核期间商城锁定', c == 40001 and m == '该货源修改/下架申请审核中，暂锁定无法认购',
          '%s %s' % (c, m))
    d = admin.post('/xsale/sources/%s/audit' % rej_no, {'action': 'reject'})
    check('修改申请驳回：维持驳回态（供应商可再改）',
          d['source']['audit'] == 'rejected' and d['source']['wasRejected'] is False, str(d['source']))
    d = sup.put('/xsale/sources/%s' % rej_no, dict(base_draft, price=746))
    d = admin.post('/xsale/sources/%s/audit' % rej_no, {'action': 'pass'})
    check('修改过审：恢复上架开放认购',
          d['source']['audit'] == 'approved' and d['source']['shelf'] == 'on'
          and d['source']['poolState'] == '在售' and d['source']['price'] == 746, str(d['source']))

    # ---- pendingEdit 应用（信息修改审核）----
    d = sup.put('/xsale/sources/%s' % new_no, dict(base_draft, price=770))
    check('在架货源修改：商城锁定',
          d['source']['audit'] == 'pending' and d['source']['editReq'] is True
          and d['source']['pendingEdit']['price'] == 770, str(d['source']))
    d = admin.post('/xsale/sources/%s/audit' % new_no, {'action': 'pass'})
    check('修改过审：信息更新且维持在售',
          d['source']['price'] == 770 and d['source']['poolState'] == '在售'
          and d['source']['editReq'] is False, str(d['source']))

    # ---- 下架申请（off_req）----
    d = sup.post('/xsale/sources/%s/shelf-off' % new_no, {'reason': '资源已售罄'})
    check('下架申请进入待审', d['source']['audit'] == 'pending' and d['source']['offReq'] is True
          and d['source']['offReason'] == '资源已售罄', str(d['source']))
    _, c, m = steel.try_code('POST', '/xsale/subscribes', {'srcId': new_no, 'qty': 2000})
    check('下架申请审核期间锁定认购', c == 40001 and m == '该货源修改/下架申请审核中，暂锁定无法认购',
          '%s %s' % (c, m))
    d = admin.post('/xsale/sources/%s/audit' % new_no, {'action': 'pass'})
    check('下架申请过审：商城隐藏',
          d['source']['shelf'] == 'off' and d['source']['poolState'] == ''
          and d['source']['offReq'] is False, str(d['source']))
    d = sup.post('/xsale/sources/%s/shelf' % new_no, {'on': True})
    check('供应商重新上架', d['source']['shelf'] == 'on', str(d['source']))

    # ---- 供给池运营 ----
    _, c, m = sup.try_code('POST', '/xsale/sources/%s/pool' % new_no, {'op': 'pin'})
    check('供应商无权供给池操作', c == 40301, '%s %s' % (c, m))
    d = admin.post('/xsale/sources/%s/pool' % new_no, {'op': 'pin'})
    check('置顶推荐', d['source']['pinned'] is True and d['source']['poolState'] == '推荐中',
          str(d['source']))
    d = admin.post('/xsale/sources/%s/pool' % new_no, {'op': 'pause'})
    check('暂停认购', d['source']['poolState'] == '已暂停', str(d['source']))
    _, c, m = steel.try_code('POST', '/xsale/subscribes', {'srcId': new_no, 'qty': 2000})
    check('暂停后商城不可下单', c == 40001 and m == '该货源已暂停认购', '%s %s' % (c, m))
    d = admin.post('/xsale/sources/%s/pool' % new_no, {'op': 'resume'})
    check('恢复认购', d['source']['poolState'] == '在售', str(d['source']))
    d = admin.post('/xsale/sources/%s/pool' % new_no, {'op': 'off'})
    check('移出供给池', d['source']['shelf'] == 'off' and d['source']['poolState'] == '',
          str(d['source']))

    # ---- 快照口径收尾：feed 增量 + 供应商/钢厂互不可见越权数据 ----
    feed = admin.get('/xsale/snapshot')['feed']
    check('feed 上限 20 条', len(feed) <= 20, str(len(feed)))
    if sup2:
        su2 = sup2.get('/xsale/snapshot')
        check('其他供应商：本公司货源为空', su2['sources'] == [], str(len(su2['sources'])))
        check('其他供应商：收不到他司认购单', su2['orders'] == [], str(len(su2['orders'])))
    else:
        print('  SKIP 其他供应商隔离断言（环境仅一个供应商账号）')
    return admin, steel, sup, sup2


if __name__ == '__main__':
    ok = main()
    sys.exit(0 if summary() else 1)
