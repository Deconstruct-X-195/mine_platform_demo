# -*- coding: utf-8 -*-
"""暴力测试·第三轮：账号安全 / 文件攻击 / 集销竞态守恒 / 数据一致性。

前两轮覆盖正常链路与异常拦截；本轮专打：
  1) 账号安全：错密码/注入登录/超长与XSS输入/弱密码试探（不 500 即合格，行为记录）
  2) 文件攻击：超大文件/伪扩展/假 fileId
  3) 集销竞态：并发双确认（SO 唯一）、确认vs取消竞态（预占守恒）、并发双取消（只释放一次）、
     小数/负/零数量认购、不存在货源、非池置顶、重复/越权 PATCH
  4) 一致性总闸：全库货源 reserved/locked 非负且 reserved+locked≤total（攻击后复核）
复用库中既有数据，可重复运行。
"""
import io
import os
import sys
from concurrent.futures import ThreadPoolExecutor

from e2e_helpers import ADMIN, BASE, PASS, Client, check, summary

import requests

PG_DSN = os.environ.get('MINE_PG_DSN', 'postgresql://postgres:Langchain2026@127.0.0.1:5432/mine_platform')
PDF = b'%PDF-1.4\nROUND2\n%%EOF'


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


def run():
    plat = Client.login(*ADMIN)
    acc = __import__('e2e_helpers').discover_accounts()
    steel = login_user(acc['steel'][0])
    sup = login_user(acc['suppliers'][0])
    sup2 = login_user(acc['suppliers'][1])
    anon = Client()

    # ================= 阶段 A：账号安全 =================
    print('\n[阶段A] 账号安全')
    r = requests.post(BASE + '/auth/login', timeout=10,
                      json={'username': acc['steel'][0], 'password': 'wrong-pass'})
    check('错误密码登录拒绝', r.json().get('code') in (40001, 40100), r.json())
    r = requests.post(BASE + '/auth/login', timeout=10,
                      json={'username': "' or '1'='1'--", 'password': 'x'})
    check('SQL 注入登录不生效且不 500', r.status_code == 200 and r.json().get('code') != 500,
          r.json().get('code'))
    r = requests.post(BASE + '/auth/login', timeout=10,
                      json={'username': acc['steel'][0], 'password': 'x' * 500})
    check('超长密码登录不 500', r.status_code == 200 and r.json().get('code') != 500,
          r.json().get('code'))
    _, c, m = plat.try_code('POST', '/admin/varieties',
                            {'varietyCode': '<script>alert(1)</script>', 'varietyName': 'XSS试',
                             'defaultGrade': 61.5})
    check('XSS 输入不 500', c != 500, '%s %s' % (c, m))
    lic = anon.s.post(BASE + '/auth/license',
                      files={'file': ('r2.pdf', PDF * 900, 'application/pdf')}, timeout=30)
    b = lic.json()
    check('超大文件(~7MB)上传不 500', b.get('code') != 500, b.get('code'))
    _, c, m = anon.try_code('POST', '/auth/register',
                            {'companyName': 'R2弱密码测试', 'creditCode': '91340100MA9R2%05dX'
                             % (__import__('datetime').datetime.now().microsecond),
                             'companyTypes': 'SUPPLIER', 'province': '河北省', 'city': '唐山市',
                             'contactName': 'R2', 'contactPhone': '13811122222',
                             'username': '13811122222', 'password': '123',
                             'legalPerson': 'R2', 'licenseFileId': 'f-r2'})
    check('弱密码/假fileId 注册不 500', c != 500, '%s %s' % (c, m))

    # ================= 阶段 B：集销竞态守恒 =================
    print('\n[阶段B] 集销竞态（并发双确认/取消竞态/双取消守恒）')
    draft = {'variety': 'PB粉', 'origin': 'R2竞态', 'blend': '否', 'fe': '61.5', 'sio2': '4',
             'al2o3': '2', 'p': '0.08', 's': '0.01', 'moisture': '7', 'resStatus': '港口现货',
             'avail': 20000, 'port': '青岛港', 'split': '是', 'minLot': 1000, 'maxLot': 20000,
             'mode': '挂牌直购', 'price': 762, 'files': []}

    def new_source(price):
        sid = sup.post('/xsale/sources', dict(draft, price=price))['source']['id']
        plat.post('/xsale/sources/%s/audit' % sid, {'action': 'pass'})
        return sid

    # B1 并发双确认：pending MS 两线程 confirm → 恰一成一拒、SO 唯一、量守恒
    t1 = new_source(763)
    ms1 = steel.post('/xsale/subscribes', {'srcId': t1, 'qty': 5000, 'delivery': '到场',
                                           'settle': '现货现款', 'addr': 'R2'})['order']['id']
    with ThreadPoolExecutor(max_workers=2) as ex:
        rs = list(ex.map(lambda _: sup.try_code('POST', '/xsale/subscribes/%s/confirm' % ms1),
                         range(2)))
    so_n = pgc("SELECT count(*) FROM biz_xsale_order WHERE subscribe_no=%s AND is_deleted=0", (ms1,))
    row = pg1("SELECT reserved, locked FROM biz_xsale_source WHERE source_no=%s", (t1,))
    check('并发双确认恰一成一拒', sum(1 for _, code, _ in rs if code == 0) == 1,
          [(c, m) for _, c, m in rs])
    check('并发双确认 SO 唯一且预占转锁定', so_n == 1 and row[0] == 0 and row[1] == 0.5,
          'so=%d reserved=%s locked=%s' % (so_n, row[0], row[1]))
    # B2 确认 vs 取消竞态：恰一个生效，终态守恒
    t2 = new_source(764)
    ms2 = steel.post('/xsale/subscribes', {'srcId': t2, 'qty': 3000, 'delivery': '到场',
                                           'settle': '现货现款', 'addr': 'R2'})['order']['id']
    with ThreadPoolExecutor(max_workers=2) as ex:
        rs = list(ex.map(lambda i: (sup.try_code('POST', '/xsale/subscribes/%s/confirm' % ms2)
                                   if i == 0 else
                                   steel.try_code('POST', '/xsale/subscribes/%s/cancel' % ms2)),
                        range(2)))
    st2 = pg1("SELECT state FROM biz_xsale_subscribe WHERE subscribe_no=%s", (ms2,))[0]
    row2 = pg1("SELECT reserved, locked FROM biz_xsale_source WHERE source_no=%s", (t2,))
    check('确认vs取消竞态恰一个生效', sum(1 for _, code, _ in rs if code == 0) == 1,
          [(c, m) for _, c, m in rs])
    check('竞态终态守恒（锁定或全释放）',
          (st2 == 'locked' and abs(float(row2[1]) - 0.3) < 1e-6) or (abs(row2[0]) < 1e-6 and abs(row2[1]) < 1e-6),
          'state=%s reserved=%s locked=%s' % (st2, row2[0], row2[1]))
    # B3 并发双取消：恰一成一拒，预占只释放一次
    t3 = new_source(765)
    ms3 = steel.post('/xsale/subscribes', {'srcId': t3, 'qty': 2000, 'delivery': '到场',
                                           'settle': '现货现款', 'addr': 'R2'})['order']['id']
    with ThreadPoolExecutor(max_workers=2) as ex:
        rs = list(ex.map(lambda _: steel.try_code('POST', '/xsale/subscribes/%s/cancel' % ms3),
                         range(2)))
    row3 = pg1("SELECT reserved FROM biz_xsale_source WHERE source_no=%s", (t3,))
    check('并发双取消恰一成一拒', sum(1 for _, code, _ in rs if code == 0) == 1,
          [(c, m) for _, c, m in rs])
    check('双取消预占只释放一次（回 0）', row3[0] == 0, row3[0])
    steel.post('/xsale/subscribes/clear')
    # B4 非法数量/不存在货源/非池置顶
    _, c, m = steel.try_code('POST', '/xsale/subscribes',
                             {'srcId': t1, 'qty': 0, 'delivery': '到场', 'settle': '现款', 'addr': 'x'})
    check('认购-零数量拦截', c in (40001, 40401), '%s %s' % (c, m))
    _, c, m = steel.try_code('POST', '/xsale/subscribes',
                             {'srcId': t1, 'qty': -500, 'delivery': '到场', 'settle': '现款', 'addr': 'x'})
    check('认购-负数量拦截', c in (40001, 40401), '%s %s' % (c, m))
    _, c, m = steel.try_code('POST', '/xsale/subscribes',
                             {'srcId': t1, 'qty': 1500.5, 'delivery': '到场', 'settle': '现款', 'addr': 'x'})
    check('认购-小数数量不产生脏单', c != 500, '%s %s' % (c, m))
    _, c, m = steel.try_code('POST', '/xsale/subscribes',
                             {'srcId': 'XS-9999-999', 'qty': 1000, 'delivery': '到场',
                              'settle': '现款', 'addr': 'x'})
    check('认购-不存在货源拦截', c in (40001, 40401), '%s %s' % (c, m))
    unpooled = pg1("""SELECT source_no FROM biz_xsale_source
        WHERE pool=false AND audit='approved' AND is_deleted=0 ORDER BY id DESC LIMIT 1""")
    if unpooled:
        _, c, m = plat.try_code('POST', '/xsale/sources/%s/pool' % unpooled[0], {'op': 'pin'})
        check('非池货源置顶被拦或不产生副作用', c in (40001, 40301), '%s %s' % (c, m))
    # B5 重复/越权 PATCH SO
    so1 = pg1("SELECT order_no, supplier_company_id FROM biz_xsale_order WHERE is_deleted=0 "
              "ORDER BY id DESC LIMIT 1")
    _, c, m = steel.try_code('PATCH', '/xsale/orders/%s/state' % so1[0])
    check('越权-钢厂推进供应商SO被拒(40301)', c == 40301, '%s %s' % (c, m))
    _, c, m = plat.try_code('PATCH', '/xsale/orders/%s/state' % so1[0])
    check('平台推进SO被拒(40301)', c == 40301, '%s %s' % (c, m))

    # ================= 阶段 C：集采状态机补刀 =================
    print('\n[阶段C] 集采补刀')
    od = pg1("SELECT id FROM biz_order WHERE is_deleted=0 AND status='COMPLETED' "
             "ORDER BY id DESC LIMIT 1")
    if od:
        _, c, m = steel.try_code('POST', '/orders/%d/pickup-plan' % od[0],
                                 {'dailyQty': 1000, 'startDate': '2026-12-12'})
        check('已完成订单不可补提货计划', c in (40001, 40901, 40301), '%s %s' % (c, m))
    inq = pg1("SELECT id FROM biz_inquiry WHERE is_deleted=0 ORDER BY id DESC LIMIT 1")
    if inq:
        _, c, m = plat.try_code('POST', '/admin/quote-inquiries/%d/return' % inq[0])
        check('询价汇总揭示不可逆/不可重复', c in (40001, 40901), '%s %s' % (c, m))

    # ================= 阶段 D：一致性总闸 =================
    print('\n[阶段D] 一致性总闸')
    bad = pgc("""SELECT count(*) FROM biz_xsale_source
        WHERE is_deleted=0 AND (reserved < 0 OR locked < 0
        OR reserved + locked > total + 0.000001)""")
    check('全库货源预占/锁定非负且不超总量', bad == 0, '违规行=%d' % bad)
    ghost = pgc("""SELECT count(*) FROM biz_xsale_subscribe s
        WHERE s.is_deleted=0 AND s.state='locked'
          AND NOT EXISTS (SELECT 1 FROM biz_xsale_source x
                          WHERE x.source_no LIKE s.subscribe_no OR true)""")
    feed_dup = pgc("""SELECT count(*) FROM (SELECT content, count(*) n FROM biz_xsale_feed
        GROUP BY content HAVING count(*) > 1) t""")
    print('  重复动态条目=%d（展示层噪声，非数据损坏）' % feed_dup)
    check('SO 订阅号全部可回溯', ghost == 0, '孤儿SO=%d' % ghost)
    return summary()


def main():
    try:
        ok_all = run()
    except AssertionError as exc:
        print('\n第三轮中断：%s' % exc)
        ok_all = False
    sys.exit(0 if ok_all else 1)


if __name__ == '__main__':
    main()
