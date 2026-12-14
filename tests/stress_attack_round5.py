# -*- coding: utf-8 -*-
"""第六轮暴力测试：JWT 会话安全 / 输入 fuzz / 并发原子性 / 越权全扫 / 全端点扫描 / 幂等状态。

用法：先起被测服务（MINE_BASE 覆盖，默认 8000），MINE_SEED_DEMO=1 环境。
    D:/Python312/python.exe tests/stress_attack_round5.py
"""
import base64
import os
import sys
from concurrent.futures import ThreadPoolExecutor

import requests as rq

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from e2e_helpers import BASE, PASS, ADMIN, Client, check, summary, discover_accounts, pg_one  # noqa: E402

NOT5 = lambda code: code not in (500, 50001)  # noqa: E731
AUTHFAIL = lambda http, code: http == 401 or code not in (None, 0)  # noqa: E731


def mk_sess(client):
    """同一身份另开连接会话（并发线程各自 requests.Session）。"""
    s = rq.Session()
    s.headers.update(client.s.headers)
    return s


def snap_src(steel, no):
    for s in steel.get('/xsale/snapshot')['sources']:
        if s['id'] == no:
            return s
    return None


def run():
    acc = discover_accounts()
    steel_user = acc['steel'][0]
    sup_user = acc['suppliers'][0]
    sup2_user = acc['suppliers'][1] if len(acc['suppliers']) > 1 else None
    carrier_user = (acc['carrier'] or [None])[0]
    steel = Client.login(steel_user, PASS)
    sup = Client.login(sup_user, PASS)
    sup2 = Client.login(sup2_user, PASS) if sup2_user else None
    carrier = None
    if carrier_user:
        try:
            carrier = Client.login(carrier_user, PASS)
        except AssertionError:
            carrier = None  # 平台暂不开放承运商端登录（40301），跳过该角色
    admin = Client.login(*ADMIN)

    # ================= A. JWT / 会话安全 =================
    print('\n[A] JWT 会话安全')
    tok = rq.post(BASE + '/auth/login', json={'username': steel_user, 'password': PASS},
                  timeout=10).json()['data']['token']
    r = rq.get(BASE + '/orders', timeout=10)
    check('无 token 拒绝', AUTHFAIL(r.status_code, r.json().get('code')), r.text[:80])
    bad = tok[:-2] + ('xx' if tok[-2:] != 'xx' else 'yy')
    r = rq.get(BASE + '/orders', headers={'Authorization': 'Bearer ' + bad}, timeout=10)
    check('篡改签名拒绝', AUTHFAIL(r.status_code, r.json().get('code')), r.text[:80])
    parts = tok.split('.')
    none_tok = base64.urlsafe_b64encode(b'{"alg":"none","typ":"JWT"}').decode().rstrip('=') \
        + '.' + parts[1] + '.'
    r = rq.get(BASE + '/orders', headers={'Authorization': 'Bearer ' + none_tok}, timeout=10)
    check('alg=none 伪造拒绝', AUTHFAIL(r.status_code, r.json().get('code')), r.text[:80])
    r = rq.get(BASE + '/orders', headers={'Authorization': 'bearer ' + tok}, timeout=10)
    check('小写 scheme 拒绝', AUTHFAIL(r.status_code, r.json().get('code')), r.text[:80])
    r = rq.get(BASE + '/orders', headers={'Authorization': 'Bearer'}, timeout=10)
    check('空 token 拒绝', AUTHFAIL(r.status_code, r.json().get('code')), r.text[:80])

    # ================= B. 输入 fuzz =================
    print('\n[B] 输入 fuzz')
    _, c, m = steel.try_code('POST', '/xsale/subscribes', {'srcId': 'XS-1201-014', 'qty': '1e309'})
    check('qty=1e309 溢出不 500', NOT5(c), '%s %s' % (c, m))
    _, c, m = steel.try_code('POST', '/xsale/subscribes', {'srcId': 'XS-1201-014', 'qty': [1000]})
    check('qty=数组不 500', NOT5(c), '%s %s' % (c, m))
    _, c, m = steel.try_code('POST', '/xsale/subscribes', {'srcId': 'XS-1201-014', 'qty': '　１０００'})
    check('qty=全角数字不 500', NOT5(c), '%s %s' % (c, m))
    d0 = {'variety': 'PB粉', 'origin': '澳大利亚', 'blend': '否', 'fe': '61', 'sio2': '4', 'al2o3': '2',
          'p': '0.08', 's': '0.01', 'moisture': '7', 'resStatus': '港口现货', 'avail': 100,
          'port': '日照港', 'split': '否', 'minLot': 10, 'maxLot': 100, 'mode': '挂牌直购', 'price': 700}
    _, c, m = sup.try_code('POST', '/xsale/sources', dict(d0, fe='61' * 2500))
    check('超长指标 40001 拦截（对齐列宽校验）', c == 40001, '%s %s' % (c, m))
    _, c, m = steel.try_code('POST', '/xsale/subscribes',
                             {'srcId': 'XS-1201-014', 'qty': 1000, 'addr': '料场🚀 ✓ <script>alert(1)</script>'})
    check('emoji/HTML 地址接受', c == 0, '%s %s' % (c, m))
    r = steel.s.post(BASE + '/xsale/subscribes', data='{"srcId":"XS-1201-014","qty":1000,"qty":99999999}',
                     headers={'Content-Type': 'application/json'}, timeout=10)
    check('重复键 JSON 不 500', r.json().get('code') not in (500, 50001), r.text[:80])

    # ================= C. 并发原子性 =================
    print('\n[C] 并发原子性')
    s0 = snap_src(steel, 'XS-1130-022')
    base_lr = float(s0['locked']) + float(s0['reserved'])
    NT, QTY = 12, 1000

    def sub_once(_i):
        b = mk_sess(steel).post(BASE + '/xsale/subscribes',
                                json={'srcId': 'XS-1130-022', 'qty': QTY}, timeout=15).json()
        return b.get('code')

    with ThreadPoolExecutor(max_workers=NT) as ex:
        codes = list(ex.map(sub_once, range(NT)))
    k = sum(1 for c0 in codes if c0 == 0)
    check('12 线程并发认购无 5xx', all(c0 in (0, 40001) for c0 in codes), codes)
    s1 = snap_src(steel, 'XS-1130-022')
    delta = float(s1['locked']) + float(s1['reserved']) - base_lr
    check('并发记账精确：delta=%d 笔×0.10' % k, abs(delta - k * 0.10) < 1e-6,
          '%s vs %s' % (delta, k * 0.10))
    check('不超卖（可售量 >= 0）',
          float(s1['total']) - float(s1['locked']) - float(s1['reserved']) >= -1e-6, s1['total'])
    ms = steel.post('/xsale/subscribes', {'srcId': 'XS-1130-022', 'qty': 2000})
    no = ms['order']['id']

    def confirm_once(_i):
        b = mk_sess(sup).post(BASE + '/xsale/subscribes/%s/confirm' % no, json={}, timeout=15).json()
        return b.get('code')

    with ThreadPoolExecutor(max_workers=4) as ex:
        ccodes = list(ex.map(confirm_once, range(4)))
    check('并发确认同一 MS 恰好 1 笔成功', ccodes.count(0) == 1, ccodes)
    check('其余并发确认被拒且无 5xx',
          all(c0 in (40301, 40001, 40901) for c0 in ccodes if c0 != 0), ccodes)

    # ================= D. 越权全扫 =================
    print('\n[D] 越权全扫')
    ms2 = steel.post('/xsale/subscribes', {'srcId': 'XS-1130-022', 'qty': 2000})
    if sup2:
        _, c, m = sup2.try_code('POST', '/xsale/subscribes/%s/confirm' % ms2['order']['id'])
        check('sup2 确认非归属认购 403', c == 40301, '%s %s' % (c, m))
    so_id = None
    for o in sup.get('/xsale/snapshot')['xsorders']:
        so_id = o['id']
        break
    if sup2 and so_id:
        _, c, m = sup2.try_code('GET', '/xsale/orders/%s' % so_id)
        check('sup2 读他商 SO 拒绝（403/404 防枚举均可）', c in (40301, 40401), '%s %s' % (c, m))
    up = steel.s.post(BASE + '/files', files={'file': ('r5.pdf', b'%PDF-1.4 round5', 'application/pdf')},
                      timeout=10).json()
    fid = (up.get('data') or {}).get('fileId')
    check('steel 上传文件成功', bool(fid), up)
    if sup2 and fid:
        j = sup2.s.get(BASE + '/files/%s' % fid, timeout=10).json()
        check('sup2 下载他人文件 403', j.get('code') in (40301, 40401),
              '%s %s' % (j.get('code'), j.get('message')))
    msgs = steel.get('/messages', isRead='0')['list']
    if sup2 and msgs:
        _, c, m = sup2.try_code('PUT', '/messages/%d/read' % msgs[0]['id'])
        check('sup2 标记他人消息已读 403', c in (40301, 40401), '%s %s' % (c, m))
    orow = pg_one("SELECT o.id FROM biz_order o JOIN sys_user u ON u.company_id=o.supplier_id "
                  "WHERE u.username=%s AND o.is_deleted=0 ORDER BY o.id DESC LIMIT 1", (sup_user,))
    if sup2 and orow:
        _, c, m = sup2.try_code('GET', '/orders/%d/archive/export' % orow[0])
        check('sup2 导出他人归档 403', c == 40301, '%s %s' % (c, m))
    _, c, m = sup.try_code('PUT', '/admin/companies/1/audit', {'approve': 'true'})
    check('supplier 调企业审核 403', c == 40301, '%s %s' % (c, m))
    _, c, m = sup.try_code('GET', '/admin/files')
    check('supplier 调平台文件 403', c == 40301, '%s %s' % (c, m))
    _, c, m = sup.try_code('GET', '/admin/waybills-ops')
    check('supplier 调运单运维 403', c == 40301, '%s %s' % (c, m))
    if carrier:
        _, c, m = carrier.try_code('POST', '/xsale/subscribes', {'srcId': 'XS-1201-014', 'qty': 1000})
        check('carrier 订购 403', c == 40301, '%s %s' % (c, m))

    # ================= E. 全端点恶意参数扫描 =================
    print('\n[E] 全端点恶意参数扫描')
    for path, params in [('/xsale/snapshot', {'kw': "' or 1=1 --"}),
                         ('/orders', {'sort': '1;DROP TABLE x'}),
                         ('/demands', {'kw': "%_%'"}),
                         ('/messages', {'page': -1}),
                         ('/admin/files', {'page': 1, 'size': 999999}),
                         ('/admin/inquiry-pool', {'page': -5, 'size': 0}),
                         ('/admin/aggregated-orders', {'status': "'; DROP --"})]:
        r = admin.s.get(BASE + path, params=params, timeout=10)
        try:
            jcode = r.json().get('code')
        except ValueError:
            jcode = None
        check('扫描 %s 不 500' % path, jcode not in (500, 50001), '%s %s' % (r.status_code, r.text[:80]))

    # ================= F. 幂等与状态 =================
    print('\n[F] 幂等与状态')
    _, c, m = admin.try_code('POST', '/xsale/sources/%s/audit' % 'XS-1127-004', {'action': 'approve'})
    check('重复 approve 拒绝(40001/40901)', c in (40001, 40901), '%s %s' % (c, m))
    _, c, m = admin.try_code('POST', '/xsale/sources/%s/pool' % 'XS-1127-004', {'op': 'pause'})
    check('pool 暂停', c == 0, '%s %s' % (c, m))
    _, c, m = admin.try_code('POST', '/xsale/sources/%s/pool' % 'XS-1127-004', {'op': 'pause'})
    check('pool 重复暂停无 5xx', c in (0, 40001, 40901), '%s %s' % (c, m))
    _, c, m = admin.try_code('POST', '/xsale/sources/%s/pool' % 'XS-1127-004', {'op': 'resume'})
    check('pool 恢复在售', c == 0, '%s %s' % (c, m))
    check('恢复后 poolState=在售', snap_src(steel, 'XS-1127-004')['poolState'] == '在售',
          snap_src(steel, 'XS-1127-004')['poolState'])
    _, c, m = sup.try_code('POST', '/xsale/subscribes/%s/confirm' % no)
    check('顺序重复确认拒绝(40001/40901)', c in (40001, 40901), '%s %s' % (c, m))
    d = steel.post('/xsale/subscribes/clear')
    check('clear 清扫 pending 预占', d.get('cleared') is True, d)
    s2 = snap_src(steel, 'XS-1130-022')
    check('clear 后仅剩已成交锁定（并发 pending 全释放）',
          abs(float(s2['locked']) + float(s2['reserved']) - (base_lr + 0.20)) < 1e-6,
          '%s vs %s' % (float(s2['locked']) + float(s2['reserved']), base_lr + 0.20))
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
