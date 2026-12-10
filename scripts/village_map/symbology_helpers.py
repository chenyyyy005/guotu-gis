# -*- coding: utf-8 -*-
"""
symbology_helpers.py
====================
从 .stylx 样式库读取符号，按 CIM 路径应用到活动地图中的图层。

复用完整 CIM 符号应用验证过的可靠路径：
    - dict_to_cim 递归构建（保留描边/字符标记/线型/填充全结构）
    - getDefinition('V2') -> setDefinition（CalculateValue 上下文唯一可靠写回方式）
    - 不碰 GP 工具 ApplySymbologyFromLayer（BUG-000155515，不可靠）

注：本模块原设计面向 Pro 内置活动工程上下文；后台独立脚本执行时应先传入显式工程副本。
"""

import copy
import json
import os
import sqlite3

import arcpy


# =========================================================
# CIM 递归构建器（自 stylx JSON 还原完整符号树）
# =========================================================
def dict_to_cim(obj, class_name=None):
    """递归将 JSON dict 转换为 CIM 对象（通过 CreateCIMObjectFromClassName 工厂）。"""
    if not isinstance(obj, dict):
        return obj
    cn = obj.get("type", class_name)
    if not cn:
        return obj
    # 颜色对象特殊处理
    if cn in ("CIMRGBColor", "CIMHSVColor", "CIMHSLColor", "CIMGrayColor"):
        cim_obj = arcpy.cim.CreateCIMObjectFromClassName(cn, "V2")
        if "values" in obj:
            cim_obj.values = obj["values"]
        return cim_obj
    # 通用 CIM 对象
    cim_obj = arcpy.cim.CreateCIMObjectFromClassName(cn, "V2")
    for key, value in obj.items():
        if key == "type":
            continue
        if isinstance(value, dict):
            setattr(cim_obj, key, dict_to_cim(value))
        elif isinstance(value, list):
            converted = []
            for item in value:
                converted.append(dict_to_cim(item) if isinstance(item, dict) else item)
            setattr(cim_obj, key, converted)
        elif isinstance(value, (str, bool, int, float)):
            setattr(cim_obj, key, value)
    return cim_obj


def _split_top_level_json(text):
    """把多个连续的顶层 JSON 对象切成列表（字符串引号与转义感知，忽略引号内的 {/}）。"""
    parts, depth, start = [], 0, None
    in_string = False
    escape = False
    for i, ch in enumerate(text):
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            if depth > 0:
                depth -= 1
                if depth == 0 and start is not None:
                    parts.append(text[start : i + 1])
                    start = None
    return parts


def load_stylx_symbols(stylx_path, symbol_type="Polygon Symbol", wanted_names=None):
    """
    从 .stylx 读取指定类型的符号，递归构建为 CIMSymbolReference。

    参数:
        stylx_path: .stylx 文件路径
        symbol_type: 'Polygon Symbol' / 'Line Symbol' / 'Point Symbol'
        wanted_names: 可选符号名集合/列表；传入时仅解析命中的符号以减少反序列化开销

    返回:
        dict {符号名: CIMSymbolReference}（已 deepcopy 安全）
    """
    if not stylx_path or not os.path.isfile(stylx_path):
        raise FileNotFoundError(f"stylx 文件不存在: {stylx_path}")
    wanted_set = set(wanted_names) if wanted_names is not None else None
    conn = sqlite3.connect(stylx_path)
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT I.NAME, I.CONTENT FROM ITEMS I
            JOIN CLASSES C ON I.CLASS = C.id
            WHERE C.name = ?
        """,
            (symbol_type,),
        )
        symbols = {}
        for name, content in cur.fetchall():
            if wanted_set is not None and name not in wanted_set:
                continue
            content = content.replace("\x00", "")
            parts = _split_top_level_json(content.strip())
            if not parts:
                continue
            try:
                sym_dict = json.loads(parts[0])
                poly_sym = dict_to_cim(sym_dict)
                sym_ref = arcpy.cim.CreateCIMObjectFromClassName("CIMSymbolReference", "V2")
                sym_ref.symbol = poly_sym
                symbols[name] = sym_ref
            except Exception as e:  # noqa: BLE001
                print(f"  [跳过] 符号 {name}: {e}")
    finally:
        conn.close()
    return symbols


# =========================================================
# 渲染：应用到活动地图图层
# =========================================================
def _ensure_unique_value_renderer(lyr, classify_field):
    """若图层非 UniqueValueRenderer，切过去（保留旧符号作默认）。返回新 cim。"""
    cim = lyr.getDefinition("V2")
    if not hasattr(cim.renderer, "groups"):
        old_symbol = copy.deepcopy(cim.renderer.symbol)
        cim.renderer = arcpy.cim.CIMUniqueValueRenderer()
        cim.renderer.defaultSymbol = old_symbol
        cim.renderer.fields = [classify_field]
        lyr.setDefinition(cim)
        cim = lyr.getDefinition("V2")
    return cim


def apply_unique_value_from_stylx(lyr, classify_field, stylx_symbols, value_to_symbol_names):
    """
    按字段值从 stylx 符号表应用唯一值渲染。

    参数:
        lyr: arcpy.mp Layer 对象（已在活动地图中）
        classify_field: 分类字段名（如 "YDYH"）
        stylx_symbols: load_stylx_symbols 返回的 {符号名: CIMSymbolReference}
        value_to_symbol_names: {字段值: [候选stylx符号名...]}，
                               候选按顺序匹配，首个命中即用（处理 "A/B" 一对多）

    返回:
        dict 报告 {"matched": int, "unmatched": [vals...]}
    """
    # 取字段唯一值
    field_vals = set()
    with arcpy.da.SearchCursor(lyr, [classify_field]) as cur:
        for row in cur:
            if row[0] not in (None, ""):
                field_vals.add(str(row[0]).strip())
    field_vals = sorted(field_vals)

    cim = _ensure_unique_value_renderer(lyr, classify_field)
    renderer = cim.renderer
    default_symbol = renderer.defaultSymbol

    group = arcpy.cim.CreateCIMObjectFromClassName("CIMUniqueValueGroup", "V2")
    group.heading = classify_field
    group.classes = []

    matched, unmatched = 0, []
    for val in field_vals:
        cls = arcpy.cim.CreateCIMObjectFromClassName("CIMUniqueValueClass", "V2")
        uv = arcpy.cim.CreateCIMObjectFromClassName("CIMUniqueValue", "V2")
        uv.fieldValues = [val]
        cls.values = [uv]
        cls.label = val
        cls.visible = True

        # 候选符号名逐个匹配
        candidates = value_to_symbol_names.get(val, [val])
        chosen = None
        for cand in candidates:
            if cand in stylx_symbols:
                chosen = stylx_symbols[cand]
                break
        if chosen is not None:
            cls.symbol = copy.deepcopy(chosen)
            matched += 1
        else:
            cls.symbol = copy.deepcopy(default_symbol) if default_symbol else cls.symbol
            unmatched.append(val)
        group.classes.append(cls)

    renderer.groups = [group]
    lyr.setDefinition(cim)
    return {"matched": matched, "unmatched": unmatched, "total": len(field_vals)}


def apply_simple_symbol_from_stylx(lyr, stylx_symbols, symbol_names):
    """
    用单一 stylx 符号设为图层 SimpleRenderer 的 symbol（整图层同一符号）。

    参数:
        lyr: arcpy.mp Layer 对象
        stylx_symbols: {符号名: CIMSymbolReference}
        symbol_names: 候选符号名列表，逐个尝试，首个命中即用

    返回:
        bool 是否命中
    """
    chosen = None
    hit_name = None
    for cand in symbol_names:
        if cand in stylx_symbols:
            chosen = stylx_symbols[cand]
            hit_name = cand
            break
    if chosen is None:
        return False
    cim = lyr.getDefinition("V2")
    # SimpleRenderer 的 symbol 在 renderer.symbol
    if hasattr(cim.renderer, "symbol"):
        cim.renderer.symbol = copy.deepcopy(chosen)
        lyr.setDefinition(cim)
        return True
    # 退化：若已是 UniqueValueRenderer，改默认符号
    if hasattr(cim.renderer, "defaultSymbol"):
        cim.renderer.defaultSymbol = copy.deepcopy(chosen)
        lyr.setDefinition(cim)
        return True
    print(f"  [警告] 图层 {lyr.name} 渲染器类型 {type(cim.renderer).__name__} 无法设置简单符号")
    return False


def add_layer_to_map(fc_path, layer_name=None, position="bottom"):
    """
    把要素类路径加到活动地图，返回 Layer 对象。

    参数:
        fc_path: 要素类完整路径（如 D:/x/output_gdb.gdb/CJDCQ_筛选）
        layer_name: 加载后重命名的图层名（None 保留 FC 名）
        position: 'top' / 'bottom'

    返回:
        arcpy.mp Layer 对象，或 None（无活动地图）
    """
    try:
        aprx = arcpy.mp.ArcGISProject("CURRENT")
        m = aprx.activeMap
    except Exception:  # noqa: BLE001
        return None
    if m is None:
        return None
    m.addDataFromPath(fc_path)
    # addDataFromPath 后图层名默认为 FC 名
    base_name = os.path.basename(fc_path.replace("\\", "/"))
    lyr = m.listLayers(base_name)[-1]
    if layer_name and lyr.name != layer_name:
        lyr.name = layer_name
    return lyr
