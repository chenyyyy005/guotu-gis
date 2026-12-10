# -*- coding: utf-8 -*-
"""
三调面积汇总统计脚本 (summary_statistics.py)
==============================================

按分级字段(一级/二级/三大类)对 DLTB 图斑面积汇总,
输出标准 Excel 汇总表(支持平方米/公顷/平方公里/亩 单位换算)。

用法:
  python summary_statistics.py --fc D:/x.gdb/DLTB --out D:/汇总.xlsx \
      --area-field TBMJ --unit 公顷 --digit 2 --group-field SDL

参数:
  --fc          : 输入要素类路径(必填)
  --out         : 输出 Excel 路径(必填,.xlsx)
  --area-field  : 面积字段名(默认 TBMJ;也可填 SHAPE@ 椭球面积或 shape_area 投影面积)
  --unit        : 面积单位 平方米/公顷/平方公里/亩 (默认 公顷)
  --digit       : 小数位数(默认 2)
  --group-field : 分组字段 SDL(三大类) / YJL(一级类) / EJL(二级类) / DLMC(地类码)
                  (默认 SDL;若字段不存在会提示先跑 classify_land.py)
  --tk-field    : 田坎系数字段(默认 KCXS);耕地田坎扣除,非耕地按 0 处理
  --admin-field : 行政单位字段(默认 ZLDWMC);按此字段分村/分乡汇总,每单位一行
  --no-admin    : 不分行政单位,整层一行汇总

依赖: arcpy + openpyxl (interpreter=system 或 anaconda_arcpy;纯 openpyxl 也可独立跑非 arcpy 部分)

算法来源: CCTool SDStatistic 系列 + ComboTool.StatisticsPlus/AreaAdjustmentNot
许可: LGPL-3.0 算法思想源自 CCTool,代码重写
"""

import sys
import os
import argparse
from collections import defaultdict

try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_dlbm_dict import LEVEL1_NAMES, SDL3_NAMES, DL_NAME_TO_LV1, DL_NAME_TO_SDL3

# 单位换算系数 (目标单位 -> 除以这个数把平方米换成目标单位)
UNIT_FACTOR = {
    "平方米": 1.0,
    "公顷": 10000.0,
    "平方公里": 1000000.0,
    "亩": 2000.0 / 3.0,
}


def round_safe(v, digit):
    """安全 round,处理 None。"""
    if v is None:
        return 0.0
    return round(v, digit)


def collect_stats(fc, area_field, group_field, tk_field, admin_field, factor, digit, no_admin):
    """
    用 arcpy.da.SearchCursor 累加面积。
    返回:
      stats: {admin: {group_name: area_sum}}
      tk_stats: {admin: tk_area_sum}  田坎面积合计
      total_area: {admin: total}  含田坎的毛面积合计
    """
    import arcpy

    # 判断面积字段: SHAPE@ 椭球面积 / 普通字段
    existing = {f.name for f in arcpy.ListFields(fc)}
    has_tk = bool(tk_field and tk_field in existing)
    if tk_field and not has_tk:
        print("[WARN] 田坎系数字段 '%s' 不存在，按 0 处理" % tk_field, file=sys.stderr)

    # 仅耕地允许扣田坎：SDL 模式需借助 DLBM/DLMC/YJL 识别耕地
    cropland_check_field = None
    if group_field == "SDL":
        for cand in ("DLBM", "DLMC", "YJL"):
            if cand in existing:
                cropland_check_field = cand
                break

    use_shape_geodesic = area_field in ("SHAPE@", "shape.geodesicarea")
    cur_fields = [
        "SHAPE@" if use_shape_geodesic else area_field,
        group_field,
        tk_field if has_tk else "OID@",
        admin_field if not no_admin else "OID@",
    ]
    if cropland_check_field:
        cur_fields.append(cropland_check_field)

    stats = defaultdict(lambda: defaultdict(float))
    tk_stats = defaultdict(float)
    total_area = defaultdict(float)
    unknown_group = 0
    warned_bad_kcxs = False
    CROPLAND_NAMES = {"水田", "水浇地", "旱地", "耕地"}
    CROPLAND_CODES = {"0101", "0102", "0103"}

    with arcpy.da.SearchCursor(fc, cur_fields) as cur:
        for row in cur:
            area_raw = row[0]
            grp = row[1]
            tk_coef = row[2] if has_tk else 0.0
            admin = "整层" if no_admin else (row[3] if row[3] else "(空)")

            if area_raw is None:
                continue
            # SHAPE@ 时算椭球面积
            if use_shape_geodesic:
                try:
                    area_m2 = float(area_raw.getArea("GEODESIC", "SQUAREMETERS"))
                except Exception:
                    continue
            else:
                try:
                    area_m2 = float(area_raw)
                except (ValueError, TypeError):
                    continue

            if grp is None or str(grp).strip() == "":
                unknown_group += 1
                continue
            grp_str = str(grp).strip()

            # 全精度累加，仅在最终写 Excel/展示时 round（避免逐行舍入累积漂移）
            area_unit = area_m2 / factor

            # 判定是否耕地（仅耕地扣田坎，非耕地按 0 处理）
            if group_field in ("DLMC", "EJL", "YJL"):
                is_cropland = grp_str in CROPLAND_NAMES
            elif cropland_check_field == "DLBM":
                cval = str(row[4]).strip().upper() if row[4] is not None else ""
                is_cropland = cval in CROPLAND_CODES
            elif cropland_check_field in ("DLMC", "YJL"):
                cval = str(row[4]).strip() if row[4] is not None else ""
                is_cropland = cval in CROPLAND_NAMES
            else:
                is_cropland = (grp_str == "农用地")

            if is_cropland:
                try:
                    tk_coef_f = float(tk_coef) if tk_coef is not None else 0.0
                except (ValueError, TypeError):
                    tk_coef_f = 0.0
                if tk_coef_f < 0.0 or tk_coef_f > 1.0:
                    if not warned_bad_kcxs:
                        print("[WARN] 发现越界田坎系数 KCXS=%s（合法范围 [0,1]），已钳位处理" % tk_coef_f,
                              file=sys.stderr)
                        warned_bad_kcxs = True
                    tk_coef_f = max(0.0, min(1.0, tk_coef_f))
            else:
                tk_coef_f = 0.0

            tk_area = area_unit * tk_coef_f
            net_area = area_unit - tk_area

            stats[admin][grp_str] += net_area
            tk_stats[admin] += tk_area
            total_area[admin] += area_unit

    return stats, tk_stats, total_area, unknown_group


def write_excel(out, stats, tk_stats, total_area, group_order, unit, digit, group_field):
    """用 openpyxl 写 Excel。"""
    try:
        from openpyxl import Workbook
    except ImportError:
        print("[ERROR] 需要 openpyxl: pip install openpyxl", file=sys.stderr)
        sys.exit(4)

    wb = Workbook()
    ws = wb.active
    ws.title = "汇总表"

    # 用 cell(row,col) 直接定位,避免 openpyxl append 游标与直接赋值错位
    title_map = {"SDL": "三大类汇总", "YJL": "一级类汇总", "EJL": "二级类汇总", "DLMC": "地类汇总"}
    ws.cell(row=1, column=1, value="三调土地利用现状%s面积汇总表" % title_map.get(group_field, ""))
    ws.cell(row=2, column=1, value="面积单位:%s (小数 %d 位)" % (unit, digit))
    ws.cell(row=3, column=1, value="注: 耕地田坎已扣除(KCXS);田坎面积单独列入田坎列")

    # 第 6 行表头
    headers = ["行政单位"] + group_order + ["田坎", "国土调查总面积"]
    HEADER_ROW = 6
    for col_idx, h in enumerate(headers, start=1):
        ws.cell(row=HEADER_ROW, column=col_idx, value=h)

    # 数据行从第 7 行开始
    DATA_START = HEADER_ROW + 1
    row_idx = DATA_START
    for admin in sorted(stats.keys()):
        ws.cell(row=row_idx, column=1, value=admin)
        col_idx = 2
        for g in group_order:
            ws.cell(row=row_idx, column=col_idx, value=round_safe(stats[admin].get(g, 0.0), digit))
            col_idx += 1
        ws.cell(row=row_idx, column=col_idx, value=round_safe(tk_stats.get(admin, 0.0), digit))
        col_idx += 1
        ws.cell(row=row_idx, column=col_idx, value=round_safe(total_area.get(admin, 0.0), digit))
        row_idx += 1

    wb.save(out)


def main():
    ap = argparse.ArgumentParser(description="三调面积汇总统计")
    ap.add_argument("--fc", required=True, help="输入要素类路径(必填)")
    ap.add_argument("--out", required=True, help="输出 Excel 路径(必填)")
    ap.add_argument("--area-field", default="TBMJ",
                    help="面积字段(默认 TBMJ;填 SHAPE@ 算椭球面积)")
    ap.add_argument("--unit", default="公顷", choices=list(UNIT_FACTOR.keys()),
                    help="面积单位(默认 公顷)")
    ap.add_argument("--digit", type=int, default=2, help="小数位(默认 2)")
    ap.add_argument("--group-field", default="SDL",
                    choices=["SDL", "YJL", "EJL", "DLMC"],
                    help="分组字段(默认 SDL 三大类;字段不存在请先跑 classify_land.py)")
    ap.add_argument("--tk-field", default="KCXS", help="田坎系数字段(默认 KCXS)")
    ap.add_argument("--admin-field", default="ZLDWMC", help="行政单位字段(默认 ZLDWMC)")
    ap.add_argument("--no-admin", action="store_true", help="不分行政单位,整层汇总")
    args = ap.parse_args()

    factor = UNIT_FACTOR[args.unit]

    print("=" * 50)
    print("[三调面积汇总]")
    print("  要素类   : %s" % args.fc)
    print("  面积字段 : %s" % args.area_field)
    print("  单位     : %s (系数 %s)" % (args.unit, factor))
    print("  小数位   : %d" % args.digit)
    print("  分组字段 : %s" % args.group_field)
    print("  行政字段 : %s%s" % (args.admin_field, "(不分)" if args.no_admin else ""))
    print("  输出     : %s" % args.out)
    print("=" * 50)

    # 确定分组顺序
    if args.group_field == "SDL":
        group_order = SDL3_NAMES
    elif args.group_field == "YJL":
        group_order = LEVEL1_NAMES
    else:
        group_order = []  # EJL/DLMC 动态收集

    stats, tk_stats, total_area, unknown = collect_stats(
        args.fc, args.area_field, args.group_field, args.tk_field,
        args.admin_field, factor, args.digit, args.no_admin
    )

    # 动态收集分组顺序(EJL/DLMC)
    if not group_order:
        seen = set()
        for admin in stats:
            for g in stats[admin].keys():
                if g not in seen:
                    seen.add(g)
                    group_order.append(g)

    print("\n[统计结果]")
    print("  行政单位数 : %d" % len(stats))
    print("  分组类数   : %d" % len(group_order))
    print("  未分组图斑 : %d (group 字段空值)" % unknown)
    print("  分组明细   : %s" % group_order)

    # 打印汇总预览
    print("\n[汇总预览]")
    for admin in sorted(stats.keys()):
        line = "  %-15s : " % admin
        parts = []
        for g in group_order:
            v = round_safe(stats[admin].get(g, 0.0), args.digit)
            if v > 0:
                parts.append("%s=%.2f" % (g[:4], v))
        line += ", ".join(parts[:6])
        if len(parts) > 6:
            line += " ..."
        line += " | 田坎=%.2f | 总面积=%.2f" % (
            round_safe(tk_stats.get(admin, 0.0), args.digit),
            round_safe(total_area.get(admin, 0.0), args.digit))
        print(line)

    # 写 Excel
    write_excel(args.out, stats, tk_stats, total_area, group_order, args.unit, args.digit, args.group_field)
    print("\n[完成] 汇总表已写入 %s" % args.out)


if __name__ == "__main__":
    main()
