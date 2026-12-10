# -*- coding: utf-8 -*-
"""
行政区代码查询/互转/联动工具。

功能模式(用 --mode 指定):
  reverse   : 代码 -> 名称(解码, 6/9/12 位均可)
  forward   : 名称 -> 代码(正向查询, 支持模糊匹配)
  cascade   : 省 -> 市 -> 县 -> 乡镇 级联查询(列出下级)
  fields    : 批量解码要素图层的行政区字段(需 arcpy, 写回 XJBM/XJMC/XZBM/XZMC)

字典文件(assets/admin_code/county_data.json + township_data.json):
  结构 = {省拼音: {代码: 名称}}
  county = 6 位县级代码, township = 9 位乡镇代码

用法示例:
  # 代码 -> 名称
  python lookup_admin_code.py --mode reverse --code 420921
  python lookup_admin_code.py --mode reverse --code 420921102

  # 名称 -> 代码(精确或模糊)
  python lookup_admin_code.py --mode forward --name "孝昌县"
  python lookup_admin_code.py --mode forward --name "孝昌" --fuzzy

  # 级联: 列出某省的所有县(或某县的所有乡镇)
  python lookup_admin_code.py --mode cascade --province "湖北"
  python lookup_admin_code.py --mode cascade --county 420921

  # 批量解码图层字段(需 arcpy, 写回 4 个字段)
  python lookup_admin_code.py --mode fields --input D:/x.gdb/Layer --code-field XZQDM

依赖:
  reverse/forward/cascade: 仅系统 Python 标准库
  fields: 需要 arcpy(使用 ArcGIS Pro 内置 ArcPy Python 调用)

字典路径默认相对本脚本 ../../assets/admin_code/, 可用 --data-dir 覆盖。
"""
import argparse
import json
import os
import re
import sys

try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass


# ============================================================
# CONFIG (AI 可改)
# ============================================================
DEFAULT_DATA_DIR = os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'assets', 'admin_code')
)
COUNTY_FILE = 'county_data.json'
TOWNSHIP_FILE = 'township_data.json'

# 拼音省名 -> 中文省名(字典 key 是拼音, 用户输入通常是中文)
PROVINCE_PINYIN_TO_CN = {
    'beijing': '北京市', 'tianjin': '天津市', 'hebei': '河北省',
    'shanxi': '山西省', 'neimenggu': '内蒙古自治区', 'liaoning': '辽宁省',
    'jilin': '吉林省', 'heilongjiang': '黑龙江省', 'shanghai': '上海市',
    'jiangsu': '江苏省', 'zhejiang': '浙江省', 'anhui': '安徽省',
    'fujian': '福建省', 'jiangxi': '江西省', 'shandong': '山东省',
    'henan': '河南省', 'hubei': '湖北省', 'hunan': '湖南省',
    'guangdong': '广东省', 'guangxi': '广西壮族自治区', 'hainan': '海南省',
    'chongqing': '重庆市', 'sichuan': '四川省', 'guizhou': '贵州省',
    'yunnan': '云南省', 'xizang': '西藏自治区', 'shaanxi': '陕西省',
    'gansu': '甘肃省', 'qinghai': '青海省', 'ningxia': '宁夏回族自治区',
    'xinjiang': '新疆维吾尔自治区',
}
# 反向:中文省名(去"省/市/自治区"等) -> 拼音 key
CN_TO_PINYIN = {}
for py, cn in PROVINCE_PINYIN_TO_CN.items():
    CN_TO_PINYIN[cn] = py
    # 去掉常见后缀做别名
    for suffix in ('省', '市', '壮族自治区', '回族自治区',
                   '维吾尔自治区', '自治区'):
        if cn.endswith(suffix):
            CN_TO_PINYIN[cn[:-len(suffix)]] = py
            break

# 直辖市代码前缀(2 位), 这些省没有地级市层
MUNICIPALITY_PREFIXES = {'11', '12', '31', '50'}
MUNICIPALITY_NAMES = {'11': '北京市', '12': '天津市', '31': '上海市', '50': '重庆市'}

# 省直辖县级市代码特征(第 3-4 位为 90)
PROV_DIRECT_CITY_PATTERN = re.compile(r'^\d{2}90')


# ============================================================
# 字典加载
# ============================================================
def load_dicts(data_dir):
    """加载县级与乡镇级字典, 返回 (county_flat, township_flat, county_by_prov, township_by_prov)。
    flat = {code: name} 全量扁平字典; by_prov = {拼音: {code: name}} 原始分组。
    """
    county_path = os.path.join(data_dir, COUNTY_FILE)
    township_path = os.path.join(data_dir, TOWNSHIP_FILE)
    if not os.path.exists(county_path):
        sys.stderr.write(f'[ERROR] 县级字典不存在: {county_path}\n')
        sys.exit(2)
    if not os.path.exists(township_path):
        sys.stderr.write(f'[ERROR] 乡镇字典不存在: {township_path}\n')
        sys.exit(2)

    with open(county_path, encoding='utf-8') as f:
        county_by_prov = json.load(f)
    with open(township_path, encoding='utf-8') as f:
        township_by_prov = json.load(f)

    county_flat = {}
    for prov, items in county_by_prov.items():
        if isinstance(items, dict):
            county_flat.update(items)
    township_flat = {}
    for prov, items in township_by_prov.items():
        if isinstance(items, dict):
            township_flat.update(items)

    return county_flat, township_flat, county_by_prov, township_by_prov


# ============================================================
# 模式 1: reverse(代码 -> 名称)
# ============================================================
def normalize_code(source):
    """提取数字部分(容错: 用户可能带空格/横线)。"""
    if not source:
        return ''
    return ''.join(ch for ch in str(source) if ch.isdigit())


def reverse_decode(code_str, county_flat, township_flat):
    """解码 6/9/12 位代码 -> 名称。
    返回 dict: {raw, normalized, county_code, county_name, township_code, township_name, valid}
    """
    normalized = normalize_code(code_str)
    result = {
        'raw': code_str,
        'normalized': normalized,
        'county_code': '',
        'county_name': '',
        'township_code': '',
        'township_name': '',
        'valid': False,
    }
    if len(normalized) < 6:
        return result
    result['valid'] = True
    result['county_code'] = normalized[:6]
    result['county_name'] = county_flat.get(result['county_code'], '')
    if len(normalized) >= 9:
        result['township_code'] = normalized[:9]
        result['township_name'] = township_flat.get(result['township_code'], '')
    return result


def mode_reverse(args, county_flat, township_flat, *extra):
    r = reverse_decode(args.code, county_flat, township_flat)
    if not r['valid']:
        print(f'[FAIL] 代码无效(数字部分不足 6 位): 原始={args.code!r}')
        sys.exit(1)
    print(f'原始输入: {r["raw"]}')
    print(f'规整后  : {r["normalized"]}')
    print(f'县级代码: {r["county_code"] or "(无)"}')
    print(f'县级名称: {r["county_name"] or "(字典未收录, 可能是港澳台或近年新设)"}')
    if r['township_code']:
        print(f'乡镇代码: {r["township_code"]}')
        print(f'乡镇名称: {r["township_name"] or "(字典未收录, 可能乡镇撤并或近年调整)"}')
    # 额外提示省层
    if r['county_code']:
        prov_code = r['county_code'][:2]
        if prov_code in MUNICIPALITY_NAMES:
            print(f'所属省级: {MUNICIPALITY_NAMES[prov_code]}(直辖市)')
        else:
            prov_cn = _province_cn_by_prefix(prov_code, county_flat)
            if prov_cn:
                print(f'所属省级: {prov_cn}')
        if PROV_DIRECT_CITY_PATTERN.match(r['county_code']):
            print('[提示] 该代码为省直辖县级市/县, 无地级市归属层')


def _province_cn_by_prefix(prov_prefix, county_flat):
    """根据省级前缀(2 位)反查中文省名。"""
    for py, cn in PROVINCE_PINYIN_TO_CN.items():
        # 取该省任意一个县的代码前 2 位比对
        pass
    # 简化: 直接枚举省级前缀映射
    prefix_map = {
        '13': '河北省', '14': '山西省', '15': '内蒙古自治区',
        '21': '辽宁省', '22': '吉林省', '23': '黑龙江省',
        '32': '江苏省', '33': '浙江省', '34': '安徽省', '35': '福建省',
        '36': '江西省', '37': '山东省',
        '41': '河南省', '42': '湖北省', '43': '湖南省', '44': '广东省',
        '45': '广西壮族自治区', '46': '海南省',
        '51': '四川省', '52': '贵州省', '53': '云南省', '54': '西藏自治区',
        '61': '陕西省', '62': '甘肃省', '63': '青海省', '64': '宁夏回族自治区',
        '65': '新疆维吾尔自治区',
    }
    prefix_map.update({k: v for k, v in MUNICIPALITY_NAMES.items()})
    return prefix_map.get(prov_prefix)


# ============================================================
# 模式 2: forward(名称 -> 代码)
# ============================================================
def mode_forward(args, county_flat, township_flat, *extra):
    name = args.name.strip()
    if not name:
        sys.stderr.write('[ERROR] --name 不能为空\n')
        sys.exit(2)
    fuzzy = args.fuzzy

    if not fuzzy:
        # 精确匹配
        hits = [(code, n) for code, n in county_flat.items() if n == name]
        hits += [(code, n) for code, n in township_flat.items() if n == name]
    else:
        # 模糊: 名称包含查询串(双向)
        hits = [(code, n) for code, n in county_flat.items()
                if name in n or n in name]
        hits += [(code, n) for code, n in township_flat.items()
                 if name in n or n in name]

    # 去重(同名可能县乡镇都有)
    seen = set()
    unique = []
    for code, n in hits:
        key = (code, n)
        if key not in seen:
            seen.add(key)
            unique.append((code, n))

    if not unique:
        print(f'[FAIL] 未找到名称包含 "{name}" 的行政区')
        print('[提示] 1) 尝试加 --fuzzy 模糊匹配; '
              '2) 可能是港澳台(未收录); 3) 可能近年区划调整')
        sys.exit(1)

    print(f'查询: {name}(模糊={fuzzy}), 命中 {len(unique)} 条:')
    for code, n in sorted(unique):
        level = '县级(6位)' if len(code) == 6 else '乡镇级(9位)'
        print(f'  [{level}] {code} = {n}')


# ============================================================
# 模式 3: cascade(级联查询下级)
# ============================================================
def mode_cascade(args, county_flat, township_flat,
                 county_by_prov, township_by_prov):
    # 三种入口: --province(列某省的县) / --county(列某县的乡镇) /
    # 无参(列所有省)
    if args.province:
        prov_py = _resolve_province(args.province)
        if not prov_py:
            print(f'[FAIL] 无法识别省份: {args.province}')
            print('[提示] 可用省份(中文或拼音):',
                  ', '.join(sorted(PROVINCE_PINYIN_TO_CN.values())[:5]),
                  '... (共 31 个)')
            sys.exit(1)
        cn = PROVINCE_PINYIN_TO_CN[prov_py]
        items = county_by_prov.get(prov_py, {})
        print(f'{cn}({prov_py}) 下属县级区划 {len(items)} 个:')
        for code, name in sorted(items.items()):
            tag = ''
            if PROV_DIRECT_CITY_PATTERN.match(code):
                tag = ' [省直辖县级市/县]'
            print(f'  {code} {name}{tag}')
        return

    if args.county:
        county_code = normalize_code(args.county)[:6]
        if len(county_code) < 6:
            print(f'[FAIL] --county 需 6 位县级代码: {args.county}')
            sys.exit(2)
        county_name = county_flat.get(county_code, '(字典未收录)')
        # 列该县下所有乡镇(代码前 9 位中前 6 == county_code)
        towns = {code: name for code, name in township_flat.items()
                 if code.startswith(county_code)}
        print(f'{county_name}({county_code}) 下属乡镇/街道 {len(towns)} 个:')
        for code, name in sorted(towns.items()):
            print(f'  {code} {name}')
        return

    # 无参: 列所有省
    print('全国省级区划(31 个, 拼音 key -> 中文):')
    for py in sorted(PROVINCE_PINYIN_TO_CN.keys()):
        cn = PROVINCE_PINYIN_TO_CN[py]
        n_county = len(county_by_prov.get(py, {}))
        n_town = len(township_by_prov.get(py, {}))
        print(f'  {py:14s} {cn:12s} [县 {n_county}, 乡镇 {n_town}]')


def _resolve_province(user_input):
    """用户输入(中文或拼音) -> 拼音 key。"""
    s = user_input.strip()
    if not s:
        return None
    # 直接拼音
    if s in PROVINCE_PINYIN_TO_CN:
        return s
    # 中文全称
    if s in CN_TO_PINYIN:
        return CN_TO_PINYIN[s]
    # 模糊拼音前缀
    for py in PROVINCE_PINYIN_TO_CN:
        if py.startswith(s.lower()):
            return py
    return None


# ============================================================
# 模式 4: fields(批量解码图层字段, 需 arcpy)
# ============================================================
def mode_fields(args, county_flat, township_flat, *extra):
    try:
        import arcpy
    except ImportError:
        sys.stderr.write('[ERROR] fields 模式需要 arcpy, '
                         '请使用 ArcGIS Pro 内置 ArcPy Python 调用\n')
        sys.exit(2)

    input_data = args.input
    code_field = args.code_field
    if not input_data or not code_field:
        sys.stderr.write('[ERROR] --input 和 --code-field 必填\n')
        sys.exit(2)

    # 输出字段名(可参数化)
    county_code_f = args.county_code_field
    county_name_f = args.county_name_field
    township_code_f = args.township_code_field
    township_name_f = args.township_name_field

    # 预检字段存在
    existing = [f.name for f in arcpy.ListFields(input_data)]
    if code_field not in existing:
        sys.stderr.write(f'[ERROR] 源字段 {code_field} 不存在于 {input_data}\n')
        sys.exit(2)

    # 补建缺失的输出字段
    field_specs = [
        (county_code_f, 'TEXT', 6),
        (county_name_f, 'TEXT', 100),
        (township_code_f, 'TEXT', 9),
        (township_name_f, 'TEXT', 100),
    ]
    for fname, ftype, flen in field_specs:
        if fname and fname not in existing:
            arcpy.management.AddField(input_data, fname, ftype,
                                      field_length=flen)
            print(f'[ADD] 创建字段 {fname}({ftype}, len={flen})')

    total = int(arcpy.management.GetCount(input_data)[0])
    processed = invalid = county_miss = township_miss = 0
    print(f'[RUN] 开始处理 {total} 行, 源字段={code_field}')

    with arcpy.da.UpdateCursor(
        input_data,
        [code_field, county_code_f, county_name_f,
         township_code_f, township_name_f]
    ) as cur:
        for row in cur:
            src = row[0]
            src_str = str(src) if src is not None else ''
            r = reverse_decode(src_str, county_flat, township_flat)

            row[1] = r['county_code'] if county_code_f else row[1]
            row[2] = r['county_name'] if county_name_f else row[2]
            row[3] = r['township_code'] if township_code_f else row[3]
            row[4] = r['township_name'] if township_name_f else row[4]
            cur.updateRow(row)

            processed += 1
            if not r['valid']:
                invalid += 1
            else:
                if r['county_code'] and not r['county_name']:
                    county_miss += 1
                if r['township_code'] and not r['township_name']:
                    township_miss += 1
            if processed % 1000 == 0 or processed == total:
                print(f'  进度: {processed}/{total}')

    print(f'[DONE] 处理 {processed}/{total}')
    print(f'  无效/空代码    : {invalid}')
    print(f'  县级名称未匹配: {county_miss}(可能港澳台或近年新设)')
    print(f'  乡镇名称未匹配: {township_miss}(可能乡镇撤并或近年调整)')


# ============================================================
# 主入口
# ============================================================
def main():
    ap = argparse.ArgumentParser(
        description='行政区代码查询/互转/联动工具')
    ap.add_argument('--mode', required=True,
                    choices=['reverse', 'forward', 'cascade', 'fields'],
                    help='查询模式')
    ap.add_argument('--data-dir', default=DEFAULT_DATA_DIR,
                    help=f'字典目录(默认 {DEFAULT_DATA_DIR})')
    # reverse
    ap.add_argument('--code', help='[reverse] 待解码的行政区代码(6/9/12 位)')
    # forward
    ap.add_argument('--name', help='[forward] 待查询的行政区名称')
    ap.add_argument('--fuzzy', action='store_true',
                    help='[forward] 模糊匹配(名称包含查询串)')
    # cascade
    ap.add_argument('--province',
                    help='[cascade] 省名(中文或拼音), 列该省所有县')
    ap.add_argument('--county',
                    help='[cascade] 6 位县级代码, 列该县所有乡镇')
    # fields
    ap.add_argument('--input',
                    help='[fields] 输入要素类/表路径(需 arcpy)')
    ap.add_argument('--code-field',
                    help='[fields] 源行政区代码字段名')
    ap.add_argument('--county-code-field', default='XJBM',
                    help='[fields] 输出县级代码字段名(默认 XJBM, 留空跳过)')
    ap.add_argument('--county-name-field', default='XJMC',
                    help='[fields] 输出县级名称字段名(默认 XJMC)')
    ap.add_argument('--township-code-field', default='XZBM',
                    help='[fields] 输出乡镇代码字段名(默认 XZBM)')
    ap.add_argument('--township-name-field', default='XZMC',
                    help='[fields] 输出乡镇名称字段名(默认 XZMC)')

    args = ap.parse_args()

    county_flat, township_flat, county_by_prov, township_by_prov = \
        load_dicts(args.data_dir)

    if args.mode == 'reverse':
        if not args.code:
            sys.stderr.write('[ERROR] reverse 模式需要 --code\n')
            sys.exit(2)
        mode_reverse(args, county_flat, township_flat)
    elif args.mode == 'forward':
        if not args.name:
            sys.stderr.write('[ERROR] forward 模式需要 --name\n')
            sys.exit(2)
        mode_forward(args, county_flat, township_flat)
    elif args.mode == 'cascade':
        mode_cascade(args, county_flat, township_flat,
                     county_by_prov, township_by_prov)
    elif args.mode == 'fields':
        mode_fields(args, county_flat, township_flat)


if __name__ == '__main__':
    main()
