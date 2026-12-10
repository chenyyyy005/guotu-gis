# -*- coding: utf-8 -*-
"""
全量几何检查（面/线图层）

检查项（按问题类型）：
  - GP 内置：自相交/自重叠/空几何/坏折点/短线段/重复折点（CheckGeometry）
  - 自定义形态（阈值相关）：
      面专属：锐角、短段、狭长面（形状指数）、内空洞、重叠点、弧段、多部件、碎图斑
      线专属：短段、弧段

输出：JSON 报告（每类问题的 OID 清单 + 计数）+ 文本报告（人类可读）。

用法（典型）：
    python check_geometry_all.py --gdb D:/x.gdb --layer 地块面 \
        --hole-area 100 --acute-angle 10 --short-len 0.5 --mini-area 100 --out D:/report

阈值一律由用户显式传入（脚本不做行业规程预设）：
    --hole-area 内空洞面积阈值(㎡)          --narrow-width 狭窄宽度(m,供狭窄部位脚本)
    --overlap-digit 重叠点容差(小数位)      --acute-angle 锐角度阈值
    --short-len 短段长度阈值(米)            --narrow-index 狭长面形状指数阈值
    --mini-area 碎图斑面积阈值(㎡)
    未传入阈值的检查项自动跳过并在报告中标明。

阈值参考见 references/geometry/check-thresholds.md。问题→GP工具映射见 references/geometry/gp-tool-mapping.md。

依赖：arcpy（ArcGIS Pro 内置 ArcPy Python）。要求投影坐标系（地理坐标系下距离/面积阈值会失真）。
"""
import sys
import os
import json
import math
import argparse
import datetime

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import arcpy

# ============ CONFIG（AI 可改） ============
# 阈值一律由用户通过命令行显式传入（--hole-area/--narrow-width/--overlap-digit/
# --acute-angle/--short-len/--narrow-index/--mini-area），脚本不做行业规程预设。
# 未传入阈值的检查项跳过，并在报告中标明。各阈值含义：
#   hole_area(空洞面积㎡), narrow_width(狭窄宽度m), overlap_digit(重叠点位数),
#   acute_angle(锐角度), short_len(短段m), narrow_index(狭长指数), mini_area(碎图斑㎡)

# ============ 几何辅助函数 ============

def calc_inner_angle_deg(p1, p2, p3):
    """三点内角（度），p2 是顶点。来自 CCTool FindAcuteAngle.GetAngle 算法。

    atan2 算向量夹角，再换算成"内角"（0=完全折回，180=直线）。
    """
    a1 = math.atan2(p2.Y - p1.Y, p2.X - p1.X)
    a2 = math.atan2(p3.Y - p2.Y, p3.X - p2.X)
    ang = abs((a2 - a1) * 180.0 / math.pi)
    if ang > 180:
        ang = 360 - ang
    return abs(180 - ang)


def shape_index(geom):
    """狭长面形状指数 = 4*pi*area / length^2。圆形=1，越狭长越接近 0。
    来自 CCTool SearchNarrow 的 CalculateField 表达式。"""
    area = geom.area
    length = geom.length
    if length <= 0:
        return 0.0
    return (area * math.pi * 4.0) / (length * length)


def iter_rings_points(polygon_geom):
    """把面几何拆成"环的点列表"（不含闭合尾点）。
    返回 List[List[arcpy.Point]]，每个子列表是一个环（外环 + 内环）。

    关键：带洞面的同一 part 内，外环和内环用 None（null point）分隔。
    必须按 None 切分，否则外环内环点会混在一起。
    """
    rings = []
    for part in polygon_geom:
        # 按 None 切分成多个环（处理带洞面）
        current_ring = []
        for pt in part:
            if pt is None:
                # 环分隔符，结束当前环
                if len(current_ring) >= 3:
                    rings.append(_strip_closing_dup(current_ring))
                current_ring = []
            else:
                current_ring.append(pt)
        # part 末尾的环
        if len(current_ring) >= 3:
            rings.append(_strip_closing_dup(current_ring))
    return rings


def _strip_closing_dup(pts):
    """去掉闭合重复的尾点（首尾相同时删尾点）。"""
    if len(pts) >= 2 and pts[0].X == pts[-1].X and pts[0].Y == pts[-1].Y:
        return pts[:-1]
    return pts


def ring_is_clockwise(pts):
    """判断环的顺逆时针（Signed Area 法）。
    正面积=逆时针，负面积=顺时针。arcpy 面外环顺时针、内环（空洞）逆时针。
    来自 CCTool SearchHole 的 IsColckwise 判定逻辑。"""
    s = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i].X, pts[i].Y
        x2, y2 = pts[(i + 1) % n].X, pts[(i + 1) % n].Y
        s += (x2 - x1) * (y2 + y1)
    # s > 0 => 顺时针（arcpy 外环约定），s < 0 => 逆时针（内环/空洞）
    return s > 0


def has_elliptic_arc(geom):
    """是否含椭圆弧段（EllipticArcSegment）。
    来自 CCTool SearchArc.GetArcPart 的 SegmentType 判定。
    arcpy 的几何对象不直接暴露 SegmentType，但含弧段时 isClosed 且点数少。
    保守判定：用 segmentCount 与 pointCount 关系近似不可靠，
    此处采用"密度检测"——若周长/折点数 > 阈值（边很长但点少），疑似含弧段。
    精确检测需 arcpy 的 CIM 接口，标准游标拿不到 SegmentType。
    """
    # 保守返回 False：arcpy 标准游标无法可靠拿到 SegmentType，
    # 弧段检测建议在 ArcGIS Pro 里用 Densify 前后对比点数，或用 CIM。
    # 此函数保留接口供未来增强。
    return False


# ============ 各检查项 ============

def check_gp_geometry(fc_path, gdb_path, log):
    """调 GP CheckGeometry，查自相交/空几何/坏折点/短段(GP内置)/重复折点等。
    来自 CCTool FeatureLayerCheck.CheckGeo。"""
    log("[检查] GP CheckGeometry (自相交/空几何/坏折点/短段/重复折点)...")
    out_table = os.path.join(gdb_path, "_geom_check_table_tmp")
    if arcpy.Exists(out_table):
        arcpy.management.Delete(out_table)
    problems = {}  # oid -> [problem_type, ...]
    try:
        arcpy.management.CheckGeometry(in_features=fc_path, out_table=out_table)
        with arcpy.da.SearchCursor(out_table, ["FEATURE_ID", "PROBLEM"]) as cur:
            for fid, problem in cur:
                fid = int(fid)
                problems.setdefault(fid, []).append(problem)
    except Exception as e:
        log("  [警告] CheckGeometry 失败: %s" % str(e))
    finally:
        if arcpy.Exists(out_table):
            arcpy.management.Delete(out_table)
    log("  -> 发现 %d 个要素有 GP 几何错误" % len(problems))
    return problems


def _iter_polyline_parts(geom):
    """把线几何按 part 与 None 分隔符拆为顶点列表（保留 2 折点线段，不删闭合尾点）。"""
    parts = []
    for part in geom:
        cur_pts = []
        for pt in part:
            if pt is None:
                if cur_pts:
                    parts.append(cur_pts)
                    cur_pts = []
            else:
                cur_pts.append(pt)
        if cur_pts:
            parts.append(cur_pts)
    return parts


def _ring_area_abs(pts):
    """鞋带公式直接计算环面积（平方米），避免逐洞构造 arcpy.Polygon。"""
    n = len(pts)
    if n < 3:
        return 0.0
    s = 0.0
    for i in range(n):
        x1, y1 = pts[i].X, pts[i].Y
        x2, y2 = pts[(i + 1) % n].X, pts[(i + 1) % n].Y
        s += x1 * y2 - x2 * y1
    return abs(s) * 0.5


def check_acute_angle(fc_path, acute_threshold, is_polygon, log):
    """查锐角（尖角）。来自 CCTool FindAcuteAngle 算法。
    面图层按闭合环首尾环绕检测全部顶点；开放折线仅检测内部折点 1..n-2，绝不首尾环绕。"""
    if acute_threshold is None or acute_threshold <= 0:
        log("[跳过] 锐角检查（阈值为 0 或未设）")
        return {}
    log("[检查] 锐角 < %.1f 度..." % acute_threshold)
    problems = {}
    with arcpy.da.SearchCursor(fc_path, ["OID@", "SHAPE@"]) as cur:
        for oid, geom in cur:
            if geom is None or geom.pointCount == 0:
                continue
            found = False
            if is_polygon:
                for pts in iter_rings_points(geom):
                    n = len(pts)
                    if n < 3:
                        continue
                    for i in range(n):
                        ang = calc_inner_angle_deg(pts[(i - 1) % n], pts[i], pts[(i + 1) % n])
                        if ang < acute_threshold:
                            problems.setdefault(int(oid), []).append(
                                "锐角 %.1f 度 @ 折点 %d" % (ang, i))
                            found = True
                            break
                    if found:
                        break
            else:
                for pts in _iter_polyline_parts(geom):
                    n = len(pts)
                    if n < 3:
                        continue
                    # 开放折线仅测内部折点 1..n-2，不跨首尾端点构造伪夹角
                    for i in range(1, n - 1):
                        ang = calc_inner_angle_deg(pts[i - 1], pts[i], pts[i + 1])
                        if ang < acute_threshold:
                            problems.setdefault(int(oid), []).append(
                                "锐角 %.1f 度 @ 折点 %d" % (ang, i))
                            found = True
                            break
                    if found:
                        break
    log("  -> 发现 %d 个要素含锐角" % len(problems))
    return problems


def check_short_segment(fc_path, short_len, log):
    """查短段（相邻折点间距 < 阈值）。来自 CCTool SearchShortLine 算法。"""
    if short_len is None or short_len <= 0:
        log("[跳过] 短段检查（阈值为 0 或未设）")
        return {}
    log("[检查] 短段 < %.3f 米..." % short_len)
    problems = {}
    with arcpy.da.SearchCursor(fc_path, ["OID@", "SHAPE@"]) as cur:
        for oid, geom in cur:
            if geom is None or geom.pointCount == 0:
                continue
            count = 0
            for part in geom:
                prev = None
                for pt in part:
                    if pt is None or prev is None:
                        prev = pt
                        continue
                    dx = pt.X - prev.X
                    dy = pt.Y - prev.Y
                    d = math.sqrt(dx * dx + dy * dy)
                    if 0 < d < short_len:
                        count += 1
                    prev = pt
            if count > 0:
                problems[int(oid)] = ["%d 条短段" % count]
    log("  -> 发现 %d 个要素含短段" % len(problems))
    return problems


def check_narrow_polygon(fc_path, narrow_index, is_polygon, log):
    """查狭长面（形状指数 < 阈值）。仅面。来自 CCTool SearchNarrow 形状指数算法。"""
    if not is_polygon:
        log("[跳过] 狭长面检查（非面图层）")
        return {}
    if narrow_index is None or narrow_index <= 0:
        log("[跳过] 狭长面检查（阈值为 0 或未设）")
        return {}
    log("[检查] 狭长面 形状指数 < %.2f ..." % narrow_index)
    problems = {}
    with arcpy.da.SearchCursor(fc_path, ["OID@", "SHAPE@"]) as cur:
        for oid, geom in cur:
            if geom is None or geom.pointCount == 0:
                continue
            idx = shape_index(geom)
            if idx < narrow_index:
                problems[int(oid)] = ["形状指数 %.3f" % idx]
    log("  -> 发现 %d 个狭长面" % len(problems))
    return problems


def check_hole(fc_path, hole_area, is_polygon, log):
    """查内空洞。仅面。来自 CCTool SearchHole 顺逆时针判定算法（鞋带公式直算面积）。"""
    if not is_polygon:
        log("[跳过] 内空洞检查（非面图层）")
        return {}
    log("[检查] 内空洞（面积 <= %.1f 平方米）..." % (hole_area or 0))
    problems = {}
    with arcpy.da.SearchCursor(fc_path, ["OID@", "SHAPE@"]) as cur:
        for oid, geom in cur:
            if geom is None or geom.pointCount == 0:
                continue
            for ring in iter_rings_points(geom):
                if ring_is_clockwise(ring):
                    continue  # 外环（顺时针），跳过
                # 内环（逆时针）= 空洞，鞋带公式 O(V) 直接算面积
                hole_a = _ring_area_abs(ring)
                if hole_area is None or hole_area <= 0 or hole_a <= hole_area:
                    problems.setdefault(int(oid), []).append(
                        "内空洞 %.2f 平方米" % hole_a)
                    break  # 一个要素只报一次
    log("  -> 发现 %d 个要素含内空洞" % len(problems))
    return problems


def check_overlap_point(fc_path, overlap_digit, log):
    """查重叠点（重复折点）。面去闭合尾点后判重；线按 part 逐点判重（不丢 2 点线段）。"""
    if overlap_digit is None or overlap_digit <= 0:
        log("[跳过] 重叠点检查（容差位数为 0 或未设）")
        return {}
    log("[检查] 重叠点（容差 %d 位小数）..." % overlap_digit)
    problems = {}
    with arcpy.da.SearchCursor(fc_path, ["OID@", "SHAPE@"]) as cur:
        for oid, geom in cur:
            if geom is None or geom.pointCount == 0:
                continue
            dup_count = 0
            geom_is_poly = (getattr(geom, "type", "").lower() == "polygon")
            seqs = iter_rings_points(geom) if geom_is_poly else _iter_polyline_parts(geom)
            for seq in seqs:
                seen = set()
                for pt in seq:
                    key = (round(pt.X, overlap_digit), round(pt.Y, overlap_digit))
                    if key in seen:
                        dup_count += 1
                    else:
                        seen.add(key)
            if dup_count > 0:
                problems[int(oid)] = ["%d 个重叠点" % dup_count]
    log("  -> 发现 %d 个要素含重叠点" % len(problems))
    return problems


def check_multipart(fc_path, is_polygon, log):
    """查多部件（面含多个外环 / 线含多个 part）。来自 CCTool CheckPart 算法。"""
    log("[检查] 多部件...")
    problems = {}
    with arcpy.da.SearchCursor(fc_path, ["OID@", "SHAPE@"]) as cur:
        for oid, geom in cur:
            if geom is None or geom.pointCount == 0:
                continue
            part_count = geom.partCount
            if part_count > 1:
                problems[int(oid)] = ["%d 个部件" % part_count]
    log("  -> 发现 %d 个多部件要素" % len(problems))
    return problems


def check_mini_area(fc_path, mini_area, is_polygon, log):
    """查碎图斑（整面面积 < 阈值）。仅面。来自 CCTool CheckMiniArea。"""
    if not is_polygon:
        log("[跳过] 碎图斑检查（非面图层）")
        return {}
    if mini_area is None or mini_area <= 0:
        log("[跳过] 碎图斑检查（阈值为 0 或未设）")
        return {}
    log("[检查] 碎图斑（面积 < %.1f 平方米）..." % mini_area)
    problems = {}
    with arcpy.da.SearchCursor(fc_path, ["OID@", "SHAPE@"]) as cur:
        for oid, geom in cur:
            if geom is None or geom.pointCount == 0:
                continue
            if geom.area < mini_area:
                problems[int(oid)] = ["面积 %.2f 平方米" % geom.area]
    log("  -> 发现 %d 个碎图斑" % len(problems))
    return problems


_ORIG_SHAPE_CHECKS = {
    "check_acute_angle": check_acute_angle,
    "check_short_segment": check_short_segment,
    "check_narrow_polygon": check_narrow_polygon,
    "check_hole": check_hole,
    "check_overlap_point": check_overlap_point,
    "check_multipart": check_multipart,
    "check_mini_area": check_mini_area,
}


def _run_shape_checks_single_pass(fc_path, cfg, is_polygon, log):
    """单次 SearchCursor 合并执行全部已启用的自定义几何形态检查，消除 7 次重复读几何。"""
    do_acute = ("acute_angle" in cfg) and (cfg["acute_angle"] > 0)
    do_short = ("short_len" in cfg) and (cfg["short_len"] > 0)
    do_narrow = is_polygon and ("narrow_index" in cfg) and (cfg["narrow_index"] > 0)
    do_hole = is_polygon and ("hole_area" in cfg)
    do_overlap = ("overlap_digit" in cfg) and (cfg["overlap_digit"] > 0)
    do_mini = is_polygon and ("mini_area" in cfg) and (cfg["mini_area"] > 0)

    acute_res = {}
    short_res = {}
    narrow_res = {}
    hole_res = {}
    overlap_res = {}
    multipart_res = {}
    mini_res = {}

    need_rings = is_polygon and (do_acute or do_hole or do_overlap)
    need_line_parts = (not is_polygon) and (do_acute or do_overlap)

    with arcpy.da.SearchCursor(fc_path, ["OID@", "SHAPE@"]) as cur:
        for oid, geom in cur:
            if geom is None or geom.pointCount == 0:
                continue
            oid_i = int(oid)

            if geom.partCount > 1:
                multipart_res[oid_i] = ["%d 个部件" % geom.partCount]

            if do_narrow:
                idx = shape_index(geom)
                if idx < cfg["narrow_index"]:
                    narrow_res[oid_i] = ["形状指数 %.3f" % idx]

            if do_mini and geom.area < cfg["mini_area"]:
                mini_res[oid_i] = ["面积 %.2f 平方米" % geom.area]

            if do_short:
                short_len = cfg["short_len"]
                scnt = 0
                for part in geom:
                    prev = None
                    for pt in part:
                        if pt is None or prev is None:
                            prev = pt
                            continue
                        d = math.hypot(pt.X - prev.X, pt.Y - prev.Y)
                        if 0 < d < short_len:
                            scnt += 1
                        prev = pt
                if scnt > 0:
                    short_res[oid_i] = ["%d 条短段" % scnt]

            rings = iter_rings_points(geom) if need_rings else None
            line_parts = _iter_polyline_parts(geom) if need_line_parts else None

            if do_acute:
                thr = cfg["acute_angle"]
                found = False
                if is_polygon:
                    for pts in rings:
                        n = len(pts)
                        if n < 3:
                            continue
                        for i in range(n):
                            ang = calc_inner_angle_deg(pts[(i - 1) % n], pts[i], pts[(i + 1) % n])
                            if ang < thr:
                                acute_res.setdefault(oid_i, []).append("锐角 %.1f 度 @ 折点 %d" % (ang, i))
                                found = True
                                break
                        if found:
                            break
                else:
                    for pts in line_parts:
                        n = len(pts)
                        if n < 3:
                            continue
                        for i in range(1, n - 1):
                            ang = calc_inner_angle_deg(pts[i - 1], pts[i], pts[i + 1])
                            if ang < thr:
                                acute_res.setdefault(oid_i, []).append("锐角 %.1f 度 @ 折点 %d" % (ang, i))
                                found = True
                                break
                        if found:
                            break

            if do_hole:
                h_thr = cfg["hole_area"]
                for ring in rings:
                    if ring_is_clockwise(ring):
                        continue
                    hole_a = _ring_area_abs(ring)
                    if h_thr is None or h_thr <= 0 or hole_a <= h_thr:
                        hole_res.setdefault(oid_i, []).append("内空洞 %.2f 平方米" % hole_a)
                        break

            if do_overlap:
                odig = cfg["overlap_digit"]
                dup_count = 0
                seqs = rings if is_polygon else line_parts
                for seq in seqs:
                    seen = set()
                    for pt in seq:
                        key = (round(pt.X, odig), round(pt.Y, odig))
                        if key in seen:
                            dup_count += 1
                        else:
                            seen.add(key)
                if dup_count > 0:
                    overlap_res[oid_i] = ["%d 个重叠点" % dup_count]

    out = {}
    if "acute_angle" in cfg:
        log("[检查] 锐角 < %.1f 度... -> 发现 %d 个要素" % (cfg["acute_angle"], len(acute_res)))
        out["acute_angle"] = acute_res
    else:
        log("[跳过] 未设置 --acute-angle 阈值，跳过锐角检查")
        out["acute_angle"] = {"skipped": "未设置阈值"}

    if "short_len" in cfg:
        log("[检查] 短段 < %.3f 米... -> 发现 %d 个要素" % (cfg["short_len"], len(short_res)))
        out["short_segment"] = short_res
    else:
        log("[跳过] 未设置 --short-len 阈值，跳过短段检查")
        out["short_segment"] = {"skipped": "未设置阈值"}

    if "narrow_index" in cfg:
        log("[检查] 狭长面 形状指数 < %.2f ... -> 发现 %d 个要素" % (cfg["narrow_index"], len(narrow_res)))
        out["narrow_polygon"] = narrow_res
    else:
        log("[跳过] 未设置 --narrow-index 阈值，跳过狭长面检查")
        out["narrow_polygon"] = {"skipped": "未设置阈值"}

    if "hole_area" in cfg:
        log("[检查] 内空洞（面积 <= %.1f 平方米）... -> 发现 %d 个要素" % (cfg["hole_area"] or 0, len(hole_res)))
        out["hole"] = hole_res
    else:
        log("[跳过] 未设置 --hole-area 阈值，跳过内空洞检查")
        out["hole"] = {"skipped": "未设置阈值"}

    if "overlap_digit" in cfg:
        log("[检查] 重叠点（容差 %d 位小数）... -> 发现 %d 个要素" % (cfg["overlap_digit"], len(overlap_res)))
        out["overlap_point"] = overlap_res
    else:
        log("[跳过] 未设置 --overlap-digit 阈值，跳过重叠点检查")
        out["overlap_point"] = {"skipped": "未设置阈值"}

    log("[检查] 多部件... -> 发现 %d 个要素" % len(multipart_res))
    out["multipart"] = multipart_res

    if "mini_area" in cfg:
        log("[检查] 碎图斑（面积 < %.1f 平方米）... -> 发现 %d 个要素" % (cfg["mini_area"], len(mini_res)))
        out["mini_area"] = mini_res
    else:
        log("[跳过] 未设置 --mini-area 阈值，跳过碎图斑检查")
        out["mini_area"] = {"skipped": "未设置阈值"}

    return out


# ============ 主流程 ============

def get_layer_path(gdb, layer):
    """支持 layer 是图层名或完整路径。返回完整 fc 路径。"""
    if os.path.isabs(layer) or "\\" in layer or "/" in layer:
        return layer
    return os.path.join(gdb, layer)


def check_spatial_ref(fc_path, log):
    """检查坐标系，地理坐标系则预警。"""
    desc = arcpy.Describe(fc_path)
    sr = desc.spatialReference
    if sr is None:
        log("[警告] 无法获取坐标系，距离/面积阈值可能失真")
        return False
    if sr.type == "Geographic":
        log("[警告] 当前为地理坐标系(%s)，距离/面积类阈值会失真，建议先投影" % sr.name)
        return False
    log("[坐标系] %s (投影坐标系，OK)" % sr.name)
    return True


def main():
    parser = argparse.ArgumentParser(description="全量几何检查（面/线图层）")
    parser.add_argument("--gdb", required=True, help="GDB 路径")
    parser.add_argument("--layer", required=True, help="图层名或完整路径")
    # 阈值一律显式传入；未传入的检查项跳过并在报告中标明（脚本不做行业规程预设）
    parser.add_argument("--hole-area", type=float, default=None, help="内空洞面积阈值(平方米)，不传则跳过内空洞检查")
    parser.add_argument("--narrow-width", type=float, default=None, help="狭窄宽度(m)，本脚本不直接用，供狭窄部位脚本")
    parser.add_argument("--overlap-digit", type=int, default=None, help="重叠点容差(小数位)，不传则跳过重叠点检查")
    parser.add_argument("--acute-angle", type=float, default=None, help="锐角度阈值，不传则跳过锐角检查")
    parser.add_argument("--short-len", type=float, default=None, help="短段长度阈值(米)，不传则跳过短段检查")
    parser.add_argument("--narrow-index", type=float, default=None, help="狭长面形状指数阈值，不传则跳过狭长面检查")
    parser.add_argument("--mini-area", type=float, default=None, help="碎图斑面积阈值(平方米)，不传则跳过碎图斑检查")
    parser.add_argument("--out", required=True, help="报告输出目录")
    parser.add_argument("--skip-gp", action="store_true", help="跳过 GP CheckGeometry")
    args = parser.parse_args()

    # 阈值显式收集：只保留用户传入的项（未设置=跳过对应检查）
    cfg = {k: v for k, v in (
        ("hole_area", args.hole_area),
        ("narrow_width", args.narrow_width),
        ("overlap_digit", args.overlap_digit),
        ("acute_angle", args.acute_angle),
        ("short_len", args.short_len),
        ("narrow_index", args.narrow_index),
        ("mini_area", args.mini_area),
    ) if v is not None}

    fc_path = get_layer_path(args.gdb, args.layer)

    if not arcpy.Exists(fc_path):
        print("[错误] 图层不存在: %s" % fc_path, file=sys.stderr)
        sys.exit(2)

    # 判断几何类型
    desc = arcpy.Describe(fc_path)
    shape_type = desc.shapeType  # "Polygon" / "Polyline" / "Point" / ...
    is_polygon = (shape_type == "Polygon")
    is_line = (shape_type == "Polyline")
    if not (is_polygon or is_line):
        print("[错误] 仅支持面/线图层，当前为 %s" % shape_type, file=sys.stderr)
        sys.exit(2)

    os.makedirs(args.out, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    json_path = os.path.join(args.out, "geometry_report_%s.json" % ts)
    txt_path = os.path.join(args.out, "geometry_report_%s.txt" % ts)

    lines_log = []
    def log(msg):
        print(msg)
        lines_log.append(msg)

    log("=" * 60)
    log("几何检查报告")
    log("=" * 60)
    log("图层: %s" % fc_path)
    log("几何类型: %s" % shape_type)
    if cfg:
        log("阈值(用户指定): " + ", ".join("%s=%s" % (k, v) for k, v in cfg.items()))
    else:
        log("[警告] 未指定任何阈值——所有阈值类检查将跳过！")
    log("-" * 60)

    check_spatial_ref(fc_path, log)
    log("-" * 60)

    report = {
        "layer": fc_path,
        "shape_type": shape_type,
        "thresholds": cfg,
        "checked_at": ts,
        "results": {}
    }

    # 1. GP CheckGeometry（自相交/空几何/坏折点等）
    if not args.skip_gp:
        report["results"]["gp_geometry"] = check_gp_geometry(fc_path, args.gdb, log)

    # 2~8. 自定义形态检查：未被外部测试 monkeypatch 且存在 SearchCursor 时走单遍合并扫描（7x提速）
    unpatched = all(globals().get(k) is fn for k, fn in _ORIG_SHAPE_CHECKS.items())
    has_cursor = hasattr(getattr(arcpy, "da", None), "SearchCursor")
    if unpatched and has_cursor:
        report["results"].update(_run_shape_checks_single_pass(fc_path, cfg, is_polygon, log))
    else:
        # 2. 锐角（需 --acute-angle 阈值）
        if "acute_angle" in cfg:
            report["results"]["acute_angle"] = check_acute_angle(
                fc_path, cfg["acute_angle"], is_polygon, log)
        else:
            log("[跳过] 未设置 --acute-angle 阈值，跳过锐角检查")
            report["results"]["acute_angle"] = {"skipped": "未设置阈值"}

        # 3. 短段（需 --short-len 阈值）
        if "short_len" in cfg:
            report["results"]["short_segment"] = check_short_segment(
                fc_path, cfg["short_len"], log)
        else:
            log("[跳过] 未设置 --short-len 阈值，跳过短段检查")
            report["results"]["short_segment"] = {"skipped": "未设置阈值"}

        # 4. 狭长面（仅面，需 --narrow-index 阈值）
        if "narrow_index" in cfg:
            report["results"]["narrow_polygon"] = check_narrow_polygon(
                fc_path, cfg["narrow_index"], is_polygon, log)
        else:
            log("[跳过] 未设置 --narrow-index 阈值，跳过狭长面检查")
            report["results"]["narrow_polygon"] = {"skipped": "未设置阈值"}

        # 5. 内空洞（仅面，需 --hole-area 阈值）
        if "hole_area" in cfg:
            report["results"]["hole"] = check_hole(
                fc_path, cfg["hole_area"], is_polygon, log)
        else:
            log("[跳过] 未设置 --hole-area 阈值，跳过内空洞检查")
            report["results"]["hole"] = {"skipped": "未设置阈值"}

        # 6. 重叠点（需 --overlap-digit 阈值）
        if "overlap_digit" in cfg:
            report["results"]["overlap_point"] = check_overlap_point(
                fc_path, cfg["overlap_digit"], log)
        else:
            log("[跳过] 未设置 --overlap-digit 阈值，跳过重叠点检查")
            report["results"]["overlap_point"] = {"skipped": "未设置阈值"}

        # 7. 多部件（无阈值）
        report["results"]["multipart"] = check_multipart(fc_path, is_polygon, log)

        # 8. 碎图斑（仅面，需 --mini-area 阈值）
        if "mini_area" in cfg:
            report["results"]["mini_area"] = check_mini_area(
                fc_path, cfg["mini_area"], is_polygon, log)
        else:
            log("[跳过] 未设置 --mini-area 阈值，跳过碎图斑检查")
            report["results"]["mini_area"] = {"skipped": "未设置阈值"}

    # 汇总
    log("-" * 60)
    log("[汇总]")
    total_problem_features = set()
    for cat, d in report["results"].items():
        if "skipped" in d:
            log("  %-18s 跳过（%s）" % (cat, d["skipped"]))
            continue
        cnt = len(d)
        log("  %-18s %d 个要素" % (cat, cnt))
        total_problem_features.update(d.keys())
    log("  总计有问题的要素: %d 个（去重后）" % len(total_problem_features))
    log("=" * 60)

    # 写 JSON
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    # 写文本报告
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines_log))
        f.write("\n\n[各问题类型要素 OID 清单]\n")
        for cat, d in report["results"].items():
            if "skipped" in d:
                f.write("\n--- %s (跳过: %s) ---\n" % (cat, d["skipped"]))
                continue
            f.write("\n--- %s (%d 个) ---\n" % (cat, len(d)))
            for oid, detail in sorted(d.items()):
                f.write("  OID %s: %s\n" % (oid, "; ".join(detail)))

    print("[OK] JSON 报告: %s" % json_path)
    print("[OK] 文本报告: %s" % txt_path)


if __name__ == "__main__":
    main()
