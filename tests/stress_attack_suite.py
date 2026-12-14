# -*- coding: utf-8 -*-
"""暴力测试·攻击套件：鉴权/幂等重复操作/边界值/跨钢厂并发/状态机违规。

与 stress_full_system.py 互补：后者验证「正常流程走得通」，本套件验证「异常路径打不穿」。
复用库中既有数据（COMPLETED 订单、revealed 询价、已过审货源等），可重复运行（自适应取最新数据）。
发现项口径：HTTP 500 / 数据被破坏 = 真缺陷；业务拦截码但文案与预期不同 = 记录行为。
"""
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from e2e_helpers import ADMIN, BASE, PASS, Client, check, summary

import requests

PG_DSN = os.environ.get('MINE_PG_DSN', 'postgresql://postgres:Langchain2026@127.0.0.1:5432/mine_platform')
PDF = b'%PDF-1.4\nATTACK\n%%EOF'


def pg1(sql, args=()):
    import psycopg
    with psycopg.connect(PG_DSN) as conn:
        return conn.execute(sql, args).fetchone()


def pgc(sql, args=()):
    return pg1(sql, args)[0]


def login_user(username):
    last = None
    for pw in (PASS, 'new123456'):
        try:
            return Client.login(username, pw)
        except Exception as e:  # noqa: BLE001
            last = e
    raise last


def latest_by_role():
    """取最近一轮暴力测试注册的钢厂/供应商账号（无则回退基线）。"""
    def find(types):
        r = pg1("""SELECT u.username FROM sys_user u
            JOIN ent_company c ON c.id=u.company_id
            WHERE c.company_types LIKE %s AND u.is_deleted=0
            ORDER BY u.id DESC LIMIT 1""", ('%' + types + '%',))
        return r[0] if r else None

    return find('STEEL'), find('SUPPLIER')


def run():
    plat = Client.login(*ADMIN)
    acc = __import__('e2e_helpers').discover_accounts()
    steel = login_user(acc['steel'][0])
    sup1 = login_user(acc['suppliers'][0])
    sup2 = login_user(acc['suppliers'][1])
    anon = Client()
    now = datetime.now()

    # 最近一轮注册的暴力测试企业账号
    u_stress_steel, u_stress_sup = latest_by_role()
    steel_new = login_user(u_stress_steel) if (u_stress_steel and u_stress_steel not in acc['steel']) else steel
    sup_new = login_user(u_stress_sup) if (u_stress_sup and u_stress_sup not in acc['suppliers']) else sup1

    # ================= 阶段 A：鉴权与越权 =================
    print('\n[阶段A] 鉴权与越权')
    r = requests.get(BASE + '/xsale/snapshot', timeout=10)
    check('无 token 访问业务接口被拒', r.status_code in (401, 403), r.status_code)
    r = requests.get(BASE + '/xsale/snapshot', timeout=10,
                     headers={'Authorization': 'Bearer fake.token.attacker'})
    check('伪造 token 被拒', r.status_code in (401, 403), r.status_code)
    _, c, m = steel.try_code('GET', '/admin/companies?size=10')
    check('钢厂调平台企业列表 403', c in (40100, 40301), '%s %s' % (c, m))
    _, c, m = sup1.try_code('POST', '/admin/quote-inquiries', {'aggOrderId': 1, 'arriveDate': '2026-01-01',
                                                               'minResponse': 1, 'inviteSupplierIds': [1]})
    check('供应商代发询价 403', c in (40100, 40301), '%s %s' % (c, m))
    other_demand = pg1("SELECT id, company_id FROM biz_demand WHERE is_deleted=0 ORDER BY id DESC LIMIT 1")
    steel_cid = pg1("SELECT company_id FROM sys_user WHERE username=%s", (acc['steel'][0],))[0]
    if other_demand and other_demand[1] != steel_cid:
        _, c, m = steel.try_code('GET', '/demands/%d' % other_demand[0])
        check('越权-他司需求不可见(40301/40401)', c in (40301, 40401), '%s %s' % (c, m))
    _, c, m = sup1.try_code('PATCH', '/xsale/orders/SO-0000-000/state')
    check('越权-供应商推进不存在SO(40401)', c == 40401, '%s %s' % (c, m))

    # ================= 阶段 B：幂等与重复操作 =================
    print('\n[阶段B] 幂等与重复操作')
    inq = pg1("""SELECT id FROM biz_inquiry WHERE is_deleted=0 AND status='REVEALED'
        ORDER BY id DESC LIMIT 1""")
    if inq:
        _, c, m = plat.try_code('POST', '/admin/quote-inquiries/%d/return' % inq[0])
        check('重复揭示被拒(40001)', c == 40001, '%s %s' % (c, m))
        var_id = pg1("SELECT variety_id FROM biz_inquiry WHERE id=%s", (inq[0],))[0]
        before = pgc("SELECT count(*) FROM biz_quote WHERE inquiry_id=%s", (inq[0],))
        _, c, m = sup1.try_code('POST', '/inquiries/%d/quotes' % inq[0],
                                {'price': 800.0, 'quantity': 1000, 'deliveryDate': '2027-01-01',
                                 'payTerms': 'T/T', 'taxType': 'INC_TAX', 'freightPrice': 0,
                                 'deliveryType': 'PORT_FOB', 'varietyId': var_id,
                                 'origin': 'x', 'grade': 61.5})
        after = pgc("SELECT count(*) FROM biz_quote WHERE inquiry_id=%s AND company_id=%s",
                    (inq['id'], sup1.user['company']['id']))
        check('已揭示询价不可再报价（报价数不增）', c != 0 or after == before,
              'resp=%s before=%s after=%s' % (c, before, after))
    od = pg1("SELECT id FROM biz_order WHERE is_deleted=0 AND status='COMPLETED' ORDER BY id DESC LIMIT 1")
    if od:
        _, c, m = sup1.try_code('PUT', '/orders/%d/confirm' % od[0])
        check('重复确认已完成订单被拒', c in (40001, 40301), '%s %s' % (c, m))
        _, c, m = steel.try_code('POST', '/orders/%d/finish-confirm' % od[0])
        check('已完成订单重复完结确认被拒', c in (40001, 40901), '%s %s' % (c, m))
    ms_l = pg1("""SELECT subscribe_no FROM biz_xsale_subscribe
        WHERE state='locked' AND is_deleted=0 ORDER BY id DESC LIMIT 1""")
    if ms_l:
        _, c, m = sup1.try_code('POST', '/xsale/subscribes/%s/confirm' % ms_l[0])
        so_n = pgc("SELECT count(*) FROM biz_xsale_order WHERE subscribe_no=%s AND is_deleted=0",
                   (ms_l[0],))
        check('重复/越权确认已锁定认购被拒且不产生双SO',
              c in (40001, 40301) and so_n <= 1, '%s %s so=%d' % (c, m, so_n))
    src_pending = pg1("""SELECT source_no FROM biz_xsale_source
        WHERE audit='approved' AND is_deleted=0 ORDER BY id DESC LIMIT 1""")
    if src_pending:
        _, c, m = plat.try_code('POST', '/xsale/sources/%s/audit' % src_pending[0], {'action': 'pass'})
        check('重复审核已过审货源被拒(40001)', c == 40001, '%s %s' % (c, m))

    # ================= 阶段 C：边界值 =================
    print('\n[阶段C] 边界值攻击')
    vs = steel.get('/base/varieties')['list']
    pb = vs[0]
    _, c, m = steel.try_code('POST', '/demands',
                             {'demandName': '攻击-零量', 'deliveryType': 'PORT_TRUCK',
                              'deliveryPlace': '青岛港', 'expectArriveStart': '2026-12-20',
                              'expectArriveEnd': '2027-01-10', 'settleType': 'COD',
                              'items': [{'varietyId': pb['id'], 'grade': 61.5, 'quantity': 0}]})
    check('需求-零数量拦截(40001)', c == 40001, '%s %s' % (c, m))
    _, c, m = steel.try_code('POST', '/demands',
                             {'demandName': '攻击-负量', 'deliveryType': 'PORT_TRUCK',
                              'deliveryPlace': '青岛港', 'expectArriveStart': '2026-12-20',
                              'expectArriveEnd': '2027-01-10', 'settleType': 'COD',
                              'items': [{'varietyId': pb['id'], 'grade': 61.5, 'quantity': -500}]})
    check('需求-负数量拦截(40001)', c == 40001, '%s %s' % (c, m))
    _, c, m = plat.try_code('POST', '/admin/aggregated-orders', {'itemIds': []})
    check('归集-空明细拦截(40001)', c == 40001, '%s %s' % (c, m))
    _, c, m = plat.try_code('POST', '/admin/aggregated-orders', {'itemIds': [999999999]})
    check('归集-不存在明细拦截', c in (40001, 40401), '%s %s' % (c, m))
    draft = {'variety': 'PB粉', 'origin': '攻击', 'blend': '否', 'fe': '61.5', 'sio2': '4',
             'al2o3': '2', 'p': '0.08', 's': '0.01', 'moisture': '7', 'resStatus': '港口现货',
             'avail': 10000, 'port': '青岛港', 'split': '是', 'minLot': 1000, 'maxLot': 10000,
             'mode': '挂牌直购', 'price': 760, 'files': []}
    _, c, m = sup_new.try_code('POST', '/xsale/sources', dict(draft, minLot=0))
    # _norm_lot 对 ≤0 兜底为默认 1000（纠偏而非拦截）——本质断言：库内不会出现非法起订
    zero_lot = pgc("SELECT count(*) FROM biz_xsale_source WHERE min_lot < 1 AND is_deleted=0")
    check('集销-库内不存在起订<1 的货源', zero_lot == 0, 'count=%d' % zero_lot)
    _, c, m = sup_new.try_code('POST', '/xsale/sources', dict(draft, price=-1))
    check('集销-负价格拦截(40001)', c == 40001, '%s %s' % (c, m))
    _, c, m = sup_new.try_code('POST', '/xsale/sources', dict(draft, avail=-100))
    check('集销-负可售量拦截(40001)', c == 40001, '%s %s' % (c, m))
    _, c, m = anon.try_code('POST', '/auth/register',
                            {'companyName': '攻' * 300, 'creditCode': '91340100MA9T%05dX'
                             % (now.second * 1000 + now.microsecond // 1000),
                             'companyTypes': 'SUPPLIER', 'province': '河北省', 'city': '唐山市',
                             'contactName': '超长', 'contactPhone': '13800099999',
                             'username': '13800099999', 'password': 'new123456',
                             'legalPerson': '超长', 'licenseFileId': 'x'})
    check('注册-超长企业名不产生 500', c != 500, '%s %s' % (c, m))

    # ================= 阶段 D：并发竞态升级 =================
    print('\n[阶段D] 并发竞态升级（跨钢厂/双审核/批量发布）')
    d = sup_new.post('/xsale/sources', dict(draft, price=771, avail=4000,
                                            minLot=1000, maxLot=4000))
    tgt = d['source']['id']
    plat.post('/xsale/sources/%s/audit' % tgt, {'action': 'pass'})
    # 跨钢厂并发：钢厂A×3 + 钢厂B×3，各 1000，可售 4000 → 恰好 4 成 2 败
    def buy(cli):
        return cli.try_code('POST', '/xsale/subscribes',
                            {'srcId': tgt, 'qty': 1000, 'delivery': '到场',
                             'settle': '现货现款', 'addr': '跨厂并发'})
    jobs = [(steel, i) for i in range(3)] + [(steel_new if steel_new is not steel else Client.login(u_stress_steel, 'new123456'), i) for i in range(3)]
    with ThreadPoolExecutor(max_workers=6) as ex:
        rs = list(ex.map(lambda x: buy(x[0]), jobs))
    wins = [1 for _, code, _ in rs if code == 0]
    check('跨钢厂并发恰好 4 成 2 败（avail 4000）', len(wins) == 4, [(c, m) for _, c, m in rs])
    s_t = [s for s in steel.get('/xsale/snapshot')['sources'] if s['id'] == tgt][0]
    check('跨厂并发预占恰 0.40 万吨', abs(s_t['reserved'] - 0.40) < 1e-6, s_t['reserved'])
    steel.post('/xsale/subscribes/clear')
    if steel_new is not steel:
        steel_new.post('/xsale/subscribes/clear')
    # 并发双审核同一货源：恰好一次生效、不产生双写
    d = sup_new.post('/xsale/sources', dict(draft, price=772))
    tgt2 = d['source']['id']
    with ThreadPoolExecutor(max_workers=2) as ex:
        rs = list(ex.map(lambda _: plat.try_code('POST', '/xsale/sources/%s/audit' % tgt2,
                                                 {'action': 'pass'}), range(2)))
    feed_audits = pgc("""SELECT count(*) FROM biz_xsale_feed
        WHERE content LIKE %s AND (content LIKE '%%通过审核%%' OR content LIKE '%%审核驳回%%')""",
        ('%' + tgt2 + '%',))
    s2 = [s for s in plat.get('/xsale/snapshot')['sources'] if s['id'] == tgt2][0]
    check('并发双审核不产生双过审（审核类 feed 仅 1 条）',
          s2['audit'] == 'approved' and feed_audits <= 1,
          'audit=%s feed_audits=%d' % (s2['audit'], feed_audits))
    # 20 并发发布单号唯一
    with ThreadPoolExecutor(max_workers=10) as ex:
        pubs = list(ex.map(lambda i: sup_new.post('/xsale/sources',
                                                  dict(draft, price=780 + i)), range(20)))
    nos = [d['source']['id'] for d in pubs]
    check('20 并发发布全部成功且单号唯一',
          all(d['source']['audit'] == 'pending' for d in pubs) and len(set(nos)) == 20)
    # 并发报价同一询价（3 家同时）
    inq2 = pg1("SELECT id FROM biz_inquiry WHERE is_deleted=0 AND status IN ('SENT','QUOTING') "
               "ORDER BY id DESC LIMIT 1")
    if inq2:
        var_id = pg1("SELECT variety_id FROM biz_inquiry WHERE id=%s", (inq2[0],))[0]
        def quote(cli):
            return cli.try_code('POST', '/inquiries/%d/quotes' % inq2[0],
                                {'price': 810.0, 'quantity': 1000, 'deliveryDate': '2027-01-01',
                                 'payTerms': 'T/T', 'taxType': 'INC_TAX', 'freightPrice': 0,
                                 'deliveryType': 'PORT_FOB', 'varietyId': var_id,
                                 'origin': '并发', 'grade': 61.5})
        with ThreadPoolExecutor(max_workers=3) as ex:
            rs = list(ex.map(lambda x: quote(x[0]), [(sup1, 0), (sup2, 0), (sup_new, 0)]))
        check('并发报价无 500（按邀请/状态拦截或正常受理）',
              all(code in (0, 40001, 40301, 40901) for _, code, _ in rs),
              [(c, m) for _, c, m in rs])

    # ================= 阶段 E：状态机违规 =================
    print('\n[阶段E] 状态机违规攻击')
    od2 = pg1("SELECT id FROM biz_order WHERE is_deleted=0 ORDER BY id DESC LIMIT 1")
    if od2:
        _, c, m = steel.try_code('POST', '/orders/%d/quality-check' % od2[0],
                                 {'arrivedQty': 100, 'conclusion': 'ACCEPT'})
        check('非履约完成态不可质检', c in (40001, 40901), '%s %s' % (c, m))
        wb = pg1("SELECT id FROM biz_waybill WHERE is_deleted=0 AND status='SIGNED' "
                 "ORDER BY id DESC LIMIT 1")
        if wb:
            _, c, m = steel.try_code('POST', '/waybills/%d/sign' % wb[0])
            check('重复签收运单被拒', c in (40001, 40901), '%s %s' % (c, m))
        dem3 = pg1("SELECT id FROM biz_demand WHERE is_deleted=0 AND status='SUBMITTED' "
                   "ORDER BY id DESC LIMIT 1")
        if dem3:
            _, c, m = steel.try_code('POST', '/demands/%d/submit' % dem3[0])
            check('重复提交需求被拒', c in (40001, 40901), '%s %s' % (c, m))
        agg_item = pg1("SELECT demand_item_id FROM biz_aggregated_order_item WHERE is_deleted=0 "
                       "ORDER BY id DESC LIMIT 1")
        if agg_item:
            _, c, m = plat.try_code('POST', '/admin/aggregated-orders', {'itemIds': [agg_item[0]]})
            check('重复归集已归集明细拦截', c in (40001, 40901, 40902), '%s %s' % (c, m))

    # 汇总
    print('\n[库完整性行数] ')
    for label, sql in [('货源', "SELECT count(*) FROM biz_xsale_source"),
                       ('报价', "SELECT count(*) FROM biz_quote"),
                       ('订单', "SELECT count(*) FROM biz_order")]:
        print('  %-8s %d' % (label, pgc(sql)))
    return summary()


def main():
    try:
        ok_all = run()
    except AssertionError as exc:
        print('\n攻击套件中断：%s' % exc)
        ok_all = False
    sys.exit(0 if ok_all else 1)


if __name__ == '__main__':
    main()
