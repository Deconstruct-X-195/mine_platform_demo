"""种子数据（幂等）：基础数据（品种档案/当日基准价/港口现货价）+ 演示数据（企业/账号）。

生产部署：MINE_SEED_BASE=1 仅写入基础数据（不含任何账号与企业，管理员经 manage.py create-admin 创建）；
本地开发/回归测试：MINE_SEED_DEMO=1 写入基础数据 + 演示数据全套。
业务单据（订单/合同/物流/消息等）由实际操作产生；集销演示单据随集销种子预置（R1/R2 落库）。

账号约定：
  平台管理员  13800000000 / admin123456
  钢厂        13800000001 / demo123456
  供应商×3    13800000002-04 / demo123456
  承运商      13800000005 / demo123456
"""
from datetime import datetime, timedelta

from .db import execute, q1
from .security import hash_password

VARIETIES = [
    # (variety_code, variety_name, default_grade, 当日基准价；None=不维护行情价)
    ('PB_FINES', 'PB粉', '61.50', 760.00),
    ('CHINA_BLEND_FINES', '中华混一号', '61.50', 745.00),
    # 「其它」：暂只做需求归集，不形成实际订单，无行情基准价
    ('OTHER', '其它', '62.00', None),
]

COMPANIES = [
    # (company_name, credit_code, company_types, phone, real_name)
    ('示范钢铁集团有限公司', '91310000MA1FL45X2K', 'STEEL', '13800000001', '钢厂采购员'),
    ('示范矿产贸易有限公司', '91310000MA1FL45X3L', 'SUPPLIER', '13800000002', '供应商销售甲'),
    ('示范矿业有限公司', '91310000MA1FL45X4M', 'SUPPLIER', '13800000003', '供应商销售乙'),
    ('示范国际供应链有限公司', '91310000MA1FL45X5N', 'SUPPLIER', '13800000004', '供应商销售丙'),
    ('示范物流运输有限公司', '91310000MA1FL45X6P', 'LOGISTICS', '13800000005', '物流操作员'),
]

# 集销演示种子（R1/R2 落库）：字段与原前端 store.js 演示种子一致。
# owner_name 保留演示展示名；company_id 统一挂演示供应商公司（示范矿产贸易有限公司，
# 账号 13800000002），归属/权限按 company_id 判定。编号沿用原演示 id 作为单号。
_XS_SEED = [
    {'id': 'XS-1201-014', 'owner': '中矿资源', 'grade': 'A', 'name': 'PB粉', 'origin': '澳洲', 'status': '港口现货', 'st': 't-blue',
     'fe': '61.80', 'sio2': '4.35', 'al2o3': '2.42', 'p': '0.085', 's': '0.015', 'moisture': '7.80', 'blend': '否',
     'price': 768, 'total': 8.20, 'locked': 2.10, 'mode': '挂牌直购', 'port': '黄骅港', 'lead': '7天内',
     'pool': True, 'report': True, 'reportText': '已上传（SGS）', 'split': '是', 'minLot': 1000, 'maxLot': 12000,
     'basis': '挂牌 + 升贴水', 'delivery': '车板交货 · 5 日内提货', 'place': '港口现货 · 黄骅港 4#堆场',
     'audit': 'approved', 'shelf': 'on', 'pinned': False, 'poolState': '在售', 'poolAt': '12-08 09:45'},
    {'id': 'XS-1201-009', 'owner': '宝武资源', 'grade': 'A', 'name': '中华混一号', 'origin': '日照', 'status': '海运在途', 'st': 't-cyan',
     'fe': '61.58', 'sio2': '5.10', 'al2o3': '2.85', 'p': '0.091', 's': '0.017', 'moisture': '8.20', 'blend': '是',
     'price': 742, 'total': 12.50, 'locked': 4.00, 'mode': '预售锁量', 'port': '日照港', 'lead': '15天内',
     'pool': False, 'report': True, 'reportText': '已上传（CIQ）', 'split': '是', 'minLot': 1000, 'maxLot': 20000,
     'basis': '挂牌价（预售）', 'delivery': '船板交货 · 到港后 7 日', 'place': '海运在途 · 12-18 到港',
     'audit': 'approved', 'shelf': 'on', 'pinned': True, 'poolState': '推荐中', 'poolAt': '12-07 16:20'},
    {'id': 'XS-1130-031', 'owner': '冀中矿业', 'grade': 'B', 'name': 'PB粉', 'origin': '澳洲', 'status': '前置仓', 'st': 't-green', 'badge': '挂牌+7%',
     'fe': '61.72', 'sio2': '4.28', 'al2o3': '2.51', 'p': '0.088', 's': '0.014', 'moisture': '7.50', 'blend': '否',
     'price': 761, 'total': 5.50, 'locked': 3.55, 'mode': '集量拼单', 'port': '青岛港', 'lead': '7天内',
     'pool': True, 'report': True, 'reportText': '已上传（SGS）', 'split': '是', 'minLot': 1000, 'maxLot': 8000,
     'basis': '挂牌 + 升贴水', 'delivery': '车板交货 · 3 日内提货', 'place': '前置仓 · 青岛港 保税堆场',
     'audit': 'approved', 'shelf': 'on', 'pinned': False, 'poolState': '在售', 'poolAt': '12-06 10:08'},
    {'id': 'XS-1130-022', 'owner': '瑞钢国际', 'grade': 'C', 'name': '卡粉', 'origin': '巴西·淡水河谷', 'status': '港口现货', 'st': 't-blue',
     'fe': '65.10', 'sio2': '1.85', 'al2o3': '1.32', 'p': '0.056', 's': '0.008', 'moisture': '6.90', 'blend': '否',
     'price': 881, 'total': 5.80, 'locked': 0, 'mode': '挂牌直购', 'port': '曹妃甸港', 'lead': '7天内',
     'pool': False, 'report': True, 'reportText': '已上传（SGS）', 'split': '是', 'minLot': 1000, 'maxLot': 20000,
     'basis': '挂牌 · 平挂 8 元', 'delivery': '车板交货 · 3 日内提货', 'place': '港口现货 · 曹妃甸港 2#堆场',
     'audit': 'approved', 'shelf': 'on', 'pinned': False, 'poolState': '在售', 'poolAt': '12-03 14:36'},
    {'id': 'XS-1129-017', 'owner': '中矿资源', 'grade': 'A', 'name': '中华混一号', 'origin': '日照', 'status': '海运在途', 'st': 't-cyan',
     'fe': '61.58', 'sio2': '5.10', 'al2o3': '2.85', 'p': '0.095', 's': '0.021', 'moisture': '8.60', 'blend': '是',
     'price': 742, 'total': 6.50, 'locked': 0.60, 'mode': '挂牌直购', 'port': '日照港', 'lead': '15天内',
     'pool': True, 'report': True, 'reportText': '已上传（CCIC）', 'split': '是', 'minLot': 1000, 'maxLot': 10000,
     'basis': '挂牌 + 升贴水', 'delivery': '船板交货 · 到港后 7 日', 'place': '海运在途 · 12-18 到港',
     'audit': 'approved', 'shelf': 'on', 'pinned': False, 'poolState': '已暂停', 'poolAt': '11-29 09:12'},
    {'id': 'XS-1128-006', 'owner': '邯郸矿业', 'grade': 'C', 'name': '超特粉', 'origin': '澳洲', 'status': '计划货源', 'st': 't-gray',
     'fe': '56.80', 'sio2': '5.33', 'al2o3': '2.90', 'p': '0.102', 's': '0.024', 'moisture': '9.10', 'blend': '否',
     'price': 642, 'total': 6.10, 'locked': 0, 'mode': '挂牌直购', 'port': '黄骅港', 'lead': '30天内',
     'pool': False, 'report': False, 'reportText': '未上传', 'split': '是', 'minLot': 1000, 'maxLot': 10000,
     'basis': '挂牌价', 'delivery': '车板交货 · 计划期提货', 'place': '计划货源 · 12-09 起提货',
     'audit': 'approved', 'shelf': 'on', 'pinned': False, 'poolState': '待撤池', 'poolAt': '11-28 17:44'},
    {'id': 'XS-1127-004', 'owner': '山东港联', 'grade': 'B', 'name': 'PB粉', 'origin': '澳洲', 'status': '港口现货', 'st': 't-blue',
     'fe': '61.20', 'sio2': '4.60', 'al2o3': '2.60', 'p': '0.093', 's': '0.016', 'moisture': '8.00', 'blend': '否',
     'price': 749, 'total': 4.40, 'locked': 0, 'mode': '挂牌直购', 'port': '天津港', 'lead': '7天内',
     'pool': True, 'report': True, 'reportText': '已上传（SGS）', 'split': '是', 'minLot': 1000, 'maxLot': 8000,
     'basis': '挂牌 + 升贴水', 'delivery': '车板交货 · 5 日内提货', 'place': '港口现货 · 天津港 1#堆场',
     'audit': 'approved', 'shelf': 'on', 'pinned': False, 'poolState': '在售', 'poolAt': '11-27 11:02'},
    {'id': 'XS-1126-002', 'owner': '冀中矿业', 'grade': 'B', 'name': '中华混一号', 'origin': '日照', 'status': '前置仓', 'st': 't-green',
     'fe': '61.35', 'sio2': '4.95', 'al2o3': '2.70', 'p': '0.097', 's': '0.020', 'moisture': '8.40', 'blend': '是',
     'price': 755, 'total': 2.80, 'locked': 0, 'mode': '集量拼单', 'port': '曹妃甸港', 'lead': '7天内',
     'pool': True, 'report': True, 'reportText': '已上传（CCIC）', 'split': '是', 'minLot': 1000, 'maxLot': 5000,
     'basis': '拼单价', 'delivery': '车板交货 · 4 日内提货', 'place': '前置仓 · 曹妃甸港 3#堆场',
     'audit': 'approved', 'shelf': 'on', 'pinned': False, 'poolState': '在售', 'poolAt': '11-26 15:30'},
    # 待审核池：运营端审核列表（含价格偏离场景）
    {'id': 'XS-1201-018', 'owner': '中矿资源', 'grade': 'A', 'name': 'PB粉', 'origin': '澳洲', 'status': '港口现货', 'st': 't-blue',
     'fe': '61.80', 'sio2': '4.35', 'al2o3': '2.42', 'p': '0.085', 's': '0.015', 'moisture': '7.80', 'blend': '否',
     'price': 768, 'total': 8.20, 'locked': 0, 'mode': '挂牌直购', 'port': '黄骅港', 'lead': '7天内',
     'pool': False, 'report': False, 'reportText': '缺 1 项（SGS）', 'split': '是', 'minLot': 1000, 'maxLot': 12000,
     'basis': '指数+升贴水', 'delivery': '车板 5 日内提货', 'place': '港口现货 · 黄骅港 4# 堆场',
     'audit': 'pending', 'shelf': 'off', 'pinned': False, 'poolState': '', 'poolAt': '',
     'submittedAt': '12-01 09:42', 'refLo': 726, 'refHi': 744, 'median': 738, 'dev': '+4.3% 超限', 'devK': 'bad'},
    {'id': 'XS-1201-017', 'owner': '宝武资源', 'grade': 'A', 'name': '中华混一号', 'origin': '日照', 'status': '海运在途', 'st': 't-cyan',
     'fe': '61.45', 'sio2': '4.52', 'al2o3': '2.38', 'p': '0.090', 's': '0.018', 'moisture': '8.20', 'blend': '是',
     'price': 742, 'total': 12.50, 'locked': 0, 'mode': '预售锁量', 'port': '日照港', 'lead': '15天内',
     'pool': False, 'report': True, 'reportText': '齐全', 'split': '是', 'minLot': 1000, 'maxLot': 20000,
     'basis': '挂牌价（预售）', 'delivery': '船板交货 · 到港后 7 日', 'place': '海运在途 · 12-18 到港',
     'audit': 'pending', 'shelf': 'off', 'pinned': False, 'poolState': '', 'poolAt': '',
     'submittedAt': '12-01 09:15', 'refLo': 728, 'refHi': 748, 'median': 740, 'dev': '-0.8% 合理', 'devK': 'ok'},
    {'id': 'XS-1201-016', 'owner': '冀中矿业', 'grade': 'B', 'name': 'PB粉', 'origin': '澳洲', 'status': '前置仓', 'st': 't-green',
     'fe': '61.72', 'sio2': '4.28', 'al2o3': '2.51', 'p': '0.088', 's': '0.014', 'moisture': '7.50', 'blend': '否',
     'price': 755, 'total': 3.60, 'locked': 0, 'mode': '挂牌直购', 'port': '青岛港', 'lead': '7天内',
     'pool': False, 'report': True, 'reportText': '齐全', 'split': '是', 'minLot': 1000, 'maxLot': 8000,
     'basis': '挂牌 + 升贴水', 'delivery': '车板交货 · 3 日内提货', 'place': '前置仓 · 青岛港 保税堆场',
     'audit': 'pending', 'shelf': 'off', 'pinned': False, 'poolState': '', 'poolAt': '',
     'submittedAt': '12-01 08:51', 'refLo': 742, 'refHi': 762, 'median': 750, 'dev': '+0.4% 合理', 'devK': 'ok'},
    {'id': 'XS-1201-015', 'owner': '瑞钢国际', 'grade': 'C', 'name': '卡粉', 'origin': '巴西', 'status': '港口现货', 'st': 't-blue',
     'fe': '65.10', 'sio2': '1.85', 'al2o3': '1.32', 'p': '0.056', 's': '0.008', 'moisture': '6.90', 'blend': '否',
     'price': 881, 'total': 5.80, 'locked': 0, 'mode': '挂牌直购', 'port': '曹妃甸港', 'lead': '7天内',
     'pool': False, 'report': False, 'reportText': '缺 2 项', 'split': '是', 'minLot': 1000, 'maxLot': 20000,
     'basis': '指数+升贴水', 'delivery': '车板交货 · 3 日内提货', 'place': '港口现货 · 曹妃甸港 2# 堆场',
     'audit': 'pending', 'shelf': 'off', 'pinned': False, 'poolState': '', 'poolAt': '',
     'submittedAt': '12-01 08:30', 'refLo': 855, 'refHi': 880, 'median': 862, 'dev': '+2.1% 说明', 'devK': 'warn'},
    {'id': 'XS-1201-013', 'owner': '邯郸矿业', 'grade': 'B', 'name': 'PB粉', 'origin': '澳洲', 'status': '计划货源', 'st': 't-gray',
     'fe': '56.80', 'sio2': '5.33', 'al2o3': '2.90', 'p': '0.102', 's': '0.024', 'moisture': '9.10', 'blend': '否',
     'price': 751, 'total': 2.40, 'locked': 0, 'mode': '挂牌直购', 'port': '黄骅港', 'lead': '30天内',
     'pool': False, 'report': True, 'reportText': '齐全', 'split': '是', 'minLot': 1000, 'maxLot': 5000,
     'basis': '挂牌价', 'delivery': '车板交货 · 计划期提货', 'place': '计划货源 · 12-09 起提货',
     'audit': 'pending', 'shelf': 'off', 'pinned': False, 'poolState': '', 'poolAt': '',
     'submittedAt': '12-01 17:20', 'refLo': 738, 'refHi': 758, 'median': 746, 'dev': '-0.3% 合理', 'devK': 'ok'},
    {'id': 'XS-1130-042', 'owner': '山东港联', 'grade': 'C', 'name': '超特粉', 'origin': '澳洲', 'status': '海运在途', 'st': 't-cyan',
     'fe': '56.80', 'sio2': '5.33', 'al2o3': '2.90', 'p': '0.104', 's': '0.026', 'moisture': '9.20', 'blend': '否',
     'price': 642, 'total': 6.10, 'locked': 0, 'mode': '挂牌直购', 'port': '天津港', 'lead': '15天内',
     'pool': False, 'report': False, 'reportText': '缺 1 项', 'split': '是', 'minLot': 1000, 'maxLot': 10000,
     'basis': '挂牌价', 'delivery': '车板交货 · 到港后 7 日', 'place': '海运在途 · 12-05 到港',
     'audit': 'pending', 'shelf': 'off', 'pinned': False, 'poolState': '', 'poolAt': '',
     'submittedAt': '11-30 16:05', 'refLo': 630, 'refHi': 652, 'median': 640, 'dev': '-1.1% 合理', 'devK': 'ok'},
]

# 认购单（MS）：相对 now 的秒偏移（created_at, deadline）；末列为成交回填的集销订单号
_XS_MS_SEED = [
    ('MS-1203-001', 'XS-1201-014', 12000, 764, '港口FOB', '现货现款', '唐山港·曹妃甸 钢厂料场', 'locked', -3600, -1800, 'SO-1203-001'),
    ('MS-1202-004', 'XS-1130-031', 20000, 755, '到场', '货到付款', '青岛港 保税堆场自提', 'pending', -480, 420, ''),
    ('MS-1130-011', 'XS-1126-002', 8000, 749, '港口自提', '现货现款', '曹妃甸港 3# 堆场', 'fulfilled', -259200, -257400, 'SO-1130-011'),
]

# 集销订单（SO）：由锁定的 MS 认购单自动生成（种子预置两条历史演示单）
_XS_SO_SEED = [
    ('SO-1203-001', 'MS-1203-001', 'XS-1201-014', 'PB粉（澳洲）', '黄骅港', 12000, 764, 916.8,
     '港口FOB', '现货现款', '唐山港·曹妃甸 钢厂料场', 'pending', -3600),
    ('SO-1130-011', 'MS-1130-011', 'XS-1126-002', '中华混一号（日照）', '曹妃甸港', 8000, 749, 599.2,
     '港口自提', '现货现款', '曹妃甸港 3# 堆场', 'done', -259200),
]


def _ensure_varieties(conn):
    """品种档案幂等补齐：按 variety_code 或同名品种判定已存在（兼容旧编码库，避免同名重复）。"""
    for code, vname, grade, price in VARIETIES:
        if q1(conn, "SELECT id FROM base_variety WHERE variety_code=%s OR variety_name=%s",
              (code, vname)):
            continue
        vid = execute(conn, """
            INSERT INTO base_variety (variety_code, variety_name, default_grade, unit, sort_no)
            VALUES (%s, %s, %s, '湿吨', %s)
            RETURNING id
        """, (code, vname, grade, 99 if code == 'OTHER' else len(code)), returning_id=True)
        if price is not None:
            execute(conn, """
                INSERT INTO base_price (variety_id, price_date, price, price_basis, source_desc)
                VALUES (%s, current_date, %s, 'WET', '运营手工维护（演示数据）')
            """, (vid, price))


def _pb_variety(conn):
    """取品种 id（按名称查找）。"""
    return q1(conn, "SELECT id FROM base_variety WHERE variety_name=%s ORDER BY id LIMIT 1", ('PB粉',))


def _ensure_port_prices(conn):
    """港口现货价演示数据（幂等：表为空时写入近 14 日 黄骅港/日照港 PB粉、黄骅港 中华混一号 价格）。
    PB粉 双品位：61.5%（主）与 60.8%（低品位，价格约低 5 元/湿吨）。"""
    if q1(conn, "SELECT id FROM base_port_price LIMIT 1"):
        return
    v = _pb_variety(conn)
    if not v:
        return
    vid = v['id']
    for offset in range(13, -1, -1):
        step = (13 - offset) % 5 - 2
        hi = 780 + step * 3
        execute(conn, """
            INSERT INTO base_port_price (variety_id, port_name, price_date, price, grade)
            VALUES (%s, '黄骅港', current_date - %s, %s, 61.5)
        """, (vid, offset, hi))
        execute(conn, """
            INSERT INTO base_port_price (variety_id, port_name, price_date, price, grade)
            VALUES (%s, '黄骅港', current_date - %s, %s, 60.8)
        """, (vid, offset, hi - 5))
        step2 = (13 - offset) % 4
        lo = 775 + step2 * 2
        execute(conn, """
            INSERT INTO base_port_price (variety_id, port_name, price_date, price, grade)
            VALUES (%s, '日照港', current_date - %s, %s, 61.5)
        """, (vid, offset, lo))
        execute(conn, """
            INSERT INTO base_port_price (variety_id, port_name, price_date, price, grade)
            VALUES (%s, '日照港', current_date - %s, %s, 60.8)
        """, (vid, offset, lo - 5))


def _ensure_grade_608(conn):
    """品位补齐（幂等）：为已有 PB粉 61.5% 港口价补写 60.8% 品位行（价格约低 5 元/湿吨）。
    适用于升级前已存在港口价数据的老库，保证双品位完整。"""
    v = _pb_variety(conn)
    if not v:
        return
    execute(conn, """
        INSERT INTO base_port_price (variety_id, port_name, price_date, price, grade)
        SELECT p.variety_id, p.port_name, p.price_date, p.price - 5, 60.8
        FROM base_port_price p
        WHERE p.variety_id=%s AND p.grade=61.5 AND p.is_deleted=0
          AND NOT EXISTS (
            SELECT 1 FROM base_port_price q
            WHERE q.variety_id=p.variety_id AND q.port_name=p.port_name
              AND q.price_date=p.price_date AND q.grade=60.8 AND q.is_deleted=0)
    """, (v['id'],))


def _seed_pb_base_prices(conn):
    """PB粉 港口+品位维度基准价分档（幂等）：61.5%/60.8% 两档。
    锚点：兰格钢铁网 2026-11-09 天津港 60.8% 657 元；61.5% 按品位价差 +10 推算 667。"""
    pb = _pb_variety(conn)
    if pb:
        for grade, tj in (('61.50', 667.00), ('60.80', 657.00)):
            for port, p in (('天津港', tj), ('黄骅港', round(tj - 2, 2))):
                execute(conn, """
                    INSERT INTO base_price (variety_id, price_date, price, price_basis, port, grade, source_desc)
                    VALUES (%s, current_date, %s, 'WET', %s, %s, '兰格钢铁网公开报价锚点·锚点间线性内插（演示）')
                    ON CONFLICT (variety_id, price_date, port, grade) DO NOTHING
                """, (pb['id'], p, port, grade))


def seed_base_data(conn):
    """生产基础数据（幂等，不含任何账号与企业）：品种档案、当日基准价、港口现货价。

    由 run.py 在 MINE_SEED_BASE=1 时调用；管理员账号经 manage.py create-admin 创建。"""
    _ensure_varieties(conn)
    # 数量单位全系统统一为湿吨：存量品种单位幂等升级
    execute(conn, "UPDATE base_variety SET unit='湿吨' WHERE unit IS NULL OR unit='' OR unit='吨'")
    _ensure_port_prices(conn)
    _ensure_grade_608(conn)
    _seed_pb_base_prices(conn)


def seed(conn):
    """幂等：基础数据按幂等补齐；已存在平台管理员则跳过演示账号/企业（集销种子仍幂等补齐）。
    普通业务单据由实际操作产生。"""
    seed_base_data(conn)
    if q1(conn, "SELECT id FROM sys_user WHERE username=%s AND is_deleted=0", ('13800000000',)):
        _seed_xsale(conn)   # 老库升级路径：集销演示种子幂等补齐
        return False
    # 平台管理员（无企业归属）
    execute(conn, """
        INSERT INTO sys_user (company_id, username, password_hash, real_name, roles, created_by)
        VALUES (NULL, %s, %s, %s, 'PLAT_ADMIN', NULL)
    """, ('13800000000', hash_password('admin123456'), '平台管理员'))
    # 演示企业 + 首个账号（已准入，直接可用）
    for name, credit, types, phone, real_name in COMPANIES:
        cid = execute(conn, """
            INSERT INTO ent_company (company_name, credit_code, company_types, province, city,
                                     address, contact_name, contact_phone, audit_status, status)
            VALUES (%s, %s, %s, '上海市', '上海市', '示范路 1 号', %s, %s, 'APPROVED', 'ENABLED')
            RETURNING id
        """, (name, credit, types, real_name, phone), returning_id=True)
        execute(conn, """
            INSERT INTO sys_user (company_id, username, password_hash, real_name, roles)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING id
        """, (cid, phone, hash_password('demo123456'), real_name,
              {'STEEL': 'STEEL_BUYER', 'SUPPLIER': 'SUPPLIER', 'LOGISTICS': 'LOGISTICS_CARRIER'}[types]))
    _seed_xsale(conn)
    return True


def _seed_xsale(conn):
    """集销演示种子（分段幂等）：货源段按 XS-1201-014 存在跳过；MS/SO 段逐条按单号幂等补齐
    （其它回归套件的 clear/确认操作清除或消耗种子单据后，重启服务可自动回补）。
    8 条在售 + 6 条待审货源、3 条认购单（buyer 挂演示钢厂公司）、2 条集销订单、5 条动态。
    时间字段动态生成（页面倒计时/时间轴照常工作），单号沿用原演示 id。"""
    # 归属企业自适应：优先 seed 演示公司，回退首个可用 STEEL/SUPPLIER 企业
    # （兼容云端测试库等非 seed 企业环境——归属/权限按 company_id 判定，展示名不受影响）
    sup = q1(conn, "SELECT id FROM ent_company WHERE credit_code=%s AND is_deleted=0", ('91310000MA1FL45X3L',)) \
        or q1(conn, """SELECT id FROM ent_company WHERE company_types LIKE '%%SUPPLIER%%'
            AND is_deleted=0 AND audit_status='APPROVED' AND status='ENABLED' ORDER BY id LIMIT 1""")
    steel = q1(conn, "SELECT id FROM ent_company WHERE credit_code=%s AND is_deleted=0", ('91310000MA1FL45X2K',)) \
        or q1(conn, """SELECT id FROM ent_company WHERE company_types LIKE '%%STEEL%%'
            AND is_deleted=0 AND audit_status='APPROVED' AND status='ENABLED' ORDER BY id LIMIT 1""")
    if not sup or not steel:
        return
    sup_id, steel_id = sup['id'], steel['id']
    now = datetime.now()
    if not q1(conn, "SELECT id FROM biz_xsale_source WHERE source_no=%s", ('XS-1201-014',)):
        for s in _XS_SEED:
            execute(conn, """
                INSERT INTO biz_xsale_source (source_no, company_id, owner_name, grade, badge, name,
                    origin, status, st, fe, sio2, al2o3, p, s, moisture, blend,
                    price, total, locked, reserved, mode, port, lead,
                    pool, report, report_text, split, min_lot, max_lot,
                    basis, delivery, place, audit, shelf, pinned, pool_state, pool_at,
                    submitted_at, ref_lo, ref_hi, median, dev, dev_k)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,0,
                    %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """, (s['id'], sup_id, s['owner'], s.get('grade'), s.get('badge', ''), s['name'],
                  s['origin'], s['status'], s['st'], s['fe'], s['sio2'], s['al2o3'], s['p'],
                  s['s'], s['moisture'], s['blend'], s['price'], s['total'], s.get('locked', 0),
                  s['mode'], s['port'], s['lead'], s['pool'], s['report'], s.get('reportText', ''),
                  s['split'], s['minLot'], s['maxLot'], s['basis'], s['delivery'], s['place'],
                  s['audit'], s['shelf'], s['pinned'], s.get('poolState', ''), s.get('poolAt', ''),
                  s.get('submittedAt', ''), s.get('refLo'), s.get('refHi'), s.get('median'),
                  s.get('dev', ''), s.get('devK', '')))
        y = (now - timedelta(days=1)).replace(second=0, microsecond=0)
        for at, content in [
            (now - timedelta(minutes=2), 'XS-1201-018 通过审核，入池开放认购'),
            (now - timedelta(hours=1), 'XS-1201-009 认购锁定 4.00 万吨（宝武资源）'),
            (now - timedelta(hours=3), 'XS-1130-031 集量拼单拼满，转入成交确认'),
            (y.replace(hour=17, minute=20), 'XS-1130-042 供应商申请撤池，待运营确认'),
            (y.replace(hour=9, minute=12), 'XS-1129-017 计划货源提货期临近，暂停认购'),
        ]:
            execute(conn, 'INSERT INTO biz_xsale_feed (content, created_at) VALUES (%s, %s)', (content, at))
    for no, sno, qty, price, delivery, settle, addr, state, c_off, d_off, so_no in _XS_MS_SEED:
        # clear 等操作软删种子单：先物理清除软删行，再按存在性幂等回补
        execute(conn, "DELETE FROM biz_xsale_subscribe WHERE subscribe_no=%s AND is_deleted=1", (no,))
        if q1(conn, "SELECT id FROM biz_xsale_subscribe WHERE subscribe_no=%s AND is_deleted=0", (no,)):
            continue
        src = q1(conn, "SELECT id, owner_name FROM biz_xsale_source WHERE source_no=%s", (sno,))
        if not src:
            continue
        execute(conn, """
            INSERT INTO biz_xsale_subscribe (subscribe_no, source_id, source_no, buyer_company_id,
                buyer_name, supplier_name, qty, price, delivery, settle, addr, state,
                deadline, so_no, created_at, created_by)
            VALUES (%s,%s,%s,%s,'钢厂演示账号',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,NULL)
        """, (no, src['id'], sno, steel_id, src['owner_name'], qty, price, delivery, settle,
              addr, state, now + timedelta(seconds=d_off), so_no or None,
              now + timedelta(seconds=c_off)))
    for no, msno, sno, name, port, qty, price, amount, delivery, settle, addr, state, c_off in _XS_SO_SEED:
        execute(conn, "DELETE FROM biz_xsale_order WHERE order_no=%s AND is_deleted=1", (no,))
        if q1(conn, "SELECT id FROM biz_xsale_order WHERE order_no=%s AND is_deleted=0", (no,)):
            continue
        src = q1(conn, "SELECT id, owner_name FROM biz_xsale_source WHERE source_no=%s", (sno,))
        if not src:
            continue
        execute(conn, """
            INSERT INTO biz_xsale_order (order_no, subscribe_no, source_id, source_no,
                buyer_company_id, buyer_name, supplier_company_id, supplier_name,
                name, port, qty, price, amount, delivery, settle, addr, state, created_at)
            VALUES (%s,%s,%s,%s,%s,'钢厂演示账号',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, (no, msno, src['id'], sno, steel_id, sup_id, src['owner_name'],
              name, port, qty, price, amount, delivery, settle, addr, state,
              now + timedelta(seconds=c_off)))
