# -*- coding: utf-8 -*-
"""暴力测试·第五轮：不合理输入专测（fuzz）。

口径：一切荒谬输入——空串/纯空格、类型错位（字符串/数组/布尔充当数值）、
非法日期（2026-13-45）、非法枚举、数值溢出（NUMERIC 边界）、分页参数越界——
均不得产生 HTTP 500/数据库异常；业务可接受的必须 40001 拦截，宽口径纠偏须落地合法值。
可重复运行。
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


def run():
    plat = Client.login(*ADMIN)
    acc = __import__('e2e_helpers').discover_accounts()
    steel = login_user(acc['steel'][0])
    sup = login_user(acc['suppliers'][0])
    anon = Client()
    now = datetime.now()
    today = now.strftime('%Y-%m-%d')
    d1 = (now.replace(day=min(now.day, 27)).strftime('%Y-%m-%d'))

    vs = steel.get('/base/varieties')['list']
    pb = vs[0]
    var_id = pb['id']

    # ================= 阶段 A：空值与空串 =================
    print('\n[阶段A] 空值与空串')
    base_demand = {'demandName': 'Fuzz需求', 'deliveryType': 'PORT_TRUCK',
                   'deliveryPlace': '青岛港', 'expectArriveStart': d1,
                   'expectArriveEnd': '2027-01-10', 'settleType': 'COD',
                   'items': [{'varietyId': var_id, 'grade': 61.5, 'quantity': 100}]}
    _, c, m = steel.try_code('POST', '/demands', dict(base_demand, demandName=''))
    check('需求-空名拦截或纠偏', c in (40001, 0), '%s %s' % (c, m))
    _, c, m = steel.try_code('POST', '/demands', dict(base_demand, demandName='   '))
    check('需求-纯空格名不产生 500', c not in (500, 50001), '%s %s' % (c, m))
    _, c, m = steel.try_code('POST', '/demands',
                             dict(base_demand, deliveryType='PLANT', deliveryPlace=''))
    check('需求-到场自提空交货地拦截(40001)', c == 40001, '%s %s' % (c, m))
    draft = {'variety': 'PB粉', 'origin': 'Fuzz', 'blend': '否', 'fe': '61.5', 'sio2': '4',
             'al2o3': '2', 'p': '0.08', 's': '0.01', 'moisture': '7', 'resStatus': '港口现货',
             'avail': 10000, 'port': '青岛港', 'split': '是', 'minLot': 1000, 'maxLot': 10000,
             'mode': '挂牌直购', 'price': 760, 'files': []}
    _, c, m = sup.try_code('POST', '/xsale/sources', dict(draft, origin=''))
    check('集销-空产地拦截(40001)', c == 40001, '%s %s' % (c, m))
    _, c, m = sup.try_code('POST', '/xsale/sources', dict(draft, variety='   '))
    check('集销-纯空格品种不产生 500', c not in (500, 50001), '%s %s' % (c, m))

    # ================= 阶段 B：类型错位 =================
    print('\n[阶段B] 类型错位（数值位传字符串/数组/布尔/对象）')
    bad_qty = ['"3000"' if False else '3000']
    _, c, m = steel.try_code('POST', '/demands',
                             dict(base_demand, items=[dict(base_demand['items'][0],
                                                           quantity='3000')]))
    check('数量传字符串"3000"：合法转或 40001，不 500', c not in (500, 50001), '%s %s' % (c, m))
    _, c, m = steel.try_code('POST', '/demands',
                             dict(base_demand, items=[dict(base_demand['items'][0],
                                                           quantity='abc')]))
    check('数量传"abc"拦截(40001)', c == 40001, '%s %s' % (c, m))
    _, c, m = steel.try_code('POST', '/demands',
                             dict(base_demand, items=[dict(base_demand['items'][0],
                                                           quantity=[1, 2])]))
    check('数量传数组拦截(40001)', c == 40001, '%s %s' % (c, m))
    _, c, m = steel.try_code('POST', '/demands',
                             dict(base_demand, items=[dict(base_demand['items'][0],
                                                           quantity=True)]))
    check('数量传布尔拦截(40001)', c == 40001, '%s %s' % (c, m))
    _, c, m = steel.try_code('POST', '/demands',
                             dict(base_demand, items=[dict(base_demand['items'][0],
                                                           grade='61.5x')]))
    check('品位传污染数值拦截(40001)', c == 40001, '%s %s' % (c, m))
    # body 结构攻击
    r = steel.s.post(BASE + '/demands', json=[1, 2, 3], timeout=10)
    check('body 传数组不 500', r.json().get('code') not in (500, 50001), r.json().get('code'))
    r = steel.s.post(BASE + '/demands', json='hack', timeout=10)
    check('body 传字符串不 500', r.json().get('code') not in (500, 50001), r.json().get('code'))
    r = steel.s.post(BASE + '/xsale/subscribes', json={'srcId': {'$gt': ''}, 'qty': 1000},
                     timeout=10)
    check('srcId 传对象（NoSQL 风格）不 500', r.json().get('code') not in (500, 50001), r.json().get('code'))

    # ================= 阶段 C：非法日期与枚举 =================
    print('\n[阶段C] 非法日期与枚举')
    for dt in ('2026-13-45', '2026-02-30', 'not-a-date', '2026/12/12', ''):
        _, c, m = steel.try_code('POST', '/demands',
                                 dict(base_demand, expectArriveStart=dt))
        check('非法日期[%s]拦截(40001)' % (dt or '空串'), c == 40001, '%s %s' % (c, m))
    _, c, m = steel.try_code('POST', '/demands', dict(base_demand, deliveryType='PORT_GARBAGE'))
    check('非法交付类型拦截(40001)', c == 40001, '%s %s' % (c, m))
    _, c, m = steel.try_code('POST', '/demands', dict(base_demand, settleType='GARBAGE'))
    check('非法结算类型拦截(40001)', c == 40001, '%s %s' % (c, m))
    _, c, m = plat.try_code('POST', '/xsale/sources/XS-0000-000/audit', {'action': 'hack'})
    check('审核 action=hack 拦截', c in (40001, 40401), '%s %s' % (c, m))
    _, c, m = plat.try_code('POST', '/xsale/sources/XS-0000-000/pool', {'op': 'destroy'})
    check('池 op=destroy 拦截', c in (40001, 40401), '%s %s' % (c, m))
    _, c, m = plat.try_code('PUT', '/admin/companies/999999999/audit', {'approve': 'false',
                                                                         'remark': 'x'})
    check('准入-不存在企业拦截', c in (40001, 40401), '%s %s' % (c, m))

    # ================= 阶段 D：数值溢出 =================
    print('\n[阶段D] 数值溢出')
    _, c, m = sup.try_code('POST', '/xsale/sources', dict(draft, price=10 ** 18))
    check('价格 1e18 不 500（PG NUMERIC 上限内或拦截）', c not in (500, 50001), '%s %s' % (c, m))
    _, c, m = sup.try_code('POST', '/xsale/sources', dict(draft, price=10 ** 30))
    check('价格 1e30 拦截(40001)', c == 40001, '%s %s' % (c, m))
    _, c, m = steel.try_code('POST', '/demands',
                             dict(base_demand, items=[dict(base_demand['items'][0],
                                                           grade=99999)]))
    check('品位 99999 拦截(40001)', c == 40001, '%s %s' % (c, m))
    _, c, m = steel.try_code('POST', '/demands',
                             dict(base_demand, items=[dict(base_demand['items'][0],
                                                           quantity=10 ** 20)]))
    check('数量 1e20 不 500（拦截或上限内）', c not in (500, 50001), '%s %s' % (c, m))
    _, c, m = plat.try_code('POST', '/admin/base-prices', {'varietyId': var_id,
                                                           'priceDate': today,
                                                           'price': 10 ** 30,
                                                           'priceBasis': 'WET'})
    check('基准价 1e30 拦截(40001)', c == 40001, '%s %s' % (c, m))
    # 分页参数攻击
    _, c, m = plat.try_code('GET', '/admin/companies?size=-1')
    check('分页 size=-1 不 500', c not in (500, 50001), '%s %s' % (c, m))
    _, c, m = plat.try_code('GET', '/admin/companies?size=abc')
    check('分页 size=abc 不 500', c not in (500, 50001), '%s %s' % (c, m))
    _, c, m = plat.try_code('GET', '/admin/companies?page=999999&size=10')
    check('超远页码不 500', c not in (500, 50001), '%s %s' % (c, m))

    # ================= 阶段 E：兜底总闸 =================
    print('\n[阶段E] 兜底总闸')
    bad = pgc("""SELECT count(*) FROM biz_xsale_source
        WHERE is_deleted=0 AND (price IS NULL OR price < 0 OR price > 1000000)""")
    check('库内货源价格均在合法区间', bad == 0, '违规行=%d' % bad)
    ghost_grade = pgc("SELECT count(*) FROM biz_demand_item WHERE grade > 99.99 OR grade < 0")
    check('库内品位均在合法区间', ghost_grade == 0, '违规行=%d' % ghost_grade)
    bad_state = pgc("""SELECT count(*) FROM biz_demand
        WHERE is_deleted=0 AND delivery_type NOT IN
        ('PLANT','STATION_SELF','PORT_FOB','PORT_TRUCK')""")
    check('库内交付类型均为合法枚举（与 demand.py 校验口径一致）', bad_state == 0, '违规行=%d' % bad_state)
    return summary()


def main():
    try:
        ok_all = run()
    except AssertionError as exc:
        print('\n第五轮中断：%s' % exc)
        ok_all = False
    sys.exit(0 if ok_all else 1)


if __name__ == '__main__':
    main()
