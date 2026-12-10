# -*- coding: utf-8 -*-
"""
三调地类分级脚本 (classify_land.py)
====================================

给三调地类图斑(DLTB)图层或要素类添加分级字段:
  - YJL (一级类)
  - EJL (二级类)
  - SDL  (三大类: 农用地/建设用地/未利用地)

用法 (使用 ArcGIS Pro 内置 ArcPy Python 调用):
  python classify_land.py --fc D:/x.gdb/DLTB --dl-field DLMC

参数:
  --fc         : 输入要素类路径 (必填)
  --dl-field   : 地类名称字段名 (默认 DLMC; 若图层用 DLBM 编码字段则配 --use-code)
  --use-code   : 切换为按 DLBM 编码字段分级(配合 --dl-field 指向编码字段)
  --overwrite  : 若 YJL/EJL/SDL 字段已存在则覆盖(默认跳过)
  --list-only  : 只统计不写字段,打印分级预览

依赖: arcpy (ArcGIS Pro 内置 ArcPy Python)

算法来源: CCTool GlobalData.dic_dlTo01/02/Sdl00 三字典,重写为 Python
许可: LGPL-3.0 算法思想源自 CCTool,代码重写
"""

import sys
import argparse

try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

# 引入本 skill 的字典模块(同目录)
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_dlbm_dict import (
    DLBM_ALL, DL_NAME_TO_LV1, DL_NAME_TO_LV2, DL_NAME_TO_SDL3,
    YD_SD, dlbm_to_name, name_to_level1, name_to_level2, name_to_sdl3,
    is_valid_dlmc,
)

try:
    import arcpy
except ImportError:
    print("[ERROR] 本脚本需要 arcpy,请使用 ArcGIS Pro 内置 ArcPy Python 运行", file=sys.stderr)
    sys.exit(2)


def classify(fc, dl_field, use_code=False, overwrite=False, list_only=False):
    """给要素类分级。返回 (总数, 成功数, 未知地类清单)。"""
    # 1. 校验字段存在
    fields = [f.name for f in arcpy.ListFields(fc)]
    if dl_field not in fields:
        print("[ERROR] 字段 '%s' 不存在,现有字段: %s" % (dl_field, fields), file=sys.stderr)
        sys.exit(3)

    # 2. 若非 list-only, 仅创建缺失字段; 已存在且未传 --overwrite 时真正跳过写入
    add_fields = ["YJL", "EJL", "SDL"]
    existing_set = set(fields)
    write_fields = []
    if not list_only:
        missing_defs = []
        for f in add_fields:
            if f not in existing_set:
                missing_defs.append([f, "TEXT", "", 50])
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
                    arcpy.management.AddField(fc, fd[0], "TEXT", field_length=50)

    # 3. 统计 + (可选) 写入（--list-only 或无可写字段时用只读 SearchCursor）
    total = 0
    ok = 0
    unknown = {}  # name -> count

    do_write = (not list_only) and bool(write_fields)
    cursor_fields = [dl_field] + (write_fields if do_write else [])
    cursor_cls = arcpy.da.UpdateCursor if do_write else arcpy.da.SearchCursor
    with cursor_cls(fc, cursor_fields) as cur:
        for row in cur:
            total += 1
            val = row[0]
            if val is None or str(val).strip() == "":
                unknown["(空值)"] = unknown.get("(空值)", 0) + 1
                continue

            val_str = str(val).strip()
            # 按名称还是按编码
            if use_code:
                name = dlbm_to_name(val_str)
                if name is None:
                    unknown[val_str] = unknown.get(val_str, 0) + 1
                    continue
            else:
                name = val_str
                if not is_valid_dlmc(name):
                    unknown[val_str] = unknown.get(val_str, 0) + 1
                    continue

            lv1 = name_to_level1(name)
            lv2 = name_to_level2(name)
            sdl3 = name_to_sdl3(name)
            if lv1 is None or sdl3 is None:
                unknown[val_str] = unknown.get(val_str, 0) + 1
                continue

            ok += 1
            if do_write:
                vals = {"YJL": lv1, "EJL": lv2, "SDL": sdl3}
                for pos, wf in enumerate(write_fields, start=1):
                    row[pos] = vals[wf]
                cur.updateRow(row)

    return total, ok, unknown


def main():
    ap = argparse.ArgumentParser(description="三调地类分级:给 DLTB 加 YJL/EJL/SDL 字段")
    ap.add_argument("--fc", required=True, help="输入要素类路径(必填)")
    ap.add_argument("--dl-field", default="DLMC", help="地类字段名(默认 DLMC)")
    ap.add_argument("--use-code", action="store_true", help="按 DLBM 编码字段分级(配合 --dl-field)")
    ap.add_argument("--overwrite", action="store_true", help="覆盖已存在的分级字段")
    ap.add_argument("--list-only", action="store_true", help="只预览不写字段")
    args = ap.parse_args()

    print("=" * 50)
    print("[三调地类分级]")
    print("  要素类   : %s" % args.fc)
    print("  地类字段 : %s (%s)" % (args.dl_field, "编码DLBM" if args.use_code else "名称DLMC"))
    print("  模式     : %s" % ("仅预览" if args.list_only else "写字段"))
    print("=" * 50)

    total, ok, unknown = classify(
        args.fc, args.dl_field,
        use_code=args.use_code, overwrite=args.overwrite, list_only=args.list_only
    )

    print("\n[结果]")
    print("  总图斑数 : %d" % total)
    print("  成功分级 : %d" % ok)
    print("  未知/空值: %d" % sum(unknown.values()))
    if unknown:
        print("  未知地类清单 (前 20 个):")
        for k, v in sorted(unknown.items(), key=lambda x: -x[1])[:20]:
            print("    %-20s : %d 个" % (k, v))
        if len(unknown) > 20:
            print("    ...还有 %d 种" % (len(unknown) - 20))

    if not args.list_only:
        print("\n[完成] 已给 %s 添加 YJL/EJL/SDL 三个分级字段" % args.fc)


if __name__ == "__main__":
    main()
