# -*- coding: utf-8 -*-
"""
test_classify.py —— huitui backward.py 的 classify_dlbm + DLBM_DICT 永久回归测试。

守护业务核心数据 DLBM_DICT（4 大类地类编码）+ classify_dlbm 分类逻辑。
历史教训：0404 编码曾被误删，仅靠临时脚本发现；此测试提供永久保护——
一旦 DLBM_DICT 与期望不符、或某编码被漏掉/串类，测试立即失败。

运行方式（需 arcpy 环境，因 backward.py 在模块顶层 import arcpy）：
    <arcgispro-py3>/python.exe scripts/huitui/test_classify.py

纯 assert + print，不依赖 pytest，可作为普通脚本直接运行。
"""
import io
import os
import sys

# 控制台 UTF-8 输出（Windows 默认 GBK 会乱码）
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
else:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

# 把本脚本所在目录加入 sys.path，以便 import backward
SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import backward  # noqa: E402  顶层 import arcpy，故必须在 arcpy 环境运行
from backward import classify_dlbm, DLBM_DICT  # noqa: E402


# =========================================
# 期望的地类编码集合（必须与 backward.py 的 DLBM_DICT 完全一致）
# 其他农用地必须含 "0404" —— 这是核心回归守护点
# =========================================
EXPECTED = {
    "耕地": {"0101", "0102", "0103", "011", "012", "013"},
    "其他农用地": {"0201", "0201K", "0202", "0202K", "0203", "0203K", "0204", "0204K",
        "0301", "0301K", "0302", "0302K", "0303", "0304", "0305", "0306",
        "0307", "0307K", "0401", "0402", "0403", "0403K", "0404", "1006",
        "1103", "1104", "1104A", "1104K", "1107", "1107A", "1203",
        "021", "022", "023", "031", "032", "033", "041", "042", "043", "104", "113", "114", "117",
        "123"},
    "建设用地": {"0501", "0502", "0503", "0504", "0505", "0506", "0507", "0508", "05H1",
        "0601", "0602", "0603", "0604", "0701", "0702", "0801", "0802", "0803",
        "0804", "0805", "0806", "0807", "0808", "0809", "0810", "0810A", "08H1",
        "08H2", "08H2A", "09", "0901", "0902", "0903", "0904", "0905", "0906",
        "1001", "1002", "1003", "1004", "1005", "1007", "1008", "1009", "1109", "1201", "1202", "1202K",
        "051", "052", "053", "054", "061", "062", "063", "071", "072", "081", "082", "083", "084",
        "085", "086", "087", "088", "091", "092", "093", "094", "095", "101", "102", "103", "105",
        "106", "107", "118", "121", "122", "201", "202", "203", "204", "205"},
    "未利用地": {"1101", "1102", "1105", "1106", "1108", "1110", "1204", "1205", "1206", "1207", "1208",
        "111", "112", "115", "116", "119", "124", "125", "126", "127"},
}


def test_dict_integrity():
    """逐类别校验 DLBM_DICT 与 EXPECTED 完全一致，报告缺漏/多余。"""
    print("[test_dict_integrity] 校验 4 大类编码集合完整性...")

    assert set(DLBM_DICT.keys()) == set(EXPECTED.keys()), (
        f"类别名集合不一致：DLBM_DICT={set(DLBM_DICT.keys())}，"
        f"EXPECTED={set(EXPECTED.keys())}"
    )

    for cat in EXPECTED:
        actual = set(DLBM_DICT[cat])
        expected = set(EXPECTED[cat])
        missing = expected - actual
        extra = actual - expected
        assert not missing, (
            f"[{cat}] 缺少编码：{sorted(missing)}（共 {len(missing)} 个）"
        )
        assert not extra, (
            f"[{cat}] 多出编码：{sorted(extra)}（共 {len(extra)} 个）"
        )
        print(f"  [{cat}] OK：{len(actual)} 个编码完全一致")

    # 显式回归守护：0404 必须在其他农用地
    assert "0404" in DLBM_DICT["其他农用地"], (
        "回归守护失败：'0404' 不在「其他农用地」中！"
        "（历史教训：0404 曾被误删，导致其他农用地漏分类）"
    )
    print("  回归守护：'0404' ∈ 其他农用地  OK")


def test_mutual_exclusivity():
    """各类别编码两两不重叠（保证 classify_dlbm 分类无歧义）。"""
    print("[test_mutual_exclusivity] 校验各类别编码互斥（无重叠）...")

    cats = list(DLBM_DICT.keys())
    all_codes = set()
    sum_of_lens = 0
    for cat in cats:
        codes = set(DLBM_DICT[cat])
        sum_of_lens += len(codes)
        all_codes |= codes

    assert len(all_codes) == sum_of_lens, (
        f"各类别编码存在重叠：并集 {len(all_codes)} 个，"
        f"各类别编码数之和 {sum_of_lens} 个，"
        f"重叠编码 = {sorted([c for c in all_codes if sum(1 for cat in cats if c in DLBM_DICT[cat]) > 1])}"
    )
    print(f"  OK：4 大类共 {len(all_codes)} 个编码，无任何重叠，classify_dlbm 分类无歧义")


def test_classify_representative():
    """每个类别取代表性编码，断言 classify_dlbm 归类正确。含 0404 / 设施农用地回归点。"""
    print("[test_classify_representative] 校验各类别代表性编码分类...")

    # 每类 2 个代表性编码（必须含回归守护点 0404 + 设施农用地）
    cases = {
        "耕地": ["0101", "013"],
        "其他农用地": ["0404", "0201K"],   # 0404 = 回归守护；0201K = 含后缀
        "建设用地": ["203", "05H1", "122", "1202"],  # 122/1202 = 设施农用地按建设用地回退
        "未利用地": ["1101", "127"],
    }

    for cat, codes in cases.items():
        for code in codes:
            got = classify_dlbm(code)
            assert got == cat, (
                f"classify_dlbm({code!r}) 期望 {cat!r}，实际 {got!r}"
            )
            print(f"  classify_dlbm({code!r}) -> {got!r}  OK")

    # 重点回归守护：0404 必须归到其他农用地
    assert classify_dlbm("0404") == "其他农用地", (
        "回归守护失败：classify_dlbm('0404') 未归到「其他农用地」"
    )
    print("  回归守护：classify_dlbm('0404') -> '其他农用地'  OK")

    # 回归守护：设施农用地 122/1202/1202K 必须归到建设用地（按建设用地回退），
    # 历史教训：原归在其他农用地，业务要求改为按建设用地回退，故此守护防止改回。
    # 1202K = 可调整设施农用地（K=可调整后缀，与 1202 同地类两形态），成对归建设。
    assert classify_dlbm("122") == "建设用地", (
        "回归守护失败：classify_dlbm('122')（设施农用地）未归到「建设用地」"
    )
    assert classify_dlbm("1202") == "建设用地", (
        "回归守护失败：classify_dlbm('1202')（设施农用地）未归到「建设用地」"
    )
    assert classify_dlbm("1202K") == "建设用地", (
        "回归守护失败：classify_dlbm('1202K')（可调整设施农用地）未归到「建设用地」"
    )
    print("  回归守护：classify_dlbm('122')/'1202'/'1202K'（设施农用地）-> '建设用地'  OK")

    # 回归守护：水库水面二调(113)/三调(1103)必须一致归到其他农用地，
    # 历史教训：113 曾误归建设用地（与三调 1103 不一致），已按权威对照表修正，此守护防止改回。
    assert classify_dlbm("113") == "其他农用地", (
        "回归守护失败：classify_dlbm('113')（二调水库水面）未归到「其他农用地」"
    )
    assert classify_dlbm("1103") == "其他农用地", (
        "回归守护失败：classify_dlbm('1103')（三调水库水面）未归到「其他农用地」"
    )
    print("  回归守护：classify_dlbm('113')/'1103'（水库水面 二调/三调一致）-> '其他农用地'  OK")


def test_classify_edges():
    """边界情况：None/空串 -> None；空白填充仍可分类；未知码 -> 未分类。"""
    print("[test_classify_edges] 校验边界情况...")

    # None -> None
    got = classify_dlbm(None)
    assert got is None, f"classify_dlbm(None) 期望 None，实际 {got!r}"
    print("  classify_dlbm(None) -> None  OK")

    # 空串 -> None
    got = classify_dlbm("")
    assert got is None, f"classify_dlbm('') 期望 None，实际 {got!r}"
    print("  classify_dlbm('') -> None  OK")

    # 空白填充的合法码 -> 仍可分类（.strip() 行为）
    got = classify_dlbm("  0101  ")
    assert got == "耕地", (
        f"classify_dlbm('  0101  ') 期望 '耕地'（应 strip 后分类），实际 {got!r}"
    )
    print("  classify_dlbm('  0101  ') -> '耕地'（strip 生效）  OK")

    # 未知码 -> 未分类
    got = classify_dlbm("9999")
    assert got == "未分类", (
        f"classify_dlbm('9999') 期望 '未分类'，实际 {got!r}"
    )
    print("  classify_dlbm('9999') -> '未分类'  OK")


TESTS = [
    test_dict_integrity,
    test_mutual_exclusivity,
    test_classify_representative,
    test_classify_edges,
]


def main():
    print("=" * 60)
    print("huitui backward.py 回归测试（classify_dlbm + DLBM_DICT）")
    print("=" * 60)
    failures = 0
    for test in TESTS:
        print()
        try:
            test()
        except AssertionError as e:
            failures += 1
            print(f"  >>> FAIL: {test.__name__}: {e}")
        except Exception as e:  # 其它异常也算失败
            failures += 1
            print(f"  >>> ERROR: {test.__name__} 抛出异常: {type(e).__name__}: {e}")

    print()
    print("=" * 60)
    total = len(TESTS)
    passed = total - failures
    if failures == 0:
        print(f"ALL PASS（{passed}/{total} 项测试全部通过）")
        return 0
    else:
        print(f"FAILED：通过 {passed}/{total}，失败 {failures} 项")
        return 1


if __name__ == "__main__":
    sys.exit(main())
