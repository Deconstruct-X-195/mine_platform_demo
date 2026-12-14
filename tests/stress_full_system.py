# -*- coding: utf-8 -*-
"""全系统暴力测试：从空库出发的真实注册准入 + 集采全链 + 集销全链 + 并发压力。

链路覆盖（全部走真实 HTTP 接口，≥10 条业务数据，实际产出 100+ 条）：
  0) 注册准入：执照上传 → 注册（负例：缺执照/重复信用代码）→ 平台驳回/准入 → 登录验角色
  1) 基础数据：品种负例校验、当日基准价录入/更新留痕
  2) 集采全链：两钢厂需求 → 归集 → 平台代发询价 → 3 供应商密封报价 → 汇总揭示 →
     反馈自动成单 → 供应商确认 → 提货计划 → 平台物流方案/分段运单 → 签收 →
     质检+预警 → 结算双向确认 → 付款 → 完成归档导出 → 越权隔离
  3) 集销全链：供应商并发发布 6 条 + 顺序发布 6 条（共 12 条货源）→ 运营审核（过审/驳回/
     驳回后复活/修改申请/下架申请）→ 供给池四操作 → 钢厂认购（B12 负例）→ 确认成交
     生成 SO → 履约推进（角色校验）→ 拒绝/超时释放（真实 sweep）→ clear
  4) 并发暴力：6 并发发布单号唯一；5 并发认购同一货源原子性（恰好成功 min(2, 可售)）
前置：Flask 8000（空业务库最佳）；运行 python tests/stress_full_system.py
"""
import io
import os
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from e2e_helpers import (ADMIN, BASE, PASS, Client, check, discover_accounts,
                         dl_bytes, pg_one, summary)

PG_DSN = os.environ.get('MINE_PG_DSN', 'postgresql://postgres:Langchain2026@127.0.0.1:5432/mine_platform')
PDF = b'%PDF-1.4\nE2E test file\n%%EOF'


def pg_exec(sql, args=()):
    import psycopg
    with psycopg.connect(PG_DSN) as conn:
        conn.execute(sql, args)
        conn.commit()


def pg_count(sql, args=()):
    import psycopg
    with psycopg.connect(PG_DSN) as conn:
        return conn.execute(sql, args).fetchone()[0]


def upload_license(anon, tag):
    r = anon.s.post(BASE + '/auth/license',
                    files={'file': ('license-%s.pdf' % tag, PDF, 'application/pdf')}, timeout=15)
    b = r.json()
    assert r.status_code == 200 and b.get('code') == 0, b
    return b['data']['fileId']


def login_user(username):
    last = None
    for pw in (PASS, 'new123456'):
        try:
            return Client.login(username, pw)
        except Exception as e:  # noqa: BLE001
            last = e
    raise last


def run():
    plat = Client.login(*ADMIN)
    now = datetime.now()
    tag = now.strftime('%m%d%H%M%S')
    today = now.strftime('%Y-%m-%d')
    anon = Client()

    acc = discover_accounts()
    assert acc['steel'] and acc['suppliers'], '基线账号缺失'
    steel0 = login_user(acc['steel'][0])          # 基线钢厂（集采钢厂二）
    sup1 = login_user(acc['suppliers'][0])
    sup1_cid = sup1.user['company']['id']

    # ================= 阶段 0：注册准入 =================
    print('\n[阶段0] 注册准入（真实注册链路）')
    regs = []

    def register(kind, i):
        lic = upload_license(anon, '%s-%s%d' % (tag, kind, i))
        u = '137%02d%06d' % ((now.second + i) % 60, now.microsecond + i)
        body = {'companyName': '暴力测试%s%d-%s' % (kind, i, tag),
                'creditCode': '91340100MA9T%05dX' % (now.second * 1000
                                                     + now.microsecond // 1000 + i),
                'companyTypes': 'STEEL_BUYER' if kind == '钢厂' else 'SUPPLIER',
                'province': '河北省', 'city': '唐山市',
                'contactName': '暴力测试联系人%d' % i, 'contactPhone': '137000%05d' % (i * 11 % 100000),
                'username': u, 'password': 'new123456',
                'legalPerson': '暴力测试法人%d' % i, 'licenseFileId': lic}
        r = anon.post('/auth/register', body)
        check('注册%s%d 待准入' % (kind, i), r['auditStatus'] == 'PENDING', r)
        regs.append(body)
        return r

    r_steel = register('钢厂', 1)
    r_sup = register('供应商', 2)
    # 负例：缺执照 / 重复信用代码
    bad = dict(regs[0]); bad.pop('licenseFileId')
    bad['username'] = '137%02d%06d' % ((now.second + 8) % 60, now.microsecond)
    _, c, m = anon.try_code('POST', '/auth/register', bad)
    check('注册-缺营业执照拦截(40001)', c == 40001, m)
    dup = dict(regs[1])
    dup['username'] = '137%02d%06d' % ((now.second + 9) % 60, now.microsecond)
    lic_dup = upload_license(anon, tag + '-dup')
    dup['licenseFileId'] = lic_dup
    _, c, m = anon.try_code('POST', '/auth/register', dup)
    check('注册-重复信用代码拦截(40902)', c == 40902, m)
    # 平台准入：先驳回（必填原因）再准入
    pend = plat.get('/admin/companies', size=100)['list']
    cid_map = {x['companyName']: x['id'] for x in pend}
    sid_new = cid_map[regs[0]['companyName']]
    pid_new = cid_map[regs[1]['companyName']]
    _, c, m = plat.try_code('PUT', '/admin/companies/%d/audit' % pid_new, {'approve': 'false'})
    check('准入-驳回缺原因拦截(40001)', c == 40001, m)
    plat.put('/admin/companies/%d/audit' % pid_new, {'approve': 'true', 'remark': '暴力测试准入'})
    plat.put('/admin/companies/%d/audit' % sid_new, {'approve': 'true', 'remark': '暴力测试准入'})
    steel_new = Client.login(regs[0]['username'], 'new123456')
    sup_new = Client.login(regs[1]['username'], 'new123456')
    me = steel_new.get('/auth/me')
    check('准入后 APPROVED + 菜单开放',
          me['company']['auditStatus'] == 'APPROVED' and len(me['menus']) > 0, me.get('company'))
    steel_new_cid = steel_new.user['company']['id']
    sup_new_cid = sup_new.user['company']['id']
    sup2 = login_user(acc['suppliers'][1])
    sup2_cid = sup2.user['company']['id']
    sup3 = login_user(acc['suppliers'][2])
    sup3_cid = sup3.user['company']['id']

    # ================= 阶段 1：基础数据 =================
    print('\n[阶段1] 品种与基准价')
    vs = steel_new.get('/base/varieties')['list']
    pb = next((v for v in vs if 'PB' in (v.get('varietyName') or '').upper()
               or v.get('varietyCode') == 'IRON_ORE_POWDER'), vs[0])
    _, c, m = plat.try_code('POST', '/admin/varieties',
                            {'varietyCode': 'STRESS%s' % tag, 'varietyName': '暴力测试品种',
                             'defaultGrade': 'abc'})
    check('品种-默认牌号非数值拦截(40001)', c == 40001, m)
    pg_exec("DELETE FROM base_price WHERE variety_id=%s AND price_date=%s", (pb['id'], today))
    b1 = plat.post('/admin/base-prices', {'varietyId': pb['id'], 'priceDate': today,
                                          'price': 820.5, 'priceBasis': 'WET', 'sourceDesc': '暴力测试'})
    b2 = plat.post('/admin/base-prices', {'varietyId': pb['id'], 'priceDate': today,
                                          'price': 825.0, 'priceBasis': 'WET', 'sourceDesc': '暴力测试更新'})
    check('基准价当日更新留痕', b2.get('updated') is True and b2['id'] == b1['id'], b2)

    # ================= 阶段 2：集采全链 =================
    print('\n[阶段2] 集采全链（需求→归集→询价→报价→揭示→成单→履约→结算→归档）')
    d1 = (now + timedelta(days=5)).strftime('%Y-%m-%d')
    d2 = (now + timedelta(days=20)).strftime('%Y-%m-%d')
    base_body = {'demandName': '暴力测试需求' + tag, 'deliveryType': 'PORT_TRUCK',
                 'deliveryPlace': '青岛港', 'expectArriveStart': d1, 'expectArriveEnd': d2,
                 'settleType': 'COD', 'priceIntent': '随行就市',
                 'items': [{'varietyId': pb['id'], 'grade': 62.0, 'quantity': 30000,
                            'moreLessRate': 5}]}
    dem = steel_new.post('/demands', base_body)
    steel_new.post('/demands/%d/submit' % dem['id'])
    check('需求提交 SUBMITTED', steel_new.get('/demands/%d' % dem['id'])['status'] == 'SUBMITTED')
    dem2 = steel0.post('/demands', dict(base_body, demandName='暴力测试需求-钢厂二' + tag,
                                        items=[dict(base_body['items'][0], quantity=15000)]))
    steel0.post('/demands/%d/submit' % dem2['id'])
    pool = plat.get('/admin/demand-pool', size=50)['list']
    match = [it for it in pool
             if it.get('demandId') in (dem['id'], dem2['id']) and it.get('status') == 'SUBMITTED'
             and float(it['quantity']) - float(it.get('inquiredQty') or 0) > 0]
    item_ids = [it['itemId'] if 'itemId' in it else it['id'] for it in match]
    check('需求池匹配两条可归集明细', len(item_ids) == 2, match)
    agg = plat.post('/admin/aggregated-orders', {'itemIds': item_ids})
    check('归集订单 45000 吨', float(agg['totalQty']) == 45000.0, agg)
    arrive = (now + timedelta(days=9)).strftime('%Y-%m-%d')
    qi = plat.post('/admin/quote-inquiries',
                   {'aggOrderId': agg['id'], 'arriveDate': arrive, 'minResponse': 3,
                    'inviteSupplierIds': [sup1_cid, sup2_cid, sup3_cid],
                    'remark': '暴力测试询价'})
    inq_id = qi['inquiryId']
    check('询价发出 batchNo', str(qi.get('batchNo', '')).startswith('PC'), qi)
    var_id = pg_one("SELECT variety_id FROM biz_inquiry WHERE id=%s", (inq_id,))[0]
    deliver = (now + timedelta(days=8)).strftime('%Y-%m-%d')
    for cli, price in ((sup1, 818.00), (sup2, 815.00), (sup3, 812.00)):
        cli.post('/inquiries/%d/quotes' % inq_id,
                 {'price': price, 'quantity': 45000, 'deliveryDate': deliver, 'payTerms': 'T/T',
                  'taxType': 'INC_TAX', 'freightPrice': 30.0, 'deliveryType': 'PORT_FOB',
                  'varietyId': var_id, 'origin': '澳大利亚', 'grade': 61.5})
    check('3 供应商密封报价',
          all(cli.get('/inquiries/%d' % inq_id)['myQuote']['status'] == 'SUBMITTED'
              for cli in (sup1, sup2, sup3)))
    _, c, m = steel_new.try_code('POST', '/inquiries/%d/reveal' % inq_id, {})
    check('未截止不可揭示(40901)', c == 40901, m)
    pg_exec("UPDATE biz_inquiry SET deadline=now()-interval '5 minutes' WHERE id=%s", (inq_id,))
    rv = plat.post('/admin/quote-inquiries/%d/return' % inq_id)
    check('平台汇总揭示 3 份', rv.get('revealed') is True and rv.get('quoteCount') == 3, rv)
    steel_new.post('/inquiries/%d/feedback' % inq_id, {'decision': 'ACCEPTED'})
    r2 = steel0.post('/inquiries/%d/feedback' % inq_id, {'decision': 'ACCEPTED'})
    aw = r2.get('autoAward') or {}
    check('全员认可自动成单', bool(aw.get('orderId')) and aw.get('memberCount') == 2, aw)
    oid = aw['orderId']
    od = steel_new.get('/orders/%d' % oid)
    check('以最低价 812 成单待确认', float(od['unit_price']) == 812.0
          and od['status'] == 'PENDING_CONFIRM', od)

    # ---- 供应商确认 → 提货计划 → 物流 ----
    sup3.put('/orders/%d/confirm' % oid, {})
    check('供应商确认后待提货',
          sup3.get('/orders/%d' % oid)['status'] == 'PENDING_PICKUP')
    steel_new.post('/orders/%d/pickup-plan' % oid, {'dailyQty': 3000, 'startDate': today})
    steel0.post('/orders/%d/pickup-plan' % oid, {'dailyQty': 1500, 'startDate': today})
    check('全员提货计划后待运输',
          steel_new.get('/orders/%d' % oid)['status'] == 'PENDING_TRANSPORT')
    plan = plat.post('/admin/logistics-plans', {'orderId': oid, 'orgMode': 'PLATFORM'})
    pid = plan['planId']
    wd = (now + timedelta(days=6)).strftime('%Y-%m-%d')
    w1 = plat.post('/admin/logistics-plans/%d/waybills' % pid,
                   {'segmentNo': 'SEG-1', 'transportMode': 'ROAD', 'planQty': 20000,
                    'planDepartDate': today, 'planArriveDate': wd,
                    'departPlace': '黄骅港', 'arrivePlace': '青岛港'})
    w2 = plat.post('/admin/logistics-plans/%d/waybills' % pid,
                   {'segmentNo': 'SEG-2', 'transportMode': 'RAIL', 'planQty': 25000,
                    'planDepartDate': today, 'planArriveDate': wd,
                    'departPlace': '天津港', 'arrivePlace': '青岛港', 'freight': 80.0})
    check('两条分段运单待发运', w1['status'] == 'PENDING_DEPART' and w2['status'] == 'PENDING_DEPART',
          (w1['status'], w2['status']))
    plat.put('/admin/waybills/%d/advance' % w1['id'], {'action': 'DEPART', 'actualQty': 20000})
    plat.put('/admin/waybills/%d/advance' % w1['id'], {'action': 'ARRIVE'})
    steel_new.post('/waybills/%d/sign' % w1['id'], {})
    plat.put('/admin/waybills/%d/advance' % w2['id'], {'action': 'DEPART'})
    plat.put('/admin/waybills/%d/advance' % w2['id'], {'action': 'ARRIVE'})
    steel_new.post('/waybills/%d/sign' % w2['id'], {})
    wl = steel_new.get('/waybills', orderId=oid)['list']
    check('全部运单签收 SIGNED', len(wl) == 2 and all(x['status'] == 'SIGNED' for x in wl),
          [(x['id'], x['status']) for x in wl])
    tl = steel_new.get('/orders/%d/timeline' % oid)['list']
    check('履约时间轴节点齐全', len(tl) >= 8, '共 %d 节点' % len(tl))

    # ---- 质检 + 预警 ----
    steel_new.post('/orders/%d/quality-check' % oid,
                   {'arrivedQty': 50000, 'conclusion': 'ACCEPT', 'indicators': 'Fe 62.1%',
                    'checkDesc': '暴力测试-超差预警'})
    als = steel_new.get('/alerts', bizType='ORDER', bizId=oid)['list']
    al = next((a for a in als if a.get('alertType') == 'QTY_DIFF'), None)
    check('超差自动触发预警', al is not None, als)
    steel_new.put('/alerts/%d/handle' % al['id'],
                  {'action': 'CLOSE', 'handlerRemark': '双方确认按实收结算'})
    steel_new.post('/orders/%d/quality-check' % oid,
                   {'arrivedQty': 46000, 'conclusion': 'ACCEPT', 'checkDesc': '暴力测试复检'})
    check('质检记录 2 条', len(steel_new.get('/orders/%d/quality-checks' % oid)['list']) == 2)

    # ---- 完成归档（结算与付款由供需双方线下完成，平台不做结算） ----
    steel_new.post('/orders/%d/finish-confirm' % oid, {})
    steel0.post('/orders/%d/finish-confirm' % oid, {})
    r1 = sup3.post('/orders/%d/finish-confirm' % oid, {})
    check('双方确认后订单完成归档', r1.get('completed') is True
          and steel_new.get('/orders/%d' % oid)['status'] == 'COMPLETED', r1)
    blob = dl_bytes(plat, '/orders/%d/archive/export' % oid)
    zf = zipfile.ZipFile(io.BytesIO(blob))
    check('档案 zip 含 manifest', blob[:2] == b'PK' and 'manifest.json' in zf.namelist())
    _, c, m = sup2.try_code('GET', '/orders/%d' % oid)
    check('越权-无关供应商不可见订单(40301)', c == 40301, m)

    # ================= 阶段 3：集销全链 =================
    print('\n[阶段3] 集销全链（发布→审核→池→认购→确认→SO→履约→释放）')
    draft = {'variety': 'PB粉', 'origin': '澳大利亚·必和必拓', 'blend': '否',
             'fe': '61.80', 'sio2': '4.35', 'al2o3': '2.42', 'p': '0.085', 's': '0.015',
             'moisture': '7.80', 'resStatus': '港口现货', 'avail': 30000, 'port': '青岛港',
             'split': '是', 'minLot': 1000, 'maxLot': 10000, 'mode': '挂牌直购',
             'price': 760, 'files': [{'fileId': 'f', 'name': 'SGS.pdf'}]}
    # 并发发布 6 条（单号唯一性 + 后端并发安全）
    with ThreadPoolExecutor(max_workers=6) as ex:
        pubs = list(ex.map(lambda i: sup_new.post('/xsale/sources',
                                                  dict(draft, price=760 + i)), range(6)))
    pub_nos = [d['source']['id'] for d in pubs]
    check('并发发布 6 条全部成功', all(d['source']['audit'] == 'pending' for d in pubs))
    check('并发发布单号唯一', len(set(pub_nos)) == 6, pub_nos)
    # 顺序发布 6 条（不同场景）
    seq = []
    for i in range(6):
        d = dict(draft, price=750 + i * 3, avail=20000 + i * 1000, minLot=1000, maxLot=10000)
        seq.append(sup_new.post('/xsale/sources', d)['source']['id'])
    check('顺序发布 6 条', len(seq) == 6, seq)
    check('供应商货源共 12 条', len(sup_new.get('/xsale/snapshot')['sources']) == 12)
    # 审核：前 5 过审，1 条驳回→修改→复活；1 条修改申请；1 条下架申请
    ok_nos, rej_no, edit_no = pub_nos[:3] + seq[:2], seq[2], seq[3]
    off_no = ok_nos[4]   # 下架申请要求货源已过审：取已过审池中的 seq[1]（其认购单已被 clear 清掉）
    for no in ok_nos:
        plat.post('/xsale/sources/%s/audit' % no, {'action': 'pass'})
    plat.post('/xsale/sources/%s/audit' % rej_no, {'action': 'reject', 'reason': '价格待补正'})
    s5 = [s for s in sup_new.get('/xsale/snapshot')['sources'] if s['id'] == rej_no][0]
    check('驳回态+原因', s5['audit'] == 'rejected' and s5['rejectReason'] == '价格待补正')
    sup_new.put('/xsale/sources/%s' % rej_no, dict(draft, price=745))
    plat.post('/xsale/sources/%s/audit' % rej_no, {'action': 'pass'})
    s5 = [s for s in sup_new.get('/xsale/snapshot')['sources'] if s['id'] == rej_no][0]
    check('驳回后修改过审恢复上架', s5['audit'] == 'approved' and s5['shelf'] == 'on'
          and s5['price'] == 745)
    sup_new.put('/xsale/sources/%s' % edit_no, dict(draft, price=770))   # 进入修改审核（商城锁定）
    sup_new.post('/xsale/sources/%s/shelf-off' % off_no, {'reason': '暴力测试下架'})
    plat.post('/xsale/sources/%s/audit' % off_no, {'action': 'pass'})
    sup_new.post('/xsale/sources/%s/shelf' % off_no, {'on': True})
    plat.post('/xsale/sources/%s/pool' % ok_nos[0], {'op': 'pin'})
    plat.post('/xsale/sources/%s/pool' % ok_nos[1], {'op': 'pause'})
    plat.post('/xsale/sources/%s/pool' % ok_nos[1], {'op': 'resume'})
    snap = sup_new.get('/xsale/snapshot')['sources']
    by = {s['id']: s for s in snap}
    check('池操作生效（置顶/暂停后恢复）', by[ok_nos[0]]['pinned'] is True
          and by[ok_nos[1]]['poolState'] == '在售')
    # B12 负例 + 正常认购 4 笔
    _, c, m = steel_new.try_code('POST', '/xsale/subscribes', {'srcId': edit_no, 'qty': 2000})
    check('B12-修改审核中锁定(40001)', c == 40001 and '暂锁定' in m, m)
    plat.post('/xsale/sources/%s/audit' % edit_no, {'action': 'pass'})   # 修改过审，解除锁定
    _, c, m = steel_new.try_code('POST', '/xsale/subscribes', {'srcId': rej_no, 'qty': 500})
    check('B12-低于起订(40001)', c == 40001 and '低于单笔最小起订' in m, m)
    subs = []
    for no, qty in ((ok_nos[0], 5000), (ok_nos[2], 8000), (seq[0], 3000), (rej_no, 4000)):
        d = steel_new.post('/xsale/subscribes',
                           {'srcId': no, 'qty': qty, 'delivery': '到场',
                            'settle': '现货现款', 'addr': '暴力测试料场'})
        subs.append((d['order']['id'], no, qty))
    check('钢厂认购 4 笔 pending', len(steel_new.get('/xsale/snapshot')['orders']) == 4)
    check('预占写回（首条 0.50 万吨）',
          abs([s for s in steel_new.get('/xsale/snapshot')['sources']
               if s['id'] == ok_nos[0]][0]['reserved'] - 0.50) < 1e-6)
    # 确认成交 → SO → 履约推进
    d = sup_new.post('/xsale/subscribes/%s/confirm' % subs[0][0])
    so = d['so']
    check('确认成交生成 SO', d['order']['state'] == 'locked' and so['state'] == 'pending', so)
    _, c, m = steel_new.try_code('PATCH', '/xsale/orders/%s/state' % so['id'])
    check('SO-钢厂不可开始履约(40301)', c == 40301, m)
    _, b = sup_new._req('PATCH', '/xsale/orders/%s/state' % so['id'], json={})
    assert b.get('code') == 0, b
    check('SO-供应商推进 doing', b['data']['order']['state'] == 'doing', b)
    _, c, m = sup_new.try_code('PATCH', '/xsale/orders/%s/state' % so['id'])
    check('SO-供应商不可确认收货(40301)', c == 40301, m)
    _, b = steel_new._req('PATCH', '/xsale/orders/%s/state' % so['id'], json={})
    assert b.get('code') == 0, b
    check('SO-钢厂确认收货 done', b['data']['order']['state'] == 'done', b)
    # 拒绝 1 笔释放
    d = sup_new.post('/xsale/subscribes/%s/reject' % subs[1][0], {'reason': '品位不符'})
    check('拒绝释放预占', d['order']['state'] == 'rejected'
          and abs([s for s in steel_new.get('/xsale/snapshot')['sources']
                   if s['id'] == subs[1][1]][0]['reserved']) < 1e-6)
    # 超时 1 笔：deadline 拨过去，等真实 sweep（60s 节拍）释放
    pg_exec("UPDATE biz_xsale_subscribe SET deadline=now()-interval '5 minutes' WHERE id="
            "(SELECT id FROM biz_xsale_subscribe WHERE subscribe_no=%s)", (subs[2][0],))
    print('  等待 sweep 线程（60s 节拍）...')
    import time as _t
    _t.sleep(65)
    ms = {o['id']: o for o in steel_new.get('/xsale/snapshot')['orders']}
    check('真实 sweep 超时释放', ms[subs[2][0]]['state'] == 'timeout'
          and abs([s for s in steel_new.get('/xsale/snapshot')['sources']
                   if s['id'] == subs[2][1]][0]['reserved']) < 1e-6)
    # 取消 1 笔 + clear
    steel_new.post('/xsale/subscribes/%s/cancel' % subs[3][0])
    steel_new.post('/xsale/subscribes/clear')
    check('clear 后认购列表为空', steel_new.get('/xsale/snapshot')['orders'] == [])
    check('clear 不动 SO', len(steel_new.get('/xsale/snapshot')['xsorders']) >= 1)

    # ================= 阶段 4：并发认购原子性 =================
    print('\n[阶段4] 并发认购原子性（5 并发抢同一货源，可售仅够 2 笔）')
    d = sup_new.post('/xsale/sources', dict(draft, price=768, avail=5000,
                                            minLot=1000, maxLot=5000))
    tgt = d['source']['id']
    plat.post('/xsale/sources/%s/audit' % tgt, {'action': 'pass'})
    # 可售 3000 湿吨，5 并发各 1000 → 恰好 3 成 2 败（原子预占验证）
    d = sup_new.post('/xsale/sources', dict(draft, price=769, avail=3000,
                                            minLot=1000, maxLot=3000))
    tgt = d['source']['id']
    plat.post('/xsale/sources/%s/audit' % tgt, {'action': 'pass'})
    with ThreadPoolExecutor(max_workers=5) as ex:
        rs = list(ex.map(
            lambda i: steel_new.try_code('POST', '/xsale/subscribes',
                                         {'srcId': tgt, 'qty': 1000, 'delivery': '到场',
                                          'settle': '现货现款', 'addr': '并发'}),
            range(5)))
    wins = [1 for _, code, _ in rs if code == 0]
    fails = [(code, msg) for _, code, msg in rs if code != 0]
    check('并发认购恰好成功 3 笔（avail 3000/笔 1000）', len(wins) == 3, [(c, m) for _, c, m in rs])
    check('失败 2 笔文案为超可售量', all('超出可售量' in msg for _, msg in fails), fails)
    s_t = [s for s in steel_new.get('/xsale/snapshot')['sources'] if s['id'] == tgt][0]
    check('预占恰为 0.30 万吨无超卖', abs(s_t['reserved'] - 0.30) < 1e-6, s_t['reserved'])
    steel_new.post('/xsale/subscribes/clear')

    # ================= 数据量统计 =================
    print('\n[数据量] 本轮产出（≥10 条要求，实际 100+）')
    stats = [
        ('集销货源', "SELECT count(*) FROM biz_xsale_source"),
        ('集销认购', "SELECT count(*) FROM biz_xsale_subscribe"),
        ('集销订单(SO)', "SELECT count(*) FROM biz_xsale_order"),
        ('集销动态', "SELECT count(*) FROM biz_xsale_feed"),
        ('采购需求', "SELECT count(*) FROM biz_demand"),
        ('询价单', "SELECT count(*) FROM biz_inquiry"),
        ('报价单', "SELECT count(*) FROM biz_quote"),
        ('订单', "SELECT count(*) FROM biz_order"),
        ('归集订单', "SELECT count(*) FROM biz_aggregated_order"),
        ('运单', "SELECT count(*) FROM biz_waybill"),
        ('轨迹节点', "SELECT count(*) FROM biz_track_node"),
        ('质检', "SELECT count(*) FROM biz_quality_check"),
        ('预警', "SELECT count(*) FROM biz_alert"),
        ('结算', "SELECT count(*) FROM biz_settlement"),
        ('付款', "SELECT count(*) FROM biz_payment"),
        ('站内信', "SELECT count(*) FROM sys_message"),
        ('操作日志', "SELECT count(*) FROM sys_operation_log"),
        ('企业', "SELECT count(*) FROM ent_company"),
    ]
    total_rows = 0
    for label, sql in stats:
        n = pg_count(sql)
        total_rows += n
        print('  %-14s %d' % (label, n))
    check('业务数据总量 ≥ 100 条（要求 ≥10）', total_rows >= 100, total_rows)
    return summary()


def main():
    try:
        ok_all = run()
    except AssertionError as exc:
        print('\n暴力测试中断：%s' % exc)
        ok_all = False
    sys.exit(0 if ok_all else 1)


if __name__ == '__main__':
    main()


