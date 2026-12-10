# -*- coding: utf-8 -*-
"""
检查图层渲染器:输出渲染器类型 + 分类字段 + 字段值到颜色/标签的映射表。

用于导出 CAD 前的"预检":确认渲染器能被 export_by_symbols.py 正确解析,
看清楚会生成哪些 CAD 图层、每个图层什么颜色。

依赖(系统默认 Python):无(纯标准库读 JSON)

用法:
    python inspect_renderer.py --lyrx D:/x.lyrx
    python inspect_renderer.py --lyrx D:/x.lyrx --out D:/report.json

说明:
    --lyrx : ArcGIS Pro 导出的 .lyrx 文件(右键图层 -> 导出 -> 保存为图层文件)
    --out  : 可选,把映射表导出为 JSON(供 export_by_symbols.py 的 --list 对照)

退出码:0=成功, 1=参数错, 2=运行错
"""
import sys
import os
import json
import argparse

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


DEFAULT_GRAY = (200, 200, 200, 255)


def cim_color_to_tuple(color_obj):
    if not color_obj or not isinstance(color_obj, dict):
        return None
    ctype = color_obj.get("type")
    vals = color_obj.get("values", []) or []
    if ctype == "CIMRGBColor":
        if len(vals) < 3:
            return None
        r = max(0, min(255, int(round(vals[0]))))
        g = max(0, min(255, int(round(vals[1]))))
        b = max(0, min(255, int(round(vals[2]))))
        a_pct = vals[3] if len(vals) > 3 else 100
        a = max(0, min(255, int(round(a_pct * 255.0 / 100.0))))
        return (r, g, b, a)
    if ctype == "CIMCMYKColor":
        if len(vals) < 4:
            return None
        C, M, Y, K = vals[0] / 100.0, vals[1] / 100.0, vals[2] / 100.0, vals[3] / 100.0
        r = max(0, min(255, int(round(255 * (1 - C) * (1 - K)))))
        g = max(0, min(255, int(round(255 * (1 - M) * (1 - K)))))
        b = max(0, min(255, int(round(255 * (1 - Y) * (1 - K)))))
        a_pct = vals[4] if len(vals) > 4 else 100
        a = max(0, min(255, int(round(a_pct * 255.0 / 100.0))))
        return (r, g, b, a)
    if ctype == "CIMGrayColor":
        v = int(round(vals[0])) if vals else 128
        v = max(0, min(255, v))
        return (v, v, v, 255)
    return None


def get_fill_color(polygon_symbol):
    if not polygon_symbol or not isinstance(polygon_symbol, dict):
        return None
    # Pro 3.x 导出的 .lyrx 中，symbol 被 CIMSymbolReference 包裹一层
    # 实际路径: symbol.symbol.symbolLayers[0].color (而非 symbol.symbolLayers[0].color)
    if polygon_symbol.get("type") == "CIMSymbolReference":
        polygon_symbol = polygon_symbol.get("symbol", {})
    layers = polygon_symbol.get("symbolLayers") or []
    for sl in layers:
        if sl.get("type") == "CIMSolidFill":
            c = cim_color_to_tuple(sl.get("color"))
            if c:
                return c
    for sl in layers:
        if sl.get("type") == "CIMHatchFill":
            ls = sl.get("lineSymbol") or {}
            for sub in ls.get("symbolLayers", []) or []:
                if sub.get("type") == "CIMSolidStroke":
                    c = cim_color_to_tuple(sub.get("color"))
                    if c:
                        return c
    return None


def inspect_renderer(renderer):
    """返回 dict 报告"""
    report = {"renderer_type": None, "field": None, "classes": [], "default_color": None}
    if not renderer or not isinstance(renderer, dict):
        report["error"] = "无渲染器或格式不对"
        return report

    rtype = renderer.get("type")
    report["renderer_type"] = rtype

    if rtype == "CIMSimpleRenderer":
        col = get_fill_color(renderer.get("symbol")) or DEFAULT_GRAY
        report["classes"].append({
            "label": "(全部要素)",
            "values": ["*"],
            "color_rgba": list(col),
            "color_hex": f"#{col[0]:02X}{col[1]:02X}{col[2]:02X}",
        })
        return report

    if rtype == "CIMUniqueValueRenderer":
        fields = renderer.get("fields") or []
        report["field"] = fields[0] if fields else None
        for g in renderer.get("groups", []) or []:
            for cls in g.get("classes", []) or []:
                col = get_fill_color(cls.get("symbol")) or DEFAULT_GRAY
                vals = []
                for v in cls.get("values", []) or []:
                    fv = (v.get("fieldValues") or [None])[0]
                    if fv is not None:
                        vals.append(str(fv))
                report["classes"].append({
                    "label": cls.get("label", ""),
                    "values": vals,
                    "color_rgba": list(col),
                    "color_hex": f"#{col[0]:02X}{col[1]:02X}{col[2]:02X}",
                })
        if renderer.get("useDefaultSymbol"):
            dcol = get_fill_color(renderer.get("defaultSymbol"))
            if dcol:
                report["default_color"] = list(dcol)
        return report

    if rtype == "CIMClassBreaksRenderer":
        report["field"] = renderer.get("field")
        for b in renderer.get("breaks", []) or []:
            col = get_fill_color(b.get("symbol")) or DEFAULT_GRAY
            report["classes"].append({
                "label": b.get("label", ""),
                "upper_bound": b.get("upperBound"),
                "color_rgba": list(col),
                "color_hex": f"#{col[0]:02X}{col[1]:02X}{col[2]:02X}",
            })
        return report

    report["error"] = f"不支持的渲染器类型: {rtype}"
    return report


def load_renderer(lyrx_path):
    if not os.path.isfile(lyrx_path):
        return None
    with open(lyrx_path, "r", encoding="utf-8") as f:
        lyrx = json.load(f)
    layer_defs = lyrx.get("layerDefinitions") or []
    if not layer_defs:
        return None
    return layer_defs[0].get("renderer")


def main():
    ap = argparse.ArgumentParser(description="检查图层渲染器(导出 CAD 前预检)")
    ap.add_argument("--lyrx", required=True, help="图层 .lyrx 文件")
    ap.add_argument("--out", default=None, help="可选,导出 JSON 报告路径")
    args = ap.parse_args()

    if not os.path.isfile(args.lyrx):
        sys.stderr.write(f"[ERR] lyrx 文件不存在: {args.lyrx}\n")
        sys.exit(1)

    try:
        renderer = load_renderer(args.lyrx)
    except Exception as e:
        sys.stderr.write(f"[ERR] 读 lyrx 失败: {e}\n")
        sys.exit(2)

    report = inspect_renderer(renderer)

    # 打印人类可读报告
    print(f"=== 渲染器检查报告 ===")
    print(f"lyrx: {args.lyrx}")
    print(f"渲染器类型: {report.get('renderer_type', '(未知)')}")

    if report.get("error"):
        print(f"[!] {report['error']}")
        sys.exit(2)

    rtype = report.get("renderer_type")
    if rtype == "CIMUniqueValueRenderer":
        print(f"分类字段: {report.get('field', '(无)')}")
        print(f"\n分类数: {len(report['classes'])}")
        print(f"{'值':<20} {'label':<20} {'颜色':<12} RGBA")
        print("-" * 70)
        for c in report["classes"]:
            vals = ",".join(c["values"]) if c["values"] else "(空)"
            print(f"{vals:<20} {c['label']:<20} {c['color_hex']:<12} {c['color_rgba']}")
    elif rtype == "CIMClassBreaksRenderer":
        print(f"分级字段: {report.get('field', '(无)')}")
        print(f"\n分级数: {len(report['classes'])}")
        print(f"{'上界':<15} {'label':<20} {'颜色':<12} RGBA")
        print("-" * 70)
        for c in report["classes"]:
            ub = c.get("upper_bound")
            ubs = f"{ub}" if ub is not None else "(最大)"
            print(f"{ubs:<15} {c['label']:<20} {c['color_hex']:<12} {c['color_rgba']}")
    elif rtype == "CIMSimpleRenderer":
        print(f"\n简单渲染,全要素同色:")
        c = report["classes"][0]
        print(f"  颜色: {c['color_hex']}  RGBA: {c['color_rgba']}")

    if report.get("default_color"):
        dc = report["default_color"]
        print(f"\n兜底色(defaultSymbol): #{dc[0]:02X}{dc[1]:02X}{dc[2]:02X} {dc}")

    # 导出 JSON
    if args.out:
        try:
            with open(args.out, "w", encoding="utf-8") as f:
                json.dump(report, f, ensure_ascii=False, indent=2)
            print(f"\n[OK] JSON 报告: {args.out}")
        except Exception as e:
            sys.stderr.write(f"[ERR] 写 JSON 失败: {e}\n")
            sys.exit(2)

    print(f"\n[OK] 检查完成")
    sys.exit(0)


if __name__ == "__main__":
    main()
