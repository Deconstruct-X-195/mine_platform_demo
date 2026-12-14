# -*- coding: utf-8 -*-
"""第八轮暴力测试：账号生命周期安全——改密令牌撤销 / 自助改密 / 防爆破 / 停用闸门。

背景（安全咨询结论）：
  - 平台原无自助改密、无注销接口；管理员重置密码后旧 JWT 仍有效 8h（真缺陷 #16）。
  - 修复：sys_user.password_changed_at 密码版本 → JWT payload.pv，build_ctx 校验不匹配即 401
    （改密/重置即撤销全部存量 token）；新增 POST /auth/password 自助改密。

用法：先起被测服务（MINE_BASE 覆盖，默认 8000），MINE_SEED_DEMO=1 环境。
    D:/Python312/python.exe tests/stress_attack_round7.py
"""
import os
import sys

import requests as rq

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from e2e_helpers import BASE, PASS, ADMIN, Client, check, summary, discover_accounts, pg_one  # noqa: E402

AUTHFAIL = lambda http, code: http == 401 or code not in (None, 0)  # noqa: E731
NEW1 = 'Reset#R8pass'
NEW2 = 'Self#R8pass'


def login_raw(username, password):
    j = rq.post(BASE + '/auth/login', json={'username': username, 'password': password},
                timeout=10).json()
    return j


def me_code(token):
    r = rq.get(BASE + '/auth/me', headers={'Authorization': 'Bearer ' + token}, timeout=10)
    return r.status_code, (r.json().get('code') if r.headers.get('Content-Type', '').startswith('application/json') else None)


def run():
    acc = discover_accounts()
    steel_user, sup_user = acc['steel'][0], acc['suppliers'][0]
    admin = Client.login(*ADMIN)
    sup_cid = pg_one("SELECT company_id FROM sys_user WHERE username=%s", (sup_user,))[0]

    # ================= A. 管理员重置 → 令牌撤销（缺陷 #16 修复验证） =================
    print('\n[A] 重置密码令牌撤销')
    sup = Client.login(sup_user, PASS)
    t1 = sup.s.headers['Authorization'].split(' ', 1)[1]
    http, code = me_code(t1)
    check('A1 改密前旧 token 可用', http == 200 and code == 0, '%s %s' % (http, code))
    r = admin.put('/admin/companies/%d/reset-password' % sup_cid, {'password': NEW1})
    check('A2 重置成功', bool(r), r)
    http, code = me_code(t1)
    check('A3 重置后旧 token 即刻失效(401)', http == 401, '%s %s' % (http, code))
    j = login_raw(sup_user, NEW1)
    check('A4 新密码可登录', j.get('code') == 0, j.get('message'))
    t2 = (j.get('data') or {}).get('token') or ''
    r = admin.put('/admin/companies/%d/reset-password' % sup_cid, {'password': PASS})
    check('A5 重置回原口令成功', bool(r), r)
    http, code = me_code(t2)
    check('A6 二次重置再次撤销存量 token(401)', http == 401, '%s %s' % (http, code))
    j = login_raw(sup_user, PASS)
    check('A7 原口令恢复登录', j.get('code') == 0, j.get('message'))

    # ================= B. 自助改密（POST /auth/password） =================
    print('\n[B] 自助改密')
    sup = Client.login(sup_user, PASS)
    t_cur = sup.s.headers['Authorization'].split(' ', 1)[1]
    _, c, m = sup.try_code('POST', '/auth/password', {'oldPassword': 'wrong-old', 'newPassword': NEW2})
    check('B1 原密码错误拦截(40001)', c == 40001, '%s %s' % (c, m))
    _, c, m = sup.try_code('POST', '/auth/password', {'oldPassword': PASS, 'newPassword': '123'})
    check('B2 新密码弱口令拦截(40001)', c == 40001, '%s %s' % (c, m))
    _, c, m = sup.try_code('POST', '/auth/password', {'oldPassword': PASS, 'newPassword': PASS})
    check('B3 新旧相同拦截(40001)', c == 40001, '%s %s' % (c, m))
    d = sup.post('/auth/password', {'oldPassword': PASS, 'newPassword': NEW2})
    t3 = d.get('token') or ''
    check('B4 改密成功返回新 token', bool(t3), d)
    http, code = me_code(t_cur)
    check('B5 改密撤销本人存量 token(401)', http == 401, '%s %s' % (http, code))
    http, code = me_code(t3)
    check('B6 新 token 可用', http == 200 and code == 0, '%s %s' % (http, code))
    # 用户级撤销范围：同企业其他用户 token 不受影响
    peer = pg_one("SELECT username FROM sys_user WHERE company_id=%s AND username<>%s "
                  "AND status='ENABLED' AND is_deleted=0 ORDER BY id LIMIT 1", (sup_cid, sup_user))
    if peer:
        jp = login_raw(peer[0], PASS)
        if jp.get('code') == 0:
            t4 = jp['data']['token']
            http, code = me_code(t4)
            check('B7 同企业他人 token 不受本人改密影响', http == 200 and code == 0,
                  '%s %s' % (http, code))
        else:
            check('B7 同企业他人 token 不受本人改密影响', True, 'peer 登录失败跳过: %s' % jp.get('message'))
    else:
        check('B7 同企业他人 token 不受本人改密影响', True, '无同企业其他用户，跳过')
    sup2c = Client(token=t3)
    d = sup2c.post('/auth/password', {'oldPassword': NEW2, 'newPassword': PASS})
    check('B8 改回原口令成功', bool(d.get('token')), d)
    http, code = me_code(t3)
    check('B9 改回后旧 token 撤销(401)', http == 401, '%s %s' % (http, code))
    j = login_raw(sup_user, PASS)
    check('B10 原口令恢复登录', j.get('code') == 0, j.get('message'))

    # ================= C. 登录防爆破（C7 限流，用幽灵用户名避免污染真实账号） =================
    print('\n[C] 登录防爆破')
    ghost = 'ghost_r8_probe_%d' % (pg_one('SELECT extract(epoch from now())::int', ())[0] % 100000)
    codes = []
    for _ in range(7):
        j = login_raw(ghost, 'WrongPass#1')
        codes.append(j.get('code'))
    check('C1 连续错误全为业务码不 5xx', all(c0 == 40001 for c0 in codes), codes)
    j = login_raw(sup_user, PASS)
    check('C2 幽灵探测不影响真实账号登录', j.get('code') == 0, j.get('message'))

    # ================= D. 停用闸门复测（注销替代兜底） =================
    print('\n[D] 停用闸门复测')
    sup = Client.login(sup_user, PASS)
    t5 = sup.s.headers['Authorization'].split(' ', 1)[1]
    try:
        admin.put('/admin/companies/%d/status' % sup_cid, {'status': 'DISABLED'})
        http, code = me_code(t5)
        check('D1 停用后有效 token 即刻冻结(40301)', code == 40301, '%s %s' % (http, code))
        j = login_raw(sup_user, PASS)
        check('D2 停用后登录被拒', j.get('code') == 40301, j.get('message'))
    finally:
        admin.put('/admin/companies/%d/status' % sup_cid, {'status': 'ENABLED'})
    http, code = me_code(t5)
    check('D3 恢复启用后原 token 复活可用（未改密未撤销）', http == 200 and code == 0,
          '%s %s' % (http, code))

    # ================= E. 注销/用户删除接口现状确认 =================
    print('\n[E] 注销与用户删除现状')
    r = sup.s.delete(BASE + '/auth/me', timeout=10)
    j = r.json()
    check('E1 DELETE /auth/me 不 500', j.get('code') not in (500, 50001),
          '%s %s' % (r.status_code, j.get('message')))
    r = sup.s.delete(BASE + '/admin/users/1', timeout=10)
    j = r.json()
    check('E2 DELETE /admin/users 不 500（无自助注销，停用为兜底）',
          j.get('code') not in (500, 50001), '%s %s' % (r.status_code, j.get('message')))

    return summary()


if __name__ == '__main__':
    sys.exit(0 if run() else 1)
