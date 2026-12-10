# -*- coding: utf-8 -*-
"""
进出平衡 PH 格式专用转换（txt <-> shp）。

PH 格式特征：
- 无 [属性描述] 段，只有 [地块坐标]
- 标题行：{点数},{地块名称},面,{地块性质},@
- 坐标行：J{n},{要素号},{X},{Y}   ← X 在前（与 GD/JSYDBP 相反）
- shp 字段名固定英文：areaName（地块名称）、areaAtt（地块性质）
- 行分隔符原版用单字符 \r，本实现兼容 \r\n

用法：
  txt -> shp:
    python ph_txt_convert.py --mode txt2shp --txt D:/in.txt --shp D:/out.shp
  shp -> txt:
    python ph_txt_convert.py --mode shp2txt --shp D:/in.shp --txt D:/out.txt \
        --field-name 地块名称 --field-attr 地块性质

依赖：arcpy（ArcGIS Pro 内置 ArcPy Python）。
"""
import sys
import os
import argparse

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def detect_encoding(path):
    try:
        with open(path, "rb") as f:
            head = f.read(3)
        if head[:3] == b"\xef\xbb\xbf":
            return "utf-8-sig"
        if head[:2] == b"\xff\xfe":
            return "utf-16-le"
    except Exception:
        pass
    for enc in ("utf-8", "gbk", "gb18030"):
        try:
            with open(path, "r", encoding=enc) as f:
                f.read()
            return enc
        except UnicodeDecodeError:
            continue
    return "gbk"


def _unclosed_ring(ring):
    """去掉环末尾与首点重合的闭合重复点，返回非闭合顶点列表。"""
    pts = list(ring)
    while (
        len(pts) > 1
        and abs(pts[0][0] - pts[-1][0]) < 1e-9
        and abs(pts[0][1] - pts[-1][1]) < 1e-9
    ):
        pts.pop()
    return pts


def get_ring_points(polygon):
    rings = []
    try:
        for part in polygon:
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
    except Exception:
        pass
    return rings


def shp2txt(shp_path, txt_path, field_name, field_attr, digit):
    """shp -> txt。"""
    try:
        import arcpy
    except ImportError:
        print("[ERR] 需要 arcpy", file=sys.stderr)
        sys.exit(3)

    if not arcpy.Exists(shp_path):
        print(f"[ERR] shp 不存在: {shp_path}", file=sys.stderr)
        sys.exit(4)

    # bugfix v1.0.3: 字段不存在时降级为留空，而不是报错中断。
    # 用户自有数据（中文字段名）常无 areaName/areaAtt。
    existing = {f.name for f in arcpy.ListFields(shp_path)}
    if field_name and field_name not in existing:
        print(f"[WARN] 名称字段 {field_name} 不存在，名称将留空", file=sys.stderr)
        field_name = ""
    if field_attr and field_attr not in existing:
        print(f"[WARN] 性质字段 {field_attr} 不存在，性质将留空", file=sys.stderr)
        field_attr = ""

    fields = ["SHAPE@"]
    if field_name:
        fields.append(field_name)
    if field_attr:
        fields.append(field_attr)

    blocks = []
    with arcpy.da.SearchCursor(shp_path, fields) as cur:
        for row in cur:
            polygon = row[0]
            if polygon is None:
                continue
            rings = [r for r in (_unclosed_ring(ring) for ring in get_ring_points(polygon)) if r]
            cur_idx = 1
            name = ""
            if field_name:
                if len(row) > cur_idx and row[cur_idx] is not None:
                    name = str(row[cur_idx])
                cur_idx += 1
            attr = ""
            if field_attr:
                if len(row) > cur_idx and row[cur_idx] is not None:
                    attr = str(row[cur_idx])
                cur_idx += 1

            # 总点数 = 实际输出坐标行数（每环 n 个唯一顶点 + 1 行闭合点）
            total_pts = sum(len(r) + 1 for r in rings)
            title = f"{total_pts},{name},面,{attr},@"

            coord_lines = []
            for ring_no, ring in enumerate(rings, start=1):
                for j, (x, y) in enumerate(ring, start=1):
                    xs = f"{x:.{digit}f}"
                    ys = f"{y:.{digit}f}"
                    # PH: J号,环号,X,Y（X 在前；多环/空洞使用递增环号以便 txt2shp 无损分环）
                    coord_lines.append(f"J{j},{ring_no},{xs},{ys}")
                # 追加闭合行回写首点
                sx, sy = ring[0]
                coord_lines.append(f"J1,{ring_no},{sx:.{digit}f},{sy:.{digit}f}")
            blocks.append((title, coord_lines))

    text = "[地块坐标]\r\n"
    for title, coord_lines in blocks:
        text += title + "\r\n"
        text += "\r\n".join(coord_lines) + "\r\n"

    out_dir = os.path.dirname(os.path.abspath(txt_path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(txt_path, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    print(f"[OK] 已生成 {txt_path}（{len(blocks)} 个地块）")


def txt2shp(txt_path, shp_path, wkid=4490):
    """txt -> shp。wkid: 输出 shp 坐标系（默认 4490 CGCS2000 地理）。"""
    if not os.path.isfile(txt_path):
        print(f"[ERR] TXT 文件不存在: {txt_path}", file=sys.stderr)
        sys.exit(4)
    try:
        import arcpy
    except ImportError:
        print("[ERR] 需要 arcpy", file=sys.stderr)
        sys.exit(3)

    sr = arcpy.SpatialReference(wkid)

    enc = detect_encoding(txt_path)
    with open(txt_path, "r", encoding=enc) as f:
        text = f.read()

    # 归一化 + @ 前移
    # bugfix v1.0.3: 标题行以 @ 结尾（"...,@"），直接 split('@') 会让
    # 每个 part = "上一地块坐标行 + 下一地块标题行" 错位，且首地块标题
    # 残留在头部段。必须先把 @ 移到标题行首（与主脚本 change_symbol 一致），
    # 使每个 part = "标题行 + 坐标行"。
    import re
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    shifted = []
    for line in normalized.split("\n"):
        rstripped = line.rstrip()
        if rstripped.endswith("@"):
            body = rstripped[:-1].strip()
            shifted.append("@" + body if body else "@")
        elif line.lstrip().startswith("@"):
            shifted.append(line.lstrip())
        else:
            shifted.append(line)
    parts = re.split(r"(?:^|\n)@", "\n".join(shifted))
    # parts[0] 为 [地块坐标] 头部（无标题行），parts[1:] 每段含 标题行+坐标行。
    # 统一处理所有 parts 亦安全（头部行 0 逗号自然被忽略）。

    # 建 shp（面 + areaName + areaAtt）
    out_dir = os.path.dirname(os.path.abspath(shp_path)) or "."
    os.makedirs(out_dir, exist_ok=True)
    out_name = os.path.splitext(os.path.basename(shp_path))[0]
    arcpy.CreateFeatureclass_management(out_dir, out_name, "POLYGON", spatial_reference=sr)  # wkid 指定（默认 4490）
    arcpy.AddField_management(shp_path, "areaName", "TEXT", field_length=255)
    arcpy.AddField_management(shp_path, "areaAtt", "TEXT", field_length=255)

    written = 0
    with arcpy.da.InsertCursor(shp_path, ["SHAPE@", "areaName", "areaAtt"]) as cur:
        for part in parts:
            if not part.strip():
                continue
            lines = [l.strip() for l in part.split("\n") if l.strip()]
            if not lines:
                continue

            # 标题行：4 逗号
            title = None
            coord_rows = []
            for line in lines:
                nc = line.count(",")
                if nc == 4 and title is None:
                    title = [x.strip() for x in line.split(",")]
                elif nc == 3:
                    coord_rows.append([x.strip() for x in line.split(",")])

            if title is None:
                continue
            # 点数,地块名称,面,地块性质
            name = title[1] if len(title) > 1 else ""
            attr = title[3] if len(title) > 3 else ""

            # 坐标行：J号,要素号,X,Y → 按"要素号"分要素（但同 part 内归一个面 ring）
            # PH 的 [2]=X, [3]=Y（X 在前）
            # 同一标题块内多个 ring（要素号相同）→ 多部件
            rings_pts = []
            current_ring = []
            last_feat = None
            for segs in coord_rows:
                if len(segs) < 4:
                    continue
                try:
                    this_feat = int(float(segs[1]))
                    x = float(segs[2])
                    y = float(segs[3])
                except (ValueError, IndexError):
                    continue
                if last_feat is not None and this_feat != last_feat:
                    if current_ring:
                        rings_pts.append(current_ring)
                        current_ring = []
                current_ring.append((x, y))
                last_feat = this_feat
            if current_ring:
                rings_pts.append(current_ring)

            if not rings_pts:
                continue

            try:
                arrays = arcpy.Array()
                for ring in rings_pts:
                    arr = arcpy.Array([arcpy.Point(x, y) for x, y in ring])
                    arrays.add(arr)
                # 必须传 spatial_reference！未传时 arcpy 用默认容差构面，
                # 经纬度坐标的顶点会被大量合并（749->7）。坐标系由 --wkid 指定。
                polygon = arcpy.Polygon(arrays, sr)
                cur.insertRow([polygon, name, attr])
                written += 1
            except Exception as e:
                print(f"[WARN] 写入几何失败: {e}", file=sys.stderr)
                continue

    print(f"[OK] 导入 {written} 个地块到 {shp_path}")

    # 导入完成后自动加入当前活动地图（Pro 内运行时）
    add_to_active_map(shp_path, out_name)


def add_to_active_map(fc_path, layer_name):
    """导入完成后把新要素类自动加入当前 ArcGIS Pro 活动地图。
    仅在 ArcGIS Pro 活动工程上下文中生效；外部独立命令行运行时静默跳过。
    地图中已有同名图层时跳过，避免重复添加。"""
    try:
        import arcpy
        aprx = arcpy.mp.ArcGISProject('CURRENT')
        m = aprx.activeMap
        if m is None:
            print("[WARN] 无活动地图，跳过添加到地图", file=sys.stderr)
            return
        if any(l.name == layer_name for l in m.listLayers()):
            print(f"[INFO] 地图「{m.name}」已有同名图层 {layer_name}，跳过添加", file=sys.stderr)
            return
        m.addDataFromPath(fc_path)
        print(f"[OK] 已将 {layer_name} 添加到地图「{m.name}」", file=sys.stderr)
    except Exception as e:
        print(f"[WARN] 添加到地图失败（非 Pro 环境或工程未打开？）: {e}", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(description="进出平衡 PH 格式转换")
    ap.add_argument("--mode", required=True, choices=["txt2shp", "shp2txt"])
    ap.add_argument("--txt", required=True, help="TXT 路径（txt2shp=输入，shp2txt=输出）")
    ap.add_argument("--shp", required=True, help="SHP 路径（shp2txt=输入，txt2shp=输出）")
    ap.add_argument("--field-name", default="", help="shp2txt: 名称字段（默认 areaName）")
    ap.add_argument("--field-attr", default="", help="shp2txt: 性质字段（默认 areaAtt）")
    ap.add_argument("--digit", type=int, default=3, help="坐标小数位")
    ap.add_argument("--wkid", type=int, default=4490, help="txt2shp: 输出 shp 坐标系 WKID（默认 4490 CGCS2000 地理）")
    args = ap.parse_args()

    field_name = args.field_name or "areaName"
    field_attr = args.field_attr or "areaAtt"

    if args.mode == "shp2txt":
        shp2txt(args.shp, args.txt, field_name, field_attr, args.digit)
    else:
        txt2shp(args.txt, args.shp, args.wkid)


if __name__ == "__main__":
    main()
