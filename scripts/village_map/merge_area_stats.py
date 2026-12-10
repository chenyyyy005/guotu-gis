# -*- coding: utf-8 -*-
"""
merge_area_stats.py
===================
现状 vs 规划后 面积统计双列对比（村庄规划底图 skill 扩展）。

复用 area_stats.py 的统计核心，对两个要素类（现状 / 规划后）分别统计，
按地类编码【并集】对齐合并，输出 3 个对比 CSV：
    面积统计_对比_详情.csv / 面积统计_对比_一级类汇总.csv / 面积统计_对比_四大类汇总.csv

顺序保证（关键设计）：
- summarize_with_template 以映射表为骨架（left join），映射表内所有二级类
  无论面积是否为 0 都出现在行骨架中，再 sorted() 按编码排序。
- 合并时以两表代码【并集】为骨架再 sorted()：
    * 映射表内新地类（现状为 0、规划后 > 0）自动插入其编码位置（如 0901 排 0802 与 1001 之间）；
    * 映射表外新地类归入"未分类"，因"未"的 Unicode 码点大于数字，自然垫底；
    * 两表行数不同也不会错位。
- 比重列各自独立：现状比重 = 现状面积 / 现状总面积，规划后同理。

用法（ArcGIS Pro 内置 ArcPy Python）:
    python merge_area_stats.py --now <现状要素类> --plan <规划后要素类> --out <输出目录>
    [--mapping <统计映射表csv>] [--skill-dir <skill根目录>]

要素类传完整路径（如 output_gdb.gdb/DLTB_村庄图斑），不依赖地图图层名。
"""

import argparse
import csv
import os
import sys

import arcpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import area_stats

CATEGORY_ORDER = area_stats.CATEGORY_ORDER


def collect(feature_class, mapping_csv):
    """对单个要素类跑统计，返回 summarize_with_template 的明细行。"""
    mapping = area_stats.load_classify_mapping(mapping_csv)
    area_dict = area_stats.compute_layer_areas(feature_class, mapping)
    rows = area_stats.summarize_with_template(area_dict, mapping)
    return rows


def align(now_rows, plan_rows, key_field, skip_blank=False):
    """
    按 key_field 并集对齐两套行，sorted() 排序（与原脚本一致，未分类垫底）。

    skip_blank=True 时跳过 key 为空的行（一级类汇总用，未分类不计入）。
    返回 list[dict]: {key, meta, now_m2, plan_m2}
      meta = now/plan 行中非空的那个的元数据（一级类代码/名称/二级类名称/土地大类等）
    """
    now_by_key = {}
    plan_by_key = {}
    for r in now_rows:
        k = r[key_field]
        if k or not skip_blank:
            now_by_key[k] = r
    for r in plan_rows:
        k = r[key_field]
        if k or not skip_blank:
            plan_by_key[k] = r

    keys = sorted(set(now_by_key) | set(plan_by_key))
    merged = []
    for k in keys:
        nr = now_by_key.get(k)
        pr = plan_by_key.get(k)
        meta = nr or pr  # 元数据取非空行
        merged.append({
            "key": k,
            "meta": meta,
            "now_m2": (nr or {}).get("面积_平方米", 0.0) or 0.0,
            "plan_m2": (pr or {}).get("面积_平方米", 0.0) or 0.0,
        })
    return merged


def pct(part, whole):
    return f"{(part / whole * 100):.2f}%" if whole > 0 else "0.00%"


def export_compare(now_rows, plan_rows, output_dir):
    """输出 3 个对比 CSV：详情 / 一级类汇总 / 四大类汇总。"""
    os.makedirs(output_dir, exist_ok=True)
    now_total = sum(r["面积_平方米"] for r in now_rows)
    plan_total = sum(r["面积_平方米"] for r in plan_rows)

    # ---------- 1. 详情（二级类） ----------
    detail_path = os.path.join(output_dir, "面积统计_对比_详情.csv")
    rows = align(now_rows, plan_rows, "二级类代码")
    with open(detail_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["一级类代码", "一级类名称", "二级类代码", "二级类名称", "土地大类",
                    "面积(公顷)_现状", "面积(平方米)_现状", "比重_现状",
                    "面积(公顷)_规划后", "面积(平方米)_规划后", "比重_规划后",
                    "变化(公顷)"])
        for m in rows:
            meta = m["meta"]
            now_ha = round(m["now_m2"] / 10000.0, 2)
            plan_ha = round(m["plan_m2"] / 10000.0, 2)
            w.writerow([
                meta.get("一级类代码", ""), meta.get("一级类名称", ""),
                m["key"], meta.get("二级类名称", ""), meta.get("土地大类", ""),
                now_ha, round(m["now_m2"], 2), pct(m["now_m2"], now_total),
                plan_ha, round(m["plan_m2"], 2), pct(m["plan_m2"], plan_total),
                round(plan_ha - now_ha, 2),
            ])
        w.writerow(["", "总计", "", "", "",
                    round(now_total / 10000.0, 2), round(now_total, 2), "100.00%",
                    round(plan_total / 10000.0, 2), round(plan_total, 2), "100.00%",
                    round((plan_total - now_total) / 10000.0, 2)])

    # ---------- 2. 一级类汇总 ----------
    def agg_class(rows):
        agg = {}
        for r in rows:
            key = r["一级类代码"] or ""
            if not key:
                continue
            a = agg.setdefault(key, {
                "一级类代码": r["一级类代码"], "一级类名称": r["一级类名称"],
                "土地大类": set(), "面积_平方米": 0.0})
            if r["土地大类"]:
                a["土地大类"].add(r["土地大类"])
            a["面积_平方米"] += r["面积_平方米"]
        return agg

    now_cls = agg_class(now_rows)
    plan_cls = agg_class(plan_rows)
    cls_keys = sorted(set(now_cls) | set(plan_cls))
    class_path = os.path.join(output_dir, "面积统计_对比_一级类汇总.csv")
    with open(class_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["一级类代码", "一级类名称", "土地大类",
                    "面积(公顷)_现状", "面积(平方米)_现状", "比重_现状",
                    "面积(公顷)_规划后", "面积(平方米)_规划后", "比重_规划后",
                    "变化(公顷)"])
        for k in cls_keys:
            nr = now_cls.get(k, {})
            pr = plan_cls.get(k, {})
            meta = nr or pr
            cats = sorted(meta["土地大类"],
                          key=lambda c: CATEGORY_ORDER.index(c) if c in CATEGORY_ORDER else 99)
            now_m2 = nr.get("面积_平方米", 0.0) or 0.0
            plan_m2 = pr.get("面积_平方米", 0.0) or 0.0
            w.writerow([k, meta.get("一级类名称", ""), " / ".join(cats),
                        round(now_m2 / 10000.0, 2), round(now_m2, 2), pct(now_m2, now_total),
                        round(plan_m2 / 10000.0, 2), round(plan_m2, 2), pct(plan_m2, plan_total),
                        round((plan_m2 - now_m2) / 10000.0, 2)])
        w.writerow(["", "总计", "",
                    round(now_total / 10000.0, 2), round(now_total, 2), "100.00%",
                    round(plan_total / 10000.0, 2), round(plan_total, 2), "100.00%",
                    round((plan_total - now_total) / 10000.0, 2)])

    # ---------- 3. 四大类汇总 ----------
    def agg_cat(rows):
        agg = {c: 0.0 for c in CATEGORY_ORDER}
        for r in rows:
            c = r["土地大类"]
            if c in agg:
                agg[c] += r["面积_平方米"]
        return agg

    now_cat = agg_cat(now_rows)
    plan_cat = agg_cat(plan_rows)
    cat_path = os.path.join(output_dir, "面积统计_对比_四大类汇总.csv")
    with open(cat_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["土地大类",
                    "面积(公顷)_现状", "面积(平方米)_现状", "比重_现状",
                    "面积(公顷)_规划后", "面积(平方米)_规划后", "比重_规划后",
                    "变化(公顷)"])
        for c in CATEGORY_ORDER:
            now_m2 = now_cat[c]
            plan_m2 = plan_cat[c]
            w.writerow([c,
                        round(now_m2 / 10000.0, 2), round(now_m2, 2), pct(now_m2, now_total),
                        round(plan_m2 / 10000.0, 2), round(plan_m2, 2), pct(plan_m2, plan_total),
                        round((plan_m2 - now_m2) / 10000.0, 2)])
        w.writerow(["总计",
                    round(now_total / 10000.0, 2), round(now_total, 2), "100.00%",
                    round(plan_total / 10000.0, 2), round(plan_total, 2), "100.00%",
                    round((plan_total - now_total) / 10000.0, 2)])

    print(f"  对比详情: {detail_path}")
    print(f"  对比一级类: {class_path}")
    print(f"  对比四大类: {cat_path}")
    print(f"  现状总面积 {round(now_total/10000,2)} 公顷 -> 规划后 {round(plan_total/10000,2)} 公顷")
    return [detail_path, class_path, cat_path]


def main():
    ap = argparse.ArgumentParser(description="现状 vs 规划后 面积统计双列对比")
    ap.add_argument("--now", required=True, help="现状要素类（完整路径）")
    ap.add_argument("--plan", required=True, help="规划后要素类（完整路径）")
    ap.add_argument("--out", required=True, help="输出目录")
    ap.add_argument("--mapping", default=None, help="统计映射表 CSV（默认 skill assets/village_map 下）")
    ap.add_argument("--skill-dir", default=None, help="skill 根目录（默认自动向上回溯三级目录）")
    args = ap.parse_args()

    skill_dir = args.skill_dir or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    mapping_csv = args.mapping or os.path.join(skill_dir, "assets", "village_map", "DLBM_用地用海分类映射表.csv")
    if not os.path.exists(mapping_csv):
        print(f"[错误] 映射表不存在: {mapping_csv}")
        sys.exit(1)

    print("=" * 60)
    print("现状 vs 规划后 面积统计双列对比")
    print("=" * 60)
    print(f"现状要素类: {args.now}")
    print(f"规划后要素类: {args.plan}")
    print(f"映射表: {mapping_csv}")
    print(f"输出目录: {args.out}")

    print("\n[1/2] 统计现状图层...")
    now_rows = collect(args.now, mapping_csv)
    print("\n[2/2] 统计规划后图层...")
    plan_rows = collect(args.plan, mapping_csv)

    print("\n[合并] 按地类编码并集对齐排序...")
    paths = export_compare(now_rows, plan_rows, args.out)

    print("\n" + "=" * 60)
    print("完成，输出文件:")
    for p in paths:
        print(f"  {p}")
    print("=" * 60)


if __name__ == "__main__":
    main()
