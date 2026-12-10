# -*- coding: utf-8 -*-
"""
village_planning.py
===================
村庄规划底图生成（arcpy 重写版）。

输入：变更调查数据库 GDB + 村庄编码（12 位村码，可多个，支持合村）
输出：
    - output_gdb.gdb（11 个固定名图层）
    - 面积统计表.csv
    - 11 个图层加载到 ArcGIS Pro 当前活动地图，并按 stylx 渲染
    - ZIP 打包（output_gdb.gdb + 面积统计表.csv）

执行环境：ArcGIS Pro 活动工程内置 Python（后台独立执行须改用显式工程副本）。
        只有 Pro 活动工程上下文能访问 arcpy.mp.ArcGISProject("CURRENT") 与活动地图，
        完成"加载 + 渲染"。若在 anaconda_arcpy / system 子进程下运行，
        数据生成与打包仍可完成，但加载渲染段会跳过。

行政区划码位数语义：6 位=县、9 位=乡镇、12 位=村。
匹配全部走属性（不用空间相交，避免细缝）。
坐标系跟随用户 GDB（运行时读取，不硬编码）。

用法：
    python village_planning.py --gdb D:/x/xxx.gdb --codes 420921105019 420921103010 --out D:/output/2026-07-02
"""

import argparse
import csv
import os
import sys
import zipfile
from datetime import datetime as _dt

import arcpy

# 同目录模块
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dlbm_to_ydyh import load_mapping, resolve_ydyh, split_ydyh_names  # noqa: E402
import symbology_helpers as sh  # noqa: E402


# =========================================================
# 输出图层规范（11 个）与渲染分流
# =========================================================
# 渲染方式三分类：
#   TEMPLATE_LAYERS: 从 muban.aprx「地图」map 复制图层 + 改数据源
#                    （保留模板的透明度/标注/渲染器，最可靠）
#   DLTB_村庄图斑 : addDataFromPath + stylx 按 YDYH 字段唯一值渲染
#   其余（CJDCQ_筛选/所在乡镇）: addDataFromPath 默认符号
TEMPLATE_MAP_NAME = "地图"
TEMPLATE_LAYERS = [
    "CJDCQ_融合",
    "CJDCQ_融合2",
    "全部乡镇",
    "全部村庄",
    "周边河流",
    "周边公路",
    "蒙版",
    "乡镇内村庄",
]
# DLTB 走 stylx 唯一值渲染
DLTB_LAYER = "DLTB_村庄图斑"
# 这两个模板没做符号，用默认符号加载
DEFAULT_LAYERS = ["CJDCQ_筛选", "所在乡镇"]

# 期望的 TOC 顺序（顶 -> 底）。
# ArcGIS Pro 语义：TOC 顶部 = 最后绘制 = 视觉最顶层（压盖在下层之上）。
# 故村界红线(CJDCQ_融合)置顶（最醒目）；蒙版垫底作背景，DLTB 图斑压在其上清晰可读。
TOC_ORDER = [
    "CJDCQ_融合",   # 村界红线（最顶，压盖所有面，最醒目）
    "CJDCQ_融合2",  # 美化线（叠加在红线下）
    "周边公路",      # 线/面
    "周边河流",      # 面
    "全部乡镇",      # 底图乡镇面
    "全部村庄",      # 底图村庄面
    DLTB_LAYER,     # 地类图斑（主图层，压在底图上）
    "蒙版",          # 10km 缓冲研究范围（最底，作背景）
]
# 这 3 个不参与规划底图主表达：放 TOC 最底部并关闭可见性。
# 数据仍保留在 output_gdb.gdb，用户需要时可手动勾开查看。
HIDDEN_LAYERS = ["乡镇内村庄", "CJDCQ_筛选", "所在乡镇"]

# 全部输出图层（数据处理生成这 11 个）
ALL_OUTPUT_LAYERS = TEMPLATE_LAYERS + [DLTB_LAYER] + DEFAULT_LAYERS

REQUIRED_INPUT_LAYERS = ["CJDCQ", "XZQ", "DLTB"]
REQUIRED_FIELDS = {
    "CJDCQ": ["ZLDWDM"],
    "XZQ": ["XZQDM"],
    "DLTB": ["DLBM", "DLMC", "ZLDWDM"],
}


# =========================================================
# 工具
# =========================================================
def log(msg):
    print(msg, flush=True)


def _in_memory_path(name):
    return f"memory/{name}"


def _safe_make_where(field, codes):
    """构造 ZLDWDM 前缀匹配 SQL（任一前缀 startswith）。
    ArcGIS SQL 不支持 startswith，用 LIKE 'code%' OR ... 拼。
    """
    parts = [f"{field} LIKE '{c}%'" for c in codes]
    return " OR ".join(parts)


# =========================================================
# 数据处理
# =========================================================
def validate_inputs(input_gdb):
    """校验 GDB 含必需图层与字段，返回 (ok, 消息)。"""
    if not os.path.exists(input_gdb):
        return False, f"GDB 不存在: {input_gdb}"
    if not input_gdb.lower().endswith(".gdb"):
        return False, f"路径必须以 .gdb 结尾: {input_gdb}"

    arcpy.env.workspace = input_gdb
    # 图层可能在数据集下，用 Walk 兜底查找
    found = {}
    walk = arcpy.da.Walk(input_gdb, datatype="FeatureClass")
    try:
        for dirpath, _dirnames, filenames in walk:
            for fc in filenames:
                if fc in REQUIRED_INPUT_LAYERS and fc not in found:
                    found[fc] = os.path.join(dirpath, fc)
    except Exception as e:  # noqa: BLE001
        return False, f"遍历 GDB 失败: {e}"

    missing = [l for l in REQUIRED_INPUT_LAYERS if l not in found]
    if missing:
        return False, f"缺少必需图层: {missing}"

    # 字段检查
    for lyr_name, req_fields in REQUIRED_FIELDS.items():
        fc_path = found[lyr_name]
        exist_fields = {f.name for f in arcpy.ListFields(fc_path)}
        miss_f = [f for f in req_fields if f not in exist_fields]
        if miss_f:
            return False, f"图层 {lyr_name} 缺字段: {miss_f}"

    return True, found


def get_layer_path(layer_map, name):
    """从 validate_inputs 返回的 found 映射拿路径。"""
    return layer_map[name]


def process_data(
    input_gdb,
    output_folder,
    village_codes,
    layer_map,
    mask_buffer="10000 Meters",
    river_where="DLBM = '1101'",
    road_where="DLBM = '1003'",
):
    """
    生成 11 个图层到 output_folder/output_gdb.gdb。
    返回 (output_gdb, 报告dict)。
    """
    output_gdb = os.path.join(output_folder, "output_gdb.gdb")
    if os.path.exists(output_gdb):
        # 整体删除重建，避免 CreateFileGDB "已存在" 与旧图层重名冲突
        try:
            arcpy.management.Delete(output_gdb)
        except Exception:  # noqa: BLE001
            pass
    arcpy.management.CreateFileGDB(output_folder, "output_gdb.gdb")

    # 坐标系从任一输入图层读取（GDB 本身无 spatialReference 属性）
    _desc = arcpy.Describe(get_layer_path(layer_map, "CJDCQ"))
    sr = _desc.spatialReference
    log(f"  坐标系: {sr.name} ({'地理' if sr.type == 'Geographic' else '投影'})")

    cjdcq = get_layer_path(layer_map, "CJDCQ")
    xzq = get_layer_path(layer_map, "XZQ")
    dltb = get_layer_path(layer_map, "DLTB")

    village_codes = [str(c) for c in village_codes]
    town_codes = sorted({c[:9] for c in village_codes})
    log(f"  目标村码(12位): {village_codes}")
    log(f"  推断乡镇码(9位): {town_codes}")

    def _select_and_copy(src, where, out_name):
        """Select + Copy 到输出 GDB。where 为空则全量复制。返回要素数。"""
        out_path = os.path.join(output_gdb, out_name)
        tmp = _in_memory_path(f"tmp_{out_name}")
        if arcpy.Exists(tmp):
            arcpy.management.Delete(tmp)
        if where:
            arcpy.management.MakeFeatureLayer(src, tmp, where)
        else:
            arcpy.management.MakeFeatureLayer(src, tmp)
        cnt = int(arcpy.management.GetCount(tmp).getOutput(0))
        arcpy.management.CopyFeatures(tmp, out_path)
        arcpy.management.Delete(tmp)
        log(f"  -> {out_name}: {cnt} 条")
        return cnt

    # 1. CJDCQ_筛选（ZLDWDM 前 12 位匹配）
    where_v = _safe_make_where("ZLDWDM", village_codes)
    cnt_sel = _select_and_copy(cjdcq, where_v, "CJDCQ_筛选")

    # 2/3. CJDCQ_融合（红线）/ CJDCQ_融合2（美化线）—— 同一 dissolve 结果两份
    out_fuse = os.path.join(output_gdb, "CJDCQ_融合")
    out_fuse2 = os.path.join(output_gdb, "CJDCQ_融合2")
    if cnt_sel > 0:
        src_sel = os.path.join(output_gdb, "CJDCQ_筛选")
        arcpy.management.Dissolve(src_sel, out_fuse)
        arcpy.management.CopyFeatures(out_fuse, out_fuse2)
        log(f"  -> CJDCQ_融合 / CJDCQ_融合2: dissolve 完成")
    else:
        # 空结果复制已生成的空 CJDCQ_筛选 模板（CopyFeatures 无 where_clause 参数）
        src_sel = os.path.join(output_gdb, "CJDCQ_筛选")
        arcpy.management.CopyFeatures(src_sel, out_fuse)
        arcpy.management.CopyFeatures(src_sel, out_fuse2)
        log(f"  -> CJDCQ_融合 / CJDCQ_融合2: 空图层")

    # 4. 所在乡镇（XZQDM 字符串相等 9 位）
    where_t = " OR ".join(f"XZQDM = '{t}'" for t in town_codes)
    _select_and_copy(xzq, where_t, "所在乡镇")

    # 5. 乡镇内村庄（ZLDWDM 前 9 位匹配乡镇码）
    where_tv = _safe_make_where("ZLDWDM", town_codes)
    _select_and_copy(cjdcq, where_tv, "乡镇内村庄")

    # 6. DLTB_村庄图斑（ZLDWDM 前 12 位匹配）+ 建 YDYH 字段
    cnt_dltb = _select_and_copy(dltb, where_v, "DLTB_村庄图斑")

    # 7. 蒙版（CJDCQ_融合 缓冲，默认 10km，可通过 --mask-buffer 调整）
    buf_src = os.path.join(output_gdb, "CJDCQ_融合")
    out_mask = os.path.join(output_gdb, "蒙版")
    try:
        if int(arcpy.management.GetCount(buf_src).getOutput(0)) > 0:
            arcpy.analysis.Buffer(buf_src, out_mask, mask_buffer)
            log(f"  -> 蒙版: {mask_buffer} 缓冲完成")
        else:
            arcpy.management.CopyFeatures(buf_src, out_mask)
            log(f"  -> 蒙版: 源为空，空图层")
    except Exception as e:  # noqa: BLE001
        log(f"  [警告] 蒙版创建失败: {e}")

    # 8. 周边河流 / 周边公路（默认 DLBM = '1101' / '1003'，可用 --river-where / --road-where 覆盖）
    _select_and_copy(dltb, river_where, "周边河流")
    _select_and_copy(dltb, road_where, "周边公路")

    # 9. 全部乡镇 / 全部村庄
    _select_and_copy(xzq, None, "全部乡镇")
    _select_and_copy(cjdcq, None, "全部村庄")

    report = {"village_codes": village_codes, "town_codes": town_codes}
    return output_gdb, report


def add_ydyh_field(output_gdb, mapping):
    """
    给 DLTB_村庄图斑 加 YDYH 字段（按 DLBM 映射用地用海中文名）。
    """
    dltb_lyr = os.path.join(output_gdb, "DLTB_村庄图斑")
    if not arcpy.Exists(dltb_lyr):
        log("  [跳过] DLTB_村庄图斑 不存在，跳过 YDYH 赋值")
        return
    # 字段已存在则不重复加
    exist = {f.name for f in arcpy.ListFields(dltb_lyr)}
    if "YDYH" not in exist:
        arcpy.management.AddField(dltb_lyr, "YDYH", "TEXT", field_length=50)
    hit, miss = 0, 0
    miss_samples = []
    with arcpy.da.UpdateCursor(dltb_lyr, ["DLBM", "YDYH"]) as cur:
        for row in cur:
            dlbm = row[0]
            ydyh = resolve_ydyh(dlbm, mapping)
            row[1] = ydyh if ydyh else ""
            cur.updateRow(row)
            if ydyh:
                hit += 1
            else:
                miss += 1
                if len(miss_samples) < 10 and dlbm:
                    miss_samples.append(str(dlbm))
    log(f"  -> YDYH 字段: 命中 {hit}, 未映射 {miss}")
    if miss_samples:
        log(f"     未映射 DLBM 样本: {miss_samples}")


def calc_area_statistics(output_gdb, output_folder, mapping_csv):
    """面积统计：调 area_stats 产出 3 个 CSV（详情/一级类/四大类）。

    保持返回"主表"csv_path 供 package_output 打包（详情表作为主表）。
    """
    dltb_lyr = os.path.join(output_gdb, "DLTB_村庄图斑")
    if not arcpy.Exists(dltb_lyr):
        log("  [跳过] DLTB_村庄图斑 不存在，跳过面积统计")
        return None
    import area_stats
    paths = area_stats.run(dltb_lyr, mapping_csv, output_folder)
    # 兼容旧打包逻辑：返回详情表路径作为主 csv
    log(f"  -> 产出 {len(paths)} 个统计 CSV，主表: {paths[0]}")
    return paths[0]


# =========================================================
# 加载到活动地图 + 渲染（模板复制 / stylx / 默认 三分流）
# =========================================================
def _get_active_map():
    try:
        aprx = arcpy.mp.ArcGISProject("CURRENT")
    except Exception:  # noqa: BLE001
        return None, None
    m = aprx.activeMap
    return aprx, m


def _open_template_map(muban_aprx_path):
    """
    打开模板 aprx，返回主底图 map 对象（不修改磁盘模板）。
    ArcGISProject(磁盘路径) 只在内存解析 aprx，不启动 Pro 实例。
    返回 (map_obj, None) 或 (None, 错误信息)。
    """
    try:
        muban_aprx = arcpy.mp.ArcGISProject(muban_aprx_path)
    except Exception as e:  # noqa: BLE001
        return None, f"打开模板 aprx 失败: {e}"
    # 按名称找，找不到取图层数最多的 map
    maps = muban_aprx.listMaps()
    target = None
    for mm in maps:
        if mm.name == TEMPLATE_MAP_NAME:
            target = mm
            break
    if target is None and maps:
        target = max(maps, key=lambda mm: len(mm.listLayers()))
    if target is None:
        return None, "模板 aprx 中未找到任何 map"
    return target, None


def _copy_layer_from_template(tpl_map, layer_name, active_map, new_gdb_path):
    """
    从模板 map 复制一个图层到活动地图，并改数据源指向新 GDB。
    保留模板的渲染器/透明度/标注。

    数据源替换不依赖任何硬编码占位路径：读取图层当前 connectionProperties
    的 database，直接替换为新 GDB（dataset 名与图层名一致，无需改）。

    参数:
        tpl_map: 模板 map 对象
        layer_name: 图层名（与输出 GDB 的 dataset 名一致）
        active_map: 当前工程活动地图
        new_gdb_path: 新生成的 output_gdb.gdb 路径

    返回:
        (True, 状态文案) 或 (False, 错误文案)
    """
    src_lyrs = tpl_map.listLayers(layer_name)
    if not src_lyrs:
        return False, "模板中无此图层"
    src_lyr = src_lyrs[0]

    # 读当前数据源 database，替换为新 GDB（通用，不依赖固定占位路径）
    # validate=False：模板里记录的源路径通常不存在于用户机器，强制替换不预检
    try:
        cp = src_lyr.connectionProperties
        old_db = cp.get("connection_info", {}).get("database", "")
        if old_db and old_db != new_gdb_path:
            src_lyr.updateConnectionProperties(
                {"connection_info": {"database": old_db}},
                {"connection_info": {"database": new_gdb_path}},
                validate=False,
            )
    except Exception as e:  # noqa: BLE001
        return False, f"改数据源失败: {e}"

    # 复制到活动地图（保留渲染器/透明度/标注）
    active_map.addLayer(src_lyr, "TOP")
    return True, "模板复制+改数据源"


def _reorder_layers(active_map):
    """把已加载的图层重排为期望的 TOC 顺序（顶->底），并把 HIDDEN_LAYERS 放底部并关可见。

    ArcGIS Pro Map.moveLayer(reference_layer, move_layer, {insert_position}):
        以 reference_layer 为锚点，把 move_layer 移到其前/后。
        insert_position 仅接受 "BEFORE"（更靠顶）/ "AFTER"（更靠底），无 "BOTTOM"。
    策略：
        1) TOC_ORDER[0] 移到当前地图最顶（BEFORE 当前最顶图层）
        2) 后续每个依次 move 到上一个的 AFTER，形成顶->底链
        3) HIDDEN_LAYERS 续接到链尾（最底）并关可见性
    """
    lyrs = active_map.listLayers()
    if not lyrs:
        return False, "活动地图无图层"

    # 名 -> Layer 映射（对象引用在 moveLayer 期间不变）
    name_to_lyr = {lyr.name: lyr for lyr in lyrs}

    # 收集本次实际加载、需排序的主图层（按 TOC_ORDER）
    ordered = []
    for name in TOC_ORDER:
        lyr = name_to_lyr.get(name)
        if lyr is not None:
            ordered.append((name, lyr))
    if not ordered:
        return False, "无待排序图层"

    placed = []
    # 1) 第一个移到地图最顶
    top_lyr = lyrs[0]  # listLayers 返回顶->底，[0] 为最顶
    first_name, first_lyr = ordered[0]
    if first_lyr is not top_lyr:
        active_map.moveLayer(top_lyr, first_lyr, "BEFORE")
    placed.append(first_name)
    anchor = first_lyr

    # 2) 后续依次移到锚点 AFTER（更靠底）
    for name, lyr in ordered[1:]:
        active_map.moveLayer(anchor, lyr, "AFTER")
        anchor = lyr
        placed.append(name)

    # 3) HIDDEN_LAYERS 续接到链尾并关可见
    hidden_placed = []
    for name in HIDDEN_LAYERS:
        lyr = name_to_lyr.get(name)
        if lyr is None:
            continue
        active_map.moveLayer(anchor, lyr, "AFTER")
        anchor = lyr
        try:
            lyr.visible = False
        except Exception:  # noqa: BLE001
            pass
        hidden_placed.append(name)

    return True, {"order": placed, "hidden": hidden_placed}


def load_and_render(output_gdb, stylx_path, muban_aprx_path):
    """
    把 11 个图层加载到活动地图并渲染。三分流：
      - TEMPLATE_LAYERS: 从 muban.aprx「地图」map 复制图层 + 改数据源
      - DLTB_村庄图斑 : addDataFromPath + stylx 按 YDYH 渲染
      - DEFAULT_LAYERS: addDataFromPath 默认符号
    无活动地图则跳过并提示。
    """
    aprx, m = _get_active_map()
    if m is None:
        log("\n[渲染] 未检测到活动地图（非 Pro 活动工程上下文或未打开工程）。")
        log("       数据已生成。请在 Pro 中打开工程后重跑，或手动加载 output_gdb.gdb。")
        return False, {"reason": "no_active_map"}

    render_report = []

    # ---- 1) 模板复制类图层 ----
    log("\n[渲染-模板] 打开 muban.aprx ...")
    tpl_map, err = _open_template_map(muban_aprx_path)
    if tpl_map is None:
        log(f"  [警告] {err}，模板类图层改用默认加载")
    else:
        log(f"  模板 map: {tpl_map.name} ({len(tpl_map.listLayers())} 图层)")
    for layer_name in TEMPLATE_LAYERS:
        fc_path = os.path.join(output_gdb, layer_name)
        if not arcpy.Exists(fc_path):
            log(f"  [跳过] {layer_name}: 输出中不存在")
            continue
        if tpl_map is not None:
            ok, status = _copy_layer_from_template(
                tpl_map, layer_name, m, output_gdb
            )
        else:
            ok, status = False, "缺模板"
        if not ok:
            # 缺模板或模板复制失败时均回退默认加载，不遗漏图层
            try:
                sh.add_layer_to_map(fc_path, layer_name=layer_name, position="top")
                status = "缺模板回退默认" if tpl_map is None else "模板失败回退默认"
            except Exception as e:  # noqa: BLE001
                status = f"加载失败: {e}"
        render_report.append((layer_name, status))

    # ---- 2) DLTB stylx 渲染 ----
    log("\n[渲染-stylx] DLTB_村庄图斑 ...")
    dltb_fc = os.path.join(output_gdb, DLTB_LAYER)
    if arcpy.Exists(dltb_fc):
        try:
            lyr = sh.add_layer_to_map(dltb_fc, layer_name=DLTB_LAYER, position="top")
            if lyr is not None:
                if not stylx_path or not os.path.isfile(stylx_path):
                    log(f"  [警告] stylx 不存在({stylx_path})，保留默认符号并跳过 stylx 渲染")
                    render_report.append((DLTB_LAYER, "默认符号(缺 stylx 跳过渲染)"))
                else:
                    # 先收集图层实际出现的 YDYH 候选名，按需从 .stylx 加载符号
                    value_map = {}
                    ydyh_vals = set()
                    with arcpy.da.SearchCursor(dltb_fc, ["YDYH"]) as cur:
                        for row in cur:
                            if row[0]:
                                ydyh_vals.add(str(row[0]).strip())
                    wanted = set()
                    for v in ydyh_vals:
                        cands = split_ydyh_names(v) or [v]
                        value_map[v] = cands
                        wanted.update(cands)
                    poly_symbols = sh.load_stylx_symbols(
                        stylx_path, "Polygon Symbol", wanted_names=wanted or None
                    )
                    r = sh.apply_unique_value_from_stylx(lyr, "YDYH", poly_symbols, value_map)
                    render_report.append(
                        (DLTB_LAYER, f"stylx 唯一值 {r['matched']}/{r['total']}", r.get("unmatched"))
                    )
            else:
                render_report.append((DLTB_LAYER, "加载失败"))
        except Exception as e:  # noqa: BLE001
            render_report.append((DLTB_LAYER, f"渲染失败: {e}"))
    else:
        render_report.append((DLTB_LAYER, "输出中不存在"))

    # ---- 3) 默认符号图层 ----
    log("\n[渲染-默认] 默认符号图层 ...")
    for layer_name in DEFAULT_LAYERS:
        fc_path = os.path.join(output_gdb, layer_name)
        if not arcpy.Exists(fc_path):
            render_report.append((layer_name, "输出中不存在"))
            continue
        try:
            lyr = sh.add_layer_to_map(fc_path, layer_name=layer_name, position="top")
            render_report.append((layer_name, "默认符号" if lyr else "加载失败"))
        except Exception as e:  # noqa: BLE001
            render_report.append((layer_name, f"加载失败: {e}"))

    log("\n[渲染] 各图层结果:")
    for item in render_report:
        name = item[0]
        status = item[1]
        extra = item[2] if len(item) > 2 else None
        extra_str = f" (未匹配候选: {extra})" if extra else ""
        log(f"  - {name}: {status}{extra_str}")

    # ---- 4) 图层重排（顶->底按 TOC_ORDER，HIDDEN_LAYERS 放底部并关可见）----
    log("\n[渲染-排序] 重排图层顺序 ...")
    ok, info = _reorder_layers(m)
    if ok:
        log(f"  顺序(顶->底): {' > '.join(info['order'])}")
        log(f"  关闭可见: {', '.join(info['hidden'])}")
    else:
        log(f"  [警告] 重排失败: {info}")

    return True, {"layers": render_report}


# =========================================================
# 打包
# =========================================================
def package_output(output_folder, output_gdb, csv_path, village_codes):
    """打包 output_gdb.gdb + 面积统计表.csv 为 ZIP。返回 zip 路径。"""
    if len(village_codes) == 1:
        village_str = village_codes[0]
    else:
        village_str = f"{len(village_codes)}个村庄"
    timestamp = _dt.now().strftime("%Y%m%d_%H%M%S")
    zip_name = f"{village_str}_规划底图_{timestamp}.zip"
    zip_path = os.path.join(output_folder, zip_name)

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        # output_gdb.gdb 目录（跳过 .lock 等运行时锁文件）
        gdb_name = os.path.basename(output_gdb)
        for root, _dirs, files in os.walk(output_gdb):
            for fn in files:
                if fn.endswith(".lock"):
                    continue
                full = os.path.join(root, fn)
                arc = os.path.join(gdb_name, os.path.relpath(full, output_gdb))
                zf.write(full, arc)
        # csv（打包所有 面积统计*.csv，向后兼容单 csv_path）
        if csv_path and os.path.exists(csv_path):
            zf.write(csv_path, os.path.basename(csv_path))
        for fn in os.listdir(output_folder):
            if fn.startswith("面积统计") and fn.endswith(".csv"):
                full = os.path.join(output_folder, fn)
                # csv_path 可能为 None（DLTB 缺失跳过统计），短路避免 abspath(None) 报错
                if not csv_path or os.path.abspath(full) != os.path.abspath(csv_path):
                    zf.write(full, fn)
    log(f"\n[打包] {zip_path}")
    return zip_path


# =========================================================
# 主入口
# =========================================================
def main():
    ap = argparse.ArgumentParser(description="村庄规划底图生成")
    ap.add_argument("--gdb", required=True, help="变更调查数据库 GDB 路径")
    ap.add_argument("--codes", nargs="+", required=True, help="12 位村庄编码（可多个）")
    ap.add_argument("--out", required=True, help="输出目录")
    ap.add_argument(
        "--skill-dir",
        default=None,
        help="skill 根目录（定位 assets/village_map/），默认自动向上回溯三级目录",
    )
    ap.add_argument(
        "--stylx",
        default=None,
        help="自定义 .stylx 样式库路径（默认使用 assets/village_map/ydyh.stylx；缺失时降级跳过 stylx 渲染）",
    )
    ap.add_argument(
        "--mask-buffer",
        default="10000 Meters",
        help="蒙版缓冲距离（默认 '10000 Meters'）",
    )
    ap.add_argument(
        "--river-where",
        default="DLBM = '1101'",
        help="周边河流筛选 SQL（默认 \"DLBM = '1101'\"）",
    )
    ap.add_argument(
        "--road-where",
        default="DLBM = '1003'",
        help="周边公路筛选 SQL（默认 \"DLBM = '1003'\"）",
    )
    args = ap.parse_args()

    skill_dir = args.skill_dir or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    assets_dir = os.path.join(skill_dir, "assets", "village_map")
    stylx_path = args.stylx or os.path.join(assets_dir, "ydyh.stylx")
    mapping_csv = os.path.join(assets_dir, "DLBM_用地用海映射表.csv")
    classify_csv = os.path.join(assets_dir, "DLBM_用地用海分类映射表.csv")
    muban_aprx_path = os.path.join(assets_dir, "muban", "muban.aprx")

    log("=" * 60)
    log("村庄规划底图生成 (arcpy + stylx 渲染)")
    log("=" * 60)
    log(f"输入 GDB: {args.gdb}")
    log(f"村庄编码: {args.codes}")
    log(f"输出目录: {args.out}")
    log(f"skill 目录: {skill_dir}")

    # 校验资源
    if not os.path.isfile(stylx_path):
        log(f"[警告] stylx 不存在: {stylx_path}（DLTB_村庄图斑 将回退默认符号加载，跳过 stylx 渲染）")
    if not os.path.exists(mapping_csv):
        log(f"[错误] 映射表不存在: {mapping_csv}")
        sys.exit(1)
    if not os.path.exists(classify_csv):
        log(f"[错误] 统计映射表不存在: {classify_csv}")
        sys.exit(1)
    if not os.path.exists(muban_aprx_path):
        log(f"[警告] 模板 aprx 不存在: {muban_aprx_path}（模板类图层将回退默认加载）")

    os.makedirs(args.out, exist_ok=True)

    # 1. 输入校验
    log("\n[1/6] 校验输入 GDB...")
    ok, info = validate_inputs(args.gdb)
    if not ok:
        log(f"[错误] {info}")
        sys.exit(1)
    layer_map = info  # {图层名: 路径}
    log(f"  必需图层与字段校验通过: {list(layer_map.keys())}")

    # 2. 数据处理
    log("\n[2/6] 数据处理（生成 11 图层）...")
    output_gdb, _report = process_data(
        args.gdb,
        args.out,
        args.codes,
        layer_map,
        mask_buffer=args.mask_buffer,
        river_where=args.river_where,
        road_where=args.road_where,
    )

    # 3. DLTB 建 YDYH 字段
    log("\n[3/6] 给 DLTB_村庄图斑 建 YDYH 字段...")
    mapping = load_mapping(mapping_csv)
    add_ydyh_field(output_gdb, mapping)

    # 4. 面积统计
    log("\n[4/6] 面积统计...")
    csv_path = calc_area_statistics(output_gdb, args.out, classify_csv)

    # 5. 加载 + 渲染
    log("\n[5/6] 加载到活动地图并渲染...")
    load_and_render(output_gdb, stylx_path, muban_aprx_path)

    # 6. 打包
    log("\n[6/6] 打包输出...")
    zip_path = package_output(args.out, output_gdb, csv_path, [str(c) for c in args.codes])

    log("\n" + "=" * 60)
    log("全部完成")
    log(f"  output_gdb.gdb: {output_gdb}")
    if csv_path:
        log(f"  面积统计表: {csv_path}")
    else:
        log("  面积统计表: 未生成（DLTB_村庄图斑 缺失，面积统计已跳过）")
    log(f"  ZIP: {zip_path}")
    log("=" * 60)


if __name__ == "__main__":
    main()
