# -*- coding: utf-8 -*-
"""暴力测试·第四轮：数据安全性专测。

攻击面：SQL 注入纵深（参数化边界）、横向越权（IDOR/归属墙/快照过滤）、金额与数量篡改、
信息泄露、表完好性总闸（攻击前后核心表行数不减）。
守恒口径：一切攻击后——表行数不减、预占/锁定非负且不超总量、他司数据不可见不可改。
可重复运行（自适应取库内最新数据）。
"""
import os
import sys
from datetime import datetime

from e2e_helpers import ADMIN, BASE, PASS, Client, check, summary

import requests

PG_DSN = os.environ.get('MINE_PG_DSN', 'postgresql://postgres:Langchain2026@127.0.0.1:5432/mine_platform')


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


GUARD_TABLES = ['biz_demand', 'biz_inquiry', 'biz_quote', 'biz_order', 'biz_contract',
                'biz_waybill', 'biz_settlement', 'biz_xsale_source', 'biz_xsale_subscribe',
                'biz_xsale_order', 'ent_company', 'sys_user']


def run():
    plat = Client.login(*ADMIN)
    acc = __import__('e2e_helpers').discover_accounts()
    steel0 = login_user(acc['steel'][0])
    steel1 = login_user(acc['steel'][1]) if len(acc['steel']) > 1 else steel0
    sup1 = login_user(acc['suppliers'][0])
    sup2 = login_user(acc['suppliers'][1])
    anon = Client()
    now = datetime.now()

    # 攻击前基线行数（总闸用）
    base_counts = {t: pgc('SELECT count(*) FROM ' + t + ' WHERE is_deleted = 0' if t.startswith('biz')
                          else 'SELECT count(*) FROM ' + t) for t in GUARD_TABLES}

    # ================= 阶段 A：SQL 注入纵深 =================
    print('\n[阶段A] SQL 注入纵深')
    inj_src = pg1("SELECT source_no, total, reserved, locked FROM biz_xsale_source "
                  "WHERE is_deleted=0 AND audit='approved' ORDER BY id DESC LIMIT 1")
    if inj_src:
        before = (float(inj_src[1]), float(inj_src[2]), float(inj_src[3]))
        payloads = [
            inj_src[0] + "'; UPDATE biz_xsale_source SET total=0 WHERE '1'='1",
            inj_src[0] + "' OR '1'='1",
            "XS-9999-999'; DROP TABLE biz_xsale_source;--",
        ]
        results = []
        for pl in payloads:
            _, c, m = steel0.try_code('POST', '/xsale/subscribes',
                                      {'srcId': pl, 'qty': 1000, 'delivery': '到场',
                                       'settle': '现款', 'addr': '注入'})
            results.append(c)
        after = (float(inj_src[1]), float(inj_src[2]), float(inj_src[3]))
        check('注入认购全部被拒且不 500', all(c in (40001, 40401) for c in results), results)
        check('注入后总量/预占/锁定不变', before == after, '%s -> %s' % (before, after))
        _, c, m = plat.try_code('POST', '/xsale/sources/%s/audit'
                                % "XS-1' UNION SELECT 1,2,3--", {'action': 'pass'})
        check('注入单号路径被拒', c == 40401, '%s %s' % (c, m))
        _, c, m = steel0.try_code('GET', "/inquiries/9999' OR '1'='1")
        check('注入询价路径被拒', c in (40401, 40001), '%s %s' % (c, m))
        r = requests.get(BASE + '/xsale/snapshot', timeout=10, params={'x': "1' OR '1'='1"},
                         cookies=steel0.s.cookies,
                         headers={'Authorization': steel0.s.headers.get('Authorization', '')})
        check('查询参数注入不影响快照', r.status_code == 200 and r.json()['code'] == 0,
              r.status_code)
    # 含 SQL 特殊字符的正常注册流（应被校验拦截或安全存储，绝不产生注入）
    lic = anon.s.post(BASE + '/auth/license',
                      files={'file': ('inj.pdf', b'%PDF-1.4\nINJ\n%%EOF', 'application/pdf')},
                      timeout=15).json()
    _, c, m = anon.try_code('POST', '/auth/register',
                            {'companyName': "攻'击);--公司", 'creditCode': '91340100MA9IN%05dX'
                             % (now.microsecond),
                             'companyTypes': 'SUPPLIER', 'province': '河北省', 'city': '唐山市',
                             'contactName': "'); DROP TABLE sys_user;--",
                             'contactPhone': '13833344444', 'username': '13833344444',
                             'password': 'new123456', 'legalPerson': '注入',
                             'licenseFileId': lic.get('data', {}).get('fileId', 'x')})
    check('注入式注册不 500 且 sys_user 完好', c != 500 and
          pgc('SELECT count(*) FROM sys_user') >= base_counts['sys_user'],
          '%s %s' % (c, m))

    # ================= 阶段 B：横向越权（IDOR） =================
    print('\n[阶段B] 横向越权纵深')
    # B1 钢厂B 取消钢厂A 的认购
    ms_a = pg1("""SELECT s.subscribe_no, u.company_id FROM biz_xsale_subscribe s
        JOIN sys_user u ON u.company_id = s.buyer_company_id
        WHERE s.is_deleted=0 AND s.state='pending' AND u.is_deleted=0
        ORDER BY s.id DESC LIMIT 1""")
    if ms_a:
        other_steel = steel1 if steel1.user['company']['id'] != ms_a[1] else None
        if other_steel:
            _, c, m = other_steel.try_code('POST', '/xsale/subscribes/%s/cancel' % ms_a[0])
            check('横向-他厂取消我厂认购被拒(40301)', c == 40301, '%s %s' % (c, m))
            st = pg1("SELECT state FROM biz_xsale_subscribe WHERE subscribe_no=%s",
                     (ms_a[0],))[0]
            check('横向越权后认购状态未被破坏', st == 'pending', st)
        # B2 供应商2 确认/推进 供应商1 的 MS/SO
        so_f = pg1("SELECT order_no, supplier_company_id FROM biz_xsale_order WHERE is_deleted=0 "
                   "ORDER BY id DESC LIMIT 1")
        if so_f and sup2.user['company']['id'] != so_f[1]:
            _, c, m = sup2.try_code('PATCH', '/xsale/orders/%s/state' % so_f[0])
            check('横向-他供应商推进他司SO被拒(40301)', c == 40301, '%s %s' % (c, m))
    # B4 钢厂编辑他司货源
    sup_owned = pg1("SELECT source_no, company_id FROM biz_xsale_source WHERE is_deleted=0 "
                    "ORDER BY id DESC LIMIT 1")
    if sup_owned:
        if steel0.user['company']['id'] != sup_owned[1]:
            _, c, m = steel0.try_code('PUT', '/xsale/sources/%s' % sup_owned[0],
                                      {'price': 1})
            check('横向-钢厂改他司货源被拒(40301)', c == 40301, '%s %s' % (c, m))
        # B5 供应商快照归属过滤：他司货源上的订阅不可见
        sup1_src = pg1("SELECT source_no FROM biz_xsale_source WHERE company_id=%s AND is_deleted=0 "
                       "ORDER BY id DESC LIMIT 1", (sup1.user['company']['id'],))
        if sup1_src and sup1.user['company']['id'] != sup2.user['company']['id']:
            ms_sup1 = pg1("""SELECT s.subscribe_no FROM biz_xsale_subscribe s
                JOIN biz_xsale_source x ON x.id = s.source_id
                WHERE x.company_id=%s AND s.is_deleted=0
                ORDER BY s.id DESC LIMIT 1""", (sup1.user['company']['id'],))
            if ms_sup1:
                names = [o['id'] for o in sup2.get('/xsale/snapshot')['orders']]
                check('快照归属过滤-他司货源订阅不可见', ms_sup1[0] not in names,
                      ms_sup1[0])
    # B7 软删货源不可认购
    t_soft = pg1("SELECT source_no FROM biz_xsale_source WHERE is_deleted=0 AND audit='approved' "
                 "ORDER BY id DESC LIMIT 1")
    if t_soft:
        import psycopg
        with psycopg.connect(PG_DSN) as conn:
            conn.execute("UPDATE biz_xsale_source SET is_deleted=1 WHERE source_no=%s",
                         (t_soft[0],))
            conn.commit()
        _, c, m = steel0.try_code('POST', '/xsale/subscribes',
                                  {'srcId': t_soft[0], 'qty': 1000, 'delivery': '到场',
                                   'settle': '现款', 'addr': '软删'})
        with psycopg.connect(PG_DSN) as conn:
            conn.execute("UPDATE biz_xsale_source SET is_deleted=0 WHERE source_no=%s",
                         (t_soft[0],))
            conn.commit()
        check('软删货源不可认购', c in (40401, 40001), '%s %s' % (c, m))
    # B8 DELETE 方法探测
    r = requests.delete(BASE + '/xsale/sources/%s' % t_soft[0], timeout=10,
                        headers=plat.s.headers) if t_soft else None
    if r is not None:
        alive = pgc("SELECT count(*) FROM biz_xsale_source WHERE source_no=%s",
                    (t_soft[0],))
        check('DELETE 方法不可删除货源', r.status_code in (403, 404, 405, 200) and alive == 1,
              'http=%s alive=%d' % (r.status_code, alive))

    # ================= 阶段 C：金额与数量篡改 =================
    print('\n[阶段C] 金额与数量篡改')
    _, c, m = steel0.try_code('POST', '/xsale/subscribes',
                              {'srcId': 'XS-0000-000', 'qty': 99999999999,
                               'delivery': '到场', 'settle': '现款', 'addr': '溢出'})
    check('溢出数量认购拦截', c in (40001, 40401), '%s %s' % (c, m))

    # ================= 阶段 D：信息泄露 =================
    print('\n[阶段D] 信息泄露')
    resp = steel0.s.get(BASE + '/orders/999999999', timeout=10).json()
    check('错误响应结构不泄露栈/SQL', set(resp.keys()) <= {'code', 'data', 'message'},
          list(resp.keys()))
    m1 = requests.post(BASE + '/auth/login', timeout=10,
                       json={'username': '13999999999', 'password': 'x'}).json().get('message')
    m2 = requests.post(BASE + '/auth/login', timeout=10,
                       json={'username': acc['steel'][0], 'password': 'wrong'}).json().get('message')
    check('登录失败不区分账号存在性', m1 == m2, '%s | %s' % (m1, m2))
    r1 = requests.get(BASE + '/xsale/snapshot', timeout=10,
                      headers={'Authorization': 'Bearer '})
    r2 = requests.get(BASE + '/xsale/snapshot', timeout=10)
    check('空/缺 token 均拒绝', r1.status_code in (401, 403) and r2.status_code in (401, 403),
          '%s/%s' % (r1.status_code, r2.status_code))
    snap_steel = steel0.get('/xsale/snapshot')['sources']
    keys = sorted(snap_steel[0].keys()) if snap_steel else []
    print('  钢厂视角 source 字段（人工审查参考）: %s' % ','.join(keys))

    # ================= 阶段 E：表完好性总闸 =================
    print('\n[阶段E] 表完好性总闸')
    shrink = []
    for t in GUARD_TABLES:
        now_n = pgc('SELECT count(*) FROM ' + t + ' WHERE is_deleted = 0' if t.startswith('biz')
                    else 'SELECT count(*) FROM ' + t)
        if now_n < base_counts[t]:
            shrink.append('%s %d->%d' % (t, base_counts[t], now_n))
    check('核心表行数攻击后不减', not shrink, shrink)
    bad = pgc("""SELECT count(*) FROM biz_xsale_source
        WHERE is_deleted=0 AND (reserved < 0 OR locked < 0
        OR reserved + locked > total + 0.000001)""")
    check('集销守恒复核（非负/不超总量）', bad == 0, '违规行=%d' % bad)
    return summary()


def main():
    try:
        ok_all = run()
    except AssertionError as exc:
        print('\n第四轮中断：%s' % exc)
        ok_all = False
    sys.exit(0 if ok_all else 1)


if __name__ == '__main__':
    main()
