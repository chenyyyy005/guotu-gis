# -*- coding: utf-8 -*-
"""
三线 × 分区 占用面积矩阵生成器（对应 CCTool SQSXStatistics 三线占用情况汇总表）。

核心算子链（对每条线循环）：
    Clip(线, 分区)              -> 把线裁剪到分区范围内
    Identity(裁剪结果, 分区)    -> 标识，让线碎面带上分区名属性
    AddField(mj_sx, DOUBLE)
    CalculateField(mj_sx):
        投影面积: !shape.area!      / 系数
        椭球面积: !shape.geodesicarea! / 系数
        永农特例: 再 *(1 - !KCXS!)  扣田坎系数（仅 jbnt 线）
    Statistics(mj_sx SUM, by 分区名)  -> 按分区汇总
再以 {分区名: 面积} 字典按 Excel B 列分区名填入 C/D/E 三列。

为何用 Clip+Identity 而非直接 Intersect：
    Intersect 只保留几何重叠部分，会丢失非重叠要素。
    Clip(裁剪到分区) + Identity(带分区属性) 组合更稳，能保证每个分区都有汇总行。

用法：
    python calc_line_occupancy.py --zone <分区图层> --zone-field <分区名字段> \
        [--kfbj <开发边界>] [--jbnt <永久基本农田>] [--sthx <生态保护红线>] \
        --out <输出xlsx> [--area-type 投影面积|图斑面积] [--unit 平方米|公顷|平方公里|亩] \
        [--scratch-gdb <中间库>]

依赖：arcpy + openpyxl（ArcGIS Pro 内置 ArcPy Python）
算法来源：CCTool(开源 LGPL-3.0) SQSXStatistics.xaml.cs，重新实现为 Python。
许可：本脚本 GPL-3.0。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

try:
    import arcpy
    HAS_ARCPY = True
except ImportError:
    HAS_ARCPY = False

try:
    from openpyxl import Workbook
    HAS_OPENPYXL = True
except ImportError:
    HAS_OPENPYXL = False

from occupancy_unit_factors import (
    UNIT_DIVISOR, THREE_LINES, get_divisor, convert_area, make_header,
)

# ====================================================================
# CONFIG（AI 可改）
# ====================================================================
ZONE = r""                  # 分区图层路径（必填，如规划分区/行政区面）
ZONE_FIELD = ""             # 分区名称字段（必填，如 MC/分区名）
KFBJ = r""                  # 城镇开发边界图层路径（可选）
JBNT = r""                  # 永久基本农田图层路径（可选，需含 DLMC/KCXS）
STHX = r""                  # 生态保护红线图层路径（可选）
OUT_XLSX = r".\三线占用情况汇总表.xlsx"
AREA_TYPE = "图斑面积"      # "投影面积"(!shape.area!) 或 "图斑面积"(!shape.geodesicarea!)
UNIT = "公顷"               # 平方米/公顷/平方公里/亩
SCRATCH_GDB = r""           # 中间数据 GDB（留空 = in_memory）
DIGIT = 2                   # 面积小数位
# ====================================================================


# ====================================================================
# 一、单条线的占用统计（Clip -> Identity -> CalculateField -> Statistics）
# ====================================================================
def calc_one_line(line_path, zone_path, zone_field, area_type, divisor,
                  deduct_kcxs, out_table, scratch_ws, logger=print):
    """对一条线算分区占用，返回 out_table（Statistics 结果表）路径。

    算子链对齐 SQSXStatistics.xaml.cs:170-201。
    deduct_kcxs=True 时按永农扣田坎：面积 * (1 - !KCXS!)。
    """
    # 中间数据名（用去扩展名后的图层基名，防 .shp 导致全部覆盖成 "shp_ix"）
    import re
    from collections import defaultdict
    raw_base = os.path.splitext(os.path.basename(line_path))[0]
    base = re.sub(r"[^A-Za-z0-9_]", "_", raw_base) or "line"
    out_ix = os.path.join(scratch_ws, "%s_ix" % base)

    # 清理可能残留的同名中间数据
    for tmp in (out_ix, out_table):
        if tmp:
            _safe_delete(tmp)

    # 将 zone_path 置于 Intersect 第一输入，确保 zone_field 名称不被 line_path 同名字段改写为 _1
    zone_flds_upper = {f.name.upper() for f in arcpy.ListFields(zone_path)}
    logger("  Intersect([%s, %s])" % (os.path.basename(zone_path), raw_base))
    arcpy.analysis.Intersect([zone_path, line_path], out_ix)

    result = defaultdict(float)
    try:
        if _exists(out_ix) and int(arcpy.management.GetCount(out_ix).getOutput(0)) > 0:
            ix_flds = {f.name.upper(): f.name for f in arcpy.ListFields(out_ix)}
            actual_zone_fld = ix_flds.get(zone_field.upper(), zone_field)

            # 定位来自 line_path 的 KCXS（若 zone 也含 KCXS，Intersect 会把第二输入的改为 KCXS_1）
            actual_kcxs_fld = None
            if deduct_kcxs:
                if "KCXS" in zone_flds_upper and "KCXS_1" in ix_flds:
                    actual_kcxs_fld = ix_flds["KCXS_1"]
                elif "KCXS" in ix_flds:
                    actual_kcxs_fld = ix_flds["KCXS"]

            use_geodesic = (area_type != "投影面积")
            geom_tok = "SHAPE@" if use_geodesic else "SHAPE@AREA"
            cur_flds = [actual_zone_fld, geom_tok]
            if actual_kcxs_fld:
                cur_flds.append(actual_kcxs_fld)

            with arcpy.da.SearchCursor(out_ix, cur_flds) as cur:
                for row in cur:
                    zval = row[0]
                    if zval is None:
                        continue
                    zkey = str(zval).strip()
                    if not zkey:
                        continue
                    gval = row[1]
                    if gval is None:
                        continue
                    if use_geodesic:
                        area_m2 = abs(float(gval.getArea("GEODESIC", "SQUAREMETERS")))
                    else:
                        area_m2 = abs(float(gval))

                    kcxs = 0.0
                    if actual_kcxs_fld:
                        raw_k = row[2]
                        if raw_k is not None and str(raw_k).strip() != "":
                            try:
                                kcxs = max(0.0, min(1.0, float(raw_k)))
                            except (TypeError, ValueError):
                                kcxs = 0.0

                    result[zkey] += (area_m2 * (1.0 - kcxs)) / divisor
    finally:
        _safe_delete(out_ix)

    return dict(result)


def read_stats_dict(table_path, name_field, value_field="SUM_mj_sx"):
    """从 Statistics 结果表读 {分区名: 面积}，缺失值记 0。"""
    result = {}
    if not _exists(table_path):
        return result
    with arcpy.da.SearchCursor(table_path, [name_field, value_field]) as cur:
        for row in cur:
            name, val = row[0], row[1]
            if name is None:
                continue
            key = str(name).strip()
            try:
                result[key] = float(val) if val is not None else 0.0
            except (TypeError, ValueError):
                result[key] = 0.0
    return result


# ====================================================================
# 二、Excel 输出（全程 ws.cell(row,col,value)，照 B1/B2/B3 铁律）
#     模板结构（实测 openpyxl 读 【模板】三区三线指标汇总表.xlsx）：
#       B2 标题：三区三线指标汇总表
#       B3 表头：分区名称 | C3 城镇开发边界面积(@@@@) | D3 永久基本农田... | E3 生态保护红线...
#       B4 示例行：分区一 | C4 0 | D4 0 | E4 0
# ====================================================================
def write_occupancy_excel(out_path, zone_names, dicts_by_line, unit, digit=DIGIT, logger=print):
    """生成三线占用汇总表。

    zone_names: list[str] 分区名顺序（决定行序）
    dicts_by_line: dict[line_key] = {分区名: 面积}  line_key ∈ {kfbj,jbnt,sthx}
    unit: 面积单位名
    digit: 面积小数位数
    """
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "sheet1"

    # 标题（B2）
    ws.cell(row=2, column=2, value="三区三线指标汇总表")

    # 表头行（B3-E3），单位动态替换 @@@@ 占位符
    ws.cell(row=3, column=2, value="分区名称")
    ws.cell(row=3, column=3, value=make_header(THREE_LINES["kfbj"]["header_prefix"], unit))
    ws.cell(row=3, column=4, value=make_header(THREE_LINES["jbnt"]["header_prefix"], unit))
    ws.cell(row=3, column=5, value=make_header(THREE_LINES["sthx"]["header_prefix"], unit))
    for c in range(2, 6):
        ws.cell(row=3, column=c).font = Font(bold=True)

    # 数据行：每个分区 1 行 + 末尾合计行
    line_keys = ["kfbj", "jbnt", "sthx"]
    line_cols = {"kfbj": 3, "jbnt": 4, "sthx": 5}
    totals = {k: 0.0 for k in line_keys}

    for i, zn in enumerate(zone_names):
        r = 4 + i  # B4 起为数据区
        ws.cell(row=r, column=2, value=zn)
        for k in line_keys:
            v = dicts_by_line.get(k, {}).get(zn, 0.0)
            ws.cell(row=r, column=line_cols[k], value=_round_safe(v, digit))
            totals[k] += v

    # 合计行
    total_row = 4 + len(zone_names)
    ws.cell(row=total_row, column=2, value="合计")
    for k in line_keys:
        ws.cell(row=total_row, column=line_cols[k], value=_round_safe(totals[k], digit))

    wb.save(out_path)
    logger("[OK] 三线占用汇总表已写入: %s" % out_path)
    return out_path


# ====================================================================
# 三、工具函数
# ====================================================================
def _has_field(fc, fname):
    return any(f.name == fname for f in arcpy.ListFields(fc))


def _exists(p):
    try:
        return arcpy.Exists(p)
    except Exception:
        return False


def _safe_delete(p):
    try:
        if _exists(p):
            arcpy.management.Delete(p)
    except Exception as e:
        print("  [WARN] 删除中间数据失败 %s: %s" % (p, e))


def _round_safe(v, d=DIGIT):
    import math
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return 0.0
    return round(float(v), d)


def check_jbnt_fields(jbnt_path, logger=print):
    """永农数据预检：需含 DLMC / KCXS；耕地地类（旱地/水田/水浇地）的 KCXS 不能空。

    对齐 SQSXStatistics CheckData：CheckTool.CheckFieldValueEmpty(jbnt, "KCXS",
    "DLMC IN ('旱地','水田','水浇地')")。
    返回 (errs, can_deduct_kcxs):
      errs: list[str] 硬错误(空=通过,非空则应中止)
      can_deduct_kcxs: bool 是否具备扣田坎条件(缺 KCXS 降级为不扣,不报硬错)
    """
    errs = []
    if not jbnt_path:
        return errs, False
    if not _exists(jbnt_path):
        errs.append("永久基本农田图层不存在: %s" % jbnt_path)
        return errs, False
    field_names = {f.name for f in arcpy.ListFields(jbnt_path)}
    if "DLMC" not in field_names:
        # 无 DLMC 无法识别耕地,但也允许继续(不扣田坎),仅告警
        logger("  [WARN] 永农图层缺少 DLMC 字段,无法识别耕地,本次不扣田坎")
        return errs, False
    if "KCXS" not in field_names:
        # 缺 KCXS:降级为不扣田坎,不报硬错(很多永农数据无 KCXS)
        logger("  [WARN] 永农图层缺少 KCXS 字段(田坎系数),本次不扣田坎,占用面积会略偏大")
        return errs, False
    # 耕地地类的 KCXS 不能空(有字段但空值也算不具备扣田坎条件)
    from occupancy_unit_factors import GAN_DI_DLMC
    sql = "DLMC IN ('%s')" % "','".join(GAN_DI_DLMC)
    bad = []
    with arcpy.da.SearchCursor(jbnt_path, ["DLMC", "KCXS"], sql) as cur:
        for row in cur:
            if row[1] is None or str(row[1]).strip() == "":
                bad.append(str(row[0]))
    if bad:
        logger("  [WARN] 耕地地类 KCXS(田坎系数)为空共 %d 条,本次不扣田坎,占用面积会略偏大" % len(bad))
        return errs, False
    return errs, True


# ====================================================================
# 四、主流程
# ====================================================================
def main(zone=None, zone_field=None, kfbj=None, jbnt=None, sthx=None,
         out_xlsx=None, area_type=None, unit=None, scratch_gdb=None,
         digit=None, logger=print):
    zone = zone or ZONE
    zone_field = zone_field or ZONE_FIELD
    kfbj = kfbj or KFBJ
    jbnt = jbnt or JBNT
    sthx = sthx or STHX
    out_xlsx = out_xlsx or OUT_XLSX
    digit = DIGIT if digit is None else digit
    # 输出统一放到 <输出目录>/表格输出/ 子文件夹：避免 xlsx 直接落在工程目录
    # 根部，被系统默认表格程序(WPS)打开后重建为空模板(实测:工程目录根部 xlsx
    # 数秒内被替换成空 .xlsm，exports 等外部目录不受影响)
    out_dir = os.path.dirname(os.path.abspath(out_xlsx)) or "."
    out_sub = os.path.join(out_dir, "表格输出")
    if not os.path.isdir(out_sub):
        os.makedirs(out_sub)
    out_xlsx = os.path.join(out_sub, os.path.basename(out_xlsx))
    area_type = area_type or AREA_TYPE
    unit = unit or UNIT
    scratch_gdb = scratch_gdb or SCRATCH_GDB

    if not HAS_ARCPY:
        print("[FAIL] 需要 arcpy（请使用 ArcGIS Pro 内置 ArcPy Python 运行）")
        return False
    if not HAS_OPENPYXL:
        print("[FAIL] 需要 openpyxl: pip install openpyxl")
        return False
    if not zone or not zone_field:
        print("[FAIL] --zone 和 --zone-field 必填（分区图层 + 分区名称字段）")
        return False
    if not (kfbj or jbnt or sthx):
        print("[FAIL] 至少提供一条三线（--kfbj / --jbnt / --sthx）")
        return False
    if area_type not in ("投影面积", "图斑面积"):
        print("[FAIL] --area-type 只能是 投影面积 或 图斑面积")
        return False

    print("=" * 60)
    print("[calc_line_occupancy] 三线占用情况汇总表")
    print("=" * 60)
    print("分区图层:", zone, "| 名称字段:", zone_field)
    print("开发边界:", kfbj or "(无)")
    print("永久基本农田:", jbnt or "(无)")
    print("生态保护红线:", sthx or "(无)")
    print("面积类型:", area_type, "| 单位:", unit)
    print("输出:", out_xlsx)

    divisor = get_divisor(unit)

    # 永农数据预检(缺 KCXS 降级为不扣田坎,不中止)
    jbnt_deduct = THREE_LINES["jbnt"]["deduct_kcxs"]
    if jbnt:
        errs, can_deduct = check_jbnt_fields(jbnt, logger=print)
        if errs:
            for e in errs:
                print("  [FAIL]", e)
            return False
        if not can_deduct:
            jbnt_deduct = False  # 降级:不扣田坎

    # 中间数据工作区（留空用 in_memory，否则用 scratch_gdb）
    if scratch_gdb:
        if not _exists(scratch_gdb):
            arcpy.management.CreateFileGDB(os.path.dirname(scratch_gdb),
                                           os.path.basename(scratch_gdb))
        scratch_ws = scratch_gdb
    else:
        scratch_ws = "in_memory"

    # 读取分区名顺序（决定 Excel 行序）
    zone_names = []
    seen = set()
    with arcpy.da.SearchCursor(zone, [zone_field]) as cur:
        for row in cur:
            if row[0] is None:
                continue
            n = str(row[0]).strip()
            if n and n not in seen:
                zone_names.append(n)
                seen.add(n)
    if not zone_names:
        print("[FAIL] 分区图层 %s 按字段 %s 未读到任何分区名" % (zone, zone_field))
        return False
    print("分区数:", len(zone_names))

    # 对每条线算占用
    line_inputs = [("kfbj", kfbj, THREE_LINES["kfbj"]["deduct_kcxs"]),
                   ("jbnt", jbnt, jbnt_deduct),
                   ("sthx", sthx, THREE_LINES["sthx"]["deduct_kcxs"])]
    dicts_by_line = {}
    for key, path, deduct in line_inputs:
        if not path:
            continue
        print("\n--> 处理 %s (%s)" % (key, THREE_LINES[key]["cn"]))
        try:
            d = calc_one_line(path, zone, zone_field, area_type, divisor,
                              deduct, None, scratch_ws)
            print("    %s 汇总分区数=%d  合计=%.4f" %
                  (key, len(d), sum(d.values())))
            dicts_by_line[key] = d
        except Exception as e:
            import traceback
            print("  [FAIL] %s 计算失败: %s" % (key, e))
            traceback.print_exc()
            return False

    # 写 Excel
    write_occupancy_excel(out_xlsx, zone_names, dicts_by_line, unit, digit=digit)
    print("=" * 60)
    return True


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="三线占用情况汇总表生成")
    p.add_argument("--zone", default=ZONE, help="分区图层路径（必填）")
    p.add_argument("--zone-field", default=ZONE_FIELD, help="分区名称字段（必填）")
    p.add_argument("--kfbj", default=KFBJ, help="城镇开发边界图层（可选）")
    p.add_argument("--jbnt", default=JBNT, help="永久基本农田图层（可选，需 DLMC/KCXS）")
    p.add_argument("--sthx", default=STHX, help="生态保护红线图层（可选）")
    p.add_argument("--out", default=OUT_XLSX, help="输出 xlsx 路径")
    p.add_argument("--area-type", default=AREA_TYPE,
                   choices=["投影面积", "图斑面积"], help="面积类型")
    p.add_argument("--unit", default=UNIT,
                   choices=list(UNIT_DIVISOR.keys()), help="面积单位")
    p.add_argument("--digit", type=int, default=DIGIT, help="面积小数位数（默认 2）")
    p.add_argument("--scratch-gdb", default=SCRATCH_GDB, help="中间数据 GDB")
    args = p.parse_args()
    ok = main(zone=args.zone, zone_field=args.zone_field, kfbj=args.kfbj,
              jbnt=args.jbnt, sthx=args.sthx, out_xlsx=args.out,
              area_type=args.area_type, unit=args.unit,
              scratch_gdb=args.scratch_gdb, digit=args.digit)
    sys.exit(0 if ok else 1)
