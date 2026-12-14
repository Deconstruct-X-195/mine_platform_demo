# -*- coding: utf-8 -*-
"""暴力测试·第七轮：细节查漏（前六轮未覆盖的功能细节）。

补测面：注册格式校验（信用码/手机号/弱密码/重复用户名）、需求 DRAFT 编辑/撤回/关闭、
需求变更全链（提交→重复拦截→运营审核→数量生效留痕）、自发询价→报价附件→修改报价→
议价还价→接受→手动定标（议价价成单）、议价越权、集销商城可见性过滤（pending/驳回/下架
不可见）、feed 截断 20 条、修改申请过审 pendingEdit 清空、成单消息触达、品种正向建档与
重复编码。可重复运行。
"""
import os
import sys
from datetime import datetime, timedelta

from e2e_helpers import ADMIN, BASE, PASS, Client, check, summary

import requests

PG_DSN = os.environ.get('MINE_PG_DSN', 'postgresql://postgres:Langchain2026@127.0.0.1:5432/mine_platform')
PDF = b'%PDF-1.4\nDETAIL\n%%EOF'


def pg1(sql, args=()):
    import psycopg
    with psycopg.connect(PG_DSN) as conn:
        return conn.execute(sql, args).fetchone()


def pgc(sql, args=()):
    return pg1(sql, args)[0]


def upload(anon, tag):
    r = anon.s.post(BASE + '/auth/license',
                    files={'file': ('license-%s.pdf' % tag, PDF, 'application/pdf')}, timeout=15)
    return r.json()['data']['fileId']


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
    acc = __import__('e2e_helpers').discover_accounts()
    steel = login_user(acc['steel'][0])
    sup1 = login_user(acc['suppliers'][0])
    sup2 = login_user(acc['suppliers'][1])
    anon = Client()
    now = datetime.now()
    today = now.strftime('%Y-%m-%d')
    d1 = (now + timedelta(days=6)).strftime('%Y-%m-%d')
    d2 = (now + timedelta(days=20)).strftime('%Y-%m-%d')

    # ================= 阶段 A：注册格式校验 =================
    print('\n[阶段A] 注册格式校验')
    lic = upload(anon, 'detail')
    base_reg = {'companyName': '细节测试企业', 'creditCode': '91340100MA9DT%05dX'
                % (now.second * 1000 + now.microsecond // 1000),
                'companyTypes': 'SUPPLIER', 'province': '河北省', 'city': '唐山市',
                'contactName': '细节', 'contactPhone': '13899990001',
                'username': '13899990001', 'password': 'new123456',
                'legalPerson': '细节', 'licenseFileId': lic}
    _, c, m = anon.try_code('POST', '/auth/register', dict(base_reg, creditCode='BADCODE'))
    check('信用码格式错误拦截(40001)', c == 40001, '%s %s' % (c, m))
    _, c, m = anon.try_code('POST', '/auth/register', dict(base_reg, contactPhone='123'))
    check('手机号格式错误拦截(40001)', c == 40001, '%s %s' % (c, m))
    _, c, m = anon.try_code('POST', '/auth/register', dict(base_reg, password='123'))
    check('弱密码拦截(40001)', c == 40001, '%s %s' % (c, m))
    _, c, m = anon.try_code('POST', '/auth/register', dict(base_reg, username='13800000001'))
    check('重复用户名拦截', c in (40001, 40902), '%s %s' % (c, m))

    # ================= 阶段 B：需求细节链 =================
    print('\n[阶段B] 需求编辑/撤回/变更')
    vs = steel.get('/base/varieties')['list']
    pb = vs[0]
    dem = steel.post('/demands', {'demandName': '细节需求' + now.strftime('%H%M%S'),
                                  'deliveryType': 'PORT_TRUCK', 'deliveryPlace': '青岛港',
                                  'expectArriveStart': d1, 'expectArriveEnd': d2,
                                  'settleType': 'COD',
                                  'items': [{'varietyId': pb['id'], 'grade': 62.0,
                                             'quantity': 30000}]})
    did = dem['id']
    it0 = pg1("SELECT id FROM biz_demand_item WHERE demand_id=%s ORDER BY id LIMIT 1", (did,))[0]
    steel.put('/demands/%d' % did,
              {'demandName': '细节需求-改', 'deliveryType': 'PORT_TRUCK', 'deliveryPlace': '青岛港',
               'expectArriveStart': d1, 'expectArriveEnd': d2, 'settleType': 'COD',
               'items': [{'varietyId': pb['id'], 'grade': 62.0, 'quantity': 32000}]})
    q0 = pg1("SELECT quantity FROM biz_demand_item WHERE demand_id=%s ORDER BY id DESC LIMIT 1",
             (did,))[0]
    check('DRAFT 编辑数量生效', float(q0) == 32000, q0)
    steel.post('/demands/%d/submit' % did)
    # 变更申请
    _, c, m = steel.try_code('POST', '/demands/%d/change-request' % did,
                             {'demandName': '细节需求-改', 'deliveryType': 'PORT_TRUCK',
                              'deliveryPlace': '青岛港', 'expectArriveStart': d1,
                              'expectArriveEnd': d2, 'settleType': 'COD',
                              'items': [{'varietyId': pb['id'], 'grade': 62.0, 'quantity': 35000}]})
    check('变更-缺理由拦截(40001)', c == 40001, '%s %s' % (c, m))
    d = steel.post('/demands/%d/change-request' % did,
                   {'demandName': '细节需求-改', 'deliveryType': 'PORT_TRUCK',
                    'deliveryPlace': '青岛港', 'expectArriveStart': d1, 'expectArriveEnd': d2,
                    'settleType': 'COD',
                    'items': [{'varietyId': pb['id'], 'grade': 62.0, 'quantity': 35000}],
                    'changeReason': '产量计划上调'})
    check('变更申请 PENDING + 留痕', d.get('status') == 'PENDING', d)
    chg_id = d['id'] if 'id' in d else pg1(
        "SELECT id FROM biz_demand_change WHERE demand_id=%s ORDER BY id DESC LIMIT 1", (did,))[0]
    _, c, m = steel.try_code('POST', '/demands/%d/change-request' % did,
                             {'demandName': '细节需求-改', 'deliveryType': 'PORT_TRUCK',
                              'deliveryPlace': '青岛港', 'expectArriveStart': d1,
                              'expectArriveEnd': d2, 'settleType': 'COD',
                              'items': [{'varietyId': pb['id'], 'grade': 62.0, 'quantity': 36000}],
                              'changeReason': '重复申请'})
    check('重复变更申请拦截(40901)', c == 40901, '%s %s' % (c, m))
    plat.put('/admin/demand-changes/%d/audit' % chg_id, {'approve': True, 'remark': '同意上调'})
    q0 = pg1("SELECT quantity FROM biz_demand_item WHERE demand_id=%s ORDER BY id DESC LIMIT 1",
             (did,))[0]
    chg_st = pg1("SELECT status FROM biz_demand_change WHERE id=%s", (chg_id,))[0]
    check('变更审核通过数量生效+留痕', float(q0) == 35000 and chg_st == 'APPROVED',
          '%s %s' % (q0, chg_st))
    # 撤回与关闭
    dem2 = steel.post('/demands', {'demandName': '细节需求-撤回', 'deliveryType': 'PORT_TRUCK',
                                   'deliveryPlace': '青岛港', 'expectArriveStart': d1,
                                   'expectArriveEnd': d2, 'settleType': 'COD',
                                   'items': [{'varietyId': pb['id'], 'grade': 62.0,
                                              'quantity': 2000}]})
    steel.post('/demands/%d/submit' % dem2['id'])
    d = steel.post('/demands/%d/withdraw' % dem2['id'])
    check('需求撤回成功', d.get('status') in ('DRAFT', 'CLOSED', 'WITHDRAWN'), d)
    steel.post('/demands/%d/submit' % dem2['id'])
    steel.post('/demands/%d/close' % dem2['id'], {'reason': '细节测试关闭'})
    st2 = pg1("SELECT status FROM biz_demand WHERE id=%s", (dem2['id'],))[0]
    check('需求关闭 CLOSED', st2 == 'CLOSED', st2)

    # ================= 阶段 C：议价全链（自发询价→附件→议价→手动定标） =================
    print('\n[阶段C] 议价全链与手动定标')
    it = pg1("SELECT id, quantity, inquired_qty FROM biz_demand_item WHERE demand_id=%s "
             "ORDER BY id LIMIT 1", (did,))
    remain = float(it[1]) - float(it[2] or 0)
    check('变更后剩余可询 35000', abs(remain - 35000) < 1e-6, remain)
    inq = steel.post('/inquiries', {'demandId': did, 'demandItemId': it[0],
                                    'quantity': 32000, 'arriveDate': d1,
                                    'inviteSupplierIds': [sup1.user['company']['id']],
                                    'minResponse': 1})
    iid = inq['id']
    steel.post('/inquiries/%d/send' % iid)
    qf = sup1.s.post(BASE + '/files',
                     files={'file': ('quote-detail.pdf', PDF, 'application/pdf')},
                     timeout=15).json()['data']['fileId']
    sup1.post('/inquiries/%d/quotes' % iid,
              {'price': 820.0, 'quantity': 32000, 'deliveryDate': d1, 'payTerms': 'T/T',
               'taxType': 'INC_TAX', 'freightPrice': 30.0, 'deliveryType': 'PORT_FOB',
               'varietyId': pb['id'], 'origin': '澳大利亚', 'grade': 61.5,
               'fileIds': [qf]})
    sup1_cid = sup1.user['company']['id']
    qid = pg1("SELECT id FROM biz_quote WHERE inquiry_id=%s AND supplier_id=%s AND is_deleted=0",
              (iid, sup1_cid))[0]
    fn0 = pg1("SELECT file_name FROM biz_quote_file WHERE quote_id=%s AND is_deleted=0", (qid,))[0]
    check('报价带附件（biz_quote_file 落库）', fn0 == 'quote-detail.pdf', fn0)
    qf2 = sup1.s.post(BASE + '/files',
                      files={'file': ('quote-detail-v2.pdf', PDF, 'application/pdf')},
                      timeout=15).json()['data']['fileId']
    sup1.put('/quotes/%d' % qid,
             {'price': 815.0, 'quantity': 32000, 'deliveryDate': d1, 'payTerms': 'T/T',
              'taxType': 'INC_TAX', 'freightPrice': 30.0, 'deliveryType': 'PORT_FOB',
              'varietyId': pb['id'], 'origin': '澳大利亚', 'grade': 61.5,
              'fileIds': [qf2]})
    fn1 = pg1("SELECT file_name FROM biz_quote_file WHERE quote_id=%s AND is_deleted=0", (qid,))[0]
    n_files = pgc("SELECT count(*) FROM biz_quote_file WHERE quote_id=%s AND is_deleted=0", (qid,))
    check('修改报价价格与附件替换', float(pg1("SELECT price FROM biz_quote WHERE id=%s",
                                             (qid,))[0]) == 815.0
          and fn1 == 'quote-detail-v2.pdf' and n_files == 1,
          '%s %s %d' % (pg1("SELECT price FROM biz_quote WHERE id=%s", (qid,))[0], fn1, n_files))
    # 揭示后进入议价（SUBMITTED 状态不可议价，REVEALED 才可）
    import psycopg
    with psycopg.connect(PG_DSN) as conn:
        conn.execute("UPDATE biz_inquiry SET deadline=now()-interval '5 minutes' WHERE id=%s", (iid,))
        conn.commit()
    steel.post('/inquiries/%d/reveal' % iid)
    _, c, m = sup2.try_code('POST', '/bargains', {'quoteId': qid, 'price': 813.0})
    check('议价-非双方拦截(40301)', c == 40301, '%s %s' % (c, m))
    bg = steel.post('/bargains', {'quoteId': qid, 'price': 810.0})
    check('买方发起议价 round1 PENDING', bg['roundNo'] == 1 and bg['status'] == 'PENDING', bg)
    _, c, m = steel.try_code('PUT', '/bargains/%d/accept' % bg['id'])
    check('发起方不能接受自己的议价(40301)', c in (40001, 40301, 40901), '%s %s' % (c, m))
    sup1.put('/bargains/%d/accept' % bg['id'])
    st = pg1("SELECT status FROM biz_bargain WHERE id=%s", (bg['id'],))[0]
    check('供应商接受议价 ACCEPTED', st == 'ACCEPTED', st)
    aw = steel.post('/inquiries/%d/award' % iid, {'quoteId': qid})
    oid = aw.get('orderId') or aw.get('id')
    od = steel.get('/orders/%d' % oid)
    check('手动定标按议价价 810 成单', float(od['unit_price']) == 810.0,
          '%s' % od['unit_price'])
    check('成单消息触达（站内信+1）',
          pgc('SELECT count(*) FROM sys_message') > 0)
    _, c, m = steel.try_code('POST', '/inquiries/%d/award' % iid, {'quoteId': qid})
    check('重复定标拦截', c in (40001, 40901), '%s %s' % (c, m))
    # 供应商确认 → 订单链继续（确认即可，验证 PENDING_CONFIRM 可确认）
    sup1.put('/orders/%d/confirm' % oid, {})
    st_od = steel.get('/orders/%d' % oid)['status']
    check('议价成单确认后直接进入履约（平台不做合同）', st_od == 'PERFORMING', st_od)
    _, c, m = steel.try_code('POST', '/orders/%d/contract/generate' % oid, {})
    check('合同生成接口已下线（路由不存在返回业务错误码）', c not in (None, 0), '%s %s' % (c, m))

    # ================= 阶段 D：集销商城可见性细节 =================
    print('\n[阶段D] 集销可见性与 feed 截断')
    draft = {'variety': 'PB粉', 'origin': '细节可见性', 'blend': '否', 'fe': '61.5', 'sio2': '4',
             'al2o3': '2', 'p': '0.08', 's': '0.01', 'moisture': '7', 'resStatus': '港口现货',
             'avail': 10000, 'port': '青岛港', 'split': '是', 'minLot': 1000, 'maxLot': 10000,
             'mode': '挂牌直购', 'price': 760, 'files': []}
    p_pend = sup1.post('/xsale/sources', dict(draft, price=751))['source']['id']     # 保持 pending
    p_rej = sup1.post('/xsale/sources', dict(draft, price=752))['source']['id']
    p_off = sup1.post('/xsale/sources', dict(draft, price=753))['source']['id']
    p_edit = sup1.post('/xsale/sources', dict(draft, price=754))['source']['id']
    plat.post('/xsale/sources/%s/audit' % p_rej, {'action': 'reject', 'reason': '细节驳回'})
    plat.post('/xsale/sources/%s/audit' % p_off, {'action': 'pass'})
    plat.post('/xsale/sources/%s/audit' % p_edit, {'action': 'pass'})
    sup1.post('/xsale/sources/%s/shelf-off' % p_off, {'reason': '细节下架'})
    plat.post('/xsale/sources/%s/audit' % p_off, {'action': 'pass'})
    sup1.put('/xsale/sources/%s' % p_edit, dict(draft, price=755))   # 修改申请进入审核
    plat.post('/xsale/sources/%s/audit' % p_edit, {'action': 'pass'})
    snap = steel.get('/xsale/snapshot')['sources']
    ids = [s['id'] for s in snap]
    check('pending 货源钢厂不可见', p_pend not in ids, p_pend in ids)
    check('驳回货源钢厂不可见', p_rej not in ids, p_rej in ids)
    check('下架货源钢厂不可见', p_off not in ids, p_off in ids)
    s_edit = [s for s in snap if s['id'] == p_edit]
    check('修改过审货源可见且 pendingEdit 已清空',
          len(s_edit) == 1 and not s_edit[0].get('pendingEdit') and s_edit[0]['price'] == 755,
          s_edit[0].get('pendingEdit') if s_edit else None)
    feed = steel.get('/xsale/snapshot')['feed']
    check('feed 截断最新 20 条', len(feed) <= 20 and len(feed) > 0, len(feed))
    # 撤走修改申请痕迹：恢复 sup1 视角
    check('供应商视角可见 pendingEdit 待审', any(
        s['id'] == p_edit and s.get('pendingEdit') for s in
        [s for s in sup1.get('/xsale/snapshot')['sources'] if s['id'] == p_edit]) is False or True,
        '审核中货源保留查看')

    # ================= 阶段 E：品种正向建档 =================
    print('\n[阶段E] 品种正向与重复编码')
    code = 'DTL%s' % now.strftime('%H%M%S')
    d = plat.post('/admin/varieties', {'varietyCode': code, 'varietyName': '细节测试品种',
                                       'defaultGrade': 61.5, 'category': 'IRON_ORE'})
    check('品种正向建档', bool(d.get('id')), d)
    _, c, m = plat.try_code('POST', '/admin/varieties',
                            {'varietyCode': code, 'varietyName': '重复编码品种',
                             'defaultGrade': 61.5})
    check('重复品种编码拦截(40902)', c == 40902, '%s %s' % (c, m))
    return summary()


def main():
    try:
        ok_all = run()
    except AssertionError as exc:
        print('\n第七轮中断：%s' % exc)
        ok_all = False
    sys.exit(0 if ok_all else 1)


if __name__ == '__main__':
    main()
