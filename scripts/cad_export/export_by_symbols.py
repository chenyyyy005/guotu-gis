# -*- coding: utf-8 -*-
"""
按渲染符号导出 CAD(主脚本)。

把 ArcGIS 图层按其渲染器(简单/唯一值/分级)的分类,导出为带 SOLID Hatch 填充和
真彩色(TrueColor)的 DXF 文件。"所见即所得"——Pro 里看到的颜色和分类,DWG/DXF 里保留。

技术路线:ezdxf(纯 Python)写 DXF。替代 CCTool 的 ACadSharp(C#)方案。
渲染器解析:读 .lyrx 的 JSON(layerDefinitions[0].renderer),不依赖 arcpy。

依赖(系统默认 Python):
    pip install ezdxf geopandas shapely

用法:
    python export_by_symbols.py \
        --input D:/x.gdb/图层名 或 D:/x.shp \
        --lyrx D:/x.lyrx \
        --output D:/out.dxf \
        [--version R2018] [--pattern SOLID] [--no-hatch] [--no-boundary] \
        [--target-crs EPSG:4528] [--list]

说明:
    --input   : 支持格式 <GDB路径>:<图层名> / 单文件 shp/geojson/geopackage
    --lyrx     : 该图层的 .lyrx 文件(含渲染器定义)。可选,无则全要素同色灰填充
    --output   : 输出 DXF 路径(.dxf)。要 DWG 用 ODA File Converter 转(见 references)
    --version  : DXF 版本 R2010/R2013/R2018,默认 R2018
    --pattern  : 填充图案名 SOLID(默认,实体填充)/ ANSI31 / HOUND 等
    --no-hatch : 不画 Hatch 填充,只画边界多段线
    --no-boundary : 不画边界多段线,只画 Hatch
    --target-crs : 投影到目标坐标系(如 EPSG:4528 CGCS2000 3度带)。不指定则用源 CRS
    --list     : 仅列出渲染器分类与颜色,不导出(配合 inspect_renderer.py 用)

退出码:0=成功, 1=参数错, 2=运行错, 3=依赖缺失
"""
import sys
import os
import json
import argparse

# Windows 终端 UTF-8
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# ============ 依赖检查 ============
try:
    import ezdxf
    from ezdxf.colors import RGB
except ImportError:
    sys.stderr.write("[ERR] 缺少 ezdxf,请先 pip install ezdxf\n")
    sys.exit(3)
try:
    import geopandas as gpd
    from shapely.geometry import Polygon, MultiPolygon
except ImportError:
    sys.stderr.write("[ERR] 缺少 geopandas/shapely,请先 pip install geopandas shapely\n")
    sys.exit(3)


# ============ CAD 图层名清洗 ============
def sanitize_layer_name(name):
    """CAD 图层名非法字符替换为 _,长度限 60。对应 CCTool SanitizeLayerName。"""
    if not name or not str(name).strip():
        return "Layer0"
    name = str(name)
    invalid = '<>"/\\:*?|,;=[]{}() '
    for c in invalid:
        name = name.replace(c, "_")
    if len(name) > 60:
        name = name[:60]
    return name


# ============ CIM 颜色解码 ============
DEFAULT_GRAY = (200, 200, 200, 255)

def cim_color_to_tuple(color_obj):
    """CIMRGBColor/CIMCMYKColor dict -> (R,G,B,A) or None"""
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
    if ctype == "CIMCMYColor":
        return None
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
    """CIMPolygonSymbol dict -> (R,G,B,A) or None。
    优先 SolidFill,次 HatchFill 的线色。"""
    if not polygon_symbol or not isinstance(polygon_symbol, dict):
        return None
    # Pro 3.x 导出的 .lyrx 中，symbol 被 CIMSymbolReference 包裹一层
    # 实际路径: symbol.symbol.symbolLayers[0].color (而非 symbol.symbolLayers[0].color)
    if polygon_symbol.get("type") == "CIMSymbolReference":
        polygon_symbol = polygon_symbol.get("symbol", {})
    layers = polygon_symbol.get("symbolLayers") or []
    # 优先 SolidFill
    for sl in layers:
        if sl.get("type") == "CIMSolidFill":
            c = cim_color_to_tuple(sl.get("color"))
            if c:
                return c
    # 次 HatchFill 的线色
    for sl in layers:
        if sl.get("type") == "CIMHatchFill":
            ls = sl.get("lineSymbol") or {}
            for sub in ls.get("symbolLayers", []) or []:
                if sub.get("type") == "CIMSolidStroke":
                    c = cim_color_to_tuple(sub.get("color"))
                    if c:
                        return c
    return None


# ============ 渲染器解析 -> (lookup_fn, field, default_color, labels) ============
def build_color_lookup(renderer):
    """解析 renderer dict,返回 (lookup_fn, field_name, default_color, labels_dict)。
    lookup_fn(field_value) -> (R,G,B,A) or None
    labels_dict: {field_value: class_label} (用于 CAD 图层命名)
    """
    if not renderer or not isinstance(renderer, dict):
        return (lambda v: None, None, DEFAULT_GRAY, {})

    rtype = renderer.get("type")

    # 简单渲染
    if rtype == "CIMSimpleRenderer":
        col = get_fill_color(renderer.get("symbol"))
        c = col or DEFAULT_GRAY
        return (lambda v: c, None, c, {})

    # 唯一值渲染
    if rtype == "CIMUniqueValueRenderer":
        fields = renderer.get("fields") or []
        field = fields[0] if fields else None
        mapping = {}
        labels = {}
        for g in renderer.get("groups", []) or []:
            for cls in g.get("classes", []) or []:
                col = get_fill_color(cls.get("symbol"))
                label = cls.get("label")
                for val in cls.get("values", []) or []:
                    fv = (val.get("fieldValues") or [None])[0]
                    if fv is not None:
                        mapping[str(fv)] = col
                        if label:
                            labels[str(fv)] = label
        use_default = renderer.get("useDefaultSymbol", False)
        default_col = get_fill_color(renderer.get("defaultSymbol")) if use_default else None

        def uv_lookup(v):
            if v is None:
                return default_col
            return mapping.get(str(v), default_col)

        return (uv_lookup, field, default_col or DEFAULT_GRAY, labels)

    # 分级渲染
    if rtype == "CIMClassBreaksRenderer":
        field = renderer.get("field")
        breaks = []
        labels = {}
        for b in renderer.get("breaks", []) or []:
            col = get_fill_color(b.get("symbol"))
            ub = b.get("upperBound")
            label = b.get("label")
            breaks.append((ub, col))
            if label and ub is not None:
                labels[str(ub)] = label

        def cb_lookup(v):
            try:
                d = float(v)
            except (TypeError, ValueError):
                return None
            for ub, col in breaks:
                if ub is None or d <= ub:
                    return col
            return None

        return (cb_lookup, field, DEFAULT_GRAY, labels)

    # 未知渲染器
    return (lambda v: None, None, DEFAULT_GRAY, {})


def load_renderer(lyrx_path):
    """从 .lyrx 读 renderer dict。返回 None 表示无渲染器。"""
    if not lyrx_path or not os.path.isfile(lyrx_path):
        return None
    try:
        with open(lyrx_path, "r", encoding="utf-8") as f:
            lyrx = json.load(f)
    except Exception as e:
        sys.stderr.write(f"[WARN] 读 lyrx 失败: {e}\n")
        return None
    layer_defs = lyrx.get("layerDefinitions") or []
    if not layer_defs:
        return None
    return layer_defs[0].get("renderer")


# ============ 图层名查找器 ============
def build_layer_name_getter(renderer, layer_name, color_lookup, field, labels):
    """返回 (layer_name_fn),入参 (field_value, color_tuple) -> CAD 图层名"""
    if not renderer:
        base = sanitize_layer_name(layer_name)
        return lambda fv, col: base

    rtype = renderer.get("type")
    if rtype == "CIMSimpleRenderer":
        base = sanitize_layer_name(layer_name)
        return lambda fv, col: base

    if rtype == "CIMUniqueValueRenderer":
        def uv_name(fv, col):
            if fv is None:
                return sanitize_layer_name(layer_name)
            key = str(fv)
            if key in labels and labels[key]:
                return sanitize_layer_name(labels[key])
            return sanitize_layer_name(f"{layer_name}_{key}")
        return uv_name

    if rtype == "CIMClassBreaksRenderer":
        cb_breaks = [
            (b.get("upperBound"), b.get("label") or "")
            for b in (renderer.get("breaks", []) or [])
        ]

        def cb_name(fv, col):
            if fv is None:
                return sanitize_layer_name(layer_name)
            try:
                d = float(fv)
            except (TypeError, ValueError):
                return sanitize_layer_name(layer_name)
            for idx, (ub, lbl) in enumerate(cb_breaks, start=1):
                if ub is None or d <= ub:
                    return sanitize_layer_name(lbl if lbl else f"{layer_name}_Class{idx}")
            return sanitize_layer_name(layer_name)
        return cb_name

    base = sanitize_layer_name(layer_name)
    return lambda fv, col: base


def color_hex_name(col):
    """(R,G,B,A) -> Fill_RRGGBB"""
    return f"Fill_{col[0]:02X}{col[1]:02X}{col[2]:02X}"


# ============ 输入解析 ============
def parse_input(input_path):
    """解析 --input 为 (data_source, layer_or_None)
    支持的格式:
      - 单文件: D:/x.shp / D:/x.geojson / D:/x.gpkg(无图层,单图层文件)
      - 多图层数据源:图层名: D:/x.gdb:LayerName / D:/x.gpkg:LayerName / D:/x.gdb/LayerName
    注意:Windows 盘符 D: 不算分隔(只匹配路径中的第二个及之后的冒号)。
    """
    p = input_path.strip()
    # 优先按冒号分隔(排除开头的盘符 D:)
    # 找最后一个不在第 2 位(盘符后)的冒号
    colon_idx = -1
    for i, c in enumerate(p):
        if c == ":" and i != 1:   # i==1 是 D: 这种盘符
            colon_idx = i
    if colon_idx > 0:
        src = p[:colon_idx]
        layer = p[colon_idx + 1:].strip() or None
        if layer:
            return src, layer
    return p, None


# ============ 几何 -> Hatch ============
def add_polygon_hatch(msp, poly, color_rgb, layer_name, pattern, draw_boundary, draw_hatch, existing_layers, doc):
    """shapely Polygon -> DXF 边界多段线 + SOLID Hatch。返回 (n_hatch, n_polyline)"""
    n_h = 0
    n_p = 0
    if poly is None or poly.is_empty:
        return 0, 0

    # 多部件拆分
    if isinstance(poly, MultiPolygon):
        for part in poly.geoms:
            nh, np_ = add_polygon_hatch(msp, part, color_rgb, layer_name, pattern,
                                        draw_boundary, draw_hatch, existing_layers, doc)
            n_h += nh
            n_p += np_
        return n_h, n_p

    if not isinstance(poly, Polygon):
        return 0, 0

    rgb3 = color_rgb[:3]

    # 建图层(带真彩色)
    if layer_name not in existing_layers:
        try:
            lyr = doc.layers.add(layer_name)
            lyr.rgb = RGB(*rgb3)
        except Exception:
            pass
        existing_layers.add(layer_name)

    # 外环坐标(shapely 自动闭合,去掉重复末点)
    ext = list(poly.exterior.coords)
    if len(ext) >= 2 and ext[0] == ext[-1]:
        ext = ext[:-1]
    if len(ext) < 3:
        return 0, 0

    # 边界多段线
    if draw_boundary:
        pl = msp.add_lwpolyline(ext, dxfattribs={"layer": layer_name, "closed": True})
        pl.rgb = RGB(*rgb3)
        n_p += 1

    # SOLID Hatch
    if draw_hatch:
        hatch = msp.add_hatch(dxfattribs={"layer": layer_name})
        if pattern and pattern.upper() != "SOLID":
            hatch.set_pattern_fill(pattern, angle=45, scale=1.0)
        else:
            # ezdxf API: 实体填充用 set_solid_fill()，不是 set_pattern_fill("SOLID")
            hatch.set_solid_fill()
        hatch.rgb = RGB(*rgb3)
        hatch.paths.add_polyline_path(ext, is_closed=True, flags=1)  # 外环
        # 内环(洞)
        for interior in poly.interiors:
            int_coords = list(interior.coords)
            if len(int_coords) >= 2 and int_coords[0] == int_coords[-1]:
                int_coords = int_coords[:-1]
            if len(int_coords) >= 3:
                hatch.paths.add_polyline_path(int_coords, is_closed=True, flags=0)  # 内环
        n_h += 1

    return n_h, n_p


# ============ main ============
def main():
    ap = argparse.ArgumentParser(description="按渲染符号导出 CAD (DXF + SOLID Hatch)")
    ap.add_argument("--input", required=True, help="输入:GDB路径:图层名 或 单文件 shp/geojson/gpkg")
    ap.add_argument("--lyrx", default=None, help="图层 .lyrx 文件(含渲染器),可选")
    ap.add_argument("--output", required=True, help="输出 DXF 路径")
    ap.add_argument("--version", default="R2018", choices=["R2010", "R2013", "R2018"], help="DXF 版本")
    ap.add_argument("--pattern", default="SOLID", help="填充图案: SOLID/ANSI31/HOUND/AR-CONC 等")
    ap.add_argument("--no-hatch", action="store_true", help="不画 Hatch 填充")
    ap.add_argument("--no-boundary", action="store_true", help="不画边界多段线")
    ap.add_argument("--target-crs", default=None, help="投影到目标 CRS,如 EPSG:4528")
    ap.add_argument("--list", action="store_true", help="仅列渲染分类与颜色,不导出")
    args = ap.parse_args()

    draw_boundary = not args.no_boundary
    draw_hatch = not args.no_hatch
    if not draw_boundary and not draw_hatch:
        sys.stderr.write("[ERR] --no-boundary 与 --no-hatch 不能同时用\n")
        sys.exit(1)

    # 1. 解析输入与渲染器（--list 模式直接读 .lyrx 返回，无需耗时加载全量几何）
    src, layer = parse_input(args.input)
    renderer = load_renderer(args.lyrx)
    if renderer:
        rtype = renderer.get("type", "Unknown")
        print(f"--> 渲染器: {rtype}")
    else:
        print("--> 无渲染器(未提供 lyrx 或读取失败),全要素同色灰填充")

    # 2. --list 模式: 仅打印分类与颜色，不加载几何/不导出
    if args.list:
        print("\n=== 渲染分类与颜色映射 ===")
        if renderer and renderer.get("type") == "CIMUniqueValueRenderer":
            fields = renderer.get("fields") or []
            print(f"分类字段: {fields[0] if fields else '(无)'}")
            for g in renderer.get("groups", []) or []:
                for cls in g.get("classes", []) or []:
                    col = get_fill_color(cls.get("symbol")) or DEFAULT_GRAY
                    label = cls.get("label", "")
                    vals = []
                    for v in cls.get("values", []) or []:
                        fv = (v.get("fieldValues") or [None])[0]
                        if fv is not None:
                            vals.append(str(fv))
                    colhex = f"#{col[0]:02X}{col[1]:02X}{col[2]:02X}"
                    print(f"  值={','.join(vals) or '(空)':<20} label={label:<20} 色={colhex} (RGBA={col})")
        elif renderer and renderer.get("type") == "CIMClassBreaksRenderer":
            print(f"分级字段: {renderer.get('field', '(无)')}")
            for b in renderer.get("breaks", []) or []:
                col = get_fill_color(b.get("symbol")) or DEFAULT_GRAY
                colhex = f"#{col[0]:02X}{col[1]:02X}{col[2]:02X}"
                print(f"  上界={b.get('upperBound'):<15} label={b.get('label',''):<20} 色={colhex}")
        elif renderer and renderer.get("type") == "CIMSimpleRenderer":
            col = get_fill_color(renderer.get("symbol")) or DEFAULT_GRAY
            print(f"  简单渲染,统一色: #{col[0]:02X}{col[1]:02X}{col[2]:02X} (RGBA={col})")
        else:
            print("  (无分类信息,全要素将用兜底灰)")
        print("\n[OK] --list 完成(未导出)")
        sys.exit(0)

    if not os.path.exists(src):
        sys.stderr.write(f"[ERR] 输入不存在: {src}\n")
        sys.exit(2)

    print(f"--> 读取: {src}" + (f" / 图层 {layer}" if layer else ""))

    # 3. 读几何(geopandas + pyogrio,支持 GDB/shp/geojson/gpkg)
    try:
        if layer:
            gdf = gpd.read_file(src, layer=layer)
        else:
            gdf = gpd.read_file(src)
    except Exception as e:
        sys.stderr.write(f"[ERR] 读几何失败: {e}\n")
        sys.exit(2)

    if len(gdf) == 0:
        sys.stderr.write("[ERR] 图层无要素\n")
        sys.exit(2)

    # 只保留面要素
    gdf = gdf[gdf.geometry.geom_type.isin(["Polygon", "MultiPolygon"])].copy()
    if len(gdf) == 0:
        sys.stderr.write("[ERR] 无面要素(仅支持 Polygon/MultiPolygon)\n")
        sys.exit(2)

    print(f"--> 面要素数: {len(gdf)}")
    print(f"--> 源 CRS: {gdf.crs}")

    # 4. 投影
    if args.target_crs and gdf.crs and str(gdf.crs).upper() != args.target_crs.upper():
        print(f"--> 投影到 {args.target_crs}")
        gdf = gdf.to_crs(args.target_crs)

    color_lookup, field, default_color, labels = build_color_lookup(renderer)
    layer_name_base = layer or os.path.splitext(os.path.basename(src))[0]
    layer_name_fn = build_layer_name_getter(renderer, layer_name_base, color_lookup, field, labels)

    # 5. 创建 DXF
    doc = ezdxf.new(args.version)
    msp = doc.modelspace()
    existing_layers = set()

    n_h_total = 0
    n_p_total = 0
    gminx = gminy = float("inf")
    gmaxx = gmaxy = float("-inf")

    # 6. 向量化数组遍历要素（避开逐行 gdf.iloc 开销）
    geoms = gdf.geometry.to_numpy()
    if field and field in gdf.columns:
        fvals = gdf[field].to_numpy()
    else:
        fvals = [None] * len(geoms)

    for geom, fv in zip(geoms, fvals):
        if geom is None or geom.is_empty:
            continue

        # 取色
        col = color_lookup(fv)
        if col is None:
            col = default_color if default_color else DEFAULT_GRAY

        # 图层名
        cad_layer = layer_name_fn(fv, col)
        if not cad_layer:
            cad_layer = color_hex_name(col)

        nh, np_ = add_polygon_hatch(
            msp, geom, col, cad_layer, args.pattern,
            draw_boundary, draw_hatch, existing_layers, doc
        )
        n_h_total += nh
        n_p_total += np_

        # 更新包络
        try:
            minx, miny, maxx, maxy = geom.bounds
            if minx < gminx: gminx = minx
            if miny < gminy: gminy = miny
            if maxx > gmaxx: gmaxx = maxx
            if maxy > gmaxy: gmaxy = maxy
        except Exception:
            pass

    # 8. 设初始视图(模型空间范围)
    if (gminx != float("inf") and gmaxx != float("-inf")
            and gmaxx > gminx and gmaxy > gminy):
        try:
            doc.header["$EXTMIN"] = (gminx, gminy, 0)
            doc.header["$EXTMAX"] = (gmaxx, gmaxy, 0)
        except Exception:
            pass

    # 9. 保存
    try:
        out_dir = os.path.dirname(os.path.abspath(args.output))
        if out_dir and not os.path.isdir(out_dir):
            os.makedirs(out_dir, exist_ok=True)
        doc.saveas(args.output)
    except Exception as e:
        sys.stderr.write(f"[ERR] 保存 DXF 失败: {e}\n")
        sys.exit(2)

    size = os.path.getsize(args.output)
    print(f"\n[OK] DXF 已生成: {args.output}")
    print(f"[OK] 文件大小: {size:,} 字节")
    print(f"[OK] DXF 版本: {args.version}")
    print(f"[OK] Hatch 实体: {n_h_total}")
    print(f"[OK] 边界多段线: {n_p_total}")
    print(f"[OK] CAD 图层数: {len(existing_layers)}")
    if existing_layers:
        sample = sorted(existing_layers)[:10]
        print(f"[OK] 图层示例: {', '.join(sample)}")
    print("\n提示: 要转 DWG,用 ODA File Converter(免费)或 AutoCAD 另存。详见 references/cad_export/ezdxf-hatch-guide.md")
    sys.exit(0)


if __name__ == "__main__":
    main()
