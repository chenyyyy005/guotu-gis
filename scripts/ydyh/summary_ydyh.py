# -*- coding: utf-8 -*-
"""
用地用海面积汇总统计脚本 (summary_ydyh.py)
==========================================

按用地用海分类(大类/中类/小类)对图斑面积汇总,
输出标准 Excel 汇总表(支持平方米/公顷/平方公里/亩 单位换算)。

依据 CCTool StatisticsYDYH 逻辑:
  1. 按编码字段分组累加面积(StatisticsPlus)
  2. 编码归一化:长短码合并(010100 -> 0101)(MergeCodeDict)
  3. 按选定级别(大类/中类/小类)拆出分组键(DecomposeSummary)
  4. 输出 Excel 三级结构汇总表

用法:
  python summary_ydyh.py --fc D:/x.gdb/GHDLTB --out D:/汇总.xlsx \
      --code-field DLBM --area-field MJ --unit 公顷 --digit 2 --level 1

参数:
  --fc          : 输入要素类路径(必填)
  --out         : 输出 Excel 路径(必填,.xlsx)
  --code-field  : 用地用海编码字段(默认 DLBM)
  --area-field  : 面积字段名(默认 MJ;也可填 SHAPE@ 椭球面积)
  --unit        : 面积单位 平方米/公顷/平方公里/亩 (默认 公顷)
  --digit       : 小数位数(默认 2)
  --level       : 汇总级别 1=大类 / 2=中类 / 3=小类 (默认 1)
  --version     : 字典版本 new/old/new_long (默认 new)
  --admin-field : 行政/分区字段(如 XZQMC);按此字段分区汇总,每区一行
  --no-admin    : 不分区,整层一行汇总
  --include-sea : 海域类(18~24)纳入汇总(默认排除,因多数项目不涉海)

依赖: arcpy + openpyxl (interpreter=system 或 anaconda_arcpy)
字典: import build_ydyh_dict (CATEGORY1_NAMES 定顺序)

算法来源: CCTool StatisticsYDYH + ComboTool.StatisticsPlus/DecomposeSummary/MergeCodeDict,重写为 Python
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
from build_ydyh_dict import (
    CATEGORY1_NAMES, SEA_CATEGORIES, code_to_name, to_category1,
    to_category2, to_category3, is_sea_category, YDYH_NEW_LONG, get_dict,
)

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


def merge_code(code):
    """编码归一化(对应 CCTool MergeCodeDict): 6位补零码 -> 最短有效码。

    规律:
      XX0000 (大类补零) -> XX        如 010000 -> 01
      XXXX00 (中类补零) -> XXXX      如 010100 -> 0101
      XXXXXX (本身6位小类) -> 不变   如 060101 保持原样
    判断依据: 去掉尾部0后若仍在字典中则归并。
    """
    code = str(code).strip()
    if len(code) == 6:
        if code.endswith("0000"):
            short = code[:2]
            if short in YDYH_NEW_LONG or short in get_dict("new"):
                return short
        elif code.endswith("00"):
            short = code[:4]
            if short in YDYH_NEW_LONG or short in get_dict("new"):
                return short
    return code


def collect_stats(fc, code_field, area_field, admin_field, factor, digit, no_admin, include_sea, version):
    """
    用 arcpy.da.SearchCursor 累加面积。
    返回:
      stats: {admin: {group_code: area_sum}}
      admin_order: [admin1, admin2, ...]  分区顺序
      group_codes_seen: set  所有出现过的分组编码
      sea_excluded: int  被排除的海域图斑数
      unknown: {code: count}  未识别编码
    """
    import arcpy

    # 字段存在性预检(避免 SearchCursor 抛 RuntimeError)
    existing = {f.name for f in arcpy.ListFields(fc)}
    if code_field not in existing:
        print("[ERROR] 编码字段 '%s' 不存在于 %s。现有字段: %s" % (code_field, fc, sorted(existing)), file=sys.stderr)
        sys.exit(3)
    if area_field not in ("SHAPE@", "shape.geodesicarea") and area_field not in existing:
        print("[ERROR] 面积字段 '%s' 不存在于 %s。现有字段: %s" % (area_field, fc, sorted(existing)), file=sys.stderr)
        print("        提示:若要按几何面积统计,可用 --area-field SHAPE@", file=sys.stderr)
        sys.exit(3)
    if not no_admin and admin_field not in existing:
        print("[ERROR] 分区字段 '%s' 不存在于 %s。现有字段: %s" % (admin_field, fc, sorted(existing)), file=sys.stderr)
        print("        提示:若不需要按行政区分区,加 --no-admin 参数", file=sys.stderr)
        sys.exit(3)

    use_shape_geodesic = area_field in ("SHAPE@", "shape.geodesicarea")
    if use_shape_geodesic:
        cur_fields = ["SHAPE@", code_field, admin_field if not no_admin else "OID@"]
    else:
        cur_fields = [area_field, code_field, admin_field if not no_admin else "OID@"]

    stats = defaultdict(lambda: defaultdict(float))
    group_codes_seen = set()
    admin_order = []
    seen_admins = set()
    sea_excluded = 0
    unknown = {}

    with arcpy.da.SearchCursor(fc, cur_fields) as cur:
        for row in cur:
            area_raw = row[0]
            code = row[1]
            admin = "整层" if no_admin else (row[2] if row[2] else "(空)")

            if area_raw is None or code is None:
                continue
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

            code_str = merge_code(str(code).strip())

            # 海域排除(18~22、24；不含 23 其他土地)
            if not include_sea and is_sea_category(code_str):
                sea_excluded += 1
                continue

            # 编码合法性校验
            if code_to_name(code_str, version) is None:
                unknown[code_str] = unknown.get(code_str, 0) + 1
                continue

            # 全精度累加，仅在最终写 Excel/展示时 round（避免逐行舍入累积漂移）
            area_unit = area_m2 / factor
            admin_key = str(admin).strip() if admin else "整层"
            if admin_key not in seen_admins:
                seen_admins.add(admin_key)
                admin_order.append(admin_key)
            stats[admin_key][code_str] += area_unit
            group_codes_seen.add(code_str)

    return stats, admin_order, group_codes_seen, sea_excluded, unknown


def decompose_to_level(code, level, version):
    """编码 -> 指定级别的分组键(对应 CCTool DecomposeSummary)。

    level=1: 返回大类码(前2位)
    level=2: 返回中类码(前4位)
    level=3: 返回原码(归一化后)
    """
    code = merge_code(code)
    if level == 1:
        return code[:2] if len(code) >= 2 else code
    elif level == 2:
        return code[:4] if len(code) >= 4 else code[:2]
    return code


def build_group_order(group_codes_seen, level, version):
    """根据级别构建分组顺序。

    group_codes_seen 是完整编码集合,需先 decompose 到目标级别再去重排序。
    level=1: 大类按 01~24 固定顺序; level=2/3: 按编码升序。
    """
    # 先把完整编码 decompose 到目标级别
    level_codes = set()
    for code in group_codes_seen:
        lc = decompose_to_level(code, level, version)
        if lc:
            level_codes.add(lc)

    if level == 1:
        # 大类固定顺序(01~24),排除未出现的
        cat1_codes = ["%02d" % i for i in range(1, 25)]
        return [c for c in cat1_codes if c in level_codes]
    # 中类/小类按编码升序
    return sorted(level_codes)


def code_display(code, version):
    """编码 -> 显示用 "编码 名称"。"""
    name = code_to_name(code, version) or "?"
    return "%s %s" % (code, name)


def aggregate_by_level(stats, admin_order, level, version):
    """一次 O(A·C) 预聚合各分区与各分组的精准面积，替代多层嵌套扫描。"""
    admin_agg = {}
    col_totals = defaultdict(float)
    for admin in admin_order:
        row_map = defaultdict(float)
        for raw_code, area in stats[admin].items():
            gcode = decompose_to_level(raw_code, level, version)
            row_map[gcode] += area
            col_totals[gcode] += area
        admin_agg[admin] = row_map
    return admin_agg, col_totals


def write_excel(out, stats, admin_order, group_order, level, unit, digit, version,
                group_codes_seen, include_sea=False):
    """用 openpyxl 写 Excel(全程 ws.cell 定位,避免 append 游标错位)。"""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, Alignment
    except ImportError:
        print("[ERROR] 需要 openpyxl: pip install openpyxl", file=sys.stderr)
        sys.exit(4)

    wb = Workbook()
    ws = wb.active
    ws.title = "用地用海汇总"

    level_name = {1: "大类", 2: "中类", 3: "小类"}[level]

    # 标题区(用 cell 显式定位)
    ws.cell(row=1, column=1, value="国土空间规划用地用海%s面积汇总表" % level_name)
    ws.cell(row=2, column=1, value="面积单位:%s (小数 %d 位)" % (unit, digit))
    ws.cell(row=3, column=1, value="字典版本:%s | 汇总级别:%s | 海域类:%s" %
            (version, level_name, "纳入" if include_sea else "排除"))

    # 表头(第5行)
    HEADER_ROW = 5
    ws.cell(row=HEADER_ROW, column=1, value="分区/单位")
    for col_idx, gcode in enumerate(group_order, start=2):
        ws.cell(row=HEADER_ROW, column=col_idx, value=code_display(gcode, version))
    ws.cell(row=HEADER_ROW, column=len(group_order) + 2, value="合计")

    # 一次预聚合 O(A·C)
    admin_agg, col_totals = aggregate_by_level(stats, admin_order, level, version)

    # 数据行(第6行起)
    DATA_START = HEADER_ROW + 1
    row_idx = DATA_START
    for admin in admin_order:
        ws.cell(row=row_idx, column=1, value=admin)
        row_map = admin_agg[admin]
        row_total = 0.0
        for col_idx, gcode in enumerate(group_order, start=2):
            val = row_map.get(gcode, 0.0)
            ws.cell(row=row_idx, column=col_idx, value=round_safe(val, digit))
            row_total += val
        ws.cell(row=row_idx, column=len(group_order) + 2, value=round_safe(row_total, digit))
        row_idx += 1

    # 合计行
    ws.cell(row=row_idx, column=1, value="合计")
    grand_total = 0.0
    for col_idx, gcode in enumerate(group_order, start=2):
        col_total = col_totals.get(gcode, 0.0)
        ws.cell(row=row_idx, column=col_idx, value=round_safe(col_total, digit))
        grand_total += col_total
    ws.cell(row=row_idx, column=len(group_order) + 2, value=round_safe(grand_total, digit))

    wb.save(out)


def main():
    ap = argparse.ArgumentParser(description="用地用海面积汇总统计")
    ap.add_argument("--fc", required=True, help="输入要素类路径(必填)")
    ap.add_argument("--out", required=True, help="输出 Excel 路径(必填,.xlsx)")
    ap.add_argument("--code-field", default="DLBM", help="用地用海编码字段(默认 DLBM)")
    ap.add_argument("--area-field", default="MJ",
                    help="面积字段(默认 MJ;填 SHAPE@ 算椭球面积)")
    ap.add_argument("--unit", default="公顷", choices=list(UNIT_FACTOR.keys()),
                    help="面积单位(默认 公顷)")
    ap.add_argument("--digit", type=int, default=2, help="小数位(默认 2)")
    ap.add_argument("--level", type=int, default=1, choices=[1, 2, 3],
                    help="汇总级别 1=大类 / 2=中类 / 3=小类(默认 1)")
    ap.add_argument("--version", default="new", choices=["new", "old", "new_long"],
                    help="字典版本(默认 new)")
    ap.add_argument("--admin-field", default="XZQMC", help="行政/分区字段(默认 XZQMC)")
    ap.add_argument("--no-admin", action="store_true", help="不分区,整层汇总")
    ap.add_argument("--include-sea", action="store_true", help="海域类(18~22、24,不含23其他土地)纳入汇总")
    args = ap.parse_args()

    factor = UNIT_FACTOR[args.unit]

    print("=" * 55)
    print("[用地用海面积汇总]")
    print("  要素类   : %s" % args.fc)
    print("  编码字段 : %s" % args.code_field)
    print("  面积字段 : %s" % args.area_field)
    print("  单位     : %s (系数 %s)" % (args.unit, factor))
    print("  小数位   : %d" % args.digit)
    print("  汇总级别 : %d (%s)" % (args.level, {1: "大类", 2: "中类", 3: "小类"}[args.level]))
    print("  字典版本 : %s" % args.version)
    print("  分区字段 : %s%s" % (args.admin_field, "(不分)" if args.no_admin else ""))
    print("  海域处理 : %s" % ("纳入" if args.include_sea else "排除"))
    print("  输出     : %s" % args.out)
    print("=" * 55)

    stats, admin_order, group_codes_seen, sea_excluded, unknown = collect_stats(
        args.fc, args.code_field, args.area_field,
        args.admin_field, factor, args.digit, args.no_admin,
        args.include_sea, args.version
    )

    group_order = build_group_order(group_codes_seen, args.level, args.version)

    print("\n[统计结果]")
    print("  分区数     : %d" % len(admin_order))
    print("  分组类数   : %d (%s级)" % (len(group_order), {1: "大", 2: "中", 3: "小"}[args.level]))
    print("  排除海域   : %d 个图斑" % sea_excluded)
    print("  未识别编码 : %d 种" % len(unknown))
    if unknown:
        print("  未识别编码清单 (前 10 个):")
        for k, v in sorted(unknown.items(), key=lambda x: -x[1])[:10]:
            print("    %-15s : %d 个" % (k, v))

    # 预览(整层汇总，复用预聚合 O(A·C))
    _, preview_totals = aggregate_by_level(stats, admin_order, args.level, args.version)
    print("\n[汇总预览 - 整层]")
    for gcode in group_order[:12]:
        total = preview_totals.get(gcode, 0.0)
        if total > 0:
            print("  %-25s : %.*f %s" % (code_display(gcode, args.version), args.digit, total, args.unit))
    if len(group_order) > 12:
        print("  ...还有 %d 类" % (len(group_order) - 12))

    # 写 Excel
    write_excel(args.out, stats, admin_order, group_order, args.level,
                args.unit, args.digit, args.version, group_codes_seen,
                include_sea=args.include_sea)
    print("\n[完成] 汇总表已写入 %s" % args.out)


if __name__ == "__main__":
    main()
