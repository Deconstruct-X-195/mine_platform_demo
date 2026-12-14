# -*- coding: utf-8 -*-
"""第九轮暴力测试：账号生命周期隐患修复验证——用户级停用 / 单用户精准重置 / 密码入参类型防御。

本轮修复（承接第八轮残余隐患）：
  - PUT /admin/users/<uid>/status 单用户启停（防呆：不可停自己/PLAT_ADMIN）；
  - reset-password 可选 username 单账号精准重置（缺省整企业，向后兼容）；
  - 密码入参非字符串（int/数组）统一 40001（validate_password isinstance + verify_password 强转）。

用法：先起被测服务（MINE_BASE 覆盖，默认 8000），MINE_SEED_DEMO=1 环境。
    D:/Python312/python.exe tests/stress_attack_round8.py
"""
import os
import sys

import requests as rq

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from e2e_helpers import BASE, PASS, ADMIN, Client, check, summary, discover_accounts, pg_one  # noqa: E402

NOT5 = lambda code: code not in (500, 50001)  # noqa: E731
SINGLE = 'Single#Reset1'


def login_raw(username, password):
    return rq.post(BASE + '/auth/login', json={'username': username, 'password': password},
                   timeout=10).json()


def me_code(token):
    r = rq.get(BASE + '/auth/me', headers={'Authorization': 'Bearer ' + token}, timeout=10)
    return r.status_code, (r.json().get('code') if r.headers.get('Content-Type', '').startswith('application/json') else None)


def run():
    acc = discover_accounts()
    steel_user, sup_user = acc['steel'][0], acc['suppliers'][0]
    admin = Client.login(*ADMIN)
    sup = Client.login(sup_user, PASS)
    t_sup = sup.s.headers['Authorization'].split(' ', 1)[1]
    sup_uid = pg_one("SELECT id FROM sys_user WHERE username=%s", (sup_user,))[0]
    sup_cid = pg_one("SELECT company_id FROM sys_user WHERE username=%s", (sup_user,))[0]
    admin_uid = pg_one("SELECT id FROM sys_user WHERE username=%s", (ADMIN[0],))[0]
    peer_row = pg_one("SELECT id, username FROM sys_user WHERE company_id=%s AND username<>%s "
                      "AND status='ENABLED' AND is_deleted=0 ORDER BY id LIMIT 1", (sup_cid, sup_user))
    other_urow = pg_one("SELECT username, company_id FROM sys_user WHERE company_id IS NOT NULL "
                        "AND company_id<>%s AND is_deleted=0 AND username IS NOT NULL "
                        "ORDER BY id LIMIT 1", (sup_cid,))
    other_cid = other_urow[1] if other_urow else None

    # ================= A. 用户级停用（新闸门） =================
    print('\n[A] 单用户停用闸门')
    if peer_row:
        peer_uid, peer_user = peer_row[0], peer_row[1]
        jp = login_raw(peer_user, PASS)
        check('A1 同企业 peer 可登录', jp.get('code') == 0, jp.get('message'))
        t_peer = (jp.get('data') or {}).get('token') or ''
        admin.put('/admin/users/%d/status' % sup_uid, {'status': 'DISABLED'})
        http, code = me_code(t_sup)
        check('A2 被停用用户 token 即刻 401', http == 401, '%s %s' % (http, code))
        j = login_raw(sup_user, PASS)
        check('A3 被停用用户登录被拒(40301)', j.get('code') == 40301, j.get('message'))
        http, code = me_code(t_peer)
        check('A4 同企业他人 token 不受影响（用户级精确性）', http == 200 and code == 0,
              '%s %s' % (http, code))
        admin.put('/admin/users/%d/status' % sup_uid, {'status': 'ENABLED'})
        http, code = me_code(t_sup)
        check('A5 恢复后原 token 复活（未改密 pv 未变）', http == 200 and code == 0,
              '%s %s' % (http, code))
        j = login_raw(sup_user, PASS)
        check('A6 恢复后登录正常', j.get('code') == 0, j.get('message'))
    else:
        peer_uid = None
        for n in ('A1', 'A2', 'A3', 'A4', 'A5', 'A6'):
            check(n, True, '无同企业第二用户，跳过')

    # ================= B. 停用防呆与越权 =================
    print('\n[B] 停用防呆与越权')
    _, c, m = admin.try_code('PUT', '/admin/users/%d/status' % admin_uid, {'status': 'DISABLED'})
    check('B1 停用自己被拦(40001)', c == 40001, '%s %s' % (c, m))
    _, c, m = admin.try_code('PUT', '/admin/users/99999999/status', {'status': 'DISABLED'})
    check('B2 不存在账号 40401', c == 40401, '%s %s' % (c, m))
    _, c, m = admin.try_code('PUT', '/admin/users/%d/status' % sup_uid, {'status': 'FROZEN'})
    check('B3 非法 status 40001', c == 40001, '%s %s' % (c, m))
    _, c, m = sup.try_code('PUT', '/admin/users/%d/status' % sup_uid, {'status': 'DISABLED'})
    check('B4 供应商调用户启停 40301', c == 40301, '%s %s' % (c, m))

    # ================= C. 单用户精准重置 =================
    print('\n[C] 单用户精准重置')
    if peer_row:
        r = admin.put('/admin/companies/%d/reset-password' % sup_cid,
                      {'password': SINGLE, 'username': peer_user})
        check('C1 单账号重置成功 reset=1', r.get('reset') == 1 and r.get('account') == peer_user, r)
        j = login_raw(peer_user, PASS)
        check('C2 peer 原密码失效', j.get('code') == 40001, j.get('message'))
        j = login_raw(peer_user, SINGLE)
        check('C3 peer 新密码可登录', j.get('code') == 0, j.get('message'))
        j = login_raw(sup_user, PASS)
        check('C4 sup_user 原密码不受波及（精准性）', j.get('code') == 0, j.get('message'))
        admin.put('/admin/companies/%d/reset-password' % sup_cid,
                  {'password': PASS, 'username': peer_user})
        j = login_raw(peer_user, PASS)
        check('C5 peer 重置回原口令恢复', j.get('code') == 0, j.get('message'))
    else:
        for n in ('C1', 'C2', 'C3', 'C4', 'C5'):
            check(n, True, '无同企业第二用户，跳过')
    _, c, m = admin.try_code('PUT', '/admin/companies/%d/reset-password' % sup_cid,
                             {'password': 'Xyz#12345', 'username': 'ghost_user_r9'})
    check('C6 重置不存在账号 40401', c == 40401, '%s %s' % (c, m))
    if other_urow:
        other_user = other_urow[0]
        _, c, m = admin.try_code('PUT', '/admin/companies/%d/reset-password' % sup_cid,
                                 {'password': 'Xyz#12345', 'username': other_user})
        check('C7 跨企业 username 40401', c == 40401, '%s %s' % (c, m))

    # ================= D. 密码入参类型防御 =================
    print('\n[D] 密码入参类型防御')
    _, c, m = sup.try_code('POST', '/auth/password', {'oldPassword': PASS, 'newPassword': 12345678})
    check('D1 newPassword=int 不 500(40001)', c == 40001 and NOT5(c), '%s %s' % (c, m))
    _, c, m = sup.try_code('POST', '/auth/password', {'oldPassword': PASS, 'newPassword': [1, 2]})
    check('D2 newPassword=数组 不 500(40001)', c == 40001 and NOT5(c), '%s %s' % (c, m))
    _, c, m = sup.try_code('POST', '/auth/password', {'oldPassword': 12345678, 'newPassword': 'Xyz#12345'})
    check('D3 oldPassword=int 不 500(40001)', c == 40001 and NOT5(c), '%s %s' % (c, m))
    _, c, m = sup.try_code('POST', '/auth/password', {'newPassword': 'Xyz#12345'})
    check('D4 缺 oldPassword 40001', c == 40001, '%s %s' % (c, m))
    r = rq.post(BASE + '/auth/password', json={'oldPassword': 'a', 'newPassword': 'b'}, timeout=10)
    check('D5 未登录 401', r.status_code == 401, '%s %s' % (r.status_code, r.text[:60]))
    _, c, m = admin.try_code('PUT', '/admin/companies/%d/reset-password' % sup_cid,
                             {'password': 12345678})
    check('D6 重置 password=int 不 500(40001)', c == 40001 and NOT5(c), '%s %s' % (c, m))

    # ================= E. 业务接口令牌撤销强化 =================
    print('\n[E] 业务接口令牌撤销')
    sup = Client.login(sup_user, PASS)
    t_old = sup.s.headers['Authorization'].split(' ', 1)[1]
    sup.post('/auth/password', {'oldPassword': PASS, 'newPassword': 'Bizv#12345'})
    r = rq.get(BASE + '/demands', headers={'Authorization': 'Bearer ' + t_old}, timeout=10)
    j = r.json()
    check('E1 改密后旧 token 调业务接口 401', r.status_code == 401 or j.get('code') == 40101,
          '%s %s' % (r.status_code, j.get('code')))
    t_new = (sup.s.headers.get('Authorization') or '').split(' ', 1)[-1]
    sup2c = Client.login(sup_user, 'Bizv#12345')
    sup2c.post('/auth/password', {'oldPassword': 'Bizv#12345', 'newPassword': PASS})
    j = login_raw(sup_user, PASS)
    check('E2 密码还原恢复登录', j.get('code') == 0, j.get('message'))

    return summary()


if __name__ == '__main__':
    sys.exit(0 if run() else 1)
