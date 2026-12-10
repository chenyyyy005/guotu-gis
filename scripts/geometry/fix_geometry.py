# -*- coding: utf-8 -*-
"""
统一几何修复入口（按问题类型分发）

支持的修复项（--fix 接逗号分隔）：
  - selfintersect   自相交/坏折点/空几何/短段(GP内置) -> RepairGeometry
  - hole            内空洞                            -> EliminatePolygonPart
  - minipolygon     碎图斑(整面太小)                  -> Eliminate
  - arc             弧段                              -> Densify
  - overlap-point   重叠点(清重复折点)                -> 游标重建几何
  - short-segment   短段(合并近点)                    -> 游标重建几何
  - acute-angle     锐角(切分,破坏性)                 -> 编辑切分

安全模式：默认 --mode copy（先复制到 <图层名>_几何修复 再改），避免误改原图层。
        --mode inplace 直接改原图层（谨慎，不可逆）。

用法（典型）：
    python fix_geometry.py --gdb D:/x.gdb --layer 地块面 \
        --fix selfintersect,hole,overlap-point --mode copy \
        --hole-area 100 --overlap-digit 3

阈值一律由用户显式传入（脚本不做行业规程预设）：
    --hole-area 内空洞面积阈值(㎡)          --overlap-digit 重叠点容差(小数位)
    --acute-angle 锐角度阈值                 --short-len 短段长度阈值(米)
    --mini-area 碎图斑面积阈值(㎡)           --densify-deviation 弧段加密偏差(米)
    某修复项所需阈值未设置时，该修复项自动跳过并提示。

阈值与 GP 工具映射详见 references/geometry/check-thresholds.md 与 references/geometry/gp-tool-mapping.md。

依赖：arcpy（ArcGIS Pro 内置 ArcPy Python）。
"""
import sys
import os
import math
import argparse
import datetime

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import arcpy

# ============ CONFIG（AI 可改） ============
# 阈值一律由用户通过命令行显式传入（--hole-area/--overlap-digit/--acute-angle/
# --short-len/--mini-area/--densify-deviation），脚本不做行业规程预设。
# 某修复项所需阈值未设置时，该修复项跳过并提示。
# 各阈值含义：
#   hole_area(空洞面积㎡), overlap_digit(重叠点位数), acute_angle(锐角度),
#   short_len(短段m), mini_area(碎图斑㎡), densify_deviation(弧段加密偏差m)
ALL_FIXES = ["selfintersect", "hole", "minipolygon", "arc",
             "overlap-point", "short-segment", "acute-angle"]

# 每项修复所需阈值（None=无需阈值）
FIX_NEEDS = {
    "selfintersect": None,
    "hole": "hole_area",
    "minipolygon": "mini_area",
    "arc": "densify_deviation",
    "overlap-point": "overlap_digit",
    "short-segment": "short_len",
    "acute-angle": "acute_angle",
}


def get_layer_path(gdb, layer):
    if os.path.isabs(layer) or "\\" in layer or "/" in layer:
        return layer
    return os.path.join(gdb, layer)


# ============ 几何辅助函数（与 check 脚本一致） ============

def calc_inner_angle_deg(p1, p2, p3):
    a1 = math.atan2(p2.Y - p1.Y, p2.X - p1.X)
    a2 = math.atan2(p3.Y - p2.Y, p3.X - p2.X)
    ang = abs((a2 - a1) * 180.0 / math.pi)
    if ang > 180:
        ang = 360 - ang
    return abs(180 - ang)


def iter_rings_points(polygon_geom):
    """把面几何拆成"环的点列表"（不含闭合尾点）。处理带洞面（None 分隔内外环）。"""
    rings = []
    for part in polygon_geom:
        current_ring = []
        for pt in part:
            if pt is None:
                if len(current_ring) >= 3:
                    rings.append(_strip_closing_dup(current_ring))
                current_ring = []
            else:
                current_ring.append(pt)
        if len(current_ring) >= 3:
            rings.append(_strip_closing_dup(current_ring))
    return rings


def _strip_closing_dup(pts):
    if len(pts) >= 2 and pts[0].X == pts[-1].X and pts[0].Y == pts[-1].Y:
        return pts[:-1]
    return pts


def point_on_line(from_pt, to_pt, distance):
    """从 from_pt 沿 to_pt 方向走 distance 的点。来自 CCTool CalPosition。"""
    dx = to_pt.X - from_pt.X
    dy = to_pt.Y - from_pt.Y
    d = math.sqrt(dx * dx + dy * dy)
    if d <= 0:
        return None
    return arcpy.Point(from_pt.X + distance * dx / d,
                       from_pt.Y + distance * dy / d)


# ============ 各修复项 ============

def fix_selfintersect(fc_path, cfg, log):
    """自相交/坏折点/空几何/短段(GP内置) -> RepairGeometry。"""
    log("[修复] RepairGeometry（自相交/坏折点/空几何/短段）...")
    # RepairGeometry 直接改输入
    arcpy.management.RepairGeometry(
        in_features=fc_path,
        delete_null="DELETE_NULL",   # 删除空几何要素
        validation_method="Esri"
    )
    log("  [OK] RepairGeometry 完成")


def fix_hole(fc_path, gdb, cfg, log):
    """内空洞 -> EliminatePolygonPart。需输出到新 fc。"""
    log("[修复] EliminatePolygonPart（消除 < %.1f 平方米的内空洞）..." % cfg["hole_area"])
    out_name = arcpy.ValidateTableName(os.path.basename(fc_path) + "_消空洞")
    out_path = os.path.join(gdb, out_name)
    if arcpy.Exists(out_path):
        arcpy.management.Delete(out_path)
    arcpy.management.EliminatePolygonPart(
        in_features=fc_path,
        out_feature_class=out_path,
        condition="AREA",                # 按面积消除
        part_area=cfg["hole_area"],     # < 此面积的部分被消除
        part_option="CONTAINED_ONLY"    # 只消除完全包含的洞
    )
    log("  [OK] 输出: %s" % out_path)
    return out_path


def fix_minipolygon(fc_path, gdb, cfg, log):
    """碎图斑 -> Eliminate（并入相邻最大面）。需面图层。"""
    log("[修复] Eliminate（消除 < %.1f 平方米的碎图斑）..." % cfg["mini_area"])
    desc = arcpy.Describe(fc_path)
    if desc.shapeType != "Polygon":
        log("  [跳过] 非面图层，不支持 Eliminate")
        return fc_path
    # Eliminate 要求输入是图层，且需先 Select 出碎面
    layer_name = "_elim_lyr_tmp"
    if arcpy.Exists(layer_name):
        arcpy.management.Delete(layer_name)
    lyr = arcpy.management.MakeFeatureLayer(fc_path, layer_name)
    arcpy.management.SelectLayerByAttribute(
        layer_name, "NEW_SELECTION", "SHAPE_Area < %f" % cfg["mini_area"])
    out_name = arcpy.ValidateTableName(os.path.basename(fc_path) + "_消碎")
    out_path = os.path.join(gdb, out_name)
    if arcpy.Exists(out_path):
        arcpy.management.Delete(out_path)
    try:
        arcpy.management.Eliminate(
            in_features=layer_name,
            out_feature_class=out_path,
            selection="AREA"
        )
        log("  [OK] 输出: %s" % out_path)
    finally:
        arcpy.management.Delete(layer_name)
    return out_path


def fix_arc(fc_path, cfg, log):
    """弧段 -> Densify（加密为折线）。直接改输入。"""
    log("[修复] Densify（加密弧段，偏差 %.3f 米）..." % cfg["densify_deviation"])
    arcpy.editing.Densify(
        in_features=fc_path,
        densification_method="OFFSET",
        max_deviation=cfg["densify_deviation"]
    )
    log("  [OK] Densify 完成")


def _split_part_by_none(part):
    """按 None 分隔符将 arcpy part 拆成多个独立环（保外环与内空洞分离，不合并破坏空洞）。"""
    rings = []
    cur = []
    for pt in part:
        if pt is None:
            if cur:
                rings.append(cur)
                cur = []
        else:
            cur.append(pt)
    if cur:
        rings.append(cur)
    return rings


def dedup_points_in_geom(geom, tolerance):
    """清除几何内的重复折点（距离 < tolerance）。
    严格按 None 分环保护内空洞；未发生删点时直接返回原 geom 对象，避免无意义 updateRow。"""
    if geom is None or geom.pointCount == 0:
        return geom
    sr = geom.spatialReference
    is_poly = (geom.type == "polygon")
    new_rings = []
    changed = False

    for part in geom:
        for ring in _split_part_by_none(part):
            if not ring:
                continue
            pts = list(ring)
            was_closed = False
            if is_poly and len(pts) >= 2 and pts[0].X == pts[-1].X and pts[0].Y == pts[-1].Y:
                pts = pts[:-1]
                was_closed = True

            cleaned = []
            prev = None
            ring_changed = False
            for pt in pts:
                if prev is not None and math.hypot(pt.X - prev.X, pt.Y - prev.Y) < tolerance:
                    ring_changed = True
                    continue
                cleaned.append(pt)
                prev = pt

            if is_poly:
                # 闭合边检查：末点与首点过近且删后仍 >= 3 个顶点则合并
                if len(cleaned) > 3 and math.hypot(cleaned[-1].X - cleaned[0].X, cleaned[-1].Y - cleaned[0].Y) < tolerance:
                    cleaned.pop()
                    ring_changed = True
                if len(cleaned) < 3:
                    # 防止退化，保留原环
                    new_rings.append(arcpy.Array(ring))
                    continue
                if ring_changed:
                    changed = True
                if was_closed or cleaned[0].X != cleaned[-1].X or cleaned[0].Y != cleaned[-1].Y:
                    cleaned.append(arcpy.Point(cleaned[0].X, cleaned[0].Y))
                new_rings.append(arcpy.Array(cleaned))
            else:
                if len(cleaned) < 2 and len(pts) >= 2:
                    cleaned = [pts[0], pts[-1]]
                if ring_changed:
                    changed = True
                if cleaned:
                    new_rings.append(arcpy.Array(cleaned))

    if not changed or not new_rings:
        return geom
    if is_poly:
        return arcpy.Polygon(arcpy.Array(new_rings), sr)
    return arcpy.Polyline(arcpy.Array(new_rings), sr)


def fix_overlap_point(fc_path, cfg, log):
    """重叠点 -> 游标清重复折点（容差 = 10^-digit）。直接改输入。"""
    tolerance = 0.5 * (10 ** (-cfg["overlap_digit"]))  # 3位 -> 0.0005m
    log("[修复] 清除重叠点（容差 %.6f 米，对应 %d 位小数）..."
        % (tolerance, cfg["overlap_digit"]))
    fixed = 0
    with arcpy.da.UpdateCursor(fc_path, ["OID@", "SHAPE@"]) as cur:
        for oid, geom in cur:
            if geom is None or geom.pointCount == 0:
                continue
            new_geom = dedup_points_in_geom(geom, tolerance)
            if new_geom is not geom:
                cur.updateRow([oid, new_geom])
                fixed += 1
    log("  [OK] 清除完成，共修 %d 个要素" % fixed)


def fix_short_segment(fc_path, cfg, log):
    """短段 -> 游标合并近点（距离 < short_len）。直接改输入。"""
    log("[修复] 合并短段（距离 < %.3f 米的近点合并）..." % cfg["short_len"])
    fixed = 0
    with arcpy.da.UpdateCursor(fc_path, ["OID@", "SHAPE@"]) as cur:
        for oid, geom in cur:
            if geom is None or geom.pointCount == 0:
                continue
            new_geom = dedup_points_in_geom(geom, cfg["short_len"])
            if new_geom is not geom:
                cur.updateRow([oid, new_geom])
                fixed += 1
    log("  [OK] 合并完成，共修 %d 个要素" % fixed)


def fix_acute_angle(fc_path, cfg, log):
    """锐角 -> 编辑切分（破坏性！）。

    来自 CCTool HandleAcuteAngle 算法：
    对每个锐角顶点 P2，在 P2->P1 和 P2->P3 方向各走 d_min 取两点 C1/C2，
    用 C1-C2 连线 Split 面。

    注意：arcpy 无直接 Split 面 GP（Edit 工具箱的 Split 针对线），
    此处用"在锐角顶点删除并重新三角化"的简化策略：直接删除锐角顶点，
    让相邻两点直连（消除尖刺）。这比 CCTool 的切分+合并简单，但效果近似。
    完整切分实现需 CIM/编辑会话，复杂度高。

    对线图层：直接删除产生锐角的中间折点。
    """
    acute_threshold = cfg["acute_angle"]
    log("[修复] 削除锐角（< %.1f 度，删除锐角顶点策略）..." % acute_threshold)
    fixed = 0
    with arcpy.da.UpdateCursor(fc_path, ["OID@", "SHAPE@"]) as cur:
        for oid, geom in cur:
            if geom is None or geom.pointCount == 0:
                continue
            sr = geom.spatialReference
            is_poly = (geom.type == "polygon")
            new_parts = []
            changed = False
            for part in geom:
                for ring in _split_part_by_none(part):
                    pts = list(ring)
                    if len(pts) < 3:
                        new_parts.append(arcpy.Array(pts))
                        continue
                    closed = False
                    if is_poly and pts[0].X == pts[-1].X and pts[0].Y == pts[-1].Y:
                        pts = pts[:-1]
                        closed = True
                    n = len(pts)
                    if n < 3:
                        new_parts.append(arcpy.Array(ring))
                        continue
                    keep = []
                    if is_poly:
                        for i in range(n):
                            ang = calc_inner_angle_deg(pts[(i - 1) % n], pts[i], pts[(i + 1) % n])
                            if ang < acute_threshold:
                                changed = True
                                continue
                            keep.append(pts[i])
                        if len(keep) < 3:
                            new_parts.append(arcpy.Array(ring))
                            continue
                        if closed:
                            keep.append(arcpy.Point(keep[0].X, keep[0].Y))
                    else:
                        # 开放折线仅削除内部锐角折点 1..n-2，保留起止端点
                        keep.append(pts[0])
                        for i in range(1, n - 1):
                            ang = calc_inner_angle_deg(pts[i - 1], pts[i], pts[i + 1])
                            if ang < acute_threshold:
                                changed = True
                                continue
                            keep.append(pts[i])
                        keep.append(pts[-1])
                    new_parts.append(arcpy.Array(keep))
            if changed and new_parts:
                if is_poly:
                    new_geom = arcpy.Polygon(arcpy.Array(new_parts), sr)
                else:
                    new_geom = arcpy.Polyline(arcpy.Array(new_parts), sr)
                cur.updateRow([oid, new_geom])
                fixed += 1
    log("  [OK] 削除完成，共修 %d 个要素" % fixed)
    log("  [提示] 锐角修复采用'删除顶点'策略（消除尖刺）。"
        "如需 CCTool 原版的'切分+合并'策略，需在 Pro 编辑会话手动操作。")


# ============ 主流程 ============

def main():
    parser = argparse.ArgumentParser(description="统一几何修复入口")
    parser.add_argument("--gdb", required=True, help="GDB 路径")
    parser.add_argument("--layer", required=True, help="图层名或路径")
    parser.add_argument("--fix", required=True,
                        help="逗号分隔的修复项: %s" % ",".join(ALL_FIXES))
    parser.add_argument("--mode", default="copy", choices=["copy", "inplace"],
                        help="copy=先复制再改(默认安全), inplace=直接改原图层(谨慎)")
    # 阈值一律显式传入；修复项所需阈值未设置时该项跳过（脚本不做行业规程预设）
    parser.add_argument("--hole-area", type=float, default=None, help="内空洞面积阈值(平方米)，hole 项需要")
    parser.add_argument("--overlap-digit", type=int, default=None, help="重叠点容差(小数位)，overlap-point 项需要")
    parser.add_argument("--acute-angle", type=float, default=None, help="锐角度阈值，acute-angle 项需要")
    parser.add_argument("--short-len", type=float, default=None, help="短段长度阈值(米)，short-segment 项需要")
    parser.add_argument("--mini-area", type=float, default=None, help="碎图斑面积阈值(平方米)，minipolygon 项需要")
    parser.add_argument("--densify-deviation", type=float, default=None, help="弧段加密偏差(米)，arc 项需要")
    parser.add_argument("--acute-move-distance", type=float, default=None, help="(预留)锐角切分移动距离，当前未使用")
    args = parser.parse_args()

    fixes = [f.strip() for f in args.fix.split(",") if f.strip()]
    invalid = [f for f in fixes if f not in ALL_FIXES]
    if invalid:
        print("[错误] 不支持的修复项: %s，支持: %s" % (invalid, ",".join(ALL_FIXES)),
              file=sys.stderr)
        sys.exit(2)

    # 阈值显式收集：只保留用户传入的项
    cfg = {k: v for k, v in (
        ("hole_area", args.hole_area),
        ("overlap_digit", args.overlap_digit),
        ("acute_angle", args.acute_angle),
        ("short_len", args.short_len),
        ("mini_area", args.mini_area),
        ("densify_deviation", args.densify_deviation),
        ("acute_move_distance", args.acute_move_distance),
    ) if v is not None}

    # 校验每个修复项的必需阈值
    missing = [f for f in fixes if FIX_NEEDS[f] is not None and FIX_NEEDS[f] not in cfg]
    if missing:
        need = {f: FIX_NEEDS[f].replace("_", "-") for f in missing}
        print("[警告] 以下修复项缺少阈值，将跳过: %s" % ", ".join(
            "%s(需--%s)" % (f, need[f]) for f in missing))
        fixes = [f for f in fixes if f not in missing]

    src_path = get_layer_path(args.gdb, args.layer)
    if not arcpy.Exists(src_path):
        print("[错误] 图层不存在: %s" % src_path, file=sys.stderr)
        sys.exit(2)

    # 模式处理：copy 先复制
    if args.mode == "copy":
        out_name = arcpy.ValidateTableName(os.path.basename(src_path) + "_几何修复")
        work_path = os.path.join(args.gdb, out_name)
        if arcpy.Exists(work_path):
            arcpy.management.Delete(work_path)
        arcpy.management.CopyFeatures(src_path, work_path)
        print("[模式] copy -> 工作副本: %s" % work_path)
        target = work_path
    else:
        print("[模式] inplace -> 直接修改原图层（不可逆！）")
        target = src_path

    print("=" * 60)
    print("几何修复")
    print("=" * 60)
    print("源: %s" % src_path)
    print("目标: %s" % target)
    print("修复项: %s" % ", ".join(fixes))
    print("阈值(用户指定): %s" % (", ".join("%s=%s" % (k, v) for k, v in cfg.items()) if cfg else "无"))
    print("-" * 60)

    # 按顺序执行修复
    # 注意：hole/minipolygon 输出到新 fc，需把后续修复的 target 切到新 fc
    for fix in fixes:
        if fix == "selfintersect":
            fix_selfintersect(target, cfg, print)
        elif fix == "hole":
            new_target = fix_hole(target, args.gdb, cfg, print)
            target = new_target  # 后续在消空洞结果上继续
        elif fix == "minipolygon":
            new_target = fix_minipolygon(target, args.gdb, cfg, print)
            target = new_target
        elif fix == "arc":
            fix_arc(target, cfg, print)
        elif fix == "overlap-point":
            fix_overlap_point(target, cfg, print)
        elif fix == "short-segment":
            fix_short_segment(target, cfg, print)
        elif fix == "acute-angle":
            fix_acute_angle(target, cfg, print)

    print("-" * 60)
    print("[OK] 全部修复完成")
    print("[OK] 最终结果: %s" % target)
    print("[提示] 建议重跑 check_geometry_all.py 验证问题数下降")


if __name__ == "__main__":
    main()
