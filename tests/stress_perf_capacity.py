# -*- coding: utf-8 -*-
"""暴力测试·第六轮：性能与容量。

前五轮覆盖功能/安全/健壮性；本轮验证「数据多了之后还稳不稳」：
  A) 容量生成：并发批量发布 100 条货源（10 线程×10 批）
  B) 性能基准：核心查询接口 20 次采样，断言 p95 < 2000ms（演示级阈值）且零错误
  C) 分页正确性：翻页无重复无遗漏、深页码/大 size 不崩
  D) 混合负载耐久：30 秒读多写少并发压测（10 并发），结束验证服务存活 + 数据守恒
可重复运行（容量自适应：已有足够货源则跳过生成）。
"""
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from e2e_helpers import ADMIN, BASE, PASS, Client, check, summary

import requests

PG_DSN = os.environ.get('MINE_PG_DSN', 'postgresql://postgres:Langchain2026@127.0.0.1:5432/mine_platform')


def pgc(sql, args=()):
    import psycopg
    with psycopg.connect(PG_DSN) as conn:
        return conn.execute(sql, args).fetchone()[0]


def pg1(sql, args=()):
    import psycopg
    with psycopg.connect(PG_DSN) as conn:
        return conn.execute(sql, args).fetchone()


def login_user(username):
    last = None
    for pw in (PASS, 'new123456'):
        try:
            return Client.login(username, pw)
        except Exception as e:  # noqa: BLE001
            last = e
    raise last


def sample(cli, path, n=20):
    """接口采样：返回 (ms 列表, 错误数)。"""
    ts, errs = [], 0
    for _ in range(n):
        t0 = time.perf_counter()
        try:
            r = cli.s.get(BASE + path, timeout=10)
            ok = r.status_code == 200 and r.json().get('code') == 0
            if not ok:
                errs += 1
        except Exception:  # noqa: BLE001
            errs += 1
        ts.append((time.perf_counter() - t0) * 1000)
        time.sleep(0.05)
    ts.sort()
    return ts, errs


def pctl(ts, p):
    return ts[min(len(ts) - 1, int(len(ts) * p))]


def run():
    plat = Client.login(*ADMIN)
    acc = __import__('e2e_helpers').discover_accounts()
    steel = login_user(acc['steel'][0])
    sup = login_user(acc['suppliers'][0])

    # ================= 阶段 A：容量生成 =================
    print('\n[阶段A] 容量生成（目标：货源总量 ≥ 100）')
    have = pgc("SELECT count(*) FROM biz_xsale_source WHERE is_deleted=0")
    need = max(0, 100 - have)
    draft = {'variety': 'PB粉', 'origin': '容量测试', 'blend': '否', 'fe': '61.5', 'sio2': '4',
             'al2o3': '2', 'p': '0.08', 's': '0.01', 'moisture': '7', 'resStatus': '港口现货',
             'avail': 10000, 'port': '青岛港', 'split': '是', 'minLot': 1000, 'maxLot': 10000,
             'mode': '挂牌直购', 'price': 760, 'files': []}
    created = 0
    if need:
        batches = [range(i * (need // 10 + 1), min(need, (i + 1) * (need // 10 + 1)))
                   for i in range(10)]
        for b in batches:
            with ThreadPoolExecutor(max_workers=10) as ex:
                rs = list(ex.map(lambda i: sup.try_code('POST', '/xsale/sources',
                                                        dict(draft, price=760 + (i % 40))),
                                 b))
            created += sum(1 for _, c, _ in rs if c == 0)
    total = pgc("SELECT count(*) FROM biz_xsale_source WHERE is_deleted=0")
    check('容量生成（新增 %d 条，总量 %d ≥ 100）' % (created, total), total >= 100, total)

    # ================= 阶段 B：性能基准 =================
    print('\n[阶段B] 性能基准（20 次采样，p95 < 2000ms 演示阈值）')
    for label, path in [('钢厂快照(货源%d条)' % total, '/xsale/snapshot'),
                        ('供应商快照', '/xsale/snapshot'),
                        ('品种列表', '/base/varieties'),
                        ('我的需求列表', '/demands?size=20'),
                        ('平台企业列表', '/admin/companies?size=20'),
                        ('平台仪表盘', '/admin/dashboard')]:
        ts, errs = sample(steel if '钢厂' in label or '品种' in label or '需求' in label
                          else (plat if '平台' in label else sup), path)
        p95 = pctl(ts, 0.95)
        print('  %-22s p50=%4.0fms p95=%4.0fms errs=%d' % (label, pctl(ts, 0.5), p95, errs))
        check('%s p95=%.0fms 且零错误' % (label, p95), p95 < 2000 and errs == 0, errs)

    # ================= 阶段 C：分页正确性 =================
    print('\n[阶段C] 分页正确性')
    seen, page = [], 1
    while page <= 40:   # 40 页 × 5 = 200 条容量，覆盖企业数持续增长（回归套件每轮注册新企业）
        d = plat.get('/admin/companies', size=5, page=page)
        rows = d.get('list') or []
        ids = [x['id'] for x in rows]
        if not ids:
            break
        seen.extend(ids)
        page += 1
    check('分页翻页无重复', len(seen) == len(set(seen)), len(seen) - len(set(seen)))
    total_comp = pgc('SELECT count(*) FROM ent_company')
    check('分页覆盖全部企业（%d/%d）' % (len(seen), total_comp), len(seen) == total_comp)
    _, c, m = plat.try_code('GET', '/admin/companies?size=1000&page=1')
    check('大 size 不崩', c != 500 and c != 50001, '%s %s' % (c, m))

    # ================= 阶段 D：混合负载耐久 =================
    print('\n[阶段D] 混合负载耐久（30s，10 并发读多写少）')
    before_rows = {t: pgc('SELECT count(*) FROM ' + t + ' WHERE is_deleted=0')
                   for t in ('biz_xsale_source', 'biz_xsale_subscribe', 'biz_demand')}
    t_end = time.time() + 30
    errors = []
    import itertools
    counter = itertools.count(next(itertools.count()))

    def worker(i):
        n_err = 0
        cli = [steel, sup, plat, Client.login(*ADMIN)][i % 4]
        while time.time() < t_end:
            try:
                op = i % 7
                if op in (0, 1, 2):
                    cli.s.get(BASE + '/xsale/snapshot', timeout=10)
                elif op == 3:
                    cli.s.get(BASE + '/base/varieties', timeout=10)
                elif op == 4:
                    cli.s.get(BASE + '/admin/companies?size=10', timeout=10)
                elif op == 5:
                    d = sup.try_code('POST', '/xsale/sources', dict(draft, price=700 + i % 30))
                    if d[1] not in (0, 40001):
                        n_err += 1
                else:
                    cli.s.get(BASE + '/demands?size=10', timeout=10)
            except Exception as e:  # noqa: BLE001
                n_err += 1
                errors.append(str(e)[:80])
            time.sleep(0.02)
        return n_err

    with ThreadPoolExecutor(max_workers=10) as ex:
        errs = list(ex.map(worker, range(10)))
    total_err = sum(errs)
    check('负载期间零异常（10 并发 × 30s）', total_err == 0,
          'errs=%d %s' % (total_err, errors[:3]))
    r = requests.get(BASE + '/xsale/snapshot', timeout=10,
                     headers={'Authorization': steel.s.headers.get('Authorization', '')})
    check('负载后服务存活且快照正常', r.status_code == 200 and r.json()['code'] == 0)
    after_rows = {t: pgc('SELECT count(*) FROM ' + t + ' WHERE is_deleted=0')
                  for t in ('biz_xsale_source', 'biz_xsale_subscribe', 'biz_demand')}
    check('负载后行数只增不减（无数据丢失）',
          all(after_rows[t] >= before_rows[t] for t in before_rows),
          {t: (before_rows[t], after_rows[t]) for t in before_rows})
    bad = pgc("""SELECT count(*) FROM biz_xsale_source
        WHERE is_deleted=0 AND (reserved < 0 OR locked < 0
        OR reserved + locked > total + 0.000001)""")
    check('负载后集销守恒复核', bad == 0, '违规行=%d' % bad)
    steel.post('/xsale/subscribes/clear')
    return summary()


def main():
    try:
        ok_all = run()
    except AssertionError as exc:
        print('\n第六轮中断：%s' % exc)
        ok_all = False
    sys.exit(0 if ok_all else 1)


if __name__ == '__main__':
    main()
