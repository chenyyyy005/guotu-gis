# -*- coding: utf-8 -*-
"""
面要素 → 界址点成果表 Excel（纯几何驱动 + 可选点面结合）。

对应 CCTool ExportBoundaryPoints.xaml.cs（纯几何驱动）+ CreateJZDB2.xaml.cs（点面结合）。

功能：
  1. 读面要素所有部件(part)的环折点，【保留 part 边界】
     - 部件内第一个环=外环，None 分隔的后续环=内环（带洞）
     - 多部件面：多个部件，每个部件都是独立外环语义（历史缺陷已修复）
  2. 用 reorder_boundary_points.reorder_polygon_parts 按部件独立做
     西北角起算 + 外环顺/内环逆重排
  3. 导出界址点成果表 Excel：
     - 简洁版(simple)：点号|纵坐标|横坐标|距离|备注（默认）
     - 多页版(multi)：  序号|点号|坐标x(m)/y(m)|边长，每页 36 点分页
  4. 编号规则(--sequence，对齐 CCTool ExportBoundaryPoints.xaml.cs 行 255-268)：
     - 点号列始终全局连续编号 J1..Jn（跨环续号，环末闭合行点号写回该环首点号）
     - 序号列(multi 版)：按点号排序=全局点序号(默认)；按部件号排序=环号(每环所有点同号)
  5. 可选点面结合(--points)：面折点与点图层按坐标(3位小数)匹配，
     匹配成功的点备注列取点图层 JZXZL 字段值（J=界址点 / Z=宗地内点），
     未匹配的边界点默认填 J（带 --j-prefix 时）
  6. 边长：投影坐标系用欧氏距离(米)；地理坐标系(如 4490)用测地线距离
     getLength("GEODESIC")（米），避免"边长是度"的无意义结果

依赖: arcpy + openpyxl（使用 ArcGIS Pro 内置 ArcPy Python 环境）
import 同目录的 reorder_boundary_points.py（纯逻辑模块）

许可：GPL-3.0（算法思想借鉴 CCTool LGPL-3.0，代码重新实现为 Python）。
"""

import argparse
import math
import os
import sys

# 让同目录的纯逻辑模块可被 import（调用工作目录可能不固定）
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import importlib  # noqa: E402
import reorder_boundary_points  # noqa: E402
# 强制刷新：常驻进程可能缓存旧版模块（历史缺陷:升级后 import 到旧函数）
importlib.reload(reorder_boundary_points)
reorder_polygon_parts = reorder_boundary_points.reorder_polygon_parts
is_clockwise = reorder_boundary_points.is_clockwise

import arcpy  # noqa: E402
import openpyxl  # noqa: E402
from openpyxl.styles import Alignment, Font  # noqa: E402


# ====================================================================
# 单位换算系数（除数：面积【平方米】除以此数 = 目标单位数值）
# 来源：公开度量衡换算常识，与 CCTool ExportBoundaryPoints.xaml.cs:158-165 一致
# ====================================================================
UNIT_DIVISOR = {
    "平方米": 1.0,
    "公顷": 10000.0,
    "平方公里": 1000000.0,
    "亩": 2000.0 / 3.0,
}


def get_divisor(unit):
    if unit in UNIT_DIVISOR:
        return UNIT_DIVISOR[unit]
    print("[WARN] 未知面积单位 %r，按平方米(除数=1)处理" % unit)
    return 1.0


# ====================================================================
# arcpy 几何读取：把 Polygon 转成 parts 结构（保留部件边界）
# ====================================================================

def read_parts_from_polygon(polygon):
    """
    读 arcpy Polygon 的所有部件与环折点，保留部件边界。

    返回 list[part]，每个 part 是 list[ring]，每个 ring 是 list[(x,y)]（已去闭合末点）。
      - part 内第一个 ring = 外环，None 分隔的后续 ring = 内环（洞）
      - 多部件面：多个 part，每个 part 都是独立外环

    arcpy 迭代约定:
      for part in polygon:      # 每个 part 独立迭代（多部件）
        for p in part:          # part 内点序列，None 分隔环（带洞）
    """
    parts = []
    for part in polygon:
        rings = []
        pts = []
        for p in part:
            if p is None:
                if pts:
                    rings.append(pts)
                    pts = []
                continue
            pts.append((p.X, p.Y))
        if pts:
            rings.append(pts)
        if rings:
            parts.append(rings)

    # 去掉每个环的闭合末点（如果末点==首点）
    cleaned = []
    for rings in parts:
        rs = []
        for ring in rings:
            if len(ring) > 1 and ring[0] == ring[-1]:
                ring = ring[:-1]
            rs.append(ring)
        cleaned.append(rs)
    return cleaned


# ====================================================================
# 面积与边长
# ====================================================================

def calc_polygon_area(polygon, area_type):
    """
    算面要素面积（平方米），再除以单位系数换算。

    area_type: "椭球面积" → !shape.geodesicarea!
               "投影面积" → !shape.area!
    """
    if area_type == "椭球面积":
        if hasattr(polygon, "getArea"):
            try:
                area_sqm = polygon.getArea("GEODETIC")
            except (ValueError, TypeError):
                # 部分 arcpy 版本只认 'GEODESIC' 枚举（实测 ArcGIS Pro 3.x）
                area_sqm = polygon.getArea("GEODESIC")
        else:
            area_sqm = polygon.area
    else:  # 投影面积
        area_sqm = polygon.area
    return area_sqm


def is_geographic_sr(sr):
    """判断坐标系是否为地理坐标系（4490 等经纬度坐标系）。"""
    try:
        return sr.type == "Geographic"
    except Exception:
        return False


def calc_segment_length(p1, p2, sr, geo):
    """
    边长计算（米）：
      - 投影坐标系：欧氏距离（米）
      - 地理坐标系：测地线距离 getLength("GEODESIC")（米），
        避免欧氏距离得到"度"的无意义结果
    """
    if geo:
        line = arcpy.Polyline(arcpy.Array([arcpy.Point(*p1), arcpy.Point(*p2)]), sr)
        try:
            return line.getLength("GEODESIC")
        except (ValueError, TypeError):
            return line.getLength("GEODETIC")
    return math.hypot(p2[0] - p1[0], p2[1] - p1[1])


# ====================================================================
# 点面结合：读点图层（CreateJZDB2 模式）
# ====================================================================

def load_point_table(point_fc, coord_digit=3):
    """
    读点图层（CreateJZDB2 点面结合模式）。

    返回 (lut, all_pts):
      lut: {(round(x,digit), round(y,digit)): jzxzl}  边界点坐标→界址线种类
      all_pts: [(x, y, jzxzl), ...]  全部点（用于识别宗地内点 Z）

    点图层坐标与面折点按 3 位小数精确匹配（与 --xy-digit 一致性见 SKILL 常见坑 10）。
    JZXZL 字段存在时取其值（J=界址点 / Z=宗地内点），无该字段时默认 "J"。
    """
    lut = {}
    all_pts = []
    if not point_fc:
        return lut, all_pts
    fields = [f.name for f in arcpy.ListFields(point_fc)]
    has_jzxzl = "JZXZL" in fields
    cursor_fields = ["SHAPE@XY", "JZXZL"] if has_jzxzl else ["SHAPE@XY"]
    with arcpy.da.SearchCursor(point_fc, cursor_fields) as cur:
        for row in cur:
            xy = row[0]
            if xy is None or xy[0] is None or xy[1] is None:
                continue
            x, y = xy
            jzxzl = str(row[1]) if (has_jzxzl and row[1]) else "J"
            all_pts.append([x, y, jzxzl])
            lut[(round(x, coord_digit), round(y, coord_digit))] = jzxzl
    print("[INFO] 点面结合: 点图层 %s 共 %d 个点已载入" % (point_fc, len(all_pts)))
    return lut, all_pts


# ====================================================================
# 界址点行构建（统一供两种样式使用）
# ====================================================================

def build_point_rows(reordered_parts, coord_order, xy_digit, dist_digit,
                     j_prefix, sequence, point_lut, all_pts, sr, geo):
    """
    把所有部件的重排后环展开成界址点行列表，末尾追加宗地内点(Z)行。

    每行: dict(no=点号, seq=序号, x=横坐标, y=纵坐标, dist=到下一个点的边长,
              remark=备注/JZXZL)

    编号规则(对齐 CCTool ExportBoundaryPoints):
      点号 no 始终全局连续 1..n（跨环续号；环末闭合行点号写回该环首点号）
      seq 序号列: 按点号排序 → 全局点序号(含闭合行，对齐 CCTool pointIndex)；
                  按部件号排序 → 环号(每环所有点同号，对齐 CCTool 的 i+1)
    末点(闭合点)的 dist=None（回到首点的边长已写在其上一行）。
    宗地内点(Z)：点图层中不在任何面折点上的点，作为 Z1..Zn 行追加在末尾，
      坐标按显示顺序输出，dist=None，remark=点图层 JZXZL 值（默认 Z）。
    """
    rows = []
    point_no = 0    # 已分配真实边界点点数（闭合行不计数）
    seq_no = 0      # 全局序号（含闭合行，对齐 CCTool pointIndex）
    ring_idx = 0    # 展平环号（跨部件计数，对齐 CCTool mapPoints 索引 i）

    # 边界折点坐标集合（用于识别宗地内点）
    boundary_keys = set()
    for rings in reordered_parts:
        for ring in rings:
            for x, y in ring:
                boundary_keys.add((round(x, xy_digit), round(y, xy_digit)))

    for part_idx, rings in enumerate(reordered_parts):
        for ring in rings:
            first_no = point_no + 1    # 本环首点号（跨环续号）
            ring_no = ring_idx + 1     # 环号（按部件号排序时序号列取值）
            ring_idx += 1
            n_ring = len(ring)
            for i, (x, y) in enumerate(ring):
                if i == n_ring - 1:
                    no = first_no      # CCTool 语义：环末闭合行点号写回该环首点号
                else:
                    point_no += 1
                    no = point_no
                seq_no += 1            # 全局序号（含闭合行）
                # 序号列：按点号排序=全局点序号；按部件号排序=环号（每环所有点同号）
                seq = ring_no if sequence == "按部件号排序" else seq_no
                # 坐标按显示顺序
                if coord_order == "yx":
                    col_y, col_x = round(y, xy_digit), round(x, xy_digit)
                else:
                    col_x, col_y = round(x, xy_digit), round(y, xy_digit)
                # 边长（到下一个点；末点=闭合点，留空，回边已写上一行）
                if i < n_ring - 1:
                    nx, ny = ring[i + 1]
                    dist = round(calc_segment_length((x, y), (nx, ny), sr, geo), dist_digit)
                else:
                    dist = None
                # 备注/界址线种类：优先点图层匹配值（J/Z），否则边界点填 J
                key = (round(x, xy_digit), round(y, xy_digit))
                remark = point_lut.get(key, "J" if j_prefix else "")
                rows.append({
                    "no": no, "seq": seq, "x": col_x, "y": col_y,
                    "dist": dist, "remark": remark,
                })

    # 宗地内点 Z（点图层中不在边界上的点）
    if all_pts:
        z_no = 0
        for x, y, jzxzl in all_pts:
            key = (round(x, xy_digit), round(y, xy_digit))
            if key in boundary_keys:
                continue  # 已在边界折点中
            z_no += 1
            seq_no += 1
            if coord_order == "yx":
                col_y, col_x = round(y, xy_digit), round(x, xy_digit)
            else:
                col_x, col_y = round(x, xy_digit), round(y, xy_digit)
            rows.append({
                "no": "Z%d" % z_no, "seq": seq_no, "x": col_x, "y": col_y,
                "dist": None, "remark": jzxzl if jzxzl else "Z",
            })
    return rows


# ====================================================================
# Excel 成果表生成
# ====================================================================

def _write_header_info(ws, label, qlr, area_val, unit):
    """表头区第 2 行（宗地号/权利人/面积）。"""
    info_parts = []
    if label:
        info_parts.append("宗地号: %s" % label)
    if qlr:
        info_parts.append("权利人: %s" % qlr)
    if area_val is not None:
        info_parts.append("宗地面积(%s): %s" % (unit, area_val))
    ws.cell(2, 1, "    ".join(info_parts))


def write_excel_simple(out_path, oid, label, qlr, area_val, unit,
                       point_rows, coord_order, j_prefix=False):
    """
    简洁单页版（默认，对应 references/jiezhidian/output-tables.md 样式 B）:
      行1 标题 | 行2 宗地信息 | 行3 列标题 | 行4+ 数据
      列: 点号 | 纵坐标 | 横坐标 | 距离 | 备注
    点号列始终全局连续（环末闭合行写回该环首点号）；无序号列，--sequence 不影响本样式。
    """
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "界址点成果表"

    ws.cell(1, 1, "界 址 点 成 果 表")
    ws.cell(1, 1).font = Font(size=14, bold=True)
    ws.cell(1, 1).alignment = Alignment(horizontal="center")
    _write_header_info(ws, label, qlr, area_val, unit)

    if coord_order == "yx":
        col2_name, col3_name = "纵坐标", "横坐标"
    else:
        col2_name, col3_name = "横坐标", "纵坐标"
    headers = ["点号", col2_name, col3_name, "距离", "备注"]
    for c, h in enumerate(headers, 1):
        ws.cell(3, c, h)
        ws.cell(3, c).font = Font(bold=True)
        ws.cell(3, c).alignment = Alignment(horizontal="center")

    for row_idx, r in enumerate(point_rows):
        row = 4 + row_idx
        no_val = r["no"]
        if isinstance(no_val, str):
            cell_no = no_val  # Z1..Zn
        else:
            cell_no = ("J%d" % no_val) if j_prefix else ("%d" % no_val)
        ws.cell(row, 1, cell_no)
        if coord_order == "yx":
            ws.cell(row, 2, r["y"])
            ws.cell(row, 3, r["x"])
        else:
            ws.cell(row, 2, r["x"])
            ws.cell(row, 3, r["y"])
        ws.cell(row, 4, r["dist"] if r["dist"] is not None else "")
        ws.cell(row, 5, r["remark"])

    ws.column_dimensions["A"].width = 10
    ws.column_dimensions["B"].width = 16
    ws.column_dimensions["C"].width = 16
    ws.column_dimensions["D"].width = 12
    ws.column_dimensions["E"].width = 10
    wb.save(out_path)
    return out_path


def write_excel_multi(out_path, oid, label, qlr, area_val, unit,
                      point_rows, coord_order, rows_per_page=36, j_prefix=False):
    """
    多页版（对应 references/jiezhidian/output-tables.md 样式 A）:
      每页一个 worksheet（第1页/第2页...），每页 rows_per_page 个界址点。
      表头区: 标题+页数 | 宗地信息 | "界 址 点 坐 标" | 序号|点号|坐标(x/y)|边长
      数据行间距 2（每条记录占 1 行，行间空 1 行），边长写在记录行列5。
      序号列(列1)按 --sequence：按点号排序=全局点序号 / 按部件号排序=环号；
      点号列(列2)始终全局连续（对齐 CCTool ExportBoundaryPoints.xaml.cs 行 255-268）。
    """
    wb = openpyxl.Workbook()
    wb.remove(wb.active)  # 去掉默认 sheet，全部用分页 sheet
    total = len(point_rows)
    n_pages = max(1, math.ceil(total / rows_per_page))

    for pg in range(n_pages):
        ws = wb.create_sheet("第%d页" % (pg + 1))
        # 行1 标题 + 页数
        ws.cell(1, 1, "界 址 点 成 果 表")
        ws.cell(1, 1).font = Font(size=14, bold=True)
        ws.cell(1, 1).alignment = Alignment(horizontal="center")
        ws.cell(1, 5, "第 %d 页  共 %d 页" % (pg + 1, n_pages))
        ws.cell(1, 5).alignment = Alignment(horizontal="right")
        # 行2 宗地信息
        _write_header_info(ws, label, qlr, area_val, unit)
        # 行3 界址点坐标
        ws.cell(3, 1, "界 址 点 坐 标")
        ws.cell(3, 1).font = Font(bold=True)
        # 行4 列标题（坐标合并两列）
        ws.cell(4, 1, "序 号"); ws.cell(4, 2, "点 号")
        ws.merge_cells("C4:D4")
        ws.cell(4, 3, "坐 标"); ws.cell(4, 5, "边 长")
        for c in (1, 2, 3, 5):
            ws.cell(4, c).font = Font(bold=True)
            ws.cell(4, c).alignment = Alignment(horizontal="center")
        # 行5 坐标子表头
        if coord_order == "yx":
            ws.cell(3 + 2, 3, "y(m)"); ws.cell(3 + 2, 4, "x(m)")
        else:
            ws.cell(3 + 2, 3, "x(m)"); ws.cell(3 + 2, 4, "y(m)")
        ws.cell(3 + 2, 3).alignment = Alignment(horizontal="center")
        ws.cell(3 + 2, 4).alignment = Alignment(horizontal="center")

        # 数据行：从第 6 行开始，间距 2（yx: 列3=y 列4=x，与表头 y(m)|x(m) 一致）
        row = 6
        for i in range(pg * rows_per_page, min((pg + 1) * rows_per_page, total)):
            r = point_rows[i]
            no_val = r["no"]
            # 序号列：按点号排序=全局序号 / 按部件号排序=环号（CCTool 语义）
            ws.cell(row, 1, r["seq"])
            # 点号列：始终全局连续（J 前缀受 --j-prefix 控制，对齐 CCTool haveJ）
            ws.cell(row, 2, no_val if isinstance(no_val, str) else ("J%d" % no_val if j_prefix else "%d" % no_val))
            if coord_order == "yx":
                ws.cell(row, 3, r["y"])
                ws.cell(row, 4, r["x"])
            else:
                ws.cell(row, 3, r["x"])
                ws.cell(row, 4, r["y"])
            ws.cell(row, 5, r["dist"] if r["dist"] is not None else "")
            row += 2

        ws.column_dimensions["A"].width = 8
        ws.column_dimensions["B"].width = 10
        ws.column_dimensions["C"].width = 16
        ws.column_dimensions["D"].width = 16
        ws.column_dimensions["E"].width = 12

    wb.save(out_path)
    return out_path


# ====================================================================
# 主流程
# ====================================================================

def main():
    parser = argparse.ArgumentParser(description="面要素 → 界址点成果表 Excel")
    parser.add_argument("--polygons", required=True, help="输入面图层（宗地/图斑面）")
    parser.add_argument("--label-field", default="", help="宗地号字段（如 ZDH）")
    parser.add_argument("--qlr-field", default="", help="权利人字段（如 QLR，可选）")
    parser.add_argument("--area-field", default="", help="面积字段（如 ZDMJ，可选）")
    parser.add_argument("--points", default="", help="点图层（可选，点面结合模式，JZXZL 从点图层读取 J/Z）")
    parser.add_argument("--out", required=True, help="输出目录")
    parser.add_argument("--unit", default="平方米",
                        choices=list(UNIT_DIVISOR.keys()), help="面积单位")
    parser.add_argument("--area-type", default="椭球面积",
                        choices=["椭球面积", "投影面积"], help="面积类型")
    parser.add_argument("--coord-order", default="yx",
                        choices=["yx", "xy"], help="坐标显示顺序（yx=测量坐标 / xy=地理坐标）")
    parser.add_argument("--xy-digit", type=int, default=3, help="坐标小数位")
    parser.add_argument("--dist-digit", type=int, default=2, help="边长小数位")
    parser.add_argument("--area-digit", type=int, default=3, help="面积小数位（默认 3）")
    parser.add_argument("--rows-per-page", type=int, default=36, help="多页版每页界址点数（默认 36）")
    parser.add_argument("--j-prefix", action="store_true", help="点号带 J 前缀")
    parser.add_argument("--sequence", default="按点号排序",
                        choices=["按点号排序", "按部件号排序"],
                        help="序号列规则(对齐CCTool)：按点号排序=全局点序号；按部件号排序=环号；点号列始终全局连续")
    parser.add_argument("--style", default="simple",
                        choices=["simple", "multi"],
                        help="成果表样式：simple=简洁单页版（默认）；multi=多页版(每页36点)")
    args = parser.parse_args()

    in_fc = args.polygons
    out_dir = args.out
    if not os.path.isdir(out_dir):
        os.makedirs(out_dir)

    print("[INFO] 输入面图层: %s" % in_fc)
    print("[INFO] 输出目录: %s" % out_dir)
    print("[INFO] 面积: %s, 单位: %s" % (args.area_type, args.unit))
    print("[INFO] 坐标顺序: %s, 坐标小数: %d, 边长小数: %d, J前缀: %s" %
          (args.coord_order, args.xy_digit, args.dist_digit, args.j_prefix))
    print("[INFO] 样式: %s, 编号规则: %s" % (args.style, args.sequence))

    # 校验输入图层
    desc = arcpy.Describe(in_fc)
    if desc.shapeType.lower() != "polygon":
        print("[ERROR] 输入必须是面图层，当前: %s" % desc.shapeType)
        sys.exit(1)

    sr = desc.spatialReference
    geo = is_geographic_sr(sr)
    if geo:
        print("[INFO] 输入为地理坐标系(%s)，边长自动用测地线距离(米)" % sr.name)
        if args.area_type == "投影面积":
            print("[WARN] 地理坐标系下投影面积是平方度(无意义)，已强制改用椭球面积")
            args.area_type = "椭球面积"
    else:
        print("[INFO] 输入为投影坐标系(%s)，边长用欧氏距离(米)" % sr.name)

    oid_field = desc.OIDFieldName

    # 点面结合（可选）
    point_lut, all_pts = load_point_table(args.points, coord_digit=args.xy_digit) if args.points else ({}, [])

    # 确定要读的字段
    fields = ["OID@", "SHAPE@"]
    if args.label_field:
        fields.append(args.label_field)
    if args.qlr_field:
        fields.append(args.qlr_field)
    if args.area_field:
        fields.append(args.area_field)

    divisor = get_divisor(args.unit)
    count = 0

    with arcpy.da.SearchCursor(in_fc, fields) as cur:
        for row in cur:
            oid = row[0]
            polygon = row[1]
            idx = 2
            label = ""
            if args.label_field and len(row) > idx:
                label = row[idx] if row[idx] is not None else ""
                idx += 1
            qlr = ""
            if args.qlr_field and len(row) > idx:
                qlr = row[idx] or ""
                idx += 1
            area_val = None
            if args.area_field and len(row) > idx:
                area_val = row[idx]
                idx += 1

            if polygon is None:
                print("[WARN] OID=%s 几何为空，跳过" % oid)
                continue

            # 面积（没给面积字段时按面积类型现算）
            if area_val is None or area_val == "":
                try:
                    area_sqm = calc_polygon_area(polygon, args.area_type)
                    area_val = round(area_sqm / divisor, args.area_digit)
                except Exception as e:
                    print("[WARN] OID=%s 面积计算失败: %s" % (oid, e))
                    area_val = None
            else:
                try:
                    area_val = round(float(area_val) / divisor, args.area_digit)
                except (ValueError, TypeError):
                    pass

            # 读部件/环折点（保留部件边界）
            parts = read_parts_from_polygon(polygon)
            if not parts:
                print("[WARN] OID=%s 无有效环，跳过" % oid)
                continue

            # 按部件独立做西北角起算 + 外环顺/内环逆重排（含闭合）
            reordered_parts = reorder_polygon_parts(parts, outer_clockwise=True, close=True)

            # 方向校验日志（每个部件的外环）
            dir_ok = True
            for pi, rings in enumerate(reordered_parts):
                outer = rings[0]
                cw = is_clockwise(outer[:-1]) if len(outer) > 3 else None
                if cw is False:
                    dir_ok = False
                print("[INFO] OID=%s label=%s 部件%d 外环顺时针=%s 环数=%d" %
                      (oid, label, pi + 1, cw, len(rings)))
            total_pts = sum(len(r) for rings in reordered_parts for r in rings)
            print("[INFO] OID=%s label=%s 总点数=%d" % (oid, label, total_pts))

            # 构建界址点行（含宗地内点 Z 行）
            point_rows = build_point_rows(
                reordered_parts, args.coord_order, args.xy_digit, args.dist_digit,
                args.j_prefix, args.sequence, point_lut, all_pts, sr, geo)

            # 输出文件名
            safe_label = str(label).replace("/", "_").replace("\\", "_").replace(":", "_") if label else ""
            fname = "%s-%s界址点成果表.xlsx" % (oid, safe_label)
            out_path = os.path.join(out_dir, fname)

            if args.style == "multi":
                write_excel_multi(out_path, oid, label, qlr, area_val, args.unit,
                                  point_rows, args.coord_order,
                                  rows_per_page=args.rows_per_page, j_prefix=args.j_prefix)
            else:
                write_excel_simple(out_path, oid, label, qlr, area_val, args.unit,
                                   point_rows, args.coord_order, j_prefix=args.j_prefix)
            count += 1
            print("  --> %s" % out_path)

    print("[OK] 完成，共生成 %d 个界址点成果表" % count)


if __name__ == "__main__":
    main()
