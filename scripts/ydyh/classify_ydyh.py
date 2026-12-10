# -*- coding: utf-8 -*-
"""
用地用海分级脚本 (classify_ydyh.py)
=====================================

给用地用海图层(如规划用地层 GHDLTB / 现状用地层 XZDLTB)添加分级字段:
  - DLBM_1 (大类/一级类编码)  +  DLMC_1 (大类名称)
  - DLBM_2 (中类/二级类编码)  +  DLMC_2 (中类名称)
  - DLBM_3 (小类/三级类编码)  +  DLMC_3 (小类名称)

依据 CCTool CreateGradYDYH 逻辑:
  大类编码 = 原编码[:2],  大类名称 = 字典查表
  中类编码 = 原编码[:4] (不足4位留空),  中类名称 = 字典查表
  小类编码 = 原编码[:6] (不足6位留空),  小类名称 = 字典查表

用法 (使用 ArcGIS Pro 内置 ArcPy Python 调用):
  python classify_ydyh.py --fc D:/x.gdb/GHDLTB --code-field DLBM --version new

参数:
  --fc          : 输入要素类路径 (必填)
  --code-field  : 用地用海编码字段名 (默认 DLBM)
  --version     : 字典版本 new(新版,默认) / old(旧版) / new_long(补零版)
  --levels      : 分级深度 1(仅大类) / 2(大类+中类) / 3(全三级,默认)
  --overwrite   : 若分级字段已存在则覆盖(默认跳过)
  --list-only   : 只统计预览不写字段

依赖: arcpy (ArcGIS Pro 内置 ArcPy Python)
字典: import build_ydyh_dict (同目录,纯 Python 无 arcpy 依赖)

算法来源: CCTool CreateGradYDYH.xaml.cs,重写为 Python
许可: LGPL-3.0 算法思想源自 CCTool,代码重写
"""

import sys
import os
import argparse

try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_ydyh_dict import (
    code_to_name, to_category1, to_category2, to_category3,
    is_valid_code, is_sea_category, get_dict, sandiao_to_ydyh,
)

try:
    import arcpy
except ImportError:
    print("[ERROR] 本脚本需要 arcpy,请使用 ArcGIS Pro 内置 ArcPy Python 运行", file=sys.stderr)
    sys.exit(2)


def classify(fc, code_field, version="new", levels=3, overwrite=False, list_only=False,
             from_sanxiao=False, name_field="DLMC"):
    """给要素类分级。返回 (总数, 成功数, 未知编码清单, 海域图斑数)。

    from_sanxiao=True 时,输入数据是三调地类(code_field 存三调 DLBM 编码),
    会先用 name_field(三调 DLMC 名称)经 sandiao_to_ydyh 映射为用地用海编码,再分级。
    """
    # 1. 校验字段存在
    fields = [f.name for f in arcpy.ListFields(fc)]
    if code_field not in fields:
        print("[ERROR] 字段 '%s' 不存在,现有字段: %s" % (code_field, fields), file=sys.stderr)
        sys.exit(3)
    if from_sanxiao and name_field not in fields:
        print("[ERROR] --from-sanxiao 模式需要名称字段 '%s'(三调 DLMC)不存在。现有字段: %s" % (name_field, fields), file=sys.stderr)
        print("        提示:三调转用地用海靠地类名称映射,请指定含三调地类名称的字段(--name-field)", file=sys.stderr)
        sys.exit(3)

    # 2. 确定要添加的分级字段（已存在且未传 --overwrite 时真正跳过写入）
    # levels=1: DLBM_1/DLMC_1; levels=2: +DLBM_2/DLMC_2; levels=3: +DLBM_3/DLMC_3
    target_fields = []
    for lv in range(1, levels + 1):
        target_fields.append("DLBM_%d" % lv)
        target_fields.append("DLMC_%d" % lv)

    existing_set = set(fields)
    write_fields = []
    if not list_only:
        missing_defs = []
        for f in target_fields:
            if f not in existing_set:
                missing_defs.append([f, "TEXT", "", 60])
                write_fields.append(f)
            elif overwrite:
                write_fields.append(f)
            else:
                print("[WARN] 字段 '%s' 已存在且未指定 --overwrite, 跳过写入该字段" % f)
        if missing_defs:
            try:
                arcpy.management.AddFields(fc, missing_defs)
            except Exception:
                for fd in missing_defs:
                    arcpy.management.AddField(fc, fd[0], "TEXT", field_length=60)

    # 3. 统计 + (可选) 写入（--list-only 或无可写字段时用只读 SearchCursor）
    total = 0
    ok = 0
    unknown = {}  # code -> count
    sea_count = 0

    do_write = (not list_only) and bool(write_fields)
    read_fields = [code_field] + ([name_field] if from_sanxiao else [])
    cursor_fields = read_fields + (write_fields if do_write else [])
    cursor_cls = arcpy.da.UpdateCursor if do_write else arcpy.da.SearchCursor
    write_start = len(read_fields)

    with cursor_cls(fc, cursor_fields) as cur:
        for row in cur:
            total += 1
            val = row[0]
            if val is None or str(val).strip() == "":
                unknown["(空值)"] = unknown.get("(空值)", 0) + 1
                continue

            code = str(val).strip()
            # 三调数据:先用地类名称映射成用地用海编码,再走分级
            if from_sanxiao:
                sd_name = row[1]
                if sd_name is None or str(sd_name).strip() == "":
                    unknown["(三调名称空)"] = unknown.get("(三调名称空)", 0) + 1
                    continue
                mapped = sandiao_to_ydyh(str(sd_name).strip())
                if mapped is None:
                    sd_key = str(sd_name).strip()
                    unknown[sd_key] = unknown.get(sd_key, 0) + 1
                    continue
                code = mapped

            name = code_to_name(code, version)
            if name is None:
                unknown[code] = unknown.get(code, 0) + 1
                continue

            # 分级
            cat1 = to_category1(code, version) or ""
            cat2 = (to_category2(code, version) or "") if levels >= 2 else ""
            cat3 = (to_category3(code, version) or "") if levels >= 3 else ""

            # 中类/小类不足位数时留空(编码本身就是大类或中类)
            code2 = code[:4] if (levels >= 2 and len(code) >= 4) else ""
            code3 = code[:6] if (levels >= 3 and len(code) >= 6) else ""

            if is_sea_category(code):
                sea_count += 1

            ok += 1
            if do_write:
                vals = {
                    "DLBM_1": code[:2], "DLMC_1": cat1,
                    "DLBM_2": code2,    "DLMC_2": cat2,
                    "DLBM_3": code3,    "DLMC_3": cat3,
                }
                for offset, wf in enumerate(write_fields):
                    row[write_start + offset] = vals[wf]
                cur.updateRow(row)

    return total, ok, unknown, sea_count


def main():
    ap = argparse.ArgumentParser(description="用地用海分级:给图层加 DLBM_1/2/3 + DLMC_1/2/3 字段")
    ap.add_argument("--fc", required=True, help="输入要素类路径(必填)")
    ap.add_argument("--code-field", default="DLBM", help="用地用海编码字段(默认 DLBM)")
    ap.add_argument("--version", default="new", choices=["new", "old", "new_long"],
                    help="字典版本(默认 new 新版)")
    ap.add_argument("--levels", type=int, default=3, choices=[1, 2, 3],
                    help="分级深度 1=大类 / 2=大类+中类 / 3=全三级(默认 3)")
    ap.add_argument("--overwrite", action="store_true", help="覆盖已存在的分级字段")
    ap.add_argument("--list-only", action="store_true", help="只预览不写字段")
    ap.add_argument("--from-sanxiao", action="store_true",
                    help="输入是三调数据:先用三调地类名称映射为用地用海编码,再分级(避免编码冲突误判)")
    ap.add_argument("--name-field", default="DLMC",
                    help="三调地类名称字段(配合 --from-sanxiao,默认 DLMC)")
    args = ap.parse_args()

    print("=" * 55)
    print("[用地用海分级]")
    print("  要素类   : %s" % args.fc)
    print("  编码字段 : %s" % args.code_field)
    if args.from_sanxiao:
        print("  三调转换 : 开启(按 %s 名称映射为用地用海编码)" % args.name_field)
    print("  字典版本 : %s" % args.version)
    print("  分级深度 : %d (%s)" % (args.levels, "大类/中类/小类"[:args.levels * 3]))
    print("  模式     : %s" % ("仅预览" if args.list_only else "写字段"))
    print("=" * 55)

    total, ok, unknown, sea_count = classify(
        args.fc, args.code_field,
        version=args.version, levels=args.levels,
        overwrite=args.overwrite, list_only=args.list_only,
        from_sanxiao=args.from_sanxiao, name_field=args.name_field
    )

    print("\n[结果]")
    print("  总图斑数 : %d" % total)
    print("  成功分级 : %d" % ok)
    print("  海域图斑 : %d (编码 18~24)" % sea_count)
    print("  未知/空值: %d" % sum(unknown.values()))
    if unknown:
        print("  未知编码清单 (前 20 个):")
        for k, v in sorted(unknown.items(), key=lambda x: -x[1])[:20]:
            print("    %-20s : %d 个" % (k, v))
        if len(unknown) > 20:
            print("    ...还有 %d 种" % (len(unknown) - 20))

    if not args.list_only:
        print("\n[完成] 已给 %s 添加分级字段 (levels=%d)" % (args.fc, args.levels))


if __name__ == "__main__":
    main()
