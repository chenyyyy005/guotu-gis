# -*- coding: utf-8 -*-
"""
上报 TXT -> 要素类（支持 6 套格式：bptxt/gd/jsydbp/yzt/zf/zjgg）

用法（典型）：
    python txt_to_featureclass.py --txt D:/input/上报.txt --format gd \
        --gdb D:/x.gdb --layer 导入地块

也支持批量目录：
    python txt_to_featureclass.py --txt D:/input_dir --format yzt \
        --gdb D:/x.gdb --layer 一张图导入

格式识别辅助：若不确定格式，用 --format auto 自动判断（按标题行逗号数 + 坐标行逗号数）。

依赖：arcpy（ArcGIS Pro 内置 ArcPy Python）。
"""
import sys
import os
import argparse
import re

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def detect_encoding(path):
    """BOM + 启发式识别编码。返回编码名。"""
    # BOM 检测
    try:
        with open(path, "rb") as f:
            head = f.read(3)
        if head[:3] == b"\xef\xbb\xbf":
            return "utf-8-sig"
        if head[:2] == b"\xff\xfe":
            return "utf-16-le"
        if head[:2] == b"\xfe\xff":
            return "utf-16-be"
    except Exception:
        pass
    # 启发式：尝试 UTF-8，失败回退 GBK
    for enc in ("utf-8", "gbk", "gb18030"):
        try:
            with open(path, "r", encoding=enc) as f:
                f.read()
            return enc
        except UnicodeDecodeError:
            continue
    return "gbk"


def read_txt(path):
    enc = detect_encoding(path)
    with open(path, "r", encoding=enc) as f:
        return f.read(), enc


def change_symbol(text):
    """仅把地块标题行行尾的 @ 移到行首（保护地块名称内部的 @ 不被删改或错切）。
    规范化后按行首 @ 切分，第一段是头部，其余每段是一个地块块。"""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    result = []
    for line in lines:
        rstripped = line.rstrip()
        if rstripped.endswith("@"):
            body = rstripped[:-1].strip()
            result.append("@" + body if body else "@")
        elif line.lstrip().startswith("@"):
            result.append(line.lstrip())
        else:
            result.append(line)
    return "\n".join(result)


def _split_at_blocks(norm_text):
    """仅按行首 @ 切分地块块，避免地块名中的内部 @ 导致误切。"""
    return re.split(r"(?:^|\n)@", norm_text)


def count_commas(s):
    return s.count(",")


def extract_project_info(block_text):
    """从文本中提取 [项目信息] 段的 key=value。返回 dict。"""
    result = {}
    m = re.search(r"\[项目信息\](.*?)\[属性描述\]", block_text, re.DOTALL)
    if not m:
        m = re.search(r"\[项目信息\](.*?)\[地块坐标\]", block_text, re.DOTALL)
    if not m:
        return result
    for line in m.group(1).split("\n"):
        line = line.strip()
        if "=" in line:
            k, _, v = line.partition("=")
            k = k.strip()
            if k:
                result[k] = v.strip()
    return result


def parse_blocks(text, fmt):
    """把归一化后的文本按行首 @ 切成地块块，解析标题行和坐标行。
    返回 [{title_fields, points:[[ (x,y), ... ], ...], point_count}, ...]"""
    parts = _split_at_blocks(text)
    # 第 0 段是头部，丢弃
    blocks = []
    title_commas = {"bptxt": 8, "gd": 8, "jsydbp": 8, "yzt": 4, "zf": 4, "zjgg": 8}[fmt]
    coord_commas = {"bptxt": 3, "gd": 3, "jsydbp": 3, "yzt": 3, "zf": 3, "zjgg": 5}[fmt]

    for part in parts[1:]:
        if not part.strip():
            continue
        lines = [l.strip() for l in part.split("\n") if l.strip()]
        if not lines:
            continue

        title_fields = []
        coord_rows = []  # [(点号, 部件号, c1, c2 [, 边长]), ...]
        for line in lines:
            nc = count_commas(line)
            if nc == title_commas and not title_fields:
                title_fields = [x.strip() for x in line.split(",")]
            elif nc == coord_commas:
                segs = [x.strip() for x in line.split(",")]
                coord_rows.append(segs)

        if not title_fields and not coord_rows:
            continue

        # 按部件号分组
        parts_dict = {}  # part_no -> [(x,y), ...]
        if fmt == "zjgg":
            # 坐标行：[0]=J号, [1]=c1, [2]=c2, [3]=边长, [4]=部件号
            # zjgg 默认 yx：c1=Y, c2=X
            for segs in coord_rows:
                if len(segs) < 5:
                    continue
                try:
                    c1 = float(segs[1])
                    c2 = float(segs[2])
                    part_no = int(float(segs[4]))
                    # zjgg 默认 Y 在前：c1=Y, c2=X
                    parts_dict.setdefault(part_no, []).append((c2, c1))
                except (ValueError, IndexError):
                    continue
        else:
            # 通用：[0]=点号, [1]=部件号, [2]=c1, [3]=c2
            for segs in coord_rows:
                if len(segs) < 4:
                    continue
                try:
                    part_no = int(float(segs[1]))
                    c1 = float(segs[2])
                    c2 = float(segs[3])
                    # 坐标顺序按格式
                    if fmt in ("gd", "jsydbp", "yzt", "bptxt"):
                        # 默认 yx: c1=Y, c2=X
                        parts_dict.setdefault(part_no, []).append((c2, c1))
                    elif fmt == "zf":
                        # X 在前: c1=X, c2=Y
                        parts_dict.setdefault(part_no, []).append((c1, c2))
                    else:
                        parts_dict.setdefault(part_no, []).append((c2, c1))
                except (ValueError, IndexError):
                    continue

        rings = [parts_dict[k] for k in sorted(parts_dict.keys()) if k in parts_dict]
        blocks.append({
            "title": title_fields,
            "rings": rings,
            "point_count": sum(len(r) for r in rings),
        })
    return blocks


def _parse_point_count(raw):
    """将标题行点数（含闭合行）安全转为 LONG 整型界址点数量，空/非法返回 None。"""
    if raw is None or str(raw).strip() == "":
        return None
    try:
        return max(0, int(float(raw)) - 1)
    except (ValueError, TypeError):
        return None


def title_to_attributes(fmt, title, src_filename, project_info):
    """按格式把标题行字段映射为要素类属性 dict。"""
    attrs = {"文件名": src_filename}
    attrs.update(project_info)  # 项目信息动态字段
    if fmt == "bptxt":
        # 点数,面积,编号,名称,面,图幅号,用途,地上
        if len(title) >= 8:
            attrs.update({
                "点数": title[0], "面积": title[1], "编号": title[2],
                "名称": title[3], "类型": title[4] if len(title) > 4 else "面",
                "图幅号": title[5], "用途": title[6],
            })
    elif fmt in ("gd", "jsydbp"):
        # 点数,面积,编号,名称,类型,图幅号,地类名称,地类编码
        if len(title) >= 8:
            attrs.update({
                "界址点数量": _parse_point_count(title[0]),
                "面积": title[1], "编号": title[2], "名称": title[3],
                "类型": title[4], "图幅号": title[5],
                "地类名称": title[6], "地类编码": title[7],
            })
    elif fmt == "yzt":
        # 编号,名称,类型,空
        if len(title) >= 3:
            attrs.update({"编号": title[0], "名称": title[1], "类型": title[2]})
    elif fmt == "zf":
        # 点数,名称,类型,用途
        if len(title) >= 4:
            attrs.update({
                "界址点数量": _parse_point_count(title[0]),
                "地块名称": title[1], "地块类型": title[2], "地块用途": title[3],
            })
    elif fmt == "zjgg":
        # 点数,面积,空,名称,空,空,空,地类名称
        if len(title) >= 8:
            attrs.update({
                "面积": title[1], "名称": title[3], "地类名称": title[7],
            })
    return attrs


def collect_all_attr_keys(all_blocks_attrs):
    """收集所有出现过的属性键，用于建字段。"""
    keys = set()
    for attrs in all_blocks_attrs:
        keys.update(attrs.keys())
    return sorted(keys)


def main():
    ap = argparse.ArgumentParser(description="上报 TXT -> 要素类")
    ap.add_argument("--txt", required=True, help="输入 TXT 文件或目录")
    ap.add_argument("--format", required=True,
                    choices=["bptxt", "gd", "jsydbp", "yzt", "zf", "zjgg", "auto"],
                    help="格式（auto 自动判断）")
    ap.add_argument("--gdb", required=True, help="目标 GDB 路径")
    ap.add_argument("--layer", required=True, help="目标图层名（不存在则创建）")
    ap.add_argument("--wkid", type=int, default=0, help="坐标系 WKID（0=不设置）")
    ap.add_argument("--encoding", default="", help="强制编码（空=自动识别）")
    args = ap.parse_args()

    if not os.path.exists(args.txt):
        print(f"[ERR] 输入不存在: {args.txt}", file=sys.stderr)
        sys.exit(2)

    # 收集输入文件
    txt_files = []
    if os.path.isdir(args.txt):
        for fn in sorted(os.listdir(args.txt)):
            if fn.lower().endswith(".txt"):
                txt_files.append(os.path.join(args.txt, fn))
    else:
        txt_files.append(args.txt)

    if not txt_files:
        print(f"[ERR] 未找到 TXT 文件: {args.txt}", file=sys.stderr)
        sys.exit(3)

    try:
        import arcpy
    except ImportError:
        print("[ERR] 需要 arcpy，请使用 ArcGIS Pro 内置 ArcPy Python 运行", file=sys.stderr)
        sys.exit(4)

    # 解析所有文件
    all_features = []  # [(rings, attrs), ...]
    for txt_path in txt_files:
        try:
            text, used_enc = read_txt(txt_path) if not args.encoding else (open(txt_path, "r", encoding=args.encoding).read(), args.encoding)
        except Exception as e:
            print(f"[WARN] 读取失败 {txt_path}: {e}", file=sys.stderr)
            continue

        # 自动判断格式
        fmt = args.format
        if fmt == "auto":
            fmt = auto_detect_format(text)
            print(f"[INFO] {os.path.basename(txt_path)} 自动识别为 {fmt} 格式（编码 {used_enc}）")

        # 提取项目信息（若有）
        proj_info = extract_project_info(text)

        # 归一化 + 切块
        normalized = change_symbol(text)
        blocks = parse_blocks(normalized, fmt)

        src_name = os.path.splitext(os.path.basename(txt_path))[0]
        for blk in blocks:
            attrs = title_to_attributes(fmt, blk["title"], src_name, proj_info)
            all_features.append((blk["rings"], attrs))

    if not all_features:
        print(f"[ERR] 未解析出任何地块", file=sys.stderr)
        sys.exit(5)

    # 建要素类
    fc_path = os.path.join(args.gdb, args.layer)
    if arcpy.Exists(fc_path):
        print(f"[WARN] 图层已存在，将追加: {fc_path}", file=sys.stderr)
    else:
        sr = None
        if args.wkid:
            sr = arcpy.SpatialReference(args.wkid)
        arcpy.CreateFeatureclass_management(args.gdb, args.layer, "POLYGON", spatial_reference=sr)
        print(f"[OK] 已创建 {fc_path}")

    # 收集所有属性键，批量建字段
    all_attrs = [a for _, a in all_features]
    all_keys = collect_all_attr_keys(all_attrs)
    existing_fields = {f.name for f in arcpy.ListFields(fc_path)}
    new_field_defs = []
    for key in all_keys:
        if key not in existing_fields:
            if key == "界址点数量":
                new_field_defs.append([key, "LONG"])
            else:
                # 含"文件名"在内的所有文本属性键都建字段。
                # "文件名"保留为溯源字段(批量导入多 TXT 时可追溯每地块来源)。
                new_field_defs.append([key, "TEXT", "", 255])
    if new_field_defs:
        try:
            arcpy.management.AddFields(fc_path, new_field_defs)
        except Exception:
            for fdef in new_field_defs:
                try:
                    if fdef[1] == "LONG":
                        arcpy.AddField_management(fc_path, fdef[0], "LONG")
                    else:
                        arcpy.AddField_management(fc_path, fdef[0], "TEXT", field_length=255)
                except Exception as e:
                    print(f"[WARN] 建字段失败 {fdef[0]}: {e}", file=sys.stderr)

    # 写入（在循环外创建一次 SpatialReference，避免逐要素重复构造）
    sr_poly = arcpy.SpatialReference(args.wkid) if args.wkid else None
    field_names = ["SHAPE@"] + [k for k in all_keys]
    written = 0

    def _coerce_attr(k, val):
        if k == "界址点数量":
            if val is None or val == "":
                return None
            try:
                return int(float(val))
            except (ValueError, TypeError):
                return None
        return "" if val is None else val

    with arcpy.da.InsertCursor(fc_path, field_names) as cur:
        for rings, attrs in all_features:
            if not rings or not rings[0]:
                continue
            # 构造 arcpy Polygon
            try:
                arrays = arcpy.Array()
                for ring in rings:
                    arr = arcpy.Array([arcpy.Point(x, y) for x, y in ring])
                    arrays.add(arr)
                # bugfix v1.0.3: 必须传 spatial_reference！未传时 arcpy 用默认容差
                # 构面，经纬度坐标(0.001°≈100m)会把顶点大量合并(749->7)；
                # 投影坐标因点间距远大于容差而不受影响。
                polygon = arcpy.Polygon(arrays, sr_poly)
                row = [polygon] + [_coerce_attr(k, attrs.get(k)) for k in all_keys]
                cur.insertRow(row)
                written += 1
            except Exception as e:
                print(f"[WARN] 写入几何失败: {e}", file=sys.stderr)
                continue

    print(f"[DONE] 导入 {written} 个地块到 {fc_path}")

    # 导入完成后自动加入当前活动地图（Pro 内运行时）
    add_to_active_map(fc_path, args.layer)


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


def auto_detect_format(text):
    """根据表头元信息、标题行/坐标行逗号数与坐标值域自动判断格式。"""
    norm = change_symbol(text)
    parts = _split_at_blocks(norm)
    header = parts[0] if parts else ""
    header_is_geo = ("计量单位=度" in header) or ("投影类型=无" in header)
    has_project_info = "[项目信息]" in header

    for part in parts[1:]:
        lines = [l.strip() for l in part.split("\n") if l.strip()]
        for line in lines:
            nc = count_commas(line)
            if nc == 8:
                # 9 字段标题：bptxt/gd/jsydbp/zjgg
                for l2 in lines:
                    nc2 = count_commas(l2)
                    if nc2 == 5:
                        return "zjgg"
                    if nc2 == 3:
                        return "bptxt" if has_project_info else "gd"
                return "bptxt" if has_project_info else "gd"
            if nc == 4:
                # 5 字段标题：yzt（投影 yx: 编号,名称,类型,,@）vs zf（地理 xy: 点数,名称,类型,用途,@）
                if header_is_geo:
                    return "zf"
                # 检查坐标行数值范围：经纬度落入 [-180,180] x [-90,90] 判为 zf
                for l2 in lines:
                    if count_commas(l2) == 3:
                        segs = [x.strip() for x in l2.split(",")]
                        try:
                            c1, c2 = float(segs[2]), float(segs[3])
                            if -180.0 <= c1 <= 180.0 and -90.0 <= c2 <= 90.0:
                                return "zf"
                            return "yzt"
                        except (ValueError, IndexError):
                            pass
                # 无有效坐标行时看标题结构：zf 首列为点数(>=3)且第4列可非空；yzt 第4列为空
                fields = [x.strip() for x in line.split(",")]
                try:
                    if len(fields) >= 4 and int(float(fields[0])) >= 3 and fields[3]:
                        return "zf"
                except (ValueError, TypeError):
                    pass
                return "yzt"
    return "gd"


if __name__ == "__main__":
    main()
