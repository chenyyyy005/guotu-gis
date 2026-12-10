# -*- coding: utf-8 -*-
r"""
国土空间规划 GDB 字段值域/约束/语义审查脚本（值层面检查）。
用法:
  全量值审查:   python audit_values.py --gdb "主库.gdb" [--gdb2 "扩展库.gdb"]
  仅YSDM语义:  python audit_values.py --gdb "..." --ysdm-only
  仅数值小数位: python audit_values.py --gdb "..." --float-only

说明:
  - 本脚本聚焦"值层面"：必填字段空缺、代码值合法性、YSDM 语义正确性、
    维护时间完整性、数值字段小数位（类型+数据双维度）。
  - 字段结构（类型/长度/别名）审查请用 audit_full.py。
  - 规程字典见 references/gdb_audit/spec-templates.md 第七、八、九节。
"""
import arcpy, os, sys, re, argparse, datetime, json
from collections import Counter

try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

# ============ 图层 base_name → 正确 YSDM（spec-templates.md 7.1）============
CORRECT_YSDM = {
    "YJJBNT":     ({"2090020212"}, "耕地和永久基本农田保护红线"),
    "YJJBNTBHHX": ({"2090020212"}, "耕地和永久基本农田保护红线"),
    "STBHHX":     ({"2090020213"}, "生态保护红线"),
    "CZKFBJ":     ({"2090020214"}, "城镇开发边界"),
    "DLCZJSYD":   ({"2001010100"}, "独立城镇建设(表11注1=2001010100,仅此单值)"),
    "LSWHBHX":    ({"2090022227"}, "历史文化保护线"),
    "ZXCQCSLX":   ({"2090020231"}, "中心城区城市蓝线"),
    "ZXCQCSLVX":  ({"2090020232"}, "中心城区城市绿线"),
    "ZXCQCSZX":   ({"2090020233"}, "中心城区城市紫线"),
    "ZXCQCSHX":   ({"2090020234"}, "中心城区城市黄线"),
    "YDYHGHFQ":   ({"2090020610"}, "用地用海规划分区"),
    "ZXCQGHFQ":   ({"2090020610"}, "中心城区规划分区"),
    "ZXCQGHYDYH": ({"2090020620"}, "中心城区规划用地用海"),
    "ZXCQDLHX":   ({"2090024135"}, "道路红线"),
    "ZXCQDLZXX":  ({"2090024134"}, "道路中心线"),
    "WWBHDWD":    ({"2090022801"}, "文物保护单位(点)"),
    "WWBHDWM":    ({"2090022803"}, "文物保护单位(面)"),
    "BKYDWWD":    ({"2090022823"}, "不可移动文物(点)"),
    "GHZZXQFW":   ({"2090029901"}, "规划镇中心区范围"),
    "ZXQGHFQ":    ({"2090029910"}, "镇中心区规划分区"),
    "ZXQGHYDYH":  ({"2090029920"}, "镇中心区规划用地用海"),
}

# 权威要素代码表（spec-templates.md 7.3 节选）
AUTH_YSDM = {
    "2090020212":"耕地和永久基本农田保护红线","2090020213":"生态保护红线",
    "2090020214":"城镇开发边界","2090022227":"历史文化保护线",
    "2090020231":"中心城区城市蓝线","2090020232":"中心城区城市绿线",
    "2090020233":"中心城区城市紫线","2090020234":"中心城区城市黄线",
    "2090020221":"天然林","2090020222":"生态公益林","2090020223":"湿地",
    "2090020224":"基本草原","2090020225":"河湖岸线","2090020226":"海岸线",
    "2090020228":"矿产资源开采保护线","2090020229":"洪涝风险控制线",
    "2090020235":"蓄滞洪区","2090020236":"水源涵养地","2090020237":"河湖水系",
    "2090020291":"工业用地控制线","2090020310":"生态系统(面)","2090020320":"生态廊道",
    "2090020330":"自然保护地","2090020340":"规划造林绿化空间",
    "2090020410":"农业生产空间布局","2090020420":"永久基本农田储备区",
    "2090020430":"耕地质量等级等别分区","2090020521":"城镇体系(点)",
    "2090020522":"镇村体系(点)","2090020610":"用地用海规划分区",
    "2090020620":"规划用地用海","2090022801":"文物保护单位(点)",
    "2090022803":"文物保护单位(面)","2090022804":"历史文化名城",
    "2090022805":"历史文化街区","2090022806":"历史文化名镇",
    "2090022807":"历史文化名村","2090022808":"传统村落","2090022809":"历史建筑(点)",
    "2090022811":"历史建筑(面)","2090022813":"大遗址","2090022814":"地下文物埋藏区",
    "2090022823":"不可移动文物(点)","2090024111":"公共服务设施(点)",
    "2090024113":"公共服务设施(面)","2090024121":"市政公用设施(点)",
    "2090024122":"市政公用设施(线)","2090024123":"市政公用设施(面)",
    "2090024131":"交通设施(点)","2090024133":"交通设施(面)",
    "2090024134":"道路中心线","2090024135":"道路红线",
    "2090024141":"防灾减灾设施(点)","2090024142":"防灾减灾设施(线)",
    "2090024143":"防灾减灾设施(面)","2090027130":"中心城区详细规划编制单元",
    "2090027160":"全域详细规划编制单元","2090027170":"村庄建设边界",
    "2090029901":"规划镇中心区范围","2090029910":"镇中心区规划分区",
    "2090029920":"镇中心区规划用地用海","2090010100":"现状用地用海",
    "2001010100":"(表11注1规定·不在权威表)",
}

# ============ 维护时间字段对照（spec-templates.md 8.1）============
WH_TIME_FIELD = {
    "YJJBNT":"BHSJ", "YJJBNTBHHX":"BHSJ",
    "STBHHX":"WHSJ","CZKFBJ":"WHSJ","DLCZJSYD":"WHSJ","GHZZXQFW":"WHSJ",
}

# ============ 必填字段（M）速查 ============
M_FIELDS_YJJBNT = ["BSM","YSDM","XZQDM","XZQMC","YJJBNTTBBH","TBBH","DLBM","DLMC",
    "QSXZ","QSDWDM","QSDWMC","ZLDWDM","ZLDWMC","YJJBNTTBMJ","YJJBNTMJ","ZLFLDM",
    "SJNF","CFZR","BHKSSJ","BHSJ","WDGD","SFWYYJJBNT"]
WHLY_N = {"N11","N21"}
WHLY_E = {"E11","E12","E13","E14","E15","E21","E22","E23","E24"}
WHLY_Y = {"Y10","Y20","Y30","Y40","Y50","Y60","Y70","Y99","Y90"}
KZBSHSLX = {"H10","B11","B21","B31","B32","B41","B51","B61","B71","B81"}
JDZBLY = {"J01","J02","J03","J10","J20","J30"}
WHLX = {"1","2","3"}

# ============ 数值字段小数位规程（spec-templates.md 第九节）============
# MJ类=2位；KCXS=4位；其余无明确规程
SPEC_FLOAT_SCALE = {
    "MJ":2, "YJJBNTTBMJ":2, "KCMJ":2, "YJJBNTMJ":2,
    "TBMJ":2, "TBDLMJ":2, "MJZB":2, "KCXS":4,
}
# Single 类型物理上无法存干净小数（SKILL.md 经验教训13），Float字段一律标警告
SINGLE_WARN_FIELDS = set(SPEC_FLOAT_SCALE.keys())

# ============ BSM 豁免名单（最高优先级保护，审查与修复共用）============
# 这三类图层的基础库沿用旧编码体系，BSM长度/中段位与表7规则不一致，
# 【审查时不报长度/中段位错误】【修复时绝不触碰】。待质检规则明确后再决定。
# 规程出处：表7注1规定BSM=18位(6+0000+8)，但此三类基础库编码体系不同。
# YJJBNTBHHX 为 YJJBNT 的表3别名，纳入同一豁免集合防别名绕过。
# ⚠️ 警告：修改此名单前必须确认，错误移除会导致脚本破坏这三个图层的BSM！
BSM_EXEMPT_BASES = {"CZKFBJ", "YJJBNT", "YJJBNTBHHX", "DLCZJSYD"}

# 维护层 base 名 → 基础库图层名 映射（规程表3三区三线名称差异）
# 维护层 WHQYJJBNT(base=YJJBNT) 对应基础库规程表3叫 YJJBNTBHHX
BSM_BASE_ALIASES = {
    "YJJBNT": ["YJJBNTBHHX", "YJJBNT"],
}

# ============ 工具函数 ============
def base_name(fc):
    up = fc.upper()
    for pre in ("WHC","WHQ","WHH"):
        if up.startswith(pre):
            rest = fc[len(pre):]
            rest_u = rest.upper()
            if rest_u.startswith("Z") and rest_u[1:3]=="ZX":
                rest = rest[1:]
            return rest
    return fc


def list_all_fcs(gdb):
    """递归枚举 GDB 根目录及全部要素数据集下的要素类，返回 [(fc_name, full_path), ...]。"""
    arcpy.env.workspace = gdb
    found = {}
    for fc in (arcpy.ListFeatureClasses() or []):
        found[fc] = os.path.join(gdb, fc)
    list_ds = getattr(arcpy, "ListDatasets", None)
    if callable(list_ds):
        for ds in (list_ds("", "Feature") or []):
            for fc in (arcpy.ListFeatureClasses(feature_dataset=ds) or []):
                found[fc] = os.path.join(gdb, ds, fc)
    return sorted(found.items(), key=lambda x: x[0])

_DICTS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dicts.json")
_DICTS = None

def _load_dicts():
    """加载四张代码表（GHFQDM/DLBM/YDYHFL/XZQDM）。失败时返回 None 并提示。"""
    global _DICTS
    if _DICTS is not None:
        return _DICTS
    if not os.path.exists(_DICTS_PATH):
        print("[WARN] 未找到 dicts.json（代码-名称匹配检查将跳过），"
              "请先运行 build_dicts.py 生成", file=sys.stderr)
        _DICTS = None
        return None
    with open(_DICTS_PATH, encoding="utf-8") as f:
        _DICTS = json.load(f)
    return _DICTS

def _norm_name(s):
    """名称归一化：去空白/全角空格/全角括号。用于码名比对。"""
    if s is None:
        return ""
    s = str(s).strip().replace(" ", "").replace("\u3000", "")
    return s

def has_field(fc, fname):
    return any(f.name == fname for f in arcpy.ListFields(fc))

def _is_geom_field(name):
    up = name.upper()
    if up == "SHAPE": return True
    return bool(re.match(r'^SHA?PE_?(LEN|AREA|LENGTH|LENG|LENTH)\w*$', up))

def _decimal_places(v):
    """返回数值小数位数（去末尾0）。None/NaN/Inf/不可解析返回None；正确支持科学计数法。"""
    if v is None:
        return None
    import math
    from decimal import Decimal, InvalidOperation
    try:
        f = float(v)
    except (ValueError, TypeError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    if f == int(f):
        return 0
    try:
        d = Decimal(str(f)).normalize()
    except InvalidOperation:
        return None
    exp = d.as_tuple().exponent
    return -exp if exp < 0 else 0

def _norm_date(v):
    """GDB Date 字段返回 datetime.datetime；规约为 YYYYMMDD 字符串便于跨库统一比对。
    返回 None 表示空值或不可解析。"""
    if v is None:
        return None
    if isinstance(v, (datetime.datetime, datetime.date)):
        return v.strftime("%Y%m%d")
    s = str(v).strip()
    if not s:
        return None
    # 容错：纯数字串（如 20260617）
    if re.fullmatch(r"\d{8}", s):
        return s
    return s  # 其它格式原样返回，便于异常排查

def scan(fc, gdb, full=None, cache=None):
    """一次游标合并扫描图层的 YSDM + 维护时间字段统计，并支持按 (gdb, fc) 缓存复用。"""
    cache_key = (gdb, fc)
    if cache is not None and cache_key in cache:
        return cache[cache_key]
    full = full or os.path.join(gdb, fc)
    bn = base_name(fc)
    total = int(arcpy.GetCount_management(full).getOutput(0))
    result = {"fc": fc, "base": bn, "total": total, "ysdm": None, "time": None}
    fld_names = {f.name for f in arcpy.ListFields(full)}
    want_ysdm = "YSDM" in fld_names
    tf = WH_TIME_FIELD.get(bn.upper())
    want_time = bool(tf and tf in fld_names)
    cur_flds = []
    if want_ysdm:
        cur_flds.append("YSDM")
    if want_time:
        cur_flds.append(tf)
    if cur_flds and total > 0:
        c_ysdm = Counter() if want_ysdm else None
        nn = 0
        date_vals = Counter() if want_time else None
        idx_t = 1 if want_ysdm else 0
        with arcpy.da.SearchCursor(full, cur_flds) as cur:
            for row in cur:
                if want_ysdm:
                    v = row[0]
                    c_ysdm[str(v) if v is not None else "<NULL>"] += 1
                if want_time:
                    d = _norm_date(row[idx_t])
                    if d is not None:
                        nn += 1
                        date_vals[d] += 1
        if want_ysdm:
            result["ysdm"] = c_ysdm
        if want_time:
            result["time"] = {"field": tf, "nonnull": nn, "values": date_vals}
    elif want_time:
        result["time"] = {"field": tf, "nonnull": 0, "values": Counter()}
    if cache is not None:
        cache[cache_key] = result
    return result

# ============ 审查函数 ============
def audit_code_name(gdb):
    """检查3：图层内代码-名称匹配（表14"值域是代码的字段值与代码名称字段值是否匹配"）。

    字段对：GHFQDM↔GHFQMC（规划分区）/ YDYHFLDM↔YDYHFLMC（用地用海）/ DLBM↔DLMC（三调地类）。
    码→名查字典，与字段实际名比对（归一化）。码不在字典 → ⚠️未知代码；码名不一致 → ❌。
    """
    print("\n" + "=" * 100)
    print(f"代码-名称匹配审查: {os.path.basename(gdb)}")
    print("=" * 100)
    d = _load_dicts()
    if not d:
        print("  ⚪ 跳过（缺少 dicts.json，运行 build_dicts.py 生成）")
        return []
    # 字段对 → 字典键
    pair_dicts = [
        ("GHFQDM", "GHFQMC", "GHFQDM"),
        ("YDYHFLDM", "YDYHFLMC", "YDYHFL"),
        ("DLBM", "DLMC", "DLBM"),
    ]
    issues = []
    for fc, full in list_all_fcs(gdb):
        fld_names = {f.name for f in arcpy.ListFields(full)}
        for code_f, name_f, dkey in pair_dicts:
            if code_f not in fld_names or name_f not in fld_names:
                continue
            dic = d.get(dkey, {})
            total = 0
            bad_pair = 0
            bad_unknown = 0
            sample_bad = []
            with arcpy.da.SearchCursor(full, [code_f, name_f]) as cur:
                for cv, nv in cur:
                    if cv is None or str(cv).strip() == "":
                        continue
                    total += 1
                    code = str(cv).strip()
                    expect = dic.get(code)
                    if expect is None:
                        bad_unknown += 1
                        continue
                    if _norm_name(nv) != _norm_name(expect):
                        bad_pair += 1
                        if len(sample_bad) < 3:
                            sample_bad.append(f"{code}:期望'{expect}'实际'{nv}'")
            if total == 0:
                continue
            if bad_pair or bad_unknown:
                print(f"  ❌ {fc:<20} {code_f}↔{name_f}  码名不一致{bad_pair}条 未知代码{bad_unknown}条"
                      + (f"  例: {'; '.join(sample_bad)}" if sample_bad else ""))
                issues.append((fc, code_f, bad_pair, bad_unknown, total))
            else:
                print(f"  ✅ {fc:<20} {code_f}↔{name_f}  {total}条全部一致")
    print("\n--- 代码-名称匹配问题汇总 ---")
    if not issues:
        print("  ✅ 所有代码-名称字段对全部匹配")
    else:
        for fc, code_f, bp, bu, total in issues:
            print(f"  {fc:<20} {code_f}: 码名不一致{bp}条 未知代码{bu}条 (共{total}条)")
    return issues

def audit_xzqdm(gdb):
    """检查4：图层内行政代码-名称匹配（表14"检查行政代码字段值与行政区名称字段值是否匹配"）。

    非空 XZQDM 前 6 位 ∈ 县级字典；XZQMC 与字典名一致（归一化）。
    """
    print("\n" + "=" * 100)
    print(f"行政代码-名称匹配审查: {os.path.basename(gdb)}")
    print("=" * 100)
    d = _load_dicts()
    if not d:
        print("  ⚪ 跳过（缺少 dicts.json）")
        return []
    xzqdm_dict = d.get("XZQDM", {})
    issues = []
    for fc, full in list_all_fcs(gdb):
        fld_names = {f.name for f in arcpy.ListFields(full)}
        if "XZQDM" not in fld_names or "XZQMC" not in fld_names:
            continue
        total = 0
        bad_code = 0
        bad_name = 0
        sample_bad = []
        with arcpy.da.SearchCursor(full, ["XZQDM", "XZQMC"]) as cur:
            for cv, nv in cur:
                if cv is None or str(cv).strip() == "":
                    continue
                total += 1
                code = str(cv).strip()
                key = code[:6] if len(code) >= 6 else code
                expect = xzqdm_dict.get(key)
                if expect is None:
                    bad_code += 1
                    continue
                if _norm_name(nv) != _norm_name(expect):
                    bad_name += 1
                    if len(sample_bad) < 3:
                        sample_bad.append(f"{code}:期望'{expect}'实际'{nv}'")
        if total == 0:
            continue
        if bad_code or bad_name:
            print(f"  ❌ {fc:<20} 行政代码未知{bad_code}条 行政名不匹配{bad_name}条"
                  + (f"  例: {'; '.join(sample_bad)}" if sample_bad else ""))
            issues.append((fc, bad_code, bad_name, total))
        else:
            print(f"  ✅ {fc:<20} {total}条 XZQDM↔XZQMC 全部匹配")
    print("\n--- 行政代码-名称匹配问题汇总 ---")
    if not issues:
        print("  ✅ 所有图层行政代码-名称全部匹配")
    else:
        for fc, bc, bn, total in issues:
            print(f"  {fc:<20} 代码未知{bc}条 名称不匹配{bn}条 (共{total}条)")
    return issues

def audit_ysdm_semantic(gdb, scan_cache=None):
    print("="*90)
    print(f"YSDM 语义审查: {os.path.basename(gdb)}")
    print("="*90)
    print(f"{'图层':<16}{'base':<14}{'YSDM值':<13}{'权威表含义':<28}{'数量':<7}{'判定'}")
    print("-"*90)
    issues = []
    for fc, full in list_all_fcs(gdb):
        r = scan(fc, gdb, full=full, cache=scan_cache)
        if r["total"]==0 or not r["ysdm"]: continue
        bn = r["base"].upper()
        if bn not in CORRECT_YSDM:
            for val,n in r["ysdm"].most_common():
                print(f"{fc:<16}{bn:<14}{val:<13}{(AUTH_YSDM.get(val,'(不在表)')):<28}{n:<7}⚪无规范")
            continue
        correct_set, correct_name = CORRECT_YSDM[bn]
        for val,n in r["ysdm"].most_common():
            auth = AUTH_YSDM.get(val, "(不在权威表)")
            if val in correct_set:
                print(f"{fc:<16}{bn:<14}{val:<13}{auth:<28}{n:<7}✅正确")
            elif val=="<NULL>":
                print(f"{fc:<16}{bn:<14}{val:<13}{'':28}{n:<7}❌空值")
                issues.append((fc,bn,val,n,list(correct_set),correct_name))
            else:
                print(f"{fc:<16}{bn:<14}{val:<13}{auth:<28}{n:<7}❌语义错(应{correct_name})")
                issues.append((fc,bn,val,n,list(correct_set),correct_name))
    print("\n--- YSDM 语义错误汇总 ---")
    if not issues: print("  ✅ 无语义错误")
    else:
        for fc,bn,val,n,cs,cn in issues:
            print(f"  {fc:<16} YSDM={val:<13} {n}条  应为{cs}({cn})")
    return issues

def audit_time(gdb, scan_cache=None):
    print("\n"+"="*90)
    print(f"维护时间审查: {os.path.basename(gdb)}")
    print("="*90)
    print(f"{'图层':<18}{'时间字段':<10}{'总要素':<10}{'非空':<10}{'取值(出现次数)':<30}{'状态'}")
    print("-"*90)
    issues = []
    # 收集本库所有时间值，用于返回给主流程做跨库统一性判定
    agg = {}  # fc -> (field, Counter(dates))
    for fc, full in list_all_fcs(gdb):
        r = scan(fc, gdb, full=full, cache=scan_cache)
        if not r["time"]: continue
        t = r["time"]
        total, nn = r["total"], t["nonnull"]
        vals = t["values"]
        agg[fc] = (t["field"], vals)
        # 取值展示（最多3个）
        vals_str = ", ".join(f"{d}×{n}" for d, n in vals.most_common(3))
        if len(vals) > 3:
            vals_str += f" ...等{len(vals)}种"
        if nn == total and total > 0:
            tag = "✅ 全填" + ("" if len(vals) == 1 else f" ⚠️ 本层有{len(vals)}个不同值")
            if nn == total and total > 0 and len(vals) > 1:
                issues.append((fc, t["field"], total, nn, "层内多值", vals))
        elif nn == 0 and total > 0:
            tag = "❌ 全空（应填维护时间YYYYMMDD）"
            issues.append((fc,t["field"],total,nn,"全空",vals))
        else:
            tag = f"⚠️ 部分空（{total-nn}条空缺）"
            issues.append((fc,t["field"],total,nn,"部分空",vals))
        print(f"{fc:<18}{t['field']:<10}{total:<10}{nn:<10}{vals_str:<30}{tag}")
    print("\n--- 维护时间问题汇总（本库）---")
    if not issues: print("  ✅ 维护时间全部完整且层内统一")
    else:
        for fc,fld,total,nn,kind,vals in issues:
            print(f"  {fc:<18} {fld}  {kind}  非空{nn}/{total}  取值={dict(vals)}")
    return issues, agg


def audit_time_consistency(all_agg):
    """跨库维护时间统一性审查：同一批动态维护成果，所有图层的 WHSJ/BHSJ
    应为同一个日期。all_agg = [(库名, {fc:(field,Counter(dates))}), ...]"""
    print("\n"+"="*90)
    print("维护时间跨库统一性审查")
    print("="*90)
    # 汇总所有出现过的日期及其来源
    global_dates = Counter()  # date -> 总要素数
    date_sources = {}  # date -> [(库名, fc, field, n), ...]
    for gdb_tag, agg in all_agg:
        for fc, (field, vals) in agg.items():
            for d, n in vals.items():
                global_dates[d] += n
                date_sources.setdefault(d, []).append((gdb_tag, fc, field, n))

    distinct = sorted(global_dates.keys())
    total_records = sum(global_dates.values())
    if not distinct:
        print("  ⚠️  无维护时间数据可比对")
        return False
    print(f"发现 {len(distinct)} 个不同维护时间，覆盖 {total_records} 条记录：")
    for d in distinct:
        n = global_dates[d]
        sample = date_sources[d][:3]
        more = f" ...等{len(date_sources[d])}个图层" if len(date_sources[d]) > 3 else ""
        src = ", ".join(f"{t}/{fc}({c})" for t, fc, f, c in sample)
        print(f"  {d}  ({n}条)  来自: {src}{more}")

    if len(distinct) == 1:
        print(f"\n  ✅ 全部图层维护时间统一: {distinct[0]}")
        return True
    else:
        # 推荐采用出现次数最多的日期作为标准
        majority = global_dates.most_common(1)[0][0]
        print(f"\n  ❌ 维护时间不统一（共{len(distinct)}种值）")
        print(f"  建议统一为: {majority}（出现最多，{global_dates[majority]}条）")
        print(f"  需修正的日期: {', '.join(d for d in distinct if d != majority)}")
        return False

def audit_required(gdb):
    print("\n"+"="*90)
    print(f"永农必填字段审查: {os.path.basename(gdb)}")
    print("="*90)
    issues = []
    all_fcs = dict(list_all_fcs(gdb))
    for fc in ["WHQYJJBNT","WHHYJJBNT"]:
        full = all_fcs.get(fc) or os.path.join(gdb, fc)
        if not arcpy.Exists(full): continue
        total = int(arcpy.GetCount_management(full).getOutput(0))
        if total == 0: continue
        print(f"\n[{fc}] 共{total}要素")
        present_flds = {f.name for f in arcpy.ListFields(full)}
        check_flds = [f for f in M_FIELDS_YJJBNT if f in present_flds]
        missing_flds = [f for f in M_FIELDS_YJJBNT if f not in present_flds]
        null_counts = [0] * len(check_flds)
        if check_flds:
            with arcpy.da.SearchCursor(full, check_flds) as cur:
                for row in cur:
                    for i, v in enumerate(row):
                        if v is None or (isinstance(v, str) and v.strip() == ""):
                            null_counts[i] += 1
        for f in missing_flds:
            print(f"  ❌ {f}: M字段缺失")
            issues.append((fc, f, total, total))
        for f, n_null in zip(check_flds, null_counts):
            if n_null:
                print(f"  ❌ {f}: M字段空值 {n_null}/{total}")
                issues.append((fc, f, n_null, total))
            else:
                print(f"  ✅ {f}: 全部填写")
    return issues

def audit_codes(gdb):
    print("\n"+"="*90)
    print(f"维护层代码字段审查: {os.path.basename(gdb)}")
    print("="*90)
    issues = []
    for fc, full in list_all_fcs(gdb):
        if not fc.upper().startswith("WHC"): continue
        fld_set = {f.name for f in arcpy.ListFields(full)}
        if "WHLX" not in fld_set: continue
        bn = base_name(fc).upper()
        if bn in ("YJJBNT","YJJBNTBHHX"): allowed_whly = WHLY_N
        elif bn == "STBHHX": allowed_whly = WHLY_E
        elif bn == "CZKFBJ": allowed_whly = WHLY_Y
        else: allowed_whly = WHLY_N | WHLY_E | WHLY_Y
        has_whly = "WHLY" in fld_set
        cur_flds = ["WHLX", "WHLY"] if has_whly else ["WHLX"]
        c_whtlx = Counter()
        c_whly = Counter()
        with arcpy.da.SearchCursor(full, cur_flds) as cur:
            for row in cur:
                c_whtlx[str(row[0])] += 1
                if has_whly:
                    c_whly[str(row[1])] += 1
        bad_whtlx = {k:v for k,v in c_whtlx.items() if k not in WHLX}
        bad_whly = sum(v for k,v in c_whly.items() if k!="None" and k not in allowed_whly) if has_whly else 0
        if bad_whtlx or bad_whly:
            print(f"  [{fc}] WHLX分布={dict(c_whtlx.most_common())} WHLY非法={bad_whly}条")
            if bad_whtlx: issues.append((fc,"WHLX",bad_whtlx))
            if bad_whly: issues.append((fc,"WHLY",bad_whly))
    if not issues: print("  ✅ 维护层代码字段全部合法")
    return issues

def audit_float(gdb):
    """数值字段小数位审查（双维度）：类型(Single警告)+数据(超精度)。单图层单次多字段游标扫描。"""
    print("\n"+"="*100)
    print(f"数值字段小数位审查: {os.path.basename(gdb)}")
    print("="*100)
    print(f"{'图层':<18}{'字段':<13}{'类型':<9}{'scale':<7}{'规程':<6}{'总要素':<8}{'非空':<7}{'最大小数':<9}{'超精度':<8}{'判定'}")
    print("-"*100)
    type_issues = []
    data_issues = []
    for fc, full in list_all_fcs(gdb):
        total = int(arcpy.GetCount_management(full).getOutput(0))
        float_fields = [
            f for f in arcpy.ListFields(full)
            if f.type in ("Single", "Double") and not _is_geom_field(f.name)
        ]
        if not float_fields:
            continue
        k = len(float_fields)
        fnames = [f.name for f in float_fields]
        specs = [SPEC_FLOAT_SCALE.get(fn) for fn in fnames]
        nns = [0] * k
        max_dps = [0] * k
        overs = [0] * k
        if total > 0:
            with arcpy.da.SearchCursor(full, fnames) as cur:
                for row in cur:
                    for i, v in enumerate(row):
                        if v is None:
                            continue
                        nns[i] += 1
                        dp = _decimal_places(v)
                        if dp is not None:
                            if dp > max_dps[i]:
                                max_dps[i] = dp
                            sc = specs[i]
                            if sc is not None and dp > sc:
                                overs[i] += 1
        for i, f in enumerate(float_fields):
            fname = f.name
            spec_sc = specs[i]
            nn, max_dp, over = nns[i], max_dps[i], overs[i]
            type_tag = ""
            if fname in SINGLE_WARN_FIELDS and f.type == "Single":
                type_tag = " ⚠️Single"
                type_issues.append((fc, fname, "Single", total))
            data_tag = ""
            if over > 0:
                data_tag = f" ❌{over}条超{spec_sc}位"
                data_issues.append((fc, fname, f.type, over, total, spec_sc))
            elif spec_sc:
                data_tag = " ✅"
            else:
                data_tag = " ⚪"
            sc_str = str(f.scale)
            sp_str = str(spec_sc) if spec_sc else "-"
            print(f"{fc:<18}{fname:<13}{f.type:<9}{sc_str:<7}{sp_str:<6}{total:<8}{nn:<7}{max_dp:<9}{over:<8}{type_tag}{data_tag}")
    print("\n--- 数值字段问题汇总 ---")
    if not type_issues and not data_issues:
        print("  ✅ 无类型问题，无数据超精度问题")
    if type_issues:
        print(f"\n  [类型问题] Float字段用了Single（物理上无法存干净小数，应改Double）:")
        for fc, fname, ftype, total in type_issues:
            print(f"    {fc}.{fname}  ({ftype}, {total}要素)  → 用 fix_common.py --rebuild-float 修复")
    if data_issues:
        print(f"\n  [数据超精度] 实际小数位超过规程要求:")
        for fc, fname, ftype, over, total, spec in data_issues:
            print(f"    {fc}.{fname}  ({ftype})  {over}/{total}条超{spec}位  → 四舍五入到{spec}位")
    return type_issues, data_issues

# ============ BSM 审查（7项检查，spec-templates.md 第十节）============
def _bsm_safe(v):
    if v is None: return None
    s = str(v).strip()
    return s if s else None

def _find_base_layer(base_name, base_fc_list):
    """基础库图层列表中查找 base_name 对应图层。精确→别名→去后缀。"""
    base_set = set(base_fc_list)
    if base_name in base_set: return base_name
    for alias in BSM_BASE_ALIASES.get(base_name, []):
        if alias in base_set: return alias
    for fc in base_fc_list:
        for suffix in ("BHHX",):
            if fc.endswith(suffix) and fc[:-len(suffix)] == base_name:
                return fc
    return None

def _load_base_bsm(base_gdb):
    """分图层收集基础库BSM（含要素数据集与独立表）。返回 {layer_name: set(bsm)} 或 None。"""
    if not base_gdb or not os.path.isdir(base_gdb): return None
    items = list(list_all_fcs(base_gdb))
    arcpy.env.workspace = base_gdb
    for tb in (arcpy.ListTables() or []):
        items.append((tb, os.path.join(base_gdb, tb)))
    base_map = {}
    for fc, full in items:
        if not has_field(full, "BSM"): continue
        s = set()
        with arcpy.da.SearchCursor(full, ["BSM"]) as cur:
            for (r,) in cur:
                b = _bsm_safe(r)
                if b: s.add(b)
        base_map[fc] = s
    return base_map

def audit_bsm(gdb, base_map=None):
    """BSM 7项检查。base_map 为 None 时跳过检查[6][7]基础库对照。"""
    label = os.path.basename(gdb)
    print("\n"+"="*90)
    print(f"BSM 标识码审查: {label}")
    print(f"  豁免图层(不查长度/中段位/不修复): {','.join(sorted(BSM_EXEMPT_BASES))}")
    print(f"  基础库对照: {'启用' if base_map else '未提供(检查6/7跳过)'}")
    print("="*90)
    issues = {"fmt":[], "unique":[], "prefix":[], "whq_in":[], "whh_notin":[]}

    base_fc_list = list(base_map.keys()) if base_map else []

    for fc, full in list_all_fcs(gdb):
        bn = base_name(fc).upper()
        if not fc.upper().startswith(("WHC","WHQ","WHH")): continue
        fld_set = {f.name for f in arcpy.ListFields(full)}
        if "BSM" not in fld_set: continue
        total = int(arcpy.GetCount_management(full).getOutput(0))
        if total == 0: continue
        exempt = bn in BSM_EXEMPT_BASES
        has_xzqdm = "XZQDM" in fld_set

        # 单次游标同时读取 BSM + XZQDM（若存在）
        bsm_list = []
        mismatch = 0
        cur_flds = ["BSM", "XZQDM"] if has_xzqdm else ["BSM"]
        with arcpy.da.SearchCursor(full, cur_flds) as cur:
            for row in cur:
                b = _bsm_safe(row[0])
                bsm_list.append(b)
                if has_xzqdm:
                    xz = _bsm_safe(row[1])
                    if b and len(b)==18 and xz and len(xz)>=6 and b[:6]!=xz[:6]:
                        mismatch += 1

        # [1] 格式：空值/长度18/中段位0000（豁免图层只查空值）
        empty = sum(1 for b in bsm_list if b is None)
        if empty:
            print(f"  ❌ {fc:<20} BSM空值 {empty}/{total}")
            issues["fmt"].append((fc,"空值",empty,total))
        if not exempt:
            len_bad = sum(1 for b in bsm_list if b and len(b)!=18)
            mid_bad = sum(1 for b in bsm_list if b and len(b)==18 and b[6:10]!="0000")
            if len_bad:
                print(f"  ❌ {fc:<20} 长度≠18 {len_bad}条")
                issues["fmt"].append((fc,"长度",len_bad,total))
            if mid_bad:
                print(f"  ❌ {fc:<20} 7-10位≠0000 {mid_bad}条")
                issues["fmt"].append((fc,"中段位",mid_bad,total))

        # [2] 唯一性
        seen = set(); dup = 0
        for b in bsm_list:
            if b is None: continue
            if b in seen: dup += 1
            else: seen.add(b)
        if dup:
            print(f"  ❌ {fc:<20} BSM重复 {dup}条")
            issues["unique"].append((fc,dup,total))

        # [4] 前缀一致（BSM前6位=XZQDM前6位）
        if has_xzqdm and mismatch:
            print(f"  ❌ {fc:<20} BSM前缀≠XZQDM前缀 {mismatch}条")
            issues["prefix"].append((fc,mismatch,total))

        # [6][7] 基础库对照（仅WHQ/WHH，分图层，大小写不敏感）
        if base_map and fc.upper().startswith(("WHQ","WHH")):
            matched = _find_base_layer(bn, base_fc_list)
            if matched is None: continue
            base_bsm = base_map[matched]
            in_base = sum(1 for b in bsm_list if b and b in base_bsm)
            not_in = sum(1 for b in bsm_list if b and b not in base_bsm)
            if fc.upper().startswith("WHQ"):
                # 期望全部∈基础库
                if not_in:
                    print(f"  ❌ {fc:<20} WHQ应∈基础库[{matched}]但缺失 {not_in}条")
                    issues["whq_in"].append((fc,matched,not_in,total))
            else:  # WHH
                # 期望全部∉基础库（豁免图层也报，但不修复）
                if in_base:
                    tag = " (豁免图层,仅报告不修复)" if exempt else ""
                    print(f"  ❌ {fc:<20} WHH应∉基础库[{matched}]但命中{in_base}条{tag}")
                    issues["whh_notin"].append((fc,matched,in_base,total,exempt))

    print("\n--- BSM 审查汇总 ---")
    tot = sum(len(v) for v in issues.values())
    if tot == 0:
        print("  ✅ BSM 无问题")
    else:
        for k, label2 in [("fmt","格式"),("unique","唯一性"),("prefix","前缀"),
                          ("whq_in","WHQ∈基础库"),("whh_notin","WHH∉基础库")]:
            if issues[k]:
                print(f"  [{label2}] {len(issues[k])}个图层有问题")
    return issues

def main():
    import contextlib

    p = argparse.ArgumentParser(description="GDB字段值域/约束/语义审查")
    p.add_argument("--gdb", required=True, help="主GDB路径")
    p.add_argument("--gdb2", help="扩展GDB路径（可选）")
    p.add_argument("--base", help="基础库GDB路径（BSM检查6/7对照用，可选）")
    p.add_argument("--ysdm-only", action="store_true", help="仅审查YSDM语义")
    p.add_argument("--float-only", action="store_true", help="仅审查数值字段小数位")
    p.add_argument("--bsm-only", action="store_true", help="仅审查BSM标识码（含基础库对照）")
    p.add_argument("--code-name-only", action="store_true",
                   help="仅审查代码-名称匹配（检查3+检查4）")
    p.add_argument("--out", help="输出到文件")
    args = p.parse_args()

    for label_p, path_p in [("主库 --gdb", args.gdb), ("扩展库 --gdb2", args.gdb2), ("基础库 --base", args.base)]:
        if path_p and not arcpy.Exists(path_p):
            print(f"[ERR] {label_p} 不存在或无法打开: {path_p}", file=sys.stderr)
            sys.exit(2)

    def _run():
        gdbs = [(args.gdb,"主库")]
        if args.gdb2: gdbs.append((args.gdb2,"扩展库"))

        # BSM 专用模式
        if args.bsm_only:
            base_map = _load_base_bsm(args.base) if args.base else None
            for gdb, tag in gdbs:
                audit_bsm(gdb, base_map)
            return

        # 代码-名称匹配专用模式（检查3+检查4）
        if args.code_name_only:
            for gdb, tag in gdbs:
                print("\n" + "#" * 90)
                print(f"# {tag}: {os.path.basename(gdb)}")
                print("#" * 90)
                audit_code_name(gdb)
                audit_xzqdm(gdb)
            return

        all_ysdm = []; all_type = []; all_data = []
        all_time_agg = []  # [(库名, {fc:(field,Counter(dates))}), ...]
        scan_cache = {}
        for gdb,tag in gdbs:
            print("\n"+"#"*90)
            print(f"# {tag}: {os.path.basename(gdb)}")
            print("#"*90)
            if not args.float_only:
                all_ysdm.extend(audit_ysdm_semantic(gdb, scan_cache=scan_cache))
                if not args.ysdm_only:
                    _, agg = audit_time(gdb, scan_cache=scan_cache)
                    all_time_agg.append((tag, agg))
            if args.float_only or (not args.ysdm_only):
                ti, di = audit_float(gdb)
                all_type.extend(ti); all_data.extend(di)
            # 检查3/4：代码-名称匹配 + 行政代码-名称匹配（全量模式；only 模式隔离，仅 --code-name-only 分支独立跑）
            if not args.float_only and not args.ysdm_only:
                audit_code_name(gdb)
                audit_xzqdm(gdb)

        # 跨库维护时间统一性（同一批动态维护成果应统一日期）
        if not args.float_only and not args.ysdm_only and all_time_agg:
            audit_time_consistency(all_time_agg)

        if not args.ysdm_only and not args.float_only:
            audit_required(args.gdb)
            audit_codes(args.gdb)

        print("\n"+"="*90)
        print("总结")
        print("="*90)
        if not args.float_only:
            print(f"YSDM语义错误: {len(all_ysdm)} 处")
        print(f"Float类型问题(Single应改Double): {len(all_type)} 处")
        print(f"数据超精度: {len(all_data)} 处")

    if args.out:
        out_dir = os.path.dirname(os.path.abspath(args.out))
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        with open(args.out, 'w', encoding='utf-8') as out_f, contextlib.redirect_stdout(out_f):
            _run()
    else:
        _run()

if __name__ == "__main__":
    main()
