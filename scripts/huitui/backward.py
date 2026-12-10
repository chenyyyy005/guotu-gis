# -*- coding: utf-8 -*-
"""
backward.py —— 勘测定界地类回推（arcpy 版）
详细实现见后续任务。
"""
import arcpy

# 建设用地回推到最后仍是建设用地时，默认兜底采用二调基准年 2009（可在 config["fallback_year"] 覆盖）
FALLBACK_YEAR = "2009"
# 精确面积换算：1 公顷 = 15 亩 = 10000 ㎡ => 1 亩 = 2000/3 ㎡
MU_DIVISOR = 2000.0 / 3.0


class ValidationNeeded(Exception):
    """validate_inputs 发现未分类编码时抛出，携带报告供对话层展示给用户核对。"""
    def __init__(self, report):
        self.report = report
        super().__init__(report.get("summary", "存在未分类地类编码，需用户核对"))

# =========================================
# DLBM 大类归属字典（纯数据，业务核心）
# =========================================
DLBM_DICT = {
    "耕地": {'0101', '0102', '0103', '011', '012', '013'},
    "其他农用地": {
        '0201', '0201K', '0202', '0202K', '0203', '0203K', '0204', '0204K',
        '0301', '0301K', '0302', '0302K', '0303', '0304', '0305', '0306',
        '0307', '0307K', '0401', '0402', '0403', '0403K', '0404', '1006',
        '1103', '1104', '1104A', '1104K', '1107', '1107A', '1203',
        '021', '022', '023', '031', '032', '033', '041', '042', '043', '104', '113', '114', '117',
        '123'
    },
    "建设用地": {
        '0501', '0502', '0503', '0504', '0505', '0506', '0507', '0508', '05H1',
        '0601', '0602', '0603', '0604', '0701', '0702', '0801', '0802', '0803',
        '0804', '0805', '0806', '0807', '0808', '0809', '0810', '0810A', '08H1',
        '08H2', '08H2A', '09', '0901', '0902', '0903', '0904', '0905', '0906',
        '1001', '1002', '1003', '1004', '1005', '1007', '1008', '1009', '1109', '1201', '1202', '1202K',
        '051', '052', '053', '054', '061', '062', '063', '071', '072', '081', '082', '083', '084',
        '085', '086', '087', '088', '091', '092', '093', '094', '095', '101', '102', '103', '105',
        '106', '107', '118', '121', '122', '201', '202', '203', '204', '205'
    },
    "未利用地": {
        '1101', '1102', '1105', '1106', '1108', '1110', '1204', '1205', '1206', '1207', '1208',
        '111', '112', '115', '116', '119', '124', '125', '126', '127'
    }
}


def classify_dlbm(dlbm_str):
    """判断 DLBM 属于哪个大类（去空白且大小写不敏感）。返回 '耕地'/'其他农用地'/'建设用地'/'未利用地'/'未分类'/None。"""
    if dlbm_str is None:
        return None
    import pandas as pd  # 仅用于 pd.isna 判空
    if dlbm_str == '' or pd.isna(dlbm_str):
        return None
    s = str(dlbm_str).strip().upper()
    if not s:
        return None
    for category, codes in DLBM_DICT.items():
        if s in codes:
            return category
    return "未分类"


def resolve_layer(source, label, apron=None):
    r"""
    把用户指定的来源解析为 arcpy feature layer 引用。

    Args:
        source: 来源描述，支持三种：
            - 地图图层名（字符串，如 "DLTB2024"）
            - 文件路径（.shp，如 r"C:\data\xxx.shp"）
            - GDB feature class 路径（如 r"C:\data\g.gdb\DLTB2024"）
        label: 该图层的语义标签（如 "项目边界"/"现状层B"/"历史层2023"），用于报错
        apron: arcpy.mp 的 active map（地图来源时用）；文件来源可省

    Returns:
        feature layer 名（字符串），后续 arcpy 工具可直接引用。
        若来源是地图图层名则原样返回；若是文件/GDB 路径则 MakeFeatureLayer 后返回 layer 名。

    Raises:
        ValueError: 来源无效或图层不存在
    """
    import os
    import arcpy

    # 判断是否为文件/GDB 路径（含分隔符且有扩展名，或指向 .gdb 内）
    is_path = (
        isinstance(source, str)
        and (os.path.sep in source or '/' in source)
        and ('.shp' in source.lower() or '.gdb' in source.lower())
    )

    if is_path:
        if not arcpy.Exists(source):
            raise ValueError(f"{label}：路径不存在 -> {source}")

        # 同一 source 在同进程内复用已创建的 layer（避免重名报错）。
        # 历史教训：原先用 abs(hash(source))%100000 生成 layer 名，Python 同进程内
        # hash 稳定，导致 validate_inputs 阶段创建的 layer 与 main 阶段重名，
        # 第二次 MakeFeatureLayer 报 ERROR 000725「输出图层已存在」。改为缓存复用。
        cache_key = str(source)
        if cache_key in _RESOLVED_LAYERS:
            existing_layer = _RESOLVED_LAYERS[cache_key]
            if arcpy.Exists(existing_layer):
                print(f"  [{label}] 文件来源 -> {source} (复用已有 layer: {existing_layer})")
                return existing_layer
            # layer 已不存在（被外部清理），落到下方重建

        # 为文件路径创建临时 layer（进程内递增计数保证唯一）
        layer_name = f"huitui_{label}_{_LAYER_SEQ[0]}"
        _LAYER_SEQ[0] += 1
        arcpy.management.MakeFeatureLayer(source, layer_name)
        _RESOLVED_LAYERS[cache_key] = layer_name
        print(f"  [{label}] 文件来源 -> {source} (layer: {layer_name})")
        return layer_name
    else:
        # 当作地图图层名处理
        if apron is None:
            # 尝试取当前活动地图
            try:
                apron = arcpy.mp.ArcGISProject("CURRENT").listMaps()[0]
            except Exception:
                raise ValueError(
                    f"{label}：无活动 Pro 工程，无法解析地图图层 '{source}'；"
                    f"请在 Pro 中运行或改用文件/GDB 路径"
                )
        existing = [lyr.name for lyr in apron.listLayers()]
        if source not in existing:
            raise ValueError(f"{label}：地图中找不到图层 '{source}'。当前地图图层：{existing}")
        print(f"  [{label}] 地图来源 -> '{source}'")
        return source


# 临时 layer 名进程内递增计数器 + source→layer 缓存（resolve_layer 用）
# 单元素 list 作可变计数器（函数内赋值需 nonlocal，list 原地改更省事）
_LAYER_SEQ = [0]
_RESOLVED_LAYERS = {}


def validate_inputs(config):
    """
    扫描所有输入 DLTB 图层的 DLBM 字段，找出未分类地类编码。

    在正式执行 build_skeleton 之前调用，让用户核对数据中的未识别编码：
    这些可能是脏数据、编码错误，也可能是 DLBM_DICT 需要补充的新编码。
    用户确认/修正数据后再执行 main()。

    Args:
        config: CONFIG dict（含 project_boundary/b_layer/history_layers 等）

    Returns:
        dict: {
            "ok": bool,                  # True=所有编码都已分类；False=存在未分类
            "layers": [                  # 每个图层的扫描结果
                {
                    "label": str,        # 图层语义标签（如 "现状层B"/"历史层2023"）
                    "year": str,         # 年份
                    "source": str,       # 来源描述
                    "total_features": int,
                    "unclassified": [    # 未分类编码列表（按出现次数降序）
                        {"code": str, "count": int, "dlmc_sample": str},
                        ...
                    ],
                    "unclassified_feature_count": int,  # 含未分类编码的图斑总数
                },
                ...
            ],
            "summary": str,              # 人类可读摘要
        }
    """
    import arcpy

    # 取活动地图
    apron = None
    try:
        apron = arcpy.mp.ArcGISProject("CURRENT").listMaps()[0]
    except Exception:
        pass

    # 待扫描的图层列表：(label, year, source)
    to_scan = [("现状层B", config["b_year"], config["b_layer"])]
    for year, src in config["history_layers"]:
        to_scan.append((f"历史层{year}", year, src))

    layers_report = []
    all_ok = True
    for label, year, source in to_scan:
        try:
            layer = resolve_layer(source, label, apron)
        except Exception as e:
            layers_report.append({
                "label": label, "year": year, "source": source,
                "total_features": 0, "unclassified": [],
                "unclassified_feature_count": 0,
                "error": f"图层解析失败：{e}",
            })
            all_ok = False
            continue

        # 探测 DLBM/DLMC 字段
        fields = [f.name for f in arcpy.ListFields(layer)]
        dlbm_field = _find_field_simple(fields, "DLBM", "地类编码", "dlbm")
        dlmc_field = _find_field_simple(fields, "DLMC", "地类名称", "dlmc")
        if dlbm_field is None:
            layers_report.append({
                "label": label, "year": year, "source": source,
                "total_features": 0, "unclassified": [],
                "unclassified_feature_count": 0,
                "error": f"未找到 DLBM 字段（现有字段：{fields}）",
            })
            all_ok = False
            continue

        # 扫描所有图斑，统计未分类编码
        from collections import Counter
        unclassified_counter = Counter()
        dlmc_samples = {}
        total = 0
        read_cols = [dlbm_field]
        if dlmc_field:
            read_cols.append(dlmc_field)
        with arcpy.da.SearchCursor(layer, read_cols) as cursor:
            for row in cursor:
                total += 1
                code = row[0]
                if classify_dlbm(code) == "未分类":
                    code_str = str(code).strip() if code is not None else "<空>"
                    unclassified_counter[code_str] += 1
                    if dlmc_field and code_str not in dlmc_samples:
                        dlmc_samples[code_str] = str(row[1]) if row[1] else ""

        unclassified_list = [
            {"code": code, "count": cnt, "dlmc_sample": dlmc_samples.get(code, "")}
            for code, cnt in unclassified_counter.most_common()
        ]
        unclassified_feat_count = sum(c for _, c in unclassified_counter.items())
        if unclassified_list:
            all_ok = False

        layers_report.append({
            "label": label, "year": year, "source": source,
            "total_features": total,
            "unclassified": unclassified_list,
            "unclassified_feature_count": unclassified_feat_count,
        })

    # 生成摘要
    if all_ok:
        summary = "所有输入图层的 DLBM 编码均已识别，无需核对。"
    else:
        lines = ["发现未分类地类编码，请核对后再执行："]
        for lr in layers_report:
            if lr.get("error"):
                lines.append(f"  - {lr['label']}({lr['year']}): {lr['error']}")
            elif lr["unclassified"]:
                codes_str = ", ".join(
                    f"{u['code']}({u['count']}个, {u['dlmc_sample']})" if u['dlmc_sample'] else f"{u['code']}({u['count']}个)"
                    for u in lr["unclassified"]
                )
                lines.append(
                    f"  - {lr['label']}({lr['year']}): 共 {lr['total_features']} 图斑，"
                    f"其中 {lr['unclassified_feature_count']} 个含未分类编码：{codes_str}"
                )
        lines.append("处理建议：确认这些编码是脏数据请修正源数据；若是 DLBM_DICT 未覆盖的新编码请联系维护者补充。")
        summary = "\n".join(lines)

    return {"ok": all_ok, "layers": layers_report, "summary": summary}


def build_skeleton_with_history(project_layer, b_layer, history_layers, scratch_gdb,
                                  b_year="B"):
    """
    基础相交 + 逐层属性挂接（方案 C：field_mapping 直接命名）。

    思路：每个图层（B + 各历史层）单独与项目边界 Intersect 后，立即用 AddField+CalculateField
    或字段映射把地类字段标准化为 {前缀}_DLBM / {前缀}_DLMC，然后再合并。
    合并阶段用 SpatialJoin 的 field_mappings 精确控制输出字段名，杜绝字段冲突。

    Args:
        project_layer: 项目边界 feature layer 名
        b_layer: 现状层 B feature layer 名
        history_layers: list of (年份字符串, feature layer 名)，按年份从近到远排序（调用方负责）
        scratch_gdb: 临时工作 GDB 路径
        b_year: B 图层的年份标签（默认 "B"，用作列名前缀）

    Returns:
        skeleton_layer: 携带 YB_DLBM/YB_DLMC + Y{年份}_DLBM/Y{年份}_DLMC 的 feature layer 名
    """
    import arcpy

    # [1] 基础骨架：项目边界 ∩ B，并把 B 的地类字段标准化为 YB_DLBM/YB_DLMC
    # 注意：arcpy.CreateScratchName（顶层），Pro 3.x 无 arcpy.management.CreateScratchName
    skeleton_fc = arcpy.CreateScratchName(
        "skeleton", "", "FeatureClass", scratch_gdb)
    arcpy.analysis.Intersect([project_layer, b_layer], skeleton_fc, "ALL", "", "INPUT")
    _standardize_fields(skeleton_fc, b_year)
    b_prefix = _field_prefix(b_year)
    print(f"  基础骨架（项目∩B）: {_get_count(skeleton_fc)} 要素，字段已标准化为 {b_prefix}_DLBM/{b_prefix}_DLMC")

    # [2] 逐历史层：单独 Intersect 得到该年份的图斑，标准化字段，再用 SpatialJoin（TARGET_FID 对齐）合并回骨架
    for year, h_layer in history_layers:
        # 该历史层单独与项目边界相交
        hist_fc = arcpy.CreateScratchName(
            f"hist_{year}", "", "FeatureClass", scratch_gdb)
        arcpy.analysis.Intersect([project_layer, h_layer], hist_fc, "ALL", "", "INPUT")
        _standardize_fields(hist_fc, year)

        # 用 SpatialJoin 把 hist_fc 的 Y{year}_DLBM/Y{year}_DLMC 挂到 skeleton_fc
        # KEEP_ALL + HAVE_THEIR_CENTER_IN（质心包含；两侧图斑分割不一致，详见 _merge_year_into_skeleton）
        # field_mappings 只保留骨架已有字段 + 该年份的两个标准字段
        joined = arcpy.CreateScratchName(
            f"joined_{year}", "", "FeatureClass", scratch_gdb)
        _merge_year_into_skeleton(skeleton_fc, hist_fc, year, joined, scratch_gdb)
        cnt = _get_count(joined)
        print(f"  挂接历史层 {year}: 当前 {cnt} 要素")
        skeleton_fc = joined

    # 用进程内递增计数生成唯一 layer 名（与 resolve_layer 同一套 _LAYER_SEQ），
    # 避免同进程多次调用 build_skeleton_with_history 时固定名 "huitui_skeleton_final" 撞车。
    skeleton_layer = f"huitui_skeleton_{_LAYER_SEQ[0]}"
    _LAYER_SEQ[0] += 1
    arcpy.management.MakeFeatureLayer(skeleton_fc, skeleton_layer)
    return skeleton_layer


def _standardize_fields(fc, year_prefix):
    """
    把 fc 中的地类字段（DLBM/DLMC 或 dlbm/dlmc 或 地类编码/地类名称）标准化为
    {year_prefix}_DLBM / {year_prefix}_DLMC。

    year_prefix 为逻辑年份标签（'B'/'2023'），内部经 _field_prefix() 转为 GDB 合法前缀
    （'YB'/'Y2023'），生成的字段名永远以字母开头（GDB 字段名不能以数字开头）。

    做法：AddField 新增标准字段 → SearchCursor 读原字段 + UpdateCursor 写标准字段（同 FC 行序一致）→ 删除原字段。
    单图层操作，无字段冲突，字段名完全可控。
    """
    import arcpy

    prefix = _field_prefix(year_prefix)
    target_dlbm = f"{prefix}_DLBM"
    target_dlmc = f"{prefix}_DLMC"
    # 注意：Pro 3.x AddField 第一个位置参数名为 in_table（非 target_fc）
    arcpy.management.AddField(in_table=fc, field_name=target_dlbm, field_type="TEXT", field_length=20)
    arcpy.management.AddField(in_table=fc, field_name=target_dlmc, field_type="TEXT", field_length=50)

    # 探测原字段名（单图层，无冲突，裸名即可）
    source_fields = [f.name for f in arcpy.ListFields(fc)]
    real_dlbm = _find_field_simple(source_fields, "DLBM", "地类编码")
    real_dlmc = _find_field_simple(source_fields, "DLMC", "地类名称")

    if real_dlbm is None or real_dlmc is None:
        print(f"    警告: {year_prefix} 层未找到地类字段（源字段：{source_fields}），{target_dlbm}/{target_dlmc} 留空")
        return

    # 单次流式 UpdateCursor 拷贝原字段至标准字段（不把整表拉进内存）
    with arcpy.da.UpdateCursor(fc, [real_dlbm, real_dlmc, target_dlbm, target_dlmc]) as uc:
        for row_t in uc:
            row_t[2] = row_t[0]
            row_t[3] = row_t[1]
            uc.updateRow(row_t)

    # 删除原裸字段，避免后续合并时产生冲突（这是方案 C 杜绝冲突的关键）
    for f in (real_dlbm, real_dlmc):
        try:
            arcpy.management.DeleteField(fc, f)
        except Exception:
            pass  # 某些字段（如 OBJECTID）删不掉，忽略


def _find_field_simple(field_names, *candidates):
    """
    单图层场景的字段查找（无冲突前缀）：大小写不敏感精确匹配。
    保留多候选是为了兼容 DLBM/dlbm/地类编码 等不同命名。
    """
    lower_map = {f.lower(): f for f in field_names}
    for c in candidates:
        if c.lower() in lower_map:
            return lower_map[c.lower()]
    return None


def _field_prefix(year):
    """
    把年份标签转为 GDB 合法的字段名前缀。

    GDB 字段名不能以数字开头（'2023_DLBM' 非法，ArcGIS 会拒绝创建），
    因此统一在年份前加 'Y' 前缀：
        'B'    -> 'YB'     （字段名 YB_DLBM / YB_DLMC）
        '2023' -> 'Y2023'  （字段名 Y2023_DLBM / Y2023_DLMC）

    这样无论年份是字母(B)还是数字(2023)，生成的字段名都以字母开头，合法且可预测。
    所有 {前缀}_DLBM / {前缀}_DLMC 字段名构造必须经此函数，禁止手拼 f"{year}_DLBM"。

    注意：此函数仅用于字段名构造；FINAL_YEAR 列里存的逻辑年份标签（'B'/'2023'）
    仍用原始 year（那是语义值不是字段名，write_outputs 会替换为真实年份）。
    """
    return f"Y{year}"


def _get_count(fc_or_layer):
    """
    取要素数（int）。封装 Pro 3.x 下 GetCount 结果的取值方式。

    Pro 3.x 的 arcpy.management.GetCount 返回 Result 对象，不能下标 [0] 取值
    （旧式 arcpy.GetCount_management 返回的也是 Result，[0] 行为不一致且易错），
    正确写法是 int(result.getOutput(0))。此处统一封装避免散落出错。
    """
    import arcpy
    result = arcpy.management.GetCount(fc_or_layer)
    return int(result.getOutput(0))


def _merge_year_into_skeleton(skeleton_fc, hist_fc, year, out_fc, scratch_gdb):
    """
    用 SpatialJoin 把 hist_fc 的 Y{year}_DLBM/Y{year}_DLMC 挂到 skeleton_fc 上。

    关键：用 field_mappings 精确控制输出字段——保留 skeleton 的全部字段 + 仅追加 hist_fc 的两个标准字段。
    这样输出字段名完全确定，无冲突、无需探测。

    匹配方式：KEEP_ALL（保留全部骨架要素，无匹配的该年份字段留空）+ HAVE_THEIR_CENTER_IN
    （质心包含匹配）。注意：skeleton 源自「项目边界 ∩ B 层 DLTB」，hist 源自「项目边界 ∩ {year} 层 DLTB」，
    B 层与各历史年份的 DLTB 图斑边界不同，因此两侧图斑分割（fragmentation）并不一致，
    几何完全一致匹配（要求两侧图斑几何完全相同）会导致零匹配、该年份字段全部落空。
    采用质心包含（HAVE_THEIR_CENTER_IN）对不同分割稳健，是该场景下正确且经旧实现验证安全的匹配方式。
    """
    import arcpy

    # 构造 field_mappings：先放入 skeleton 的所有字段，再追加 hist 的两个标准字段
    fms = arcpy.FieldMappings()
    # skeleton 字段全部保留
    for f in arcpy.ListFields(skeleton_fc):
        if f.type not in ("Geometry", "OID") and f.editable:
            fm = arcpy.FieldMap()
            fm.addInputField(skeleton_fc, f.name)
            out_f = fm.outputField
            out_f.name = f.name
            fm.outputField = out_f
            fms.addFieldMap(fm)
    # hist 的两个标准字段追加（重命名为同样的标准名，不会冲突，因为 skeleton 里没有 Y{year}_ 前缀字段）
    year_dlbm = f"{_field_prefix(year)}_DLBM"
    year_dlmc = f"{_field_prefix(year)}_DLMC"
    for std_field in (year_dlbm, year_dlmc):
        fm = arcpy.FieldMap()
        fm.addInputField(hist_fc, std_field)
        out_f = fm.outputField
        out_f.name = std_field
        fm.outputField = out_f
        fms.addFieldMap(fm)

    arcpy.analysis.SpatialJoin(
        skeleton_fc, hist_fc, out_fc,
        join_type="KEEP_ALL",
        field_mapping=fms,
        match_option="HAVE_THEIR_CENTER_IN"
    )

    # 匹配质量自检：若该年份 DLBM 空值比例过高，提示可能匹配失败
    _warn_if_high_null_ratio(out_fc, year_dlbm, year)


def _warn_if_high_null_ratio(fc, field_name, year, threshold=0.5):
    """检查 fc 中 field_name 的空值比例，超过阈值则警告（提示空间匹配可能失败）。"""
    import arcpy
    total = 0
    null_cnt = 0
    with arcpy.da.SearchCursor(fc, [field_name]) as cursor:
        for row in cursor:
            total += 1
            v = row[0]
            if v is None or str(v).strip() == "":
                null_cnt += 1
    if total == 0:
        return
    ratio = null_cnt / total
    if ratio > threshold:
        print(
            f"    [警告] {year} 年地类字段 {field_name} 空值比例 {ratio:.0%}（{null_cnt}/{total}），"
            f"空间匹配可能失败，请检查该年份图层与项目边界的空间关系/坐标系一致性"
        )


def apply_backward_rules(skeleton_layer, history_years, farm_plan="A", c_year=None, fallback_year=None):
    """
    按回推规则给骨架图层赋 DLBM_FINAL / DLMC_FINAL / FINAL_YEAR。

    Args:
        skeleton_layer: build_skeleton_with_history 的输出 feature layer
        history_years: list of 年份字符串，按从近到远排序（如 ["2023","2022","2020","2009"]），
                       即用户实际提供的历史层年份序列
        farm_plan: "A" 或 "B"（其他农用地方案）
        c_year: 方案 B 的 C 层年份（= B−1）。farm_plan=="B" 时必填，且必须 ∈ history_years
        fallback_year: 建设用地兜底基准年（默认 "2009"）

    回推规则（spec 第 2.2 节）：
        耕地/未利用地 → 直接采用 B
        建设用地 → 倒序查 history_years，取首个非建设用地；全为建设用地则采用兜底基准年地类
                  （基准年为强制前置条件：history_years 必须含 fallback_year，缺则在函数入口 raise）
        其他农用地 →
            方案 A：直接采用 B
            方案 B：查 c_year 层，若为耕地则采用之，否则保持 B
    """
    import arcpy
    fb_year = str(fallback_year or FALLBACK_YEAR)

    # 字段存在性校验（B 的字段名前缀为 'YB'，经 _field_prefix 转换）
    existing_fields = [f.name for f in arcpy.ListFields(skeleton_layer)]
    b_prefix = _field_prefix(b_year_label())
    b_dlbm = f"{b_prefix}_DLBM" if f"{b_prefix}_DLBM" in existing_fields else None
    b_dlmc = f"{b_prefix}_DLMC" if f"{b_prefix}_DLMC" in existing_fields else None
    if b_dlbm is None:
        raise ValueError(f"骨架图层缺少 {b_prefix}_DLBM 字段，build_skeleton_with_history 可能未正确执行")

    if farm_plan == "B" and c_year not in history_years:
        raise ValueError(f"方案 B 要求 C 层年份 {c_year} ∈ 历史层年份 {history_years}")

    # 兜底基准年强制校验：建设用地全历史层回查仍为建设用地时，兜底采用基准年（默认 2009）地类，
    # 缺失直接报错，不静默降级（否则地类用 B、年份却标基准年，语义错乱）。
    if fb_year not in history_years:
        raise ValueError(
            f"历史层必须包含 {fb_year} 年图层（建设用地兜底回查依赖）；"
            f"当前历史层年份为 {history_years}，缺少 {fb_year}。"
        )

    # 新增结果字段
    for fn in ["DLBM_FINAL", "DLMC_FINAL", "FINAL_YEAR"]:
        if fn not in existing_fields:
            arcpy.management.AddField(skeleton_layer, fn, "TEXT", field_length=50 if fn != "FINAL_YEAR" else 10)

    # 构造读取字段列表（历史年份字段名前缀为 'Y{year}'，经 _field_prefix 转换）
    read_fields = [b_dlbm, b_dlmc]
    year_dlbm_cols = {y: f"{_field_prefix(y)}_DLBM" for y in history_years if f"{_field_prefix(y)}_DLBM" in existing_fields}
    year_dlmc_cols = {y: f"{_field_prefix(y)}_DLMC" for y in history_years if f"{_field_prefix(y)}_DLMC" in existing_fields}

    if farm_plan == "B" and c_year not in year_dlbm_cols:
        raise ValueError(
            f"方案 B 的 C 层 {c_year} 缺少 {_field_prefix(c_year)}_DLBM 列，无法回查耕地；"
            f"请改选方案 A 或检查 {c_year} 年图层字段"
        )
    if fb_year not in year_dlbm_cols:
        raise ValueError(
            f"兜底基准年 {fb_year} 缺少 {_field_prefix(fb_year)}_DLBM 列，无法执行兜底回查；"
            f"请检查 {fb_year} 年图层字段或修改 fallback_year"
        )

    for y in history_years:
        if y in year_dlbm_cols:
            read_fields.append(year_dlbm_cols[y])
        if y in year_dlmc_cols:
            read_fields.append(year_dlmc_cols[y])

    write_fields = ["DLBM_FINAL", "DLMC_FINAL", "FINAL_YEAR"]
    all_fields = read_fields + write_fields

    fallback_count = 0
    with arcpy.da.UpdateCursor(skeleton_layer, all_fields) as cursor:
        col_idx = {name: i for i, name in enumerate(cursor.fields)}
        idx_b_dlbm = col_idx[b_dlbm]
        idx_b_dlmc = col_idx[b_dlmc]
        idx_final_dlbm = col_idx["DLBM_FINAL"]
        idx_final_dlmc = col_idx["DLMC_FINAL"]
        idx_final_year = col_idx["FINAL_YEAR"]
        year_dlbm_idx = {y: col_idx[col] for y, col in year_dlbm_cols.items()}
        year_dlmc_idx = {y: col_idx[col] for y, col in year_dlmc_cols.items()}
        fb_dlbm_i = year_dlbm_idx[fb_year]
        fb_dlmc_i = year_dlmc_idx.get(fb_year)
        c_dlbm_i = year_dlbm_idx.get(c_year) if c_year else None
        c_dlmc_i = year_dlmc_idx.get(c_year) if c_year else None

        for row in cursor:
            b_v = row[idx_b_dlbm]
            b_mc = row[idx_b_dlmc]
            b_type = classify_dlbm(b_v)

            final_dlbm = b_v
            final_dlmc = b_mc
            final_year = b_year_label()  # 默认随 B，下面按规则覆盖

            # 规则：耕地/未利用地 → B（默认值，无需改）
            # 规则：建设用地 → 倒序查首个非建设用地
            if b_type == "建设用地":
                found = False
                for y in history_years:  # 已按从近到远排序
                    yi = year_dlbm_idx.get(y)
                    if yi is None:
                        continue  # 该年份字段缺失，跳过
                    y_v = row[yi]
                    y_type = classify_dlbm(y_v)
                    if y_type and y_type != "建设用地":
                        final_dlbm = y_v
                        ymc_i = year_dlmc_idx.get(y)
                        final_dlmc = row[ymc_i] if ymc_i is not None else None
                        final_year = y
                        found = True
                        break
                if not found:
                    # 全部历史层都是建设用地，兜底采用基准年（默认 2009）地类。
                    final_dlbm = row[fb_dlbm_i]
                    final_dlmc = row[fb_dlmc_i] if fb_dlmc_i is not None else None
                    final_year = fb_year
                    fallback_count += 1

            # 规则：其他农用地
            elif b_type == "其他农用地":
                if farm_plan == "B" and c_dlbm_i is not None:
                    c_v = row[c_dlbm_i]
                    c_type = classify_dlbm(c_v)
                    if c_type == "耕地":
                        final_dlbm = c_v
                        final_dlmc = row[c_dlmc_i] if c_dlmc_i is not None else None
                        final_year = c_year
                    # else 保持 B（默认值）
                # 方案 A：保持 B（默认值）

            row[idx_final_dlbm] = final_dlbm
            row[idx_final_dlmc] = final_dlmc
            row[idx_final_year] = final_year
            cursor.updateRow(row)

    if fallback_count:
        print(f"  [提示] {fallback_count} 个建设用地图斑回推到最后仍为建设用地，已采用 {fb_year} 年地类")
    print(f"  回推赋值完成")


def b_year_label():
    """B 图层的年份标签。

    返回 'B'（逻辑标签）。对应的 GDB 字段名前缀经 _field_prefix() 转为 'YB'
    （即 YB_DLBM/YB_DLMC，GDB 字段名不能以数字开头，故 B 也加 Y 前缀保持一致规则）。
    build_skeleton_with_history 的 b_year 参数用此逻辑标签。
    write_outputs 会把 FINAL_YEAR 列里的 'B' 替换为 B 的真实年份用于展示。"""
    return "B"


def write_outputs(skeleton_layer, project_layer, b_layer, b_real_year,
                    history_years, farm_plan, output_dir, scratch_gdb):
    """
    输出全部产物。

    Args:
        skeleton_layer: 已赋 DLBM_FINAL/DLMC_FINAL/FINAL_YEAR 的骨架 feature layer
        project_layer: 项目边界 layer
        b_layer: 现状层 B
        b_real_year: B 的真实年份字符串（如 "2024"），用于 FINAL_YEAR 展示替换
        history_years: 历史层年份列表
        farm_plan: "A"/"B"
        output_dir: 输出目录
        scratch_gdb: 临时 GDB

    Returns:
        dict: 各产物路径 + 文字描述
    """
    import os, arcpy

    os.makedirs(output_dir, exist_ok=True)

    # [1] 把 FINAL_YEAR 里的 "B" 替换为 B 的真实年份
    with arcpy.da.UpdateCursor(skeleton_layer, ["FINAL_YEAR"]) as cursor:
        for row in cursor:
            if row[0] == "B":
                row[0] = b_real_year
                cursor.updateRow(row)

    # [2] 导出回推结果（feature class 到 GDB，或 shp）
    result_fc = os.path.join(scratch_gdb, "huitui_result")
    if arcpy.Exists(result_fc):
        arcpy.management.Delete(result_fc)
    arcpy.management.CopyFeatures(skeleton_layer, result_fc)
    # 同时导一份 shp 到 output_dir（方便用户直接用）。导出前删旧 shp（含附属文件），
    # 否则 ExportFeatures 遇到已存在文件报 ERROR 000725（用户重复跑/产物目录已有同名时会触发）。
    result_shp = os.path.join(output_dir, "回推结果.shp")
    if arcpy.Exists(result_shp):
        arcpy.management.Delete(result_shp)
    arcpy.conversion.ExportFeatures(result_fc, result_shp)

    # [3] 现状相交图层（项目 ∩ B）
    intersect_fc = os.path.join(scratch_gdb, "huitui_intersect_B")
    if arcpy.Exists(intersect_fc):
        arcpy.management.Delete(intersect_fc)
    arcpy.analysis.Intersect([project_layer, b_layer], intersect_fc, "ALL", "", "INPUT")
    intersect_shp = os.path.join(output_dir, "现状相交.shp")
    if arcpy.Exists(intersect_shp):
        arcpy.management.Delete(intersect_shp)
    arcpy.conversion.ExportFeatures(intersect_fc, intersect_shp)

    # [4] 面积计算（投影坐标系下）
    # 用 SHAPE@AREA 读取（需确保图层在投影坐标系；若是地理坐标系应先投影，此处假设调用方已投影）
    stats_backward = _compute_area_stats(result_fc, group_fields=["DLBM_FINAL", "DLMC_FINAL"])
    stats_intersect = _compute_area_stats(intersect_fc, group_fields=["DLBM", "DLMC"])

    # [5] 写 xlsx
    stats_backward_path = os.path.join(output_dir, "回推面积统计表.xlsx")
    stats_intersect_path = os.path.join(output_dir, "现状面积统计表.xlsx")
    _write_stats_xlsx(stats_backward, stats_backward_path)
    _write_stats_xlsx(stats_intersect, stats_intersect_path)

    # [6] 地类转换明细表
    transform_path = os.path.join(output_dir, "地类转换明细表.xlsx")
    _write_transform_xlsx(result_fc, b_real_year, history_years, transform_path)

    # [7] 文字描述
    description = _build_description(
        stats_backward, b_real_year, history_years, farm_plan
    )

    return {
        "回推结果": result_shp,
        "现状相交": intersect_shp,
        "回推面积统计表": stats_backward_path,
        "现状面积统计表": stats_intersect_path,
        "地类转换明细表": transform_path,
        "文字描述": description,
    }


def _compute_area_stats(fc, group_fields):
    """按 group_fields 分组统计面积（平方米/亩/占比）。返回 list of dict。"""
    import arcpy
    # 面积统计依赖投影坐标系；地理坐标系下 SHAPE@AREA 是平方度，数值无意义
    desc = arcpy.Describe(fc)
    sr = desc.spatialReference
    if sr is None or sr.type != "Projected":
        print(f"    [警告] {desc.name} 非投影坐标系（{sr.name if sr else '未知'}），"
              f"面积统计可能无意义，请先投影到投影坐标系（如 CGCS2000 高斯-克吕格带）")
    existing = [f.name for f in arcpy.ListFields(fc)]
    usable = [g for g in group_fields if g in existing]
    if not usable:
        return []
    rows = []
    with arcpy.da.SearchCursor(fc, usable + ["SHAPE@AREA"]) as cursor:
        for row in cursor:
            key = tuple(row[:len(usable)])
            area = row[-1]
            rows.append((key, area))
    # 聚合
    from collections import defaultdict
    agg = defaultdict(float)
    for key, area in rows:
        agg[key] += area
    result = []
    for key, area in sorted(agg.items(), key=lambda kv: tuple("" if v is None else str(v) for v in kv[0])):
        result.append({
            "key": key,
            "usable_fields": usable,
            "面积_平方米": round(area, 2),
            "面积_亩": round(area / MU_DIVISOR, 4),
        })
    return result


def _write_stats_xlsx(stats, path):
    """把 _compute_area_stats 的结果写 xlsx，两个 sheet（按编码、按名称）。"""
    from openpyxl import Workbook
    wb = Workbook()
    # 按 usable_fields 的第一个（编码）和第二个（名称）拆两个 sheet
    if not stats:
        wb.active.title = "空"
        wb.save(path)
        return
    usable = stats[0]["usable_fields"]
    # Sheet 1：按编码（usable[0]）
    ws1 = wb.active
    ws1.title = f"按{usable[0]}"
    ws1.append([usable[0], "面积_平方米", "面积_亩", "占比"])
    # 按编码聚合
    code_agg = {}
    for s in stats:
        code = s["key"][0]
        code_agg.setdefault(code, {"面积_平方米": 0, "面积_亩": 0})
        code_agg[code]["面积_平方米"] += s["面积_平方米"]
        code_agg[code]["面积_亩"] += s["面积_亩"]
    for code in sorted(code_agg, key=lambda c: "" if c is None else str(c)):
        ws1.append([code, round(code_agg[code]["面积_平方米"], 2), round(code_agg[code]["面积_亩"], 4), ""])
    # 占比重算
    total_m2 = sum(v["面积_平方米"] for v in code_agg.values()) or 1
    for r in range(2, ws1.max_row + 1):
        ws1.cell(row=r, column=4, value=round(ws1.cell(row=r, column=2).value / total_m2 * 100, 2))

    # Sheet 2：按名称（usable[1]，若有）
    if len(usable) >= 2:
        ws2 = wb.create_sheet(f"按{usable[1]}")
        ws2.append([usable[1], "面积_平方米", "面积_亩", "占比"])
        name_agg = {}
        for s in stats:
            name = s["key"][1] if len(s["key"]) >= 2 else ""
            name_agg.setdefault(name, {"面积_平方米": 0, "面积_亩": 0})
            name_agg[name]["面积_平方米"] += s["面积_平方米"]
            name_agg[name]["面积_亩"] += s["面积_亩"]
        for name in sorted(name_agg, key=lambda x: "" if x is None else str(x)):
            ws2.append([name, round(name_agg[name]["面积_平方米"], 2), round(name_agg[name]["面积_亩"], 4), ""])
        total_m2n = sum(v["面积_平方米"] for v in name_agg.values()) or 1
        for r in range(2, ws2.max_row + 1):
            ws2.cell(row=r, column=4, value=round(ws2.cell(row=r, column=2).value / total_m2n * 100, 2))

    wb.save(path)
    print(f"  已写统计表: {path}")


def _write_transform_xlsx(fc, b_real_year, history_years, path):
    """每图斑逐年份地类 + 回推结果，单 sheet。"""
    from openpyxl import Workbook
    import arcpy
    wb = Workbook()
    ws = wb.active
    ws.title = "地类转换明细"

    existing = [f.name for f in arcpy.ListFields(fc)]
    # 列：序号、B真实年份的地类、各历史年份地类、回推结果
    # 字段名前缀经 _field_prefix 转换（B->YB，2023->Y2023，GDB 字段名不能以数字开头）
    b_prefix = _field_prefix("B")
    header = ["序号", f"{b_real_year}地类编码", f"{b_real_year}地类名称"]
    year_cols_existing = [y for y in history_years if f"{_field_prefix(y)}_DLBM" in existing]
    for y in year_cols_existing:
        header.append(f"{y}地类编码")
        header.append(f"{y}地类名称")
    final_cols_existing = [c for c in ["DLBM_FINAL", "DLMC_FINAL", "FINAL_YEAR"] if c in existing]
    if "DLBM_FINAL" in final_cols_existing:
        header.append("回推地类编码")
    if "DLMC_FINAL" in final_cols_existing:
        header.append("回推地类名称")
    if "FINAL_YEAR" in final_cols_existing:
        header.append("回推年份")
    ws.append(header)

    read_cols = [f"{b_prefix}_DLBM", f"{b_prefix}_DLMC"]
    for y in year_cols_existing:
        read_cols.append(f"{_field_prefix(y)}_DLBM")
        read_cols.append(f"{_field_prefix(y)}_DLMC")
    read_cols += ["DLBM_FINAL", "DLMC_FINAL", "FINAL_YEAR"]
    read_cols = [c for c in read_cols if c in existing]

    with arcpy.da.SearchCursor(fc, read_cols) as cursor:
        for i, row in enumerate(cursor, 1):
            ws.append([i] + list(row))

    wb.save(path)
    print(f"  已写明细表: {path}")


def _build_description(stats_backward, b_real_year, history_years, farm_plan):
    """生成文字描述（返回字符串，供对话展示）。"""
    if not stats_backward:
        return "无统计数据。"
    total_m2 = sum(s["面积_平方米"] for s in stats_backward)
    total_mu = round(total_m2 / MU_DIVISOR, 4)
    lines = []
    lines.append(f"【地类回推结果描述】")
    lines.append(f"- 总用地面积：{total_m2:.2f} 平方米（{total_mu} 亩）")
    lines.append(f"- 现状层 B 年份：{b_real_year}")
    lines.append(f"- 历史回查层：{history_years if history_years else '（无）'}")
    lines.append(f"- 农用地方案：{'A（不回查）' if farm_plan == 'A' else 'B（查前一年耕地）'}")
    lines.append(f"- 各回推地类面积占比：")
    code_agg = {}
    for s in stats_backward:
        code = s["key"][0]
        code_agg.setdefault(code, 0)
        code_agg[code] += s["面积_平方米"]
    for code, area in sorted(code_agg.items(), key=lambda x: -x[1]):
        pct = area / total_m2 * 100 if total_m2 else 0
        lines.append(f"    - {code}: {area:.2f} 平方米（{pct:.2f}%）")
    # 涉及耕地
    farm_codes = DLBM_DICT["耕地"]
    farm_area = sum(a for c, a in code_agg.items() if c in farm_codes)
    lines.append(f"- 涉及耕地面积：{farm_area:.2f} 平方米（{farm_area / MU_DIVISOR:.4f} 亩）")
    return "\n".join(lines)


# =========================================
# CONFIG —— 启动确认后由助手填入
# =========================================
CONFIG = {
    # 项目边界：地图图层名 或 文件/GDB 路径
    "project_boundary": "项目边界",  # 示例：地图图层名
    # 现状层 B
    "b_layer": "DLTB2024",
    "b_year": "2024",  # B 的真实年份
    # 农用地方案："A"（不回查）或 "B"（查前一年耕地）
    "farm_plan": "A",
    # 历史回查层：list of (年份, 图层名/路径)，按年份从近到远
    # 方案 B 时必须包含 (B−1 年, ...) 作为 C 层
    "history_layers": [
        ("2023", "DLTB2023"),
        ("2020", "DLTB2020"),
        ("2009", "DLTB2009"),
    ],
    # 输出目录
    "output_dir": "./huitui_output",
    # 地类字段名（若各图层字段名不一致，需在数据预处理时统一；默认 DLBM/DLMC）
    "dlbm_field": "DLBM",
    "dlmc_field": "DLMC",
    # 建设用地兜底基准年（默认二调基准年 2009，可按地方口径覆盖）
    "fallback_year": FALLBACK_YEAR,
}


def format_update_skill_prompt(outputs, config):
    """
    生成执行完成后的摘要与外部 JSON 配置保存提示（不修改脚本源码）。
    """
    lines = [
        "地类回推已执行完成。产物：",
    ]
    for k, v in outputs.items():
        if k != "文字描述":
            lines.append(f"  - {k}: {v}")
    lines.append("")
    lines.append("本次执行使用的配置：")
    lines.append(f"  - 现状层 B：{config['b_layer']}（{config['b_year']}年）")
    lines.append(f"  - 农用地方案：{config['farm_plan']}")
    lines.append(f"  - 历史层：{config['history_layers']}")
    lines.append(f"  - 兜底基准年：{config.get('fallback_year', FALLBACK_YEAR)}")
    lines.append("")
    lines.append("提示：如需下次复用相同配置，请将配置保存为项目目录 JSON 文件，并通过 `python backward.py --config <config.json>` 运行（无需修改脚本源码）。")
    return "\n".join(lines)


def main(config=None, validate_first=True):
    """主入口。config 为 None 时用模块级 CONFIG。"""
    import os, arcpy
    cfg = config or CONFIG

    print("=" * 50)
    print("勘测定界地类回推（arcpy 版）")
    print("=" * 50)

    # 临时 GDB（存放中间结果；先转绝对路径避免相对路径 dirname 为空串）
    out_abs = os.path.abspath(cfg["output_dir"])
    scratch_gdb = arcpy.env.scratchGDB or os.path.join(
        os.path.dirname(out_abs), "huitui_scratch.gdb")
    if not arcpy.Exists(scratch_gdb):
        scratch_parent = os.path.dirname(os.path.abspath(scratch_gdb))
        os.makedirs(scratch_parent, exist_ok=True)
        arcpy.management.CreateFileGDB(scratch_parent, os.path.basename(scratch_gdb))
    print(f"临时 GDB: {scratch_gdb}")

    # 取活动地图（地图来源用）
    apron = None
    try:
        apron = arcpy.mp.ArcGISProject("CURRENT").listMaps()[0]
    except Exception:
        print("（未检测到活动 Pro 工程，仅文件来源可用）")

    # [0] 预检：扫描输入图层未分类地类
    if validate_first:
        print("\n[0] 预检：扫描输入图层未分类地类...")
        report = validate_inputs(cfg)
        print(report["summary"])
        if not report["ok"]:
            raise ValidationNeeded(report)
        print("  预检通过，继续执行。")

    # [1] 解析图层
    print("\n[1] 解析图层来源...")
    project_layer = resolve_layer(cfg["project_boundary"], "项目边界", apron)
    b_layer = resolve_layer(cfg["b_layer"], "现状层B", apron)
    resolved_history = []
    for year, src in cfg["history_layers"]:
        lyr = resolve_layer(src, f"历史层{year}", apron)
        resolved_history.append((year, lyr))

    # C 层校验（方案 B）
    c_year = None
    if cfg["farm_plan"] == "B":
        b_year_int = int(cfg["b_year"])
        c_year = str(b_year_int - 1)
        if c_year not in [y for y, _ in resolved_history]:
            raise ValueError(
                f"方案 B 要求 C 层年份 {c_year}（= B−1）∈ 历史层，"
                f"但实际历史层年份为 {[y for y,_ in resolved_history]}。请改选方案 A 或补齐 {c_year} 年数据。"
            )

    # [2] 构建骨架 + 挂接历史
    print("\n[2] 基础相交 + 逐层属性挂接...")
    history_years_sorted = sorted(
        [y for y, _ in resolved_history],
        key=lambda y: int(y),
        reverse=True  # 从近到远
    )
    skeleton = build_skeleton_with_history(
        project_layer, b_layer, resolved_history, scratch_gdb, b_year="B"
    )

    # [3] 回推赋值
    print("\n[3] 回推赋值...")
    fallback_year = str(cfg.get("fallback_year", FALLBACK_YEAR))
    apply_backward_rules(
        skeleton, history_years_sorted,
        farm_plan=cfg["farm_plan"], c_year=c_year,
        fallback_year=fallback_year,
    )

    # [4] 输出
    print("\n[4] 输出产物...")
    outputs = write_outputs(
        skeleton, project_layer, b_layer, cfg["b_year"],
        history_years_sorted, cfg["farm_plan"], cfg["output_dir"], scratch_gdb
    )

    print("\n[OK] 处理完成")
    for k, v in outputs.items():
        if k != "文字描述":
            print(f"  {k}: {v}")
    print("\n" + outputs["文字描述"])
    print("\n" + format_update_skill_prompt(outputs, cfg))
    return outputs


def _cli():
    import argparse
    import json
    import os
    import sys

    ap = argparse.ArgumentParser(description="勘测定界地类回推（支持外部 JSON 配置）")
    ap.add_argument("--config", help="JSON 配置文件路径（字段同 CONFIG，可选含 fallback_year，默认 2009）")
    ap.add_argument("--validate-only", action="store_true", help="仅执行未分类地类编码预检，不跑回推")
    ap.add_argument("--skip-validate", action="store_true", help="跳过预检直接执行（仅在用户已确认预检结果后使用）")
    args = ap.parse_args()

    cfg = dict(CONFIG)
    if args.config:
        if not os.path.isfile(args.config):
            print(f"[ERR] 配置文件不存在: {args.config}", file=sys.stderr)
            sys.exit(2)
        with open(args.config, "r", encoding="utf-8") as f:
            loaded = json.load(f)
        if not isinstance(loaded, dict):
            print("[ERR] 配置文件顶层必须是 JSON 对象", file=sys.stderr)
            sys.exit(2)
        if "history_layers" in loaded:
            loaded["history_layers"] = [(str(item[0]), item[1]) for item in loaded["history_layers"]]
        cfg.update(loaded)

    if args.validate_only:
        report = validate_inputs(cfg)
        print(report["summary"])
        sys.exit(0 if report["ok"] else 1)

    main(cfg, validate_first=not args.skip_validate)


if __name__ == "__main__":
    _cli()
