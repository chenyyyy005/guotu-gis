# -*- coding: utf-8 -*-
"""
狭窄部位检查（面图层的细颈部位）

两条路径：
  路径 A（精确）：arcpy.topographic.IdentifyNarrowPolygons
    - 需 Esri Defense Mapping / Production Mapping 扩展
    - 脚本自动探测扩展可用性，有则用（精确识别真正的细颈）
    - 两次精筛（CCTool SearchNarrowPart 算法）：识别 -> 提取(split_type IN 0,2) -> 再识别
  路径 B（回退）：狭长面形状指数 4*pi*A/L^2 近似
    - 无扩展时自动降级
    - 只能粗筛"整体狭长"的面，可能漏报"整体不狭长但局部收窄"的真正细颈

用法（典型）：
    python check_narrow_part.py --gdb D:/x.gdb --layer 地块面 --min-width 1 --out D:/report

阈值与扩展依赖说明见 references/geometry/check-thresholds.md §2.2。

依赖：arcpy（ArcGIS Pro 内置 ArcPy Python）。要求投影坐标系。
"""
import sys
import os
import math
import json
import argparse
import datetime

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import arcpy


def get_layer_path(gdb, layer):
    if os.path.isabs(layer) or "\\" in layer or "/" in layer:
        return layer
    return os.path.join(gdb, layer)


def shape_index(geom):
    """形状指数 = 4*pi*area / length^2。圆形=1，越狭长越接近 0。"""
    area = geom.area
    length = geom.length
    if length <= 0:
        return 0.0
    return (area * math.pi * 4.0) / (length * length)


def try_identify_narrow_polygons(fc_path, out_fc, min_width, log):
    """尝试用 topographic.IdentifyNarrowPolygons（需扩展）。成功返回 True。

    探测策略：先看 arcpy.topographic 模块是否存在，再用 ListTools 确认工具可用，
    最后才调用（调用时可能因扩展未授权失败，由 except 捕获）。
    """
    try:
        # 第一道探测：arcpy.topographic 模块存在性
        if not hasattr(arcpy, "topographic"):
            log("  [探测] 无 arcpy.topographic 模块（缺 Defense/Production Mapping 扩展）")
            return False
        # 第二道探测：工具是否在工具列表里
        tool_name = "topographic.IdentifyNarrowPolygons"
        try:
            available = arcpy.ListTools(tool_name)
        except Exception:
            available = None
        if not available:
            log("  [探测] 工具 %s 不在可用工具列表（扩展未安装/未授权）" % tool_name)
            return False
        # 第三道：实际调用（扩展可能存在但未授权，此处会抛错）
        width_str = "%s Meters" % min_width
        arcpy.topographic.IdentifyNarrowPolygons(
            in_features=fc_path,
            out_feature_class=out_fc,
            minimum_width=width_str,
            minimum_length=width_str,
            taper_length="0 Meters"
        )
        return True
    except arcpy.ExecuteError as e:
        msg = str(e)
        if "not licensed" in msg.lower() or "extension" in msg.lower() or \
           "not found" in msg.lower() or "000800" in msg:
            log("  [探测] IdentifyNarrowPolygons 不可用（扩展未授权或未安装）: %s" % msg[:100])
            return False
        log("  [警告] IdentifyNarrowPolygons 执行错误: %s" % msg[:200])
        return False
    except Exception as e:
        msg = str(e)
        if "module" in msg.lower() and "topographic" in msg.lower():
            log("  [探测] 无 arcpy.topographic 模块（缺扩展）")
            return False
        log("  [警告] IdentifyNarrowPolygons 异常: %s" % msg[:200])
        return False


def fallback_narrow_by_shape_index(fc_path, min_width, fallback_index, log):
    """回退路径：用形状指数近似找狭长面。
    min_width 在此处只作参考（宽度越小越可能狭长），实际用可配置的形状指数阈值。"""
    log("  [回退] 用形状指数 4*pi*A/L^2 < %.4g 近似找狭长面..." % fallback_index)
    problems = {}
    with arcpy.da.SearchCursor(fc_path, ["OID@", "SHAPE@"]) as cur:
        for oid, geom in cur:
            if geom is None or geom.pointCount == 0:
                continue
            idx = shape_index(geom)
            if idx < fallback_index:
                problems[int(oid)] = idx
    return problems


def main():
    parser = argparse.ArgumentParser(description="狭窄部位检查（面图层）")
    parser.add_argument("--gdb", required=True, help="GDB 路径")
    parser.add_argument("--layer", required=True, help="面图层名或路径")
    parser.add_argument("--min-width", type=float, required=True,
                        help="最小宽度（米，必填；按项目规程显式传入，脚本不做行业阈值预设）")
    parser.add_argument("--fallback-index", type=float, default=0.3,
                        help="无扩展回退路径的形状指数阈值 4*pi*A/L^2（默认 0.3，可按规程调整）")
    parser.add_argument("--out", required=True, help="报告输出目录")
    parser.add_argument("--force-fallback", action="store_true",
                        help="强制用回退路径（形状指数近似），不尝试扩展")
    args = parser.parse_args()

    if args.min_width <= 0:
        print("[错误] --min-width 必须 > 0", file=sys.stderr)
        sys.exit(2)
    if args.fallback_index <= 0 or args.fallback_index > 1:
        print("[错误] --fallback-index 必须在 (0, 1] 范围内", file=sys.stderr)
        sys.exit(2)

    fc_path = get_layer_path(args.gdb, args.layer)
    if not arcpy.Exists(fc_path):
        print("[错误] 图层不存在: %s" % fc_path, file=sys.stderr)
        sys.exit(2)

    desc = arcpy.Describe(fc_path)
    if desc.shapeType != "Polygon":
        print("[错误] 狭窄部位检查仅支持面图层，当前为 %s" % desc.shapeType,
              file=sys.stderr)
        sys.exit(2)

    sr = desc.spatialReference
    if sr is None or sr.type == "Geographic":
        print("[警告] 地理坐标系下宽度阈值会失真，建议先投影", file=sys.stderr)

    os.makedirs(args.out, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")

    print("=" * 60)
    print("狭窄部位检查")
    print("=" * 60)
    print("图层: %s" % fc_path)
    print("最小宽度: %.2f 米" % args.min_width)
    print("坐标系: %s" % (sr.name if sr else "未知"))
    print("-" * 60)

    report = {
        "layer": fc_path,
        "min_width": args.min_width,
        "method": None,
        "checked_at": ts,
        "narrow_features": []
    }

    used_extension = False
    if not args.force_fallback:
        # 路径 A：尝试用 IdentifyNarrowPolygons（两次精筛，CCTool 算法）
        print("[路径 A] 尝试 IdentifyNarrowPolygons（精确）...")
        pass1_path = os.path.join(args.gdb, "_narrow_id1_tmp")
        pass2_path = os.path.join(args.gdb, "_narrow_id2_tmp")
        for p in [pass1_path, pass2_path]:
            if arcpy.Exists(p):
                arcpy.management.Delete(p)

        ok1 = try_identify_narrow_polygons(fc_path, pass1_path, args.min_width, print)
        if ok1 and arcpy.Exists(pass1_path):
            # 第一次识别成功，按 split_type IN (0,2) 提取
            pass1_sel = os.path.join(args.gdb, "_narrow_sel1_tmp")
            if arcpy.Exists(pass1_sel):
                arcpy.management.Delete(pass1_sel)
            try:
                arcpy.analysis.Select(
                    in_features=pass1_path,
                    out_feature_class=pass1_sel,
                    where_clause="split_type IN (0, 2)"
                )
                # 第二次精筛
                if int(arcpy.GetCount_management(pass1_sel)[0]) > 0:
                    ok2 = try_identify_narrow_polygons(
                        pass1_sel, pass2_path, args.min_width, print)
                # 收集结果（从第二次或第一次结果取 OID）
                result_fc = pass2_path if arcpy.Exists(pass2_path) else pass1_sel
                if arcpy.Exists(result_fc) and int(arcpy.GetCount_management(result_fc)[0]) > 0:
                    with arcpy.da.SearchCursor(result_fc, ["OID@", "SHAPE@"]) as cur:
                        for oid, geom in cur:
                            report["narrow_features"].append({
                                "oid": int(oid),
                                "area": geom.area if geom else None
                            })
                used_extension = True
                report["method"] = "IdentifyNarrowPolygons (extension, 两步精筛)"
            except Exception as e:
                print("  [警告] 精筛步骤出错，降级回退: %s" % str(e)[:150])
                used_extension = False
            finally:
                for p in [pass1_path, pass1_sel, pass2_path]:
                    if arcpy.Exists(p):
                        try:
                            arcpy.management.Delete(p)
                        except Exception:
                            pass
        else:
            used_extension = False

    if not used_extension:
        # 路径 B：回退用形状指数
        print("[路径 B] 回退到形状指数近似...")
        report["method"] = "形状指数近似 (fallback, 无扩展)"
        report["fallback_index"] = args.fallback_index
        problems = fallback_narrow_by_shape_index(
            fc_path, args.min_width, args.fallback_index, print)
        for oid, idx in problems.items():
            report["narrow_features"].append({"oid": oid, "shape_index": round(idx, 4)})

    print("-" * 60)
    print("[结果]")
    print("  使用方法: %s" % report["method"])
    print("  狭窄面数量: %d" % len(report["narrow_features"]))
    if not used_extension:
        print("  [提示] 回退路径只能粗筛整体狭长面，可能漏报局部细颈。")
        print("         精确检查需安装 Defense/Production Mapping 扩展。")
    print("=" * 60)

    # 写 JSON
    json_path = os.path.join(args.out, "narrow_part_report_%s.json" % ts)
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print("[OK] JSON 报告: %s" % json_path)


if __name__ == "__main__":
    main()
