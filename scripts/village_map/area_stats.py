# -*- coding: utf-8 -*-
"""
area_stats.py
=============
面积统计核心库（村庄规划底图 skill 用）。

复刻 cunzhuangguihua_v4 (mjtongji.py/sjcl.py) 的面积计算形式：
    1. 三级面积策略：Shape_Area 字段优先 -> SHAPE@AREA(投影) -> 重投影(地理)
    2. 模板化多级汇总：映射表 left join + 新地类追加
    3. 输出 详情/一级类/四大类 3 个 CSV（均含总计行 + 比重）

供主流程 village_planning.py 和独立入口 run_area_stats.py 共用。
依赖 arcpy（三级面积策略用 SearchCursor）。
"""

import csv
import os

# 四大类固定顺序（一级类汇总的土地大类列、四大类汇总共用）
CATEGORY_ORDER = ["农用地", "建设用地", "未利用地", "海域"]


def load_classify_mapping(csv_path):
    """
    加载统计映射表（DLBM_用地用海分类映射表.csv）。

    返回:
        dict{DLBM(str): {二级类代码, 二级类名称, 一级类代码, 一级类名称, 土地大类}}
        DLBM 键保留原始字符串（如 "0101"、"05H1"）。

    编码自动探测 utf-8-sig/gbk（兼容 Excel 导出的两种编码）。
    """
    if not os.path.exists(csv_path):
        raise FileNotFoundError(f"映射表不存在: {csv_path}")
    with open(csv_path, "rb") as f:
        raw = f.read()
    text = None
    for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError(f"无法解码映射表: {csv_path}")

    mapping = {}
    reader = csv.DictReader(text.splitlines())
    for row in reader:
        dlbm = (row.get("DLBM") or "").strip()
        if not dlbm:
            continue
        mapping[dlbm] = {
            "二级类代码": (row.get("二级类代码") or "").strip(),
            "二级类名称": (row.get("二级类名称") or "").strip(),
            "一级类代码": (row.get("一级类代码") or "").strip(),
            "一级类名称": (row.get("一级类名称") or "").strip(),
            "土地大类": (row.get("土地大类") or "").strip(),
        }
    return mapping


def resolve_classify_code(dlbm, mapping):
    """
    解析三调 DLBM 对应的用地用海二级类代码（主对应）。

    精确匹配映射表键；DLBM 为空或查不到返回 None。
    """
    if not dlbm:
        return None
    dlbm = str(dlbm).strip()
    return mapping.get(dlbm, {}).get("二级类代码")


def compute_layer_areas(feature_class, mapping, prefer_field="YDYHFLDM"):
    """
    三级面积策略 + 分组汇总。

    参数:
        feature_class: arcpy 要素类路径（如 output_gdb/DLTB_村庄图斑）
        mapping: load_classify_mapping 返回的映射 dict
        prefer_field: 优先用作分组键的字段（"YDYHFLDM"）；该字段不存在则用 DLBM 转码

    返回:
        dict{二级类代码(str): 平方米(float)}
        DLBM 转码失败的要素归入 "未分类"。

    三级面积策略（复刻 mjtongji.py:27-40）：
        ① 优先 Shape_Area 字段（ArcGIS 维护的面积，平方米）
        ② 无 Shape_Area -> SHAPE@AREA（投影坐标系直接用）
        ③ 地理坐标系 -> 先 Project 到 CGCS2000 投影带再算（改进自 3857）
    """
    import arcpy

    exist_fields = {f.name for f in arcpy.ListFields(feature_class)}

    # 决定分组字段
    if prefer_field in exist_fields:
        classify_field = prefer_field
        use_translate = False  # YDYHFLDM 直接是二级类代码，无需转码
    elif "DLBM" in exist_fields:
        classify_field = "DLBM"
        use_translate = True  # 需经 resolve_classify_code 转码
    else:
        raise ValueError(
            f"图层缺少分类字段: 既无 {prefer_field} 也无 DLBM"
        )

    # 先检查坐标系，再决定面积来源（地理坐标系下 GDB 的 Shape_Area 为平方度，绝不可直接使用）
    desc = arcpy.da.Describe(feature_class)
    sr = desc["spatialReference"]
    if sr is None:
        raise ValueError(f"图层无坐标系，无法计算面积: {feature_class}")

    use_geodesic = sr.type == "Geographic"
    if use_geodesic:
        area_field = "SHAPE@"
        source_desc = f"SHAPE@.getArea('GEODESIC','SQUAREMETERS')(地理坐标系 {sr.name})"
    elif "Shape_Area" in exist_fields:
        area_field = "Shape_Area"
        source_desc = f"Shape_Area 字段(投影坐标系 {sr.name})"
    else:
        area_field = "SHAPE@AREA"
        source_desc = f"SHAPE@AREA(投影坐标系 {sr.name})"

    # 遍历汇总
    area_dict = {}
    unmatched_dlbm = set()  # 转码失败的原始 DLBM（仅用于日志，不进返回值）
    with arcpy.da.SearchCursor(feature_class, [classify_field, area_field]) as cur:
        for raw_code, area_or_geom in cur:
            # 空分类不静默丢弃，统一归入"未分类"以保证三张表总面积严格守恒
            if raw_code is None:
                code = "未分类"
            elif use_translate:
                raw_str = str(raw_code).strip()
                code = resolve_classify_code(raw_str, mapping) or "未分类"
                if code == "未分类" and raw_str:
                    unmatched_dlbm.add(raw_str)
            else:
                code = str(raw_code).strip() or "未分类"
            try:
                if use_geodesic:
                    if area_or_geom is None:
                        continue
                    a = float(area_or_geom.getArea("GEODESIC", "SQUAREMETERS") or 0)
                else:
                    a = float(area_or_geom or 0)
            except (TypeError, ValueError):
                continue
            if a != a:  # NaN 检测
                continue
            area_dict[code] = area_dict.get(code, 0.0) + a

    if unmatched_dlbm:
        print(f"  未映射 DLBM 样本: {sorted(unmatched_dlbm)[:10]}  共{len(unmatched_dlbm)}个")

    print(f"  面积来源: {source_desc}")
    print(f"  分类字段: {classify_field}{'(转码)' if use_translate else ''}, 共 {len(area_dict)} 个二级类")
    return area_dict


def summarize_with_template(area_dict, mapping):
    """
    以映射表为骨架合并面积数据（left join），模板外新地类自动追加。

    参数:
        area_dict: compute_layer_areas 返回的 {二级类代码: 平方米}
        mapping: load_classify_mapping 返回的映射 dict

    返回:
        list[dict]，每行 = {
            一级类代码, 一级类名称, 二级类代码, 二级类名称, 土地大类,
            面积_公顷, 面积_平方米
        }
        模板内所有二级类都出现（面积为0），模板外的二级类追加（名称/大类留空）。
        保留 mjtongji.py:94-119 的新地类追加逻辑。
    """
    # 1. 映射表去重出二级类骨架（一个二级类代码对应唯一的一级类/大类）
    template_rows = {}  # {二级类代码: {...}}
    for dlbm, info in mapping.items():
        code = info["二级类代码"]
        if code and code not in template_rows:
            template_rows[code] = {
                "一级类代码": info["一级类代码"],
                "一级类名称": info["一级类名称"],
                "二级类代码": code,
                "二级类名称": info["二级类名称"],
                "土地大类": info["土地大类"],
            }

    # 2. 找模板外的二级类（area_dict 有但模板没有），追加
    #     注：含"未分类"——它进入明细行（保证详情总计含其面积），
    #     但一级类代码/土地大类为空，不会计入一级类汇总和四大类汇总。
    new_codes = set(area_dict.keys()) - set(template_rows.keys())
    for code in new_codes:
        template_rows[code] = {
            "一级类代码": "",
            "一级类名称": "",
            "二级类代码": code,
            "二级类名称": "",
            "土地大类": "",
        }
    if new_codes:
        print(f"  发现 {len(new_codes)} 个模板外二级类，已追加: {sorted(new_codes)[:10]}")

    # 3. 合并面积（公顷 + 平方米）
    rows = []
    for code in sorted(template_rows.keys()):
        base = template_rows[code]
        m2 = area_dict.get(code, 0.0)
        rows.append({
            "一级类代码": base["一级类代码"],
            "一级类名称": base["一级类名称"],
            "二级类代码": code,
            "二级类名称": base["二级类名称"],
            "土地大类": base["土地大类"],
            "面积_公顷": round(m2 / 10000.0, 2),
            "面积_平方米": round(m2, 2),
        })
    return rows


def export_three_summaries(detail_rows, output_dir):
    """
    输出 3 个 CSV：详情/一级类汇总/四大类汇总，均含总计行 + 比重。

    参数:
        detail_rows: summarize_with_template 返回的明细行列表
        output_dir: 输出目录（不存在则创建）

    返回:
        list[str]，3 个 CSV 路径（详情/一级类/四大类）
    """
    os.makedirs(output_dir, exist_ok=True)
    total_m2 = sum(r["面积_平方米"] for r in detail_rows)
    total_ha = round(total_m2 / 10000.0, 2)

    def pct(part, whole):
        return f"{(part / whole * 100):.2f}%" if whole > 0 else "0.00%"

    # ---- 1. 详情 CSV（二级类明细）----
    detail_path = os.path.join(output_dir, "面积统计_详情.csv")
    with open(detail_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["一级类代码", "一级类名称", "二级类代码", "二级类名称", "土地大类",
                    "面积(公顷)", "面积(平方米)", "比重"])
        for r in detail_rows:
            w.writerow([r["一级类代码"], r["一级类名称"], r["二级类代码"], r["二级类名称"],
                        r["土地大类"], r["面积_公顷"], r["面积_平方米"], pct(r["面积_平方米"], total_m2)])
        w.writerow(["", "总计", "", "", "", total_ha, round(total_m2, 2), "100.00%"])

    # ---- 2. 一级类汇总 CSV ----
    # 土地大类列收集该一级类下所有涉及的大类（一个一级类可能跨多个大类，
    # 如 05湿地/17陆地水域 同时含农用地与未利用地），跨大类时按固定顺序连接展示。
    # 无一级类代码的模板外/未分类行若有正面积，保留独立"未分类"行以保证总计守恒。
    class_agg = {}
    for r in detail_rows:
        key = r["一级类代码"] or ""
        if not key:
            if r["面积_平方米"] <= 0:
                continue
            key = "未分类"
            agg = class_agg.setdefault(key, {
                "一级类代码": "", "一级类名称": "未分类",
                "土地大类": {"未分类"}, "面积_平方米": 0.0
            })
            agg["面积_平方米"] += r["面积_平方米"]
            continue
        agg = class_agg.setdefault(key, {
            "一级类代码": r["一级类代码"], "一级类名称": r["一级类名称"],
            "土地大类": set(), "面积_平方米": 0.0
        })
        if r["土地大类"]:
            agg["土地大类"].add(r["土地大类"])
        agg["面积_平方米"] += r["面积_平方米"]
    class_path = os.path.join(output_dir, "面积统计_一级类汇总.csv")
    with open(class_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["一级类代码", "一级类名称", "土地大类", "面积(公顷)", "面积(平方米)", "比重"])
        ordered_keys = sorted(k for k in class_agg.keys() if k != "未分类")
        if "未分类" in class_agg:
            ordered_keys.append("未分类")
        for key in ordered_keys:
            agg = class_agg[key]
            cats = sorted(agg["土地大类"],
                          key=lambda c: CATEGORY_ORDER.index(c) if c in CATEGORY_ORDER else 99)
            ha = round(agg["面积_平方米"] / 10000.0, 2)
            w.writerow([agg["一级类代码"], agg["一级类名称"], " / ".join(cats),
                        ha, round(agg["面积_平方米"], 2), pct(agg["面积_平方米"], total_m2)])
        w.writerow(["", "总计", "", total_ha, round(total_m2, 2), "100.00%"])

    # ---- 3. 四大类汇总 CSV（固定 4 行，即使为 0；若有未分类面积则追加"未分类"行保证守恒）----
    categories = CATEGORY_ORDER
    cat_agg = {c: 0.0 for c in categories}
    unclassified_cat_m2 = 0.0
    for r in detail_rows:
        c = r["土地大类"]
        if c in cat_agg:
            cat_agg[c] += r["面积_平方米"]
        elif r["面积_平方米"] > 0:
            unclassified_cat_m2 += r["面积_平方米"]
    cat_path = os.path.join(output_dir, "面积统计_四大类汇总.csv")
    with open(cat_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["土地大类", "面积(公顷)", "面积(平方米)", "比重"])
        for c in categories:
            ha = round(cat_agg[c] / 10000.0, 2)
            w.writerow([c, ha, round(cat_agg[c], 2), pct(cat_agg[c], total_m2)])
        if unclassified_cat_m2 > 0:
            w.writerow(["未分类", round(unclassified_cat_m2 / 10000.0, 2),
                        round(unclassified_cat_m2, 2), pct(unclassified_cat_m2, total_m2)])
        w.writerow(["总计", total_ha, round(total_m2, 2), "100.00%"])

    print(f"  -> 详情: {detail_path}")
    print(f"  -> 一级类汇总: {class_path}")
    print(f"  -> 四大类汇总: {cat_path}")
    print(f"  总面积: {total_ha} 公顷 ({round(total_m2, 2)} 平方米)")
    return [detail_path, class_path, cat_path]


def run(feature_class, mapping_csv, output_dir):
    """
    一站式入口：面积统计全流程（主流程和独立脚本都调它）。

    参数:
        feature_class: arcpy 要素类路径
        mapping_csv: 统计映射表 CSV 路径
        output_dir: 输出目录

    返回:
        list[str]，3 个 CSV 路径
    """
    mapping = load_classify_mapping(mapping_csv)
    area_dict = compute_layer_areas(feature_class, mapping)
    rows = summarize_with_template(area_dict, mapping)
    return export_three_summaries(rows, output_dir)
