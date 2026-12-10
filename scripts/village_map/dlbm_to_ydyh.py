# -*- coding: utf-8 -*-
"""
dlbm_to_ydyh.py
===============
国土三调地类编码 (DLBM) -> 用地用海分类 (YDYH, 中文名) 映射。

映射数据来源：assets/village_map/DLBM_用地用海映射表.csv（两列 DLBM,YDYH）。
运行时从 CSV 加载，便于用户直接改 CSV 调整映射，无需改代码。

匹配规则（DLBM 最长前缀优先）：
    DLTB.DLBM 形如 "0101"/"1003"，先查全码；查不到时按层级回退：
    4 位 -> 2 位大类。映射表里同时收录了 2 位大类（"01"->耕地）与
    3-4 位细码，最长前缀命中保证最细类优先。

注意：映射值可能带 "/" 表示一对多（如 "城镇住宅用地/城镇居住用地"），
      渲染时按斜杠拆分，逐个尝试在 stylx 中匹配。
"""

import csv
import os


def load_mapping(csv_path):
    """
    从 CSV 加载映射表，返回 dict {DLBM(字符串): YDYH(字符串)}。

    编码自动探测：先 utf-8-sig（Excel 导出的 UTF-8），失败回退 gbk
    （Windows 中文 Excel 默认保存编码）。

    参数:
        csv_path: 映射表 CSV 路径（表头 DLBM,YDYH）

    返回:
        dict
    """
    if not os.path.exists(csv_path):
        raise FileNotFoundError(f"映射表不存在: {csv_path}")

    # 读原始字节，按编码探测
    with open(csv_path, "rb") as f:
        raw = f.read()
    text = None
    for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError(f"无法解码映射表（尝试 utf-8/gbk 均失败）: {csv_path}")

    mapping = {}
    reader = csv.DictReader(text.splitlines())
    for row in reader:
        dlbm = (row.get("DLBM") or "").strip()
        ydyh = (row.get("YDYH") or "").strip()
        if dlbm and ydyh:
            mapping[dlbm] = ydyh
    return mapping


def resolve_ydyh(dlbm, mapping):
    """
    解析单个 DLBM 对应的 YDYH 名称。
    最长前缀优先：先精确匹配，再按 4 位 -> 2 位回退。

    参数:
        dlbm: 三调地类编码字符串（如 "0101"）
        mapping: load_mapping 返回的 dict

    返回:
        YDYH 名称字符串；无法匹配返回 None。
    """
    if not dlbm:
        return None
    dlbm = str(dlbm).strip()
    # 精确匹配
    if dlbm in mapping:
        return mapping[dlbm]
    # 最长前缀回退（4位->2位）
    for n in (4, 3, 2):
        if len(dlbm) >= n:
            prefix = dlbm[:n]
            if prefix in mapping:
                return mapping[prefix]
    return None


def split_ydyh_names(ydyh_value):
    """
    将 YDYH 值按 "/" 拆分为候选名称列表（一对多场景）。

    参数:
        ydyh_value: 映射值，如 "城镇住宅用地/城镇居住用地"

    返回:
        list[str]，如 ["城镇住宅用地", "城镇居住用地"]；
        输入 None 返回空列表。
    """
    if not ydyh_value:
        return []
    return [p.strip() for p in str(ydyh_value).split("/") if p.strip()]
