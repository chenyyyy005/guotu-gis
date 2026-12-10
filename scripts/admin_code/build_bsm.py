# -*- coding: utf-8 -*-
"""
BSM(标识码)构造工具。

BSM = 村庄码(12 位) + OID(8 位右补零) = 20 位
  村庄码 = 行政区代码(6) + 乡镇(3) + 村(3) = 12 位
  OID    = 要素在该村范围内的顺序号, 右对齐补零至 8 位

功能模式(--mode):
  single : 单条构造(给一个村庄码 + 一个 OID)
  batch  : 批量构造(读图层, 按村庄码分组, 组内 OID 从 1 递增, 写回 BSM 字段)
  decode : 解码(给一个 20 位 BSM, 拆出村庄码 + OID + 县级代码 + 乡镇代码)

用法示例:
  # 单条构造
  python build_bsm.py --mode single --village 420921102200 --oid 1
  # --> BSM = 42092110220000000001

  # 解码
  python build_bsm.py --mode decode --bsm 42092110220000000042
  # --> village=420921102200 oid=42 county=420921 township=420921102

  # 批量(需 arcpy): 按 VILLAGE 字段分组, 组内 OID 递增, 写回 BSM 字段
  python build_bsm.py --mode batch \\
      --input D:/x.gdb/JQDLTB \\
      --village-field VILLAGE --bsm-field BSM

依赖:
  single/decode: 仅系统 Python 标准库
  batch: 需要 arcpy(使用 ArcGIS Pro 内置 ArcPy Python 调用)
"""
import argparse
import os
import sys

try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass


# ============================================================
# CONFIG
# ============================================================
VILLAGE_CODE_LEN = 12
OID_LEN = 8
BSM_LEN = VILLAGE_CODE_LEN + OID_LEN  # 20


# ============================================================
# 核心: 构造与解码
# ============================================================
def build_bsm(village_code, oid):
    """构造 20 位 BSM。
    village_code: 12 位纯数字字符串(必须恰好 12 位, 短码/超长均报错)
    oid:         正整数(>=1)或纯数字字符串(右补零至 8 位; 拒绝负数/0/小数/布尔)
    返回: 20 位 BSM 字符串
    """
    if village_code is None or isinstance(village_code, bool):
        raise ValueError(f'村庄码非法: {village_code!r}')
    vc_raw = str(village_code).strip()
    if not vc_raw.isdigit():
        raise ValueError(f'村庄码必须为纯数字: {village_code!r}')
    vc = vc_raw
    if len(vc) < VILLAGE_CODE_LEN:
        raise ValueError(
            f'村庄码过短: {vc}(len={len(vc)}), 应恰好 {VILLAGE_CODE_LEN} 位; '
            f'村庄码=县级(6)+乡镇(3)+村(3), 村段(后3位)不能省略, '
            f'如不知村码可先用乡镇码(9位)+000 占位')
    if len(vc) > VILLAGE_CODE_LEN:
        raise ValueError(
            f'村庄码超长: {vc}(len={len(vc)}), 应恰好 {VILLAGE_CODE_LEN} 位')

    if oid is None or isinstance(oid, bool):
        raise ValueError(f'OID 必须为正整数: {oid!r}')
    if isinstance(oid, int):
        oid_int = oid
    elif isinstance(oid, str):
        s = oid.strip()
        if not s or not s.isdigit():
            raise ValueError(f'OID 必须为正整数(不能为负数、小数或含非数字): {oid!r}')
        oid_int = int(s)
    else:
        raise ValueError(f'OID 必须为正整数: {oid!r}')
    if oid_int <= 0:
        raise ValueError(f'OID 必须为正整数(>= 1): {oid!r}')

    oid_str = str(oid_int)
    if len(oid_str) > OID_LEN:
        raise ValueError(
            f'OID 超长: {oid_str}(len={len(oid_str)}), 应不超过 {OID_LEN} 位')
    oid_str = oid_str.zfill(OID_LEN)

    bsm = vc + oid_str
    if len(bsm) != BSM_LEN:
        raise ValueError(f'BSM 长度错误: {bsm}(len={len(bsm)})')
    return bsm


def decode_bsm(bsm):
    """解码 20 位 BSM -> dict。"""
    s = ''.join(ch for ch in str(bsm) if ch.isdigit())
    if len(s) != BSM_LEN:
        raise ValueError(f'BSM 长度错误: {bsm}(数字部分 len={len(s)}), 应 {BSM_LEN} 位')
    return {
        'bsm': s,
        'village_code': s[:VILLAGE_CODE_LEN],
        'oid': int(s[VILLAGE_CODE_LEN:]),
        'county_code': s[:6],
        'township_code': s[:9],
    }


# ============================================================
# 模式 1: single
# ============================================================
def mode_single(args):
    try:
        bsm = build_bsm(args.village, args.oid)
    except ValueError as e:
        sys.stderr.write(f'[ERROR] {e}\n')
        sys.exit(1)
    print(f'村庄码: {args.village}')
    print(f'OID   : {args.oid}')
    print(f'BSM   : {bsm}')
    # 附加结构解析
    d = decode_bsm(bsm)
    print(f'  县级代码(前6) : {d["county_code"]}')
    print(f'  乡镇代码(前9) : {d["township_code"]}')
    print(f'  村庄码(前12)  : {d["village_code"]}')
    print(f'  OID(后8)      : {d["oid"]:08d}')


# ============================================================
# 模式 2: decode
# ============================================================
def mode_decode(args):
    try:
        d = decode_bsm(args.bsm)
    except ValueError as e:
        sys.stderr.write(f'[ERROR] {e}\n')
        sys.exit(1)
    print(f'输入 BSM: {args.bsm}')
    print(f'规整后  : {d["bsm"]}')
    print(f'村庄码  : {d["village_code"]}')
    print(f'  县级代码(前6): {d["county_code"]}')
    print(f'  乡镇代码(前9): {d["township_code"]}')
    print(f'OID     : {d["oid"]}')


# ============================================================
# 模式 3: batch(需 arcpy)
# ============================================================
def mode_batch(args):
    try:
        import arcpy
    except ImportError:
        sys.stderr.write('[ERROR] batch 模式需要 arcpy, '
                         '请使用 ArcGIS Pro 内置 ArcPy Python 调用\n')
        sys.exit(2)

    input_data = args.input
    village_field = args.village_field
    bsm_field = args.bsm_field
    if not input_data or not village_field or not bsm_field:
        sys.stderr.write('[ERROR] --input/--village-field/--bsm-field 必填\n')
        sys.exit(2)

    existing = [f.name for f in arcpy.ListFields(input_data)]
    if village_field not in existing:
        sys.stderr.write(
            f'[ERROR] 村庄码字段 {village_field} 不存在于 {input_data}\n')
        sys.exit(2)
    if bsm_field not in existing:
        sys.stderr.write(
            f'[ERROR] BSM 字段 {bsm_field} 不存在, 请先创建(TEXT, len>=20)\n')
        sys.exit(2)

    # 单遍 UpdateCursor 按村庄码分组递增分配 OID 并写回 BSM（严格校验恰好 12 位数字，不静默截断）
    from collections import defaultdict
    group_cursor = defaultdict(int)
    processed = 0
    invalid_vc = 0
    errors = 0
    print(f'[RUN] 单遍扫描并写回 BSM 到字段 {bsm_field}...')
    with arcpy.da.UpdateCursor(input_data,
                               [village_field, bsm_field]) as cur:
        for row in cur:
            vc_raw, _ = row
            vc = str(vc_raw).strip() if vc_raw is not None else ''
            if not vc.isdigit() or len(vc) != VILLAGE_CODE_LEN:
                invalid_vc += 1
                if invalid_vc <= 5:
                    sys.stderr.write(
                        f'  [WARN] 行 {processed}: 村庄码 {vc_raw!r} 非法(应恰好 {VILLAGE_CODE_LEN} 位纯数字), 已跳过\n')
                processed += 1
                continue
            group_cursor[vc] += 1
            oid = group_cursor[vc]
            try:
                bsm = build_bsm(vc, oid)
                row[1] = bsm
                cur.updateRow(row)
            except ValueError as e:
                errors += 1
                if errors <= 5:
                    sys.stderr.write(f'  [WARN] 行 {processed}: {e}\n')
            processed += 1
            if processed % 1000 == 0:
                print(f'  进度: {processed}')

    if invalid_vc:
        print(f'[WARN] {invalid_vc} 行村庄码长度或格式不合法(非 {VILLAGE_CODE_LEN} 位纯数字), 已跳过')
    print(f'[DONE] 处理 {processed} 行, 有效村庄组 {len(group_cursor)} 个, 错误 {errors}')
    print(f'[STAT] 各村庄组 OID 区间: '
          f'min={1 if group_cursor else 0}, max={max(group_cursor.values()) if group_cursor else 0}')


# ============================================================
# 主入口
# ============================================================
def main():
    ap = argparse.ArgumentParser(description='BSM(标识码)构造工具')
    ap.add_argument('--mode', required=True,
                    choices=['single', 'decode', 'batch'])
    # single
    ap.add_argument('--village', help='[single] 12 位村庄码')
    ap.add_argument('--oid', help='[single] OID(正整数)')
    # decode
    ap.add_argument('--bsm', help='[decode] 20 位 BSM')
    # batch
    ap.add_argument('--input',
                    help='[batch] 输入要素类/图层路径(需 arcpy)')
    ap.add_argument('--village-field', default='VILLAGE',
                    help='[batch] 村庄码字段名(默认 VILLAGE)')
    ap.add_argument('--bsm-field', default='BSM',
                    help='[batch] BSM 写回字段名(默认 BSM, 需预先存在)')
    args = ap.parse_args()

    if args.mode == 'single':
        if not args.village or args.oid is None:
            sys.stderr.write('[ERROR] single 模式需要 --village 和 --oid\n')
            sys.exit(2)
        mode_single(args)
    elif args.mode == 'decode':
        if not args.bsm:
            sys.stderr.write('[ERROR] decode 模式需要 --bsm\n')
            sys.exit(2)
        mode_decode(args)
    elif args.mode == 'batch':
        mode_batch(args)


if __name__ == '__main__':
    main()
