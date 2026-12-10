# -*- coding: utf-8 -*-
"""
图层占用字段添加器（对应 CCTool IntersectStatistics 相交占比分析）。

给目标图层逐个叠加多个面图层，追加两个字段：
    <标记>MJ  重叠面积（按单位换算）
    <标记>ZB  占比 = 重叠面积 / 要素面积 * 比例系数

算子链（对每个叠加面层循环）：
    AddField(origin, 标记, LONG) + CalculateField(!OID!)      # 临时 ID
    Intersect([origin, overlay_layer], intersect)             # 求交
    AddField(intersect, 面积标记, DOUBLE)
    CalculateField(面积标记, !shape.area!)                    # 重叠面积
    Statistics(intersect, "面积标记 SUM", by 标记)            # 按要素 ID 汇总
    AlterField(统计表, SUM_面积标记 -> <标记>MJ)
    JoinField(origin, OID, 统计表, 标记, <标记>MJ)            # 连回原图层
    CalculateField(<标记>ZB, round(MJ/Shape.Area*比例, zbDigit))
    CalculateField(<标记>MJ, round(MJ/单位系数, mjDigit))

用法：
    python add_overlap_fields.py --origin <目标图层> \
        --overlays "图层A:标记A,图层B:标记B" \
        [--unit 平方米|公顷|平方公里|亩] [--pa 百分数|小数] \
        [--mj-digit 6] [--zb-digit 6] [--scratch-gdb <中间库>]

依赖：arcpy（ArcGIS Pro 内置 ArcPy Python）
算法来源：CCTool(开源 LGPL-3.0) IntersectStatistics.xaml.cs，重新实现为 Python。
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

from occupancy_unit_factors import UNIT_DIVISOR, get_divisor

# ====================================================================
# CONFIG（AI 可改）
# ====================================================================
ORIGIN = r""                       # 目标图层路径（要加占用字段的图层，必填）
OVERLAYS = "图层A:标记A,图层B:标记B"  # 叠加面图层列表，格式 路径:标记,路径:标记
UNIT = "公顷"                      # 面积单位（除数）
PA = "百分数"                      # 占比表达：百分数(*100) 或 小数(*1)
MJ_DIGIT = 6                      # 面积字段小数位
ZB_DIGIT = 6                      # 占比字段小数位
SCRATCH_GDB = r""                 # 中间数据 GDB（留空 = in_memory）
# ====================================================================


# ====================================================================
# 工具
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


def _oid_field(fc):
    """取图层 OBJECTID 字段名（Describe.OIDFieldName）。"""
    desc = arcpy.Describe(fc)
    return desc.OIDFieldName


def parse_overlays(spec):
    """解析 '路径A:标记A,路径B:标记B' -> [(路径, 标记), ...]。

    注意：Windows 路径含盘符冒号（如 D:\\\\x.shp），必须从右切最后一个冒号，
    否则 D:\\\\x.shp:YJJBNT 会被错切成 ('D', '\\\\x.shp:YJJBNT')。
    """
    result = []
    if not spec:
        return result
    for item in spec.split(","):
        item = item.strip()
        if not item or ":" not in item:
            continue
        # rsplit 从右切最后一个冒号，避开盘符冒号
        path, tag = item.rsplit(":", 1)
        path, tag = path.strip(), tag.strip()
        if path and tag:
            result.append((path, tag))
    return result


# ====================================================================
# 主流程：对单个叠加面层加占用字段
# ====================================================================
def add_one_overlap(origin, overlay_path, tag, unit_divisor, pa_xs,
                    mj_digit, zb_digit, scratch_ws, logger=print):
    """给 origin 叠加一个 overlay 面层，追加 <tag>MJ / <tag>ZB 两字段。

    高效实现：单次 Intersect(ONLY_FID) + 游标按原 OID 字典聚合 + AddFields + 单次 UpdateCursor，
    无需向源图层污染临时“标记”字段，并防 0 面积除零异常。
    """
    from collections import defaultdict
    import re

    mj_field = tag + "MJ"
    zb_field = tag + "ZB"
    safe_tag = re.sub(r"[^A-Za-z0-9_]", "_", tag) or "ov"
    intersect = os.path.join(scratch_ws, "intersect_%s" % safe_tag)

    # 清理同名旧字段（重跑不报错）
    existing = {f.name for f in arcpy.ListFields(origin)}
    to_del = [f for f in (mj_field, zb_field) if f in existing]
    if to_del:
        arcpy.management.DeleteField(origin, to_del)

    _safe_delete(intersect)

    logger("  Intersect([origin, %s], ONLY_FID)" % os.path.basename(overlay_path))
    arcpy.analysis.Intersect([origin, overlay_path], intersect, "ONLY_FID")

    # 汇总每个 origin OID 的重叠总面积（平方米）
    overlap_by_oid = defaultdict(float)
    try:
        if _exists(intersect) and int(arcpy.management.GetCount(intersect).getOutput(0)) > 0:
            ix_fields = [f.name for f in arcpy.ListFields(intersect)]
            fid_fields = [fn for fn in ix_fields if fn.upper().startswith("FID_")]
            if not fid_fields:
                raise RuntimeError("Intersect(ONLY_FID) 结果缺少 FID_* 字段: %s" % ix_fields)
            # Intersect([origin, overlay_path], ONLY_FID) 的首个 FID_* 固定对应 origin
            fid_origin = fid_fields[0]
            with arcpy.da.SearchCursor(intersect, [fid_origin, "SHAPE@AREA"]) as cur:
                for orig_oid, ov_area in cur:
                    if orig_oid is not None and ov_area is not None:
                        overlap_by_oid[int(orig_oid)] += float(ov_area)
    finally:
        _safe_delete(intersect)

    # 批量添加 <tag>MJ 与 <tag>ZB 字段
    try:
        arcpy.management.AddFields(origin, [[mj_field, "DOUBLE"], [zb_field, "DOUBLE"]])
    except Exception:
        arcpy.management.AddField(origin, mj_field, "DOUBLE")
        arcpy.management.AddField(origin, zb_field, "DOUBLE")

    # 单次 UpdateCursor 同时写入占比与换算后面积（零面积防除零，无重叠写 0.0）
    logger("  回写 %s / %s" % (mj_field, zb_field))
    with arcpy.da.UpdateCursor(origin, ["OID@", "SHAPE@AREA", mj_field, zb_field]) as cur:
        for row in cur:
            orig_oid = int(row[0])
            shape_area = float(row[1]) if row[1] is not None else 0.0
            ov = overlap_by_oid.get(orig_oid, 0.0)
            row[2] = round(ov / unit_divisor, mj_digit)
            row[3] = round((ov / shape_area) * pa_xs, zb_digit) if shape_area > 0.0 else 0.0
            cur.updateRow(row)

    return mj_field, zb_field


def main(origin=None, overlays=None, unit=None, pa=None,
         mj_digit=None, zb_digit=None, scratch_gdb=None, logger=print):
    origin = origin or ORIGIN
    overlays = overlays or OVERLAYS
    unit = unit or UNIT
    pa = pa or PA
    mj_digit = MJ_DIGIT if mj_digit is None else mj_digit
    zb_digit = ZB_DIGIT if zb_digit is None else zb_digit
    scratch_gdb = scratch_gdb or SCRATCH_GDB

    if not HAS_ARCPY:
        print("[FAIL] 需要 arcpy（请使用 ArcGIS Pro 内置 ArcPy Python 运行）")
        return False
    if not origin:
        print("[FAIL] --origin 必填（目标图层）")
        return False

    pairs = parse_overlays(overlays)
    if not pairs:
        print('[FAIL] --overlays 解析为空，格式 "路径:标记,路径:标记"')
        return False

    print("=" * 60)
    print("[add_overlap_fields] 图层占用字段添加")
    print("=" * 60)
    print("目标图层:", origin)
    print("叠加面层:")
    for p, t in pairs:
        print("  - %s -> %sMJ/%sZB" % (p, t, t))
    print("单位:", unit, "| 占比:", pa, "| MJ小数:", mj_digit, "| ZB小数:", zb_digit)

    divisor = get_divisor(unit)
    pa_xs = 100.0 if pa == "百分数" else 1.0

    if scratch_gdb:
        if not _exists(scratch_gdb):
            arcpy.management.CreateFileGDB(os.path.dirname(scratch_gdb),
                                           os.path.basename(scratch_gdb))
        scratch_ws = scratch_gdb
    else:
        scratch_ws = "in_memory"

    for overlay_path, tag in pairs:
        if not _exists(overlay_path):
            print("[FAIL] 叠加图层不存在: %s" % overlay_path)
            return False
        print("\n--> 叠加 %s (标记 %s)" % (overlay_path, tag))
        try:
            mj_f, zb_f = add_one_overlap(
                origin, overlay_path, tag, divisor, pa_xs,
                mj_digit, zb_digit, scratch_ws)
            print("    [OK] 已添加字段 %s / %s" % (mj_f, zb_f))
        except Exception as e:
            import traceback
            print("  [FAIL] 叠加失败: %s" % e)
            traceback.print_exc()
            return False
        finally:
            # 删临时 ID 字段
            if _has_field(origin, "标记"):
                try:
                    arcpy.management.DeleteField(origin, "标记")
                except Exception:
                    pass

    print("=" * 60)
    print("[OK] 全部占用字段已添加到:", origin)
    return True


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="图层占用字段添加")
    p.add_argument("--origin", default=ORIGIN, help="目标图层路径（必填）")
    p.add_argument("--overlays", default=OVERLAYS,
                   help='叠加面图层 "路径:标记,路径:标记"')
    p.add_argument("--unit", default=UNIT, choices=list(UNIT_DIVISOR.keys()))
    p.add_argument("--pa", default=PA, choices=["百分数", "小数"])
    p.add_argument("--mj-digit", type=int, default=MJ_DIGIT)
    p.add_argument("--zb-digit", type=int, default=ZB_DIGIT)
    p.add_argument("--scratch-gdb", default=SCRATCH_GDB)
    args = p.parse_args()
    ok = main(origin=args.origin, overlays=args.overlays, unit=args.unit,
              pa=args.pa, mj_digit=args.mj_digit, zb_digit=args.zb_digit,
              scratch_gdb=args.scratch_gdb)
    sys.exit(0 if ok else 1)
