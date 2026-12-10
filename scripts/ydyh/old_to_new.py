# -*- coding: utf-8 -*-
"""
用地用海旧版转新版脚本 (old_to_new.py)
========================================

将图层中旧版用地用海编码批量转换为 2023 新版编码,并同步写出新版名称。

依据 CCTool YDYHOld2New + Data/Excel/旧用地用海编码_to_新用地用海编码.xlsx,
重写为 Python 字典映射,无需外部 Excel。

新旧版主要差异(转换规则,详见 references/ydyh/old-to-new-mapping.md):
  - 0203 橡胶园 -> 橡胶园地 (仅改名)
  - 0204 其他园地 -> 0204 油料园地 或 0205 其他园地 (拆分,默认归 0205)
  - 0601 乡村道路用地(含060101村道/060102村庄内部道路) -> 0601 农村道路(060101村道/060102田间道)
  - 0602 种植设施建设用地 -> 0602 设施农用地
  - 0603 畜禽养殖设施建设用地 / 0604 水产养殖设施建设用地 -> 0602 设施农用地下 060202/060203
  - 0903 娱乐康体用地 -> 0903 娱乐用地
  - 090301 娱乐用地 / 090302 康体用地 -> 0903 娱乐用地
  - 1207 城镇道路用地 -> 1207 城镇村道路用地
  - 1311 干渠 -> 1705 沟渠 (旧版干渠在公用设施,新版并入陆地水域沟渠)
  - 1312 水工设施用地 -> 1311 水工设施用地 (顺移)
  - 1313 其他公用设施用地 -> 1312 其他公用设施用地 (顺移)
  - 2102 体休闲娱乐用海 -> 2102 文体休闲娱乐用海 (改名)
  - 2202 其他特殊用海 -> 拆分 2202 科研教育用海 / 2206 其他特殊用海 (默认归 2206)
  - 新增 1804/2004/2005/2203/2204/2205 等无旧版对应(不可逆转换)

用法 (使用 ArcGIS Pro 内置 ArcPy Python 调用):
  python old_to_new.py --fc D:/x.gdb/GHDLTB --old-field DLBM --new-field DLBM_NEW --name-field DLMC_NEW

参数:
  --fc          : 输入要素类路径 (必填)
  --old-field   : 旧版编码字段名 (默认 DLBM)
  --new-field   : 新版编码输出字段名 (默认 DLBM_NEW;若与 old-field 同名需 --inplace)
  --name-field  : 新版名称输出字段名 (默认 DLMC_NEW;留空则不写名称)
  --inplace     : 就地覆盖 old-field (new-field 必须与 old-field 相同)
  --list-only   : 只预览转换结果不写字段

依赖: arcpy (ArcGIS Pro 内置 ArcPy Python)
字典: import build_ydyh_dict (YDYH_NEW 查名称)

算法来源: CCTool YDYHOld2New.xaml.cs + 旧转新映射表,重写为 Python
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
from build_ydyh_dict import YDYH_NEW, YDYH_OLD, code_to_name, normalize_code


# ============================================================
# 旧版编码 -> 新版编码 映射表
# ============================================================
# 大部分编码不变(同名同码),这里只列有变化的。
# 未列出的编码表示新旧一致(如 01/0101/0102 等)。
# 拆分类(一对多)默认取主映射,歧义编码会在转换时标注。
OLD2NEW_CODE = {
    # 园地
    "0203": "0203",        # 橡胶园 -> 橡胶园地 (仅改名,码不变)
    "0204": "0205",        # 其他园地 -> 拆分,默认归 0205 其他园地(原 0204 让位给油料园地)
    # 农业设施建设用地(06 重组)
    "0601": "0601",        # 乡村道路用地 -> 农村道路 (码不变,改名)
    "060101": "060101",    # 村道用地 -> 村道用地 (不变)
    "060102": "060102",    # 村庄内部道路用地 -> 田间道 (旧060102消失,归新060102田间道)
    "0602": "0602",        # 种植设施建设用地 -> 设施农用地 (码不变,改名+扩展)
    "0603": "060202",      # 畜禽养殖设施建设用地 -> 并入 0602 设施农用地下 060202
    "0604": "060203",      # 水产养殖设施建设用地 -> 并入 0602 设施农用地下 060203
    # 商业服务业
    "0903": "0903",        # 娱乐康体用地 -> 娱乐用地 (码不变,改名)
    "090301": "0903",      # 娱乐用地(旧中类) -> 娱乐用地(新中类)
    "090302": "0903",      # 康体用地 -> 并入 0903 娱乐用地 (新版取消康体)
    # 交通运输
    "1207": "1207",        # 城镇道路用地 -> 城镇村道路用地 (码不变,改名)
    # 公用设施(13 顺移:旧1311干渠移走,1312/1313前移)
    "1311": "1705",        # 干渠(旧公用设施) -> 新版并入陆地水域 1705 沟渠
    "1312": "1311",        # 水工设施用地 -> 1311
    "1313": "1312",        # 其他公用设施用地 -> 1312
    # 游憩用海
    "2102": "2102",        # 体休闲娱乐用海 -> 文体休闲娱乐用海 (码不变,改名)
    # 特殊用海(22 拆分)
    "2202": "2206",        # 其他特殊用海 -> 拆分,默认归 2206 其他特殊用海
    # 其他土地(23 调整: 旧2302田坎顺移至2303, 旧2303田间道移入060102)
    "2302": "2303",        # 田坎(旧2302) -> 田坎(新2303; 新2302为新增后备耕地)
    "2303": "060102",      # 田间道(旧2303) -> 田间道(新060102, 归入农村道路)
}


# 默认归并的歧义编码(一对多拆分时,标注需人工复核)
AMBIGUOUS_CODES = {"0204", "2202"}


def convert_code(old_code):
    """旧版编码 -> (新版编码, 是否歧义需复核)。未知/非法旧编码返回 (None, False)。"""
    raw = str(old_code).strip()
    if not raw or not raw.isdigit() or len(raw) not in (2, 4, 6):
        return None, False
    # 先对补零码归一化(如 060300 -> 0603, 010100 -> 0101),避免拼接出 8 位非法码
    code = normalize_code(raw)
    # 1. 直接命中旧转新映射表
    if code in OLD2NEW_CODE:
        return OLD2NEW_CODE[code], code in AMBIGUOUS_CODES
    # 2. 新旧一致的合法编码
    if code in YDYH_NEW:
        return code, False
    # 3. 6 位旧小类按前 4 位前缀转换（仅接受 YDYH_OLD 中合法旧码或补零码，拒绝如 060399 的非法码）
    if len(code) == 6 and (code in YDYH_OLD or code.endswith("00")):
        prefix4 = code[:4]
        if prefix4 in OLD2NEW_CODE:
            new_prefix = OLD2NEW_CODE[prefix4]
            if len(new_prefix) == 4:
                cand = new_prefix + code[4:]
                if cand in YDYH_NEW:
                    return cand, prefix4 in AMBIGUOUS_CODES
            return new_prefix, prefix4 in AMBIGUOUS_CODES
        if code in YDYH_OLD and prefix4 in YDYH_NEW:
            return prefix4, False
    return None, False


def main():
    ap = argparse.ArgumentParser(description="用地用海旧版转新版编码")
    ap.add_argument("--fc", required=True, help="输入要素类路径(必填)")
    ap.add_argument("--old-field", default="DLBM", help="旧版编码字段(默认 DLBM)")
    ap.add_argument("--new-field", default="DLBM_NEW", help="新版编码输出字段(默认 DLBM_NEW)")
    ap.add_argument("--name-field", default="DLMC_NEW", help="新版名称输出字段(默认 DLMC_NEW;留空不写)")
    ap.add_argument("--inplace", action="store_true", help="就地覆盖 old-field")
    ap.add_argument("--list-only", action="store_true", help="只预览不写字段")
    args = ap.parse_args()

    import arcpy

    write_name = args.name_field and args.name_field.strip() != ""
    out_code_field = args.old_field if args.inplace else args.new_field

    print("=" * 55)
    print("[用地用海旧版转新版]")
    print("  要素类     : %s" % args.fc)
    print("  旧编码字段 : %s" % args.old_field)
    print("  新编码字段 : %s%s" % (out_code_field, "(就地覆盖)" if args.inplace else ""))
    print("  新名称字段 : %s" % (args.name_field if write_name else "(不写)"))
    print("  模式       : %s" % ("仅预览" if args.list_only else "写字段"))
    print("=" * 55)

    # 校验字段
    fields = [f.name for f in arcpy.ListFields(args.fc)]
    if args.old_field not in fields:
        print("[ERROR] 旧编码字段 '%s' 不存在" % args.old_field, file=sys.stderr)
        sys.exit(3)

    # 添加输出字段
    if not args.list_only:
        add_defs = []
        if out_code_field not in fields:
            add_defs.append([out_code_field, "TEXT", "", 60])
        if write_name and args.name_field not in fields:
            add_defs.append([args.name_field, "TEXT", "", 60])
        if add_defs:
            try:
                arcpy.management.AddFields(args.fc, add_defs)
            except Exception:
                for fd in add_defs:
                    arcpy.management.AddField(args.fc, fd[0], "TEXT", field_length=60)

    # 转换（--list-only 用只读 SearchCursor；--inplace 避免重复字段名）
    total = 0
    converted = 0
    unchanged = 0
    unknown = {}
    ambiguous = {}
    if args.list_only:
        with arcpy.da.SearchCursor(args.fc, [args.old_field]) as cur:
            for row in cur:
                total += 1
                old_code = row[0]
                if old_code is None or str(old_code).strip() == "":
                    continue
                old_str = str(old_code).strip()
                new_code, is_amb = convert_code(old_str)
                if new_code is None:
                    unknown[old_str] = unknown.get(old_str, 0) + 1
                    continue
                if new_code == old_str:
                    unchanged += 1
                else:
                    converted += 1
                if is_amb:
                    ambiguous[old_str] = ambiguous.get(old_str, 0) + 1
    else:
        cursor_fields = [args.old_field]
        if out_code_field == args.old_field:
            out_idx = 0
        else:
            out_idx = len(cursor_fields)
            cursor_fields.append(out_code_field)
        name_idx = None
        if write_name:
            if args.name_field in cursor_fields:
                name_idx = cursor_fields.index(args.name_field)
            else:
                name_idx = len(cursor_fields)
                cursor_fields.append(args.name_field)

        with arcpy.da.UpdateCursor(args.fc, cursor_fields) as cur:
            for row in cur:
                total += 1
                old_code = row[0]
                if old_code is None or str(old_code).strip() == "":
                    continue
                old_str = str(old_code).strip()
                new_code, is_amb = convert_code(old_str)
                if new_code is None:
                    unknown[old_str] = unknown.get(old_str, 0) + 1
                    continue
                if new_code == old_str:
                    unchanged += 1
                else:
                    converted += 1
                if is_amb:
                    ambiguous[old_str] = ambiguous.get(old_str, 0) + 1

                row[out_idx] = new_code
                if name_idx is not None:
                    row[name_idx] = code_to_name(new_code, "new") or ""
                cur.updateRow(row)

    print("\n[结果]")
    print("  总图斑数   : %d" % total)
    print("  实际转换   : %d (编码有变化)" % converted)
    print("  原样保留   : %d (新旧编码一致)" % unchanged)
    print("  未知旧编码 : %d" % sum(unknown.values()))
    print("  歧义需复核 : %d (一对多拆分,已按默认归并,建议人工核对)" % sum(ambiguous.values()))
    if unknown:
        print("  未知编码清单 (前 20 个):")
        for k, v in sorted(unknown.items(), key=lambda x: -x[1])[:20]:
            print("    %-15s : %d 个" % (k, v))
    if ambiguous:
        print("  歧义编码清单 (前 20 个,建议人工核对归并是否合理):")
        for k, v in sorted(ambiguous.items(), key=lambda x: -x[1])[:20]:
            print("    %-15s : %d 个" % (k, v))

    if not args.list_only:
        print("\n[完成] 新版编码已写入 %s.%s" % (args.fc, out_code_field))


if __name__ == "__main__":
    main()
