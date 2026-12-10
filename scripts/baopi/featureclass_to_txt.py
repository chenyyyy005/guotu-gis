# -*- coding: utf-8 -*-
"""
要素类 -> 上报 TXT（支持 6 套格式：bptxt/gd/jsydbp/yzt/zf/zjgg）

用法（典型）：
    python featureclass_to_txt.py --gdb D:/x.gdb --layer 地块面 --format gd \
        --out D:/output --field-name 地块名称 --field-area 地块面积 \
        --field-code 地块编号 --field-map 图幅号 --field-dlmc 地类名称 --field-dlbm 地类编码

格式与字段映射关系详见 references/baopi/format-specs.md。
坐标顺序：默认 yx（Y 在前，即 北距,东距），ZF/PH 用 xy。可用 --xy-order 覆盖。

依赖：arcpy（ArcGIS Pro 内置 ArcPy Python）。
"""
import sys
import os
import argparse
import datetime

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# ============ CONFIG（AI 可改） ============
# 每套格式的默认参数（用户未传 --xxx 时套用）
FORMAT_DEFAULTS = {
    "bptxt":   {"xy_order": "yx", "j_prefix": True,  "digit": 3},
    "gd":      {"xy_order": "yx", "j_prefix": True,  "digit": 3},
    "jsydbp":  {"xy_order": "yx", "j_prefix": True,  "digit": 3},
    "yzt":     {"xy_order": "yx", "j_prefix": True,  "digit": 3},
    "zf":      {"xy_order": "xy", "j_prefix": True,  "digit": 6},  # 地理坐标高精度
    "zjgg":    {"xy_order": "yx", "j_prefix": True,  "digit": 3},
}

# 6 套格式的 [属性描述] 段模板（支持按坐标系/格式动态填充投影、分带、单位与精度）
PROPERTY_DESC = {
    "bptxt":  "[属性描述]\r\n"
              "记录日期={today}\r\n坐标系={crs_label}\r\n几度分带={band}\r\n"
              "投影类型={proj}\r\n计量单位={unit}\r\n带号={zone}\r\n精度={precision}\r\n转换参数=,,,,,,\r\n",
    "gd":     "[属性描述]\r\n格式版本号=\r\n数据产生单位=\r\n数据产生日期=\r\n"
              "坐标系={crs_label}\r\n几度分带={band}\r\n投影类型={proj}\r\n"
              "计量单位={unit}\r\n带号={zone}\r\n精度={precision}\r\n转换参数=,,,,,,\r\n",
    "jsydbp": "[属性描述]\r\n坐标系={crs_label}\r\n几度分带={band}\r\n"
              "投影类型={proj}\r\n计量单位={unit}\r\n带号={zone}\r\n精度={precision}\r\n"
              "转换参数=,,,,,,\r\n格式版本号=\r\n数据产生单位=\r\n数据产生日期=\r\n",
    "yzt":    "[属性描述]\r\n坐标系={crs_label}\r\n几度分带={band}\r\n"
              "投影类型={proj}\r\n计量单位={unit}\r\n带号={zone}\r\n精度={precision}\r\n转换参数=,,,,,,\r\n",
    "zf":     "[属性描述]\r\n坐标系={crs_label}\r\n几度分带={band}\r\n"
              "投影类型={proj}\r\n计量单位={unit}\r\n带号={zone}\r\n精度={precision}\r\n转换参数=,,,,,,\r\n",
    "zjgg":   "[属性描述]\r\n投影类型={proj}\r\n坐标系={crs_label}\r\n"
              "分带={band}\r\n带号={zone}\r\n",
}

# BPTXT 专用：[项目信息] 段（23 字段）
BPTXT_PROJECT_INFO = "[项目信息]\r\n" \
    "项目名称={p_name}\r\n勘测定界名称={p_kcdj}\r\n项目所在县区代码={p_code}\r\n" \
    "项目所在市县名称={p_county}\r\n项目类别={p_cat}\r\n项目投资额={p_invest}\r\n" \
    "开发用途={p_use}\r\n总用地面积={p_total}\r\n占用基本农田面积={p_farmland}\r\n" \
    "农用地面积={p_nong}\r\n耕地面积={p_geng}\r\n园地面积={p_yuan}\r\n" \
    "林地面积={p_lin}\r\n养殖水面面积={p_yang}\r\n其他农用地面积={p_qtn}\r\n" \
    "带K地类面积={p_k}\r\n建设用地面积={p_jianshe}\r\n未利用地面积={p_weili}\r\n" \
    "围填海面积={p_weitianhai}\r\n是否增减挂钩项目={p_zjgg}\r\n" \
    "是否属于增减挂钩中发展改革小城镇试点项目={p_zjgg_xz}\r\n" \
    "是否属于建设用地指标调整项目={p_zhibiao}\r\n备注={p_remark}\r\n"


def round_with_fill(value, digit):
    """仿 CCTool RoundWithFill：四舍五入到 digit 位，末位补零。"""
    try:
        return f"{float(value):.{digit}f}"
    except (ValueError, TypeError):
        return ""


def get_ring_points(polygon):
    """从 arcpy Polygon 提取 rings，每 ring 是 [(x,y),...] 列表。
    返回 [[(x,y),...], ...]（外环在前，内环/空洞在后）。"""
    rings = []
    try:
        # arcpy Polygon 的 part 访问
        for part in polygon:
            pts = []
            for p in part:
                if p is None:
                    # None 分隔多 part
                    if pts:
                        rings.append(pts)
                        pts = []
                    continue
                pts.append((p.X, p.Y))
            if pts:
                rings.append(pts)
    except Exception:
        # 退化情况：空几何
        pass
    return rings


def _unclosed_ring(ring):
    """去掉环末尾与起点重合的闭合重复点，返回非闭合顶点列表。"""
    pts = list(ring)
    while (
        len(pts) > 1
        and abs(pts[0][0] - pts[-1][0]) < 1e-9
        and abs(pts[0][1] - pts[-1][1]) < 1e-9
    ):
        pts.pop()
    return pts


def _signed_area2(ring):
    """鞋带公式计算 2 倍有符号面积：顺时针 < 0，逆时针 > 0。"""
    n = len(ring)
    if n < 3:
        return 0.0
    area2 = 0.0
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        area2 += (x1 * y2 - x2 * y1)
    return area2


def _point_in_ring(pt, ring):
    """射线法判断点是否在多边形环内部。"""
    x, y = pt
    inside = False
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            x_inter = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            if x < x_inter:
                inside = not inside
    return inside


def _ring_inside(inner, outer):
    """判断 inner 环是否位于 outer 环内部（用于区分外环与空洞内环）。"""
    if len(inner) < 3 or len(outer) < 3:
        return False
    if abs(_signed_area2(inner)) >= abs(_signed_area2(outer)):
        return False
    ox = [p[0] for p in outer]
    oy = [p[1] for p in outer]
    ix = [p[0] for p in inner]
    iy = [p[1] for p in inner]
    if min(ix) < min(ox) - 1e-9 or max(ix) > max(ox) + 1e-9:
        return False
    if min(iy) < min(oy) - 1e-9 or max(iy) > max(oy) + 1e-9:
        return False
    # 取首个不与外环顶点重合的测试点（兜底用首点）
    for pt in inner:
        if not any(abs(pt[0] - op[0]) < 1e-9 and abs(pt[1] - op[1]) < 1e-9 for op in outer):
            return _point_in_ring(pt, outer)
    return _point_in_ring(inner[0], outer)


def reshot_northwest(rings):
    """顶点从西北角起算重排（仿 ReshotMapPoint）：
    - 外环强制顺时针（area2 < 0），内环/空洞强制逆时针（area2 > 0）；
    - 反转方向时固定首点（西北角）在索引 0；
    - 返回非闭合顶点列表（闭合行由 build_coord_lines 统一追加）。"""
    cleaned = [_unclosed_ring(r) for r in rings]
    result = []
    for idx, ring in enumerate(cleaned):
        if len(ring) < 3:
            result.append(ring)
            continue
        # 统计包含当前环的其他环数：偶数=外环(CW)，奇数=内环空洞(CCW)
        depth = sum(
            1 for j, other in enumerate(cleaned)
            if j != idx and _ring_inside(ring, other)
        )
        is_hole = (depth % 2 == 1)

        # 找西北角索引（X 最小者中 Y 最大）
        min_x = min(p[0] for p in ring)
        candidates = [i for i, p in enumerate(ring) if abs(p[0] - min_x) < 1e-9]
        start = max(candidates, key=lambda i: ring[i][1])
        reordered = ring[start:] + ring[:start]

        # 方向校正：反转时保持西北角首点不变
        area2 = _signed_area2(reordered)
        if (not is_hole and area2 > 0) or (is_hole and area2 < 0):
            reordered = [reordered[0]] + list(reversed(reordered[1:]))
        result.append(reordered)
    return result


def format_coord(v, digit):
    return round_with_fill(v, digit)


def build_title_line(fmt, feat_fields, ring_count_total, rings):
    """按格式构造标题行。feat_fields 是 dict，键见 FIELD_KEYS。"""
    mj = feat_fields.get("area", "")
    bh = feat_fields.get("code", "")
    mc = feat_fields.get("name", "")
    lx = feat_fields.get("type", "面")
    tfh = feat_fields.get("map", "")
    dlmc = feat_fields.get("dlmc", "")
    dlbm = feat_fields.get("dlbm", "")
    yt = feat_fields.get("yt", dlmc)
    # 总点数 = 输出坐标总行数（每个环 n 个唯一顶点 + 1 行闭合点）
    total_pts = sum(len(_unclosed_ring(r)) + 1 for r in rings if _unclosed_ring(r))

    if fmt in ("bptxt",):
        # {点数},{面积},{编号},{名称},面,{图幅号},{用途},地上,@
        return f"{total_pts},{mj},{bh},{mc},面,{tfh},{yt},地上,@"
    if fmt in ("gd", "jsydbp"):
        # 点数,面积,编号,名称,类型,图幅号,地类名称,地类编码,@
        return f"{total_pts},{mj},{bh},{mc},{lx},{tfh},{dlmc},{dlbm},@"
    if fmt == "yzt":
        # 编号,名称,类型,,@
        return f"{bh},{mc},{lx},,@"
    if fmt == "zf":
        # 点数,名称,类型,用途,@
        return f"{total_pts},{mc},{lx},{yt},@"
    if fmt == "zjgg":
        # 点数,面积,,名称,,,,地类名称,@
        return f"{total_pts},{mj},,{mc},,,,{dlmc},@"
    raise ValueError(f"未知格式: {fmt}")


def build_coord_lines(fmt, rings, xy_order, j_prefix, digit):
    """构造坐标行列表。每个环先输出全部 n 个唯一顶点，再追加第 n+1 行闭合点回写起点。"""
    lines = []
    pt_idx = 1
    for part_no, ring in enumerate(rings, start=1):
        pts = _unclosed_ring(ring)
        if not pts:
            continue
        first_idx = pt_idx
        first_prefix = f"J{first_idx}" if j_prefix else f"{first_idx}"
        for j, (x, y) in enumerate(pts):
            prefix = f"J{pt_idx}" if j_prefix else f"{pt_idx}"
            xs = format_coord(x, digit)
            ys = format_coord(y, digit)
            c1, c2 = (ys, xs) if xy_order == "yx" else (xs, ys)
            if fmt == "zjgg":
                edge = ""
                if j > 0:
                    px, py = pts[j - 1]
                    edge = round_with_fill(((x - px) ** 2 + (y - py) ** 2) ** 0.5, digit)
                lines.append(f"{prefix},{c1},{c2},{edge},{part_no},")
            else:
                lines.append(f"{prefix},{part_no},{c1},{c2}")
            pt_idx += 1

        # 追加第 n+1 行闭合点（坐标与点号均回写本环起点）
        sx, sy = pts[0]
        sxs = format_coord(sx, digit)
        sys_ = format_coord(sy, digit)
        cc1, cc2 = (sys_, sxs) if xy_order == "yx" else (sxs, sys_)
        if fmt == "zjgg":
            px, py = pts[-1]
            close_edge = round_with_fill(((sx - px) ** 2 + (sy - py) ** 2) ** 0.5, digit)
            lines.append(f"{first_prefix},{cc1},{cc2},{close_edge},{part_no},")
        else:
            lines.append(f"{first_prefix},{part_no},{cc1},{cc2}")
    return lines


def detect_band_width(sr):
    """从投影坐标系名称或 EPSG 推断分带宽度（3 或 6）；地理坐标系返回空串。"""
    if sr is None or getattr(sr, "type", "") == "Geographic":
        return ""
    name = (getattr(sr, "name", "") or "").lower()
    if "6_degree" in name or "6degree" in name or "6度" in name:
        return "6"
    fc = getattr(sr, "factoryCode", None)
    if fc and (4491 <= fc <= 4512):
        return "6"
    return "3"


def get_zone_no(rings, xy_order, sr=None):
    """推断高斯克吕格带号：优先读投影 CRS 中央经线，次校验 8 位带号东距 X；无法判定时返回空串。"""
    if sr is not None and getattr(sr, "type", "") == "Geographic":
        return ""
    if sr is not None and getattr(sr, "type", "") == "Projected":
        cm = getattr(sr, "centralMeridian", None)
        if cm is not None and cm > 0:
            band = detect_band_width(sr)
            if band == "6":
                return str(int(round((float(cm) + 3.0) / 6.0)))
            return str(int(round(float(cm) / 3.0)))
    if not rings or not rings[0]:
        return ""
    x0, _y0 = rings[0][0]
    try:
        ax = abs(float(x0))
        # 仅当东距为 8 位带号坐标（如 38509997）时取前两位，避免误切 6 位无带号东距或经纬度
        if 10_000_000.0 <= ax < 100_000_000.0:
            return str(int(ax))[:2]
    except Exception:
        pass
    return ""


def build_header_meta(fmt, sr, zone_override, rings, xy_order, digit):
    """按格式与空间参考生成 [属性描述] 元信息字典。"""
    is_geo = (sr is not None and getattr(sr, "type", "") == "Geographic") or (
        fmt == "zf" and (sr is None or getattr(sr, "type", "") != "Projected")
    )
    if is_geo:
        precision = f"{10.0 ** (-digit):.{digit}f}" if digit > 0 else "0.000001"
        return {
            "crs_label": "2000国家大地坐标系",
            "band": "",
            "proj": "无",
            "unit": "度",
            "zone": zone_override or "",
            "precision": precision,
        }
    band = detect_band_width(sr) or "3"
    zone = zone_override or get_zone_no(rings, xy_order, sr=sr)
    if not zone:
        print("[WARN] 未能从坐标系或8位东距坐标自动识别带号，[属性描述] 带号已留空（可用 --zone 显式指定）",
              file=sys.stderr)
    precision = f"{10.0 ** (-digit):.{digit}f}" if digit > 0 else "0.001"
    return {
        "crs_label": "2000国家大地坐标系",
        "band": band,
        "proj": "高斯克吕格",
        "unit": "米",
        "zone": zone,
        "precision": precision,
    }


def calc_area_from_geometry(polygon):
    """几何面积（平方米）转公顷；地理坐标系自动用椭球面积。"""
    try:
        sr = getattr(polygon, "spatialReference", None)
        if sr is not None and getattr(sr, "type", "") == "Geographic":
            return abs(float(polygon.getArea("GEODESIC", "SQUAREMETERS"))) / 10000.0
        return abs(float(polygon.area)) / 10000.0
    except Exception:
        return 0.0


def read_feature_fields(row, field_names_map, feature):
    """从 row 读取字段值，几何面积回退。field_names_map: {逻辑键->实际字段名或空}。"""
    result = {}
    for key, fname in field_names_map.items():
        if fname:
            try:
                val = row.getValue(fname)
                if val is None:
                    val = ""
                # 面积字段特殊：shape_area 类自动 /10000
                if key == "area" and fname and "shape" in fname.lower() and "area" in fname.lower():
                    try:
                        val = float(val) / 10000.0
                    except (ValueError, TypeError):
                        pass
                result[key] = str(val) if val is not None else ""
            except Exception:
                result[key] = ""
        else:
            result[key] = ""
    return result


def main():
    ap = argparse.ArgumentParser(description="要素类 -> 上报 TXT")
    ap.add_argument("--gdb", required=True, help="输入 File GDB 路径")
    ap.add_argument("--layer", required=True, help="面要素图层名")
    ap.add_argument("--format", required=True,
                    choices=["bptxt", "gd", "jsydbp", "yzt", "zf", "zjgg"],
                    help="上报格式")
    ap.add_argument("--out", required=True, help="输出目录")
    ap.add_argument("--field-name", default="", help="名称字段")
    ap.add_argument("--field-area", default="", help="面积字段（空则按几何算）")
    ap.add_argument("--field-code", default="", help="编号字段")
    ap.add_argument("--field-type", default="", help="类型字段（空则固定'面'）")
    ap.add_argument("--field-map", default="", help="图幅号字段")
    ap.add_argument("--field-dlmc", default="", help="地类名称字段")
    ap.add_argument("--field-dlbm", default="", help="地类编码字段")
    ap.add_argument("--field-yt", default="", help="用途字段（空则用地类名称）")
    ap.add_argument("--xy-order", choices=["xy", "yx"], default="", help="坐标顺序（默认按格式）")
    ap.add_argument("--j-prefix", choices=["yes", "no"], default="", help="J 前缀（默认按格式）")
    ap.add_argument("--digit", type=int, default=None, help="小数位（默认按格式，支持传 0）")
    ap.add_argument("--area-digit", type=int, default=6, help="标题行面积小数位（默认 6）")
    ap.add_argument("--zone", default="", help="显式指定高斯克吕格带号（默认自动从投影 CRS 或 8 位东距识别）")
    ap.add_argument("--encoding", default="utf-8", help="输出编码（utf-8/gbk）")
    ap.add_argument("--merge", action="store_true", help="合并成一个 TXT（默认按名称字段分文件）")
    ap.add_argument("--open-folder", action="store_true", help="完成后打开输出目录")
    # BPTXT 项目信息头字段（可选，留空用默认）
    ap.add_argument("--p-name", default="", help="项目名称")
    ap.add_argument("--p-kcdj", default="", help="勘测定界名称")
    ap.add_argument("--p-code", default="", help="县区代码")
    ap.add_argument("--p-county", default="", help="市县名称")
    args = ap.parse_args()

    fmt = args.format
    defaults = FORMAT_DEFAULTS[fmt]
    xy_order = args.xy_order or defaults["xy_order"]
    j_prefix = (args.j_prefix == "yes") if args.j_prefix else defaults["j_prefix"]
    digit = defaults["digit"] if args.digit is None else args.digit

    if not os.path.isdir(args.gdb):
        print(f"[ERR] GDB 不存在: {args.gdb}", file=sys.stderr)
        sys.exit(2)
    os.makedirs(args.out, exist_ok=True)

    try:
        import arcpy
    except ImportError:
        print("[ERR] 需要 arcpy，请使用 ArcGIS Pro 内置 ArcPy Python 运行", file=sys.stderr)
        sys.exit(3)

    fc_path = os.path.join(args.gdb, args.layer)
    if not arcpy.Exists(fc_path):
        print(f"[ERR] 图层不存在: {fc_path}", file=sys.stderr)
        sys.exit(4)

    desc = arcpy.Describe(fc_path)
    shape_type = desc.shapeType
    if shape_type != "Polygon":
        print(f"[ERR] 仅支持面要素，当前为 {shape_type}", file=sys.stderr)
        sys.exit(5)

    field_map = {
        "name": args.field_name, "area": args.field_area, "code": args.field_code,
        "type": args.field_type, "map": args.field_map, "dlmc": args.field_dlmc,
        "dlbm": args.field_dlbm, "yt": args.field_yt,
    }

    today = datetime.datetime.now().strftime("%Y/%m/%d")
    created_files = []

    # 先扫一遍拿到带号和总数
    total_features = int(arcpy.GetCount_management(fc_path).getOutput(0))
    if total_features == 0:
        print(f"[WARN] 图层 {args.layer} 无要素，输出空 TXT", file=sys.stderr)

    # 收集每个"文件分组"的地块块；同时顺带采样首要素折点用于表头元信息（避免二次游标扫描）
    file_blocks = {}  # filename -> list of (title_line, coord_lines)
    sample_rings = []
    is_geo_sr = (
        desc.spatialReference is not None
        and getattr(desc.spatialReference, "type", "") == "Geographic"
    )

    with arcpy.da.SearchCursor(fc_path, ["SHAPE@"] + [v for v in field_map.values() if v]) as cur:
        for i, row in enumerate(cur, start=1):
            polygon = row[0]
            if polygon is None:
                continue
            rings = get_ring_points(polygon)
            if not sample_rings and rings and rings[0]:
                sample_rings = rings
            rings = reshot_northwest(rings)

            # 读属性
            feat_fields = {}
            fi = 1
            for key, fname in field_map.items():
                if fname:
                    val = row[fi]
                    fi += 1
                    if val is None:
                        val = ""
                    if key == "area":
                        if fname and "shape" in fname.lower() and "area" in fname.lower():
                            if is_geo_sr:
                                # 地理坐标系下 Shape_Area 单位是平方度，改用椭球公顷面积
                                val = calc_area_from_geometry(polygon)
                            else:
                                try:
                                    val = float(val) / 10000.0
                                except (ValueError, TypeError):
                                    pass
                        if val == "" or val == 0:
                            val = round_with_fill(calc_area_from_geometry(polygon), args.area_digit)
                        else:
                            val = round_with_fill(val, args.area_digit)
                    feat_fields[key] = str(val)
                else:
                    if key == "area":
                        feat_fields[key] = round_with_fill(calc_area_from_geometry(polygon), args.area_digit)
                    elif key == "type":
                        feat_fields[key] = "面"
                    else:
                        feat_fields[key] = ""

            # 自动名（名称字段为空时）
            if not feat_fields.get("name"):
                feat_fields["name"] = f"地块{i}"

            title_line = build_title_line(fmt, feat_fields, 0, rings)
            coord_lines = build_coord_lines(fmt, rings, xy_order, j_prefix, digit)
            block = title_line + "\r\n" + "\r\n".join(coord_lines) + "\r\n"

            # 文件分组
            if args.merge:
                fkey = args.layer
            elif feat_fields.get("name"):
                safe = "".join(c if c not in '<>:"/\\|?*' else "_" for c in feat_fields["name"])
                fkey = safe or args.layer
            else:
                fkey = args.layer

            file_blocks.setdefault(fkey, []).append(block)

    # 结合坐标系与首要素折点构建 [属性描述] 元信息（不再硬编码 38 带或投影米）
    header_meta = build_header_meta(fmt, desc.spatialReference, args.zone.strip(), sample_rings, xy_order, digit)

    # 组装每个文件
    for fkey, blocks in file_blocks.items():
        head = ""
        if fmt == "bptxt":
            head = BPTXT_PROJECT_INFO.format(
                p_name=args.p_name, p_kcdj=args.p_kcdj, p_code=args.p_code,
                p_county=args.p_county, p_cat="", p_invest="0", p_use="",
                p_total="0", p_farmland="0", p_nong="0", p_geng="0", p_yuan="0",
                p_lin="0", p_yang="0", p_qtn="0", p_k="0", p_jianshe="0",
                p_weili="0", p_weitianhai="0", p_zjgg="否", p_zjgg_xz="否",
                p_zhibiao="否", p_remark="",
            )
        if fmt in PROPERTY_DESC:
            head += PROPERTY_DESC[fmt].format(today=today, **header_meta)
        head += "[地块坐标]\r\n"

        full_txt = head + "".join(blocks)
        out_path = os.path.join(args.out, f"{fkey}.txt")
        enc = args.encoding
        with open(out_path, "w", encoding=enc, newline="") as f:
            f.write(full_txt)
        created_files.append(out_path)
        print(f"[OK] 已生成 {out_path}（{len(blocks)} 个地块）")

    print(f"[DONE] 共生成 {len(created_files)} 个 TXT 文件于 {args.out}")
    if args.open_folder:
        try:
            import subprocess
            if sys.platform.startswith("win"):
                subprocess.Popen(["explorer.exe", os.path.abspath(args.out)])
            else:
                subprocess.Popen(["xdg-open", args.out])
        except Exception:
            pass


if __name__ == "__main__":
    main()
