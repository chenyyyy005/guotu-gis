# -*- coding: utf-8 -*-
"""
run_area_stats.py
=================
面积统计独立入口（村庄规划底图 skill）。

不依赖 ArcGIS 工程，传 GDB 路径 + 村码即可统计。
供不需要生成底图、只想出面积统计的场景使用。

执行环境：ArcGIS Pro 内置 ArcPy Python。

用法:
    python run_area_stats.py --gdb D:/x/xxx.gdb --village 420921105019 --out D:/output
    python run_area_stats.py --gdb D:/x/xxx.gdb --village 420921105019 420921103010 --out D:/output
"""

import argparse
import os
import sys

import arcpy

# 同目录模块
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import area_stats


def _safe_make_where(field, codes):
    """构造 ZLDWDM 前缀匹配 SQL（复用主流程逻辑，避免 import village_planning）。"""
    parts = [f"{field} LIKE '{c}%'" for c in codes]
    return " OR ".join(parts)


def find_dltb(gdb_path):
    """在 GDB 中查找 DLTB 图层（可能在数据集下，用 Walk 兜底）。"""
    for dirpath, _dirnames, filenames in arcpy.da.Walk(gdb_path, datatype="FeatureClass"):
        for fc in filenames:
            if fc == "DLTB":
                return os.path.join(dirpath, fc)
    return None


def select_village_dltb(gdb_path, village_codes):
    """
    按村码筛选 DLTB 到内存图层，返回要素类路径。

    村码 12 位，匹配 ZLDWDM 前 12 位（支持多村合并）。
    """
    if not os.path.exists(gdb_path) or not gdb_path.lower().endswith(".gdb"):
        raise FileNotFoundError(f"GDB 不存在或非 .gdb 路径: {gdb_path}")
    dltb_src = find_dltb(gdb_path)
    if dltb_src is None:
        raise FileNotFoundError(f"GDB 中无 DLTB 图层: {gdb_path}")
    where = _safe_make_where("ZLDWDM", village_codes)
    out_fc = "memory/_dltb_selected"
    if arcpy.Exists(out_fc):
        arcpy.management.Delete(out_fc)  # 清理可能存在的旧图层
    # 用 analysis.Select（要素类->要素类，按 where 选），不是 management.SelectLayerByAttribute（需先建图层）
    arcpy.analysis.Select(dltb_src, out_fc, where)
    count = int(arcpy.management.GetCount(out_fc).getOutput(0))
    print(f"  筛选 DLTB: 村码 {village_codes} -> {count} 个图斑")
    return out_fc


def main():
    ap = argparse.ArgumentParser(description="村庄规划面积统计（独立运行）")
    ap.add_argument("--gdb", required=True, help="变更调查数据库 GDB 路径")
    ap.add_argument("--village", nargs="+", required=True, help="12 位村庄编码（可多个）")
    ap.add_argument("--out", required=True, help="输出目录")
    ap.add_argument(
        "--skill-dir", default=None,
        help="skill 根目录（定位 assets/village_map/），默认自动向上回溯三级目录",
    )
    args = ap.parse_args()

    # 村码位数校验（6 位=县、9 位=乡镇、12 位=村，统计须 12 位村码）
    for c in args.village:
        if len(str(c).strip()) != 12:
            print(f"[错误] 村庄编码必须为 12 位村码: {c}")
            sys.exit(1)

    skill_dir = args.skill_dir or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    mapping_csv = os.path.join(skill_dir, "assets", "village_map", "DLBM_用地用海分类映射表.csv")
    if not os.path.exists(mapping_csv):
        print(f"[错误] 映射表不存在: {mapping_csv}")
        sys.exit(1)

    print("=" * 60)
    print("村庄规划面积统计 (独立运行)")
    print("=" * 60)
    print(f"输入 GDB: {args.gdb}")
    print(f"村庄编码: {args.village}")
    print(f"输出目录: {args.out}")

    # 1. 筛选村庄 DLTB
    print("\n[1/2] 筛选村庄 DLTB...")
    fc = select_village_dltb(args.gdb, [str(c) for c in args.village])

    # 2. 面积统计
    print("\n[2/2] 面积统计...")
    paths = area_stats.run(fc, mapping_csv, args.out)

    print("\n" + "=" * 60)
    print("完成，输出文件:")
    for p in paths:
        print(f"  {p}")
    print("=" * 60)


if __name__ == "__main__":
    main()
