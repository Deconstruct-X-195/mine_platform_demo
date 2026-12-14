"""到货质检与订单完成归档（PRD 4.9 部分保留）：质检录入、订单完成确认、归档导出。

平台定位撮合与订单形成（2026-12-12）：结算与付款由供需双方线下完成，平台不提供
结算单据流程，原 T17-T19 结算生成/双向确认/付款登记/结算查询接口已下线。
- 订单完成确认：各钢厂成员与供应商各自确认「已完成提货验收及所有结算」；
  全部确认齐备后订单自动完成并归档。
"""
import io
import json
import zipfile
from decimal import Decimal

from flask import g, send_file

from ..alerts import create_alert
from ..common import (ApiError, decimal_field, doc_no, get_params, json_payload,
                      ok, op_log, require_fields, send_msg)
from ..db import execute, q1, qall
from ..security import ROLE_STEEL, auth_required, plat_required, roles_required
from ..state_machine import add_node, transition
from . import bp


def _order_of(oid):
    row = q1(g.conn, "SELECT * FROM biz_order WHERE id=%s AND is_deleted=0", (oid,))
    if not row:
        raise ApiError(40401, '订单不存在')
    return row


def _order_visible(order):
    """订单可见性：需方=普通订单 buyer 或聚合订单成员钢厂；供方=supplier。"""
    if g.ctx.is_plat:
        return
    cid = g.ctx.company['id'] if g.ctx.company else None
    if order['buyer_id']:
        buyer_ok = order['buyer_id'] == cid
    else:  # 集采聚合订单（buyer_id 为空）：成员钢厂可见
        buyer_ok = q1(g.conn, """
            SELECT id FROM biz_order_member
            WHERE order_id=%s AND company_id=%s AND is_deleted=0
            """, (order['id'], cid)) is not None
    if not buyer_ok and order['supplier_id'] != cid:
        raise ApiError(40301, '无权限访问该订单')


# ---------------- 质检录入（FR-09-02） ----------------

@bp.post('/orders/<int:oid>/quality-check')
@roles_required(ROLE_STEEL)
def create_quality_check(oid):
    order = _order_of(oid)
    _order_visible(order)
    if order['status'] != 'PERFORMING':
        raise ApiError(40901, '订单当前状态为 %s，不能录入质检' % order['status'])
    p = get_params()
    require_fields(p, 'arrivedQty', 'conclusion')
    if p['conclusion'] not in ('ACCEPT', 'REJECT'):
        raise ApiError(40001, 'conclusion 须为 ACCEPT 或 REJECT')
    arrived = decimal_field(p, 'arrivedQty')
    check_no = doc_no(g.conn, 'ZJ')  # TODO(PRD待确认): 质检单前缀未在 PRD 3.3 定义，最小实现 ZJ
    cid = execute(g.conn, """
        INSERT INTO biz_quality_check (check_no, order_id, arrived_qty, indicators,
                                       conclusion, check_desc, file_url, created_by)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id
    """, (check_no, oid, arrived, p.get('indicators'), p['conclusion'],
          p.get('checkDesc'), p.get('fileId'), g.ctx.user['id']), returning_id=True)
    # 数量偏差超溢短装比例 → 生成 QTY_DIFF 预警（需方：聚合订单通知成员钢厂；供方）
    qty = order['quantity']
    rate = order['more_less_rate'] or Decimal('5.00')
    if abs(arrived - qty) / qty * 100 > rate:
        buyers = ([order['buyer_id']] if order['buyer_id'] else
                  [m['company_id'] for m in qall(g.conn, """
                      SELECT DISTINCT company_id FROM biz_order_member
                      WHERE order_id=%s AND is_deleted=0
                  """, (oid,))])
        create_alert(
            g.conn, 'QTY_DIFF', 'ORDER', oid,
            [r for r in buyers + [order['supplier_id']] if r],
            content='到货数量 %s 与订单数量 %s 偏差超过允差 %s%%，请双方确认处理意见'
                    % (arrived, qty, rate),
        )
    add_node(g.conn, g.ctx, 'ORDER', oid, 'QUALITY_CHECKED',
             remark='质检 %s，结论 %s' % (check_no, p['conclusion']))
    op_log(g.conn, g.ctx, 'biz_quality_check', cid, 'CREATE', None,
           {'checkNo': check_no, 'arrivedQty': str(arrived), 'conclusion': p['conclusion']})
    send_msg(g.conn, order['supplier_id'], '到货质检完成', '订单 %s 质检结论：%s' % (order['order_no'], p['conclusion']),
             'ORDER', oid)
    return ok({'id': cid, 'checkNo': check_no})


@bp.get('/orders/<int:oid>/quality-checks')
@auth_required
def list_quality_checks(oid):
    _order_visible(_order_of(oid))
    rows = qall(g.conn, """
        SELECT id, check_no AS "checkNo", order_id AS "orderId", arrived_qty AS "arrivedQty",
               indicators, conclusion, check_desc AS "checkDesc", file_url AS "fileUrl",
               created_at AS "createdAt"
        FROM biz_quality_check WHERE order_id=%s AND is_deleted=0 ORDER BY id DESC
    """, (oid,))
    return ok({'list': json_payload(rows)})


# ---------------- 订单完成确认与归档（FR-09-06） ----------------
# 平台定位撮合与订单形成（2026-12-12）：合同签订与付款结算由供需双方线下完成，
# 平台不做结算与合同核验，结算/付款接口已下线。
# 订单完成确认：各钢厂成员与供应商各自确认「已完成提货验收及所有结算」；
# 全部确认齐备后订单自动完成并归档（前端确认入口以物流服务推送过轨迹为前置）。


def _demand_members(oid):
    """归集聚合订单的参与钢厂成员（含订单完成确认时间）。"""
    return qall(g.conn, """
        SELECT m.company_id AS "companyId", c.company_name AS "companyName",
               m.quantity, m.finish_confirm_at AS "finishConfirmAt"
        FROM biz_order_member m JOIN ent_company c ON c.id = m.company_id
        WHERE m.order_id=%s AND m.is_deleted=0 ORDER BY m.id
    """, (oid,))


def _steel_confirmed(order):
    """需方（钢厂侧）完成确认：归集单看全部成员钢厂 finish_confirm_at；传统单看 buyer_finish_confirm_at。"""
    members = qall(g.conn, "SELECT finish_confirm_at FROM biz_order_member "
                           "WHERE order_id=%s AND is_deleted=0", (order['id'],))
    if members:
        return all(m['finish_confirm_at'] for m in members)
    return bool(order['buyer_finish_confirm_at'])


def _order_receivers(order):
    """订单相关企业：供方 + 需方（传统单）或参与钢厂成员（归集单）。"""
    cids = [order['supplier_id']]
    if order['buyer_id']:
        cids.append(order['buyer_id'])
    cids += [m['companyId'] for m in _demand_members(order['id'])]
    return [c for c in dict.fromkeys(cids) if c]


def _maybe_finish(order):
    """各钢厂成员 + 供应商均确认「订单完成」后，订单自动完成并归档。"""
    oid = order['id']
    if order['status'] != 'PERFORMING':
        return False
    if not (order['supplier_finish_confirm_at'] and _steel_confirmed(order)):
        return False
    transition(g.conn, g.ctx, 'biz_order', '订单', 'biz_order', oid, 'COMPLETED',
               node_biz_type='ORDER', node_code='ORDER_ARCHIVED')
    for cid in _order_receivers(order):
        send_msg(g.conn, cid, '订单已完成归档',
                 '订单 %s 各方已确认订单完成，订单已自动完成并归档。' % order['order_no'], 'ORDER', oid)
    op_log(g.conn, g.ctx, 'biz_order', oid, 'ORDER COMPLETE', None, {'archive': True})
    return True


@bp.get('/orders/<int:oid>/finish-status')
@auth_required
def finish_status(oid):
    """订单完成确认状态：供应商/各钢厂成员确认时间与完成条件是否满足。"""
    order = _order_of(oid)
    _order_visible(order)
    return ok({
        'orderNo': order['order_no'], 'status': order['status'],
        'supplierFinishConfirmAt': order['supplier_finish_confirm_at'],
        'buyerFinishConfirmAt': order['buyer_finish_confirm_at'],
        'steelConfirmed': _steel_confirmed(order),
        'members': _demand_members(oid),
        'canComplete': order['status'] == 'PERFORMING'
                       and bool(order['supplier_finish_confirm_at']) and _steel_confirmed(order),
    })


@bp.post('/orders/<int:oid>/finish-confirm')
@auth_required
def finish_confirm(oid):
    """订单完成确认：钢厂成员/供应商确认「已完成提货验收及所有结算」；
    全部钢厂成员 + 供应商确认齐备后订单自动完成。"""
    order = _order_of(oid)
    _order_visible(order)
    cid = g.ctx.company['id'] if g.ctx.company else None
    if not cid:
        raise ApiError(40301, '平台不参与订单完成确认，请由供需双方确认')
    if order['status'] != 'PERFORMING':
        raise ApiError(40901, '订单当前状态为 %s，不可确认订单完成' % order['status'])
    if order['supplier_id'] == cid:
        if order['supplier_finish_confirm_at']:
            raise ApiError(40901, '供应商已确认订单完成，无需重复操作')
        execute(g.conn, "UPDATE biz_order SET supplier_finish_confirm_at=now(), updated_by=%s, updated_at=now() "
                        "WHERE id=%s", (g.ctx.user['id'], oid))
        add_node(g.conn, g.ctx, 'ORDER', oid, 'SUPPLIER_FINISH_CONFIRMED')
        note = '供应商已确认订单完成'
    else:
        m = q1(g.conn, "SELECT finish_confirm_at FROM biz_order_member "
                       "WHERE order_id=%s AND company_id=%s AND is_deleted=0", (oid, cid))
        if m:
            if m['finish_confirm_at']:
                raise ApiError(40901, '本厂已确认订单完成，无需重复操作')
            execute(g.conn, "UPDATE biz_order_member SET finish_confirm_at=now() "
                            "WHERE order_id=%s AND company_id=%s AND is_deleted=0", (oid, cid))
            add_node(g.conn, g.ctx, 'ORDER', oid, 'MILL_FINISH_CONFIRMED', remark='成员钢厂订单完成确认')
        elif order['buyer_id'] == cid:
            if order['buyer_finish_confirm_at']:
                raise ApiError(40901, '本厂已确认订单完成，无需重复操作')
            execute(g.conn, "UPDATE biz_order SET buyer_finish_confirm_at=now(), updated_by=%s, updated_at=now() "
                            "WHERE id=%s", (g.ctx.user['id'], oid))
            add_node(g.conn, g.ctx, 'ORDER', oid, 'MILL_FINISH_CONFIRMED')
        else:
            raise ApiError(40301, '仅需方钢厂或供应商可确认订单完成')
        note = '钢厂已确认订单完成'
    for c in [x for x in _order_receivers(order) if x != cid]:
        send_msg(g.conn, c, note, '订单 %s %s，请及时确认订单完成。' % (order['order_no'], note), 'ORDER', oid,
                need_action=True)
    op_log(g.conn, g.ctx, 'biz_order', oid, 'FINISH CONFIRM', None, {'company': cid})
    completed = _maybe_finish(_order_of(oid))
    return ok({'confirmed': True, 'completed': completed})


@bp.post('/orders/<int:oid>/archive')
@plat_required
def archive_order(oid):
    """完成归档兜底触发（平台）：各方订单完成确认齐备时手动触发自动完成检查。"""
    order = _order_of(oid)
    _order_visible(order)
    completed = _maybe_finish(order)
    if not completed:
        raise ApiError(40901, '完成条件未齐备：需各钢厂成员与供应商均确认订单完成')
    return ok({'id': oid, 'status': 'COMPLETED'})


@bp.get('/orders/<int:oid>/archive/export')
@auth_required
def export_archive(oid):
    """订单档案导出：单据 JSON 清单 + 关联盖章件/凭证打包 zip。"""
    order = _order_of(oid)
    _order_visible(order)
    manifest = {
        'order': json_payload(order),
        'contracts': json_payload(qall(g.conn, "SELECT * FROM biz_contract WHERE order_id=%s AND is_deleted=0 ORDER BY version", (oid,))),
        'logisticsPlans': json_payload(qall(g.conn, "SELECT * FROM biz_logistics_plan WHERE order_id=%s AND is_deleted=0", (oid,))),
        'waybills': json_payload(qall(g.conn, "SELECT * FROM biz_waybill WHERE order_id=%s AND is_deleted=0 ORDER BY segment_no", (oid,))),
        'qualityChecks': json_payload(qall(g.conn, "SELECT * FROM biz_quality_check WHERE order_id=%s AND is_deleted=0", (oid,))),
        'settlements': json_payload(qall(g.conn, "SELECT * FROM biz_settlement WHERE order_id=%s AND is_deleted=0", (oid,))),
        'payments': json_payload(qall(g.conn, """
            SELECT p.* FROM biz_payment p JOIN biz_settlement s ON s.id=p.settlement_id
            WHERE s.order_id=%s AND p.is_deleted=0
        """, (oid,))),
        'trackNodes': json_payload(qall(g.conn, """
            SELECT * FROM biz_track_node WHERE (biz_type='ORDER' AND biz_id=%s)
               OR (biz_type='WAYBILL' AND biz_id IN (SELECT id FROM biz_waybill WHERE order_id=%s))
               OR (biz_type='SETTLEMENT' AND biz_id IN (SELECT id FROM biz_settlement WHERE order_id=%s))
            ORDER BY occur_time, id
        """, (oid, oid, oid))),
        'alerts': json_payload(qall(g.conn, """
            SELECT * FROM biz_alert WHERE (biz_type='ORDER' AND biz_id=%s)
               OR (biz_type='WAYBILL' AND biz_id IN (SELECT id FROM biz_waybill WHERE order_id=%s))
            ORDER BY id
        """, (oid, oid))),
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2, default=str))
        # 关联附件（fileId → sys_file 实际文件）
        file_ids = []
        for c in manifest['contracts'] or []:
            if c.get('file_url'):
                file_ids.append(c['file_url'])
        for t in ('qualityChecks', 'payments'):
            for r in manifest[t] or []:
                if r.get('file_url'):
                    file_ids.append(r['file_url'])
        for fid in dict.fromkeys(file_ids):  # 去重保序
            f = q1(g.conn, "SELECT file_name, path FROM sys_file WHERE file_id=%s AND is_deleted=0", (fid,))
            if f:
                import os
                full = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                                    'uploads', f['path'])
                if os.path.isfile(full):
                    z.write(full, 'files/%s' % f['file_name'])
    buf.seek(0)
    return send_file(buf, mimetype='application/zip', as_attachment=True,
                     download_name='archive-%s.zip' % order['order_no'])
