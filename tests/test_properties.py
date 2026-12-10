# -*- coding: utf-8 -*-
"""Deterministic property-based regression tests for 国土规划工具箱 (guotu-gis).

Uses Python 3 standard library only (no ArcPy / openpyxl / pandas / third-party deps).
Run with:
    PYTHONPYCACHEPREFIX=%TEMP%\\pycache_prop py -3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import contextlib
import csv
import importlib.util
import io
import json
import math
import os
import random
import re
import runpy
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

SEED = 20261210
SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / "scripts"


def _make_arcpy_stub() -> types.ModuleType:
    """Create a minimal stdlib-only arcpy module stub."""
    arcpy_mod = types.ModuleType("arcpy")
    arcpy_mod.mp = types.SimpleNamespace()
    arcpy_mod.da = types.SimpleNamespace()
    arcpy_mod.management = types.SimpleNamespace()
    arcpy_mod.analysis = types.SimpleNamespace()
    arcpy_mod.conversion = types.SimpleNamespace()
    arcpy_mod.cim = types.SimpleNamespace()
    arcpy_mod.env = types.SimpleNamespace(workspace="", scratchGDB="", overwriteOutput=True)
    arcpy_mod.ExecuteError = type("ExecuteError", (RuntimeError,), {})
    return arcpy_mod


def _make_openpyxl_stub() -> dict[str, types.ModuleType]:
    opxl = types.ModuleType("openpyxl")
    opxl.Workbook = object
    styles = types.ModuleType("openpyxl.styles")
    styles.Alignment = object
    styles.Font = object
    opxl.styles = styles
    return {"openpyxl": opxl, "openpyxl.styles": styles}


class _IterGeom:
    """Iterable geometry stub (special __iter__ must live on the class, not SimpleNamespace)."""

    def __init__(self, parts, **attrs):
        self._parts = parts
        self.partCount = len(parts)
        for k, v in attrs.items():
            setattr(self, k, v)

    def __iter__(self):
        return iter(self._parts)


def _make_pandas_stub() -> types.ModuleType:
    pd = types.ModuleType("pandas")

    def _isna(val):
        if val is None:
            return True
        if isinstance(val, float) and math.isnan(val):
            return True
        return False

    pd.isna = _isna
    return pd


def _load_module(name: str, path: Path, extra_sys_modules: dict[str, object] | None = None):
    spec = importlib.util.spec_from_file_location(name, str(path))
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load module {name} from {path}")
    mod = importlib.util.module_from_spec(spec)
    with mock.patch.dict(sys.modules, extra_sys_modules or {}):
        spec.loader.exec_module(mod)
    return mod


def _rand_unicode_relpath(rng: random.Random) -> str:
    pool = ["样式库", "村规 符号", "missing dir", "test_stylx", "图斑-边界"]
    return os.path.join(*[rng.choice(pool) + f"_{rng.randint(100, 9999)}" for _ in range(rng.randint(1, 3))])


class TestSymbologyHelpersProperties(unittest.TestCase):
    """Property 1: symbology_helpers.py never creates 0-byte .stylx on missing path."""

    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module(
            "prop_symbology_helpers",
            SCRIPTS_DIR / "village_map" / "symbology_helpers.py",
            {"arcpy": _make_arcpy_stub()},
        )

    def test_fuzz_missing_stylx_raises_and_leaves_no_zero_byte_file(self):
        rng = random.Random(SEED + 101)
        with tempfile.TemporaryDirectory() as tmp:
            # Empty / None paths
            for bad in ("", None):
                with self.assertRaises(FileNotFoundError):
                    self.mod.load_stylx_symbols(bad)

            # Fuzz 30 random non-existent .stylx paths (flat & nested, Unicode & spaces)
            for i in range(30):
                if i % 2 == 0:
                    # Parent exists (where sqlite3.connect WOULD create a 0-byte file if unguarded!)
                    p = os.path.join(tmp, f"缺失 样式_{i}_{rng.randint(1000, 9999)}.stylx")
                else:
                    sub = os.path.join(tmp, _rand_unicode_relpath(rng))
                    os.makedirs(sub, exist_ok=True)
                    p = os.path.join(sub, f"missing_{i}.stylx")

                self.assertFalse(os.path.exists(p))
                with self.assertRaises(FileNotFoundError):
                    self.mod.load_stylx_symbols(p)
                self.assertFalse(
                    os.path.exists(p),
                    f"sqlite3 side-effect left behind a file at {p}!",
                )


class TestStatutoryMuConversionProperties(unittest.TestCase):
    """Property 2: Statutory 亩 conversion exactness across all 5 modules."""

    @classmethod
    def setUpClass(cls):
        stubs = {"arcpy": _make_arcpy_stub()}
        stubs.update(_make_openpyxl_stub())
        cls.backward = _load_module("prop_mu_backward", SCRIPTS_DIR / "huitui" / "backward.py", stubs)
        cls.jzd = _load_module("prop_mu_jzd", SCRIPTS_DIR / "jiezhidian" / "export_boundary_points.py", stubs)
        cls.occ = _load_module("prop_mu_occ", SCRIPTS_DIR / "occupancy" / "occupancy_unit_factors.py", stubs)
        cls.sd = _load_module("prop_mu_sd", SCRIPTS_DIR / "sandiao" / "summary_statistics.py", stubs)
        cls.ydyh = _load_module("prop_mu_ydyh", SCRIPTS_DIR / "ydyh" / "summary_ydyh.py", stubs)

    def test_fuzz_100_positive_areas_exact_statutory_mu_across_5_modules(self):
        rng = random.Random(SEED + 201)
        # Edge areas + 100 log-uniform positive areas spanning [1e-2 .. 1e10]
        areas = [1e-2, 1.0, 2000.0 / 3.0, 666.67, 10000.0, 1e6, 1e10] + [
            10.0 ** rng.uniform(-2.0, 10.0) for _ in range(100)
        ]

        div_backward = self.backward.MU_DIVISOR
        div_jzd = self.jzd.get_divisor("亩")
        div_occ = self.occ.get_divisor("亩")
        div_sd = self.sd.UNIT_FACTOR["亩"]
        div_ydyh = self.ydyh.UNIT_FACTOR["亩"]

        expected_div = 2000.0 / 3.0
        for name, d in (
            ("huitui/backward", div_backward),
            ("jiezhidian/export_boundary_points", div_jzd),
            ("occupancy/occupancy_unit_factors", div_occ),
            ("sandiao/summary_statistics", div_sd),
            ("ydyh/summary_ydyh", div_ydyh),
        ):
            self.assertAlmostEqual(d, expected_div, delta=1e-12, msg=f"{name} divisor drift: {d}")
            self.assertNotAlmostEqual(d, 666.67, places=3, msg=f"{name} still uses 666.67!")

        for area in areas:
            expected_mu = area * 15.0 / 10000.0
            vals = [
                area / div_backward,
                area / div_jzd,
                self.occ.convert_area(area, "亩"),
                area / div_sd,
                area / div_ydyh,
            ]
            # All 5 modules must agree pairwise to 1e-9 (exact equality on same divisor)
            for v in vals[1:]:
                self.assertLessEqual(abs(v - vals[0]), 1e-9)
            # And agree with exact area * 15 / 10000 (within float64 ULP / 1e-9 rel & abs)
            for v in vals:
                self.assertTrue(
                    math.isclose(v, expected_mu, rel_tol=1e-12, abs_tol=1e-9),
                    f"area={area}: got {v}, expected {expected_mu}",
                )

        # Explicit 1 ha = 15 亩 check (666.67 would drift by 7.5e-5)
        self.assertLess(abs(self.occ.convert_area(10000.0, "亩") - 15.0), 1e-9)

        # Verify source files have zero 666.67 hardcode
        for rel in (
            "huitui/backward.py",
            "jiezhidian/export_boundary_points.py",
            "occupancy/occupancy_unit_factors.py",
            "sandiao/summary_statistics.py",
            "ydyh/summary_ydyh.py",
        ):
            src = (SCRIPTS_DIR / rel).read_text(encoding="utf-8")
            self.assertNotIn("666.67", src, f"{rel} still contains 666.67")


class TestCheckGeometryAllProperties(unittest.TestCase):
    """Property 3: check_geometry_all.py skipped-check aggregation invariant (T6 regression)."""

    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module(
            "prop_check_geometry_all",
            SCRIPTS_DIR / "geometry" / "check_geometry_all.py",
            {"arcpy": _make_arcpy_stub()},
        )

    def test_fuzz_skipped_empty_and_oid_dicts_aggregation(self):
        rng = random.Random(SEED + 301)

        threshold_checks = [
            ("acute_angle", "--acute-angle", "10", "check_acute_angle"),
            ("short_segment", "--short-len", "0.5", "check_short_segment"),
            ("narrow_polygon", "--narrow-index", "0.3", "check_narrow_polygon"),
            ("hole", "--hole-area", "100", "check_hole"),
            ("overlap_point", "--overlap-digit", "3", "check_overlap_point"),
            ("mini_area", "--mini-area", "50", "check_mini_area"),
        ]

        fake_sr = types.SimpleNamespace(type="Projected", name="CGCS2000_3_Degree_GK_Zone_38")
        fake_desc = types.SimpleNamespace(shapeType="Polygon", spatialReference=fake_sr)
        fake_arcpy = _make_arcpy_stub()
        fake_arcpy.Exists = lambda _p: True
        fake_arcpy.Describe = lambda _p: fake_desc

        with tempfile.TemporaryDirectory() as tmp:
            for trial in range(40):
                out_dir = os.path.join(tmp, f"trial_{trial}")
                argv = ["check_geometry_all.py", "--gdb", "fake.gdb", "--layer", "Parcels", "--out", out_dir]

                expected_oids: set[int] = set()
                expected_skipped: set[str] = set()
                expected_counts: dict[str, int] = {}
                patches: dict[str, object] = {}

                def _rand_oid_dict():
                    mode = rng.choice(["empty", "populated"])
                    if mode == "empty":
                        return {}
                    n_oids = rng.randint(1, 8)
                    return {
                        rng.randint(1, 20): [f"defect_{k}" for k in range(rng.randint(1, 3))]
                        for _ in range(n_oids)
                        for k in (0,)
                    }

                # Toggle GP check
                skip_gp = rng.random() < 0.35
                if skip_gp:
                    argv.append("--skip-gp")
                else:
                    gp_res = _rand_oid_dict()
                    expected_oids.update(gp_res.keys())
                    expected_counts["gp_geometry"] = len(gp_res)
                    patches["check_gp_geometry"] = lambda *_a, _r=gp_res: _r

                # Always-run multipart check
                mp_res = _rand_oid_dict()
                expected_oids.update(mp_res.keys())
                expected_counts["multipart"] = len(mp_res)
                patches["check_multipart"] = lambda *_a, _r=mp_res: _r

                # Randomly skip or enable each of the 6 threshold checks
                for key, flag, val, fn_name in threshold_checks:
                    if rng.random() < 0.5:
                        # Skipped!
                        expected_skipped.add(key)
                    else:
                        argv.extend([flag, val])
                        res = _rand_oid_dict()
                        expected_oids.update(res.keys())
                        expected_counts[key] = len(res)
                        patches[fn_name] = lambda *_a, _r=res: _r

                out_buf = io.StringIO()
                with mock.patch.object(self.mod, "arcpy", fake_arcpy), \
                     mock.patch.multiple(self.mod, **patches), \
                     mock.patch.object(sys, "argv", argv), \
                     contextlib.redirect_stdout(out_buf):
                    self.mod.main()

                stdout = out_buf.getvalue()
                # Verify exact deduplicated defect count (skipped checks add 0, never 1!)
                m = re.search(r"总计有问题的要素:\s*(\d+)\s*个（去重后）", stdout)
                self.assertIsNotNone(m, f"Missing summary count in stdout:\n{stdout}")
                reported_total = int(m.group(1))
                self.assertEqual(
                    reported_total,
                    len(expected_oids),
                    f"Trial {trial}: skipped={expected_skipped}, expected={len(expected_oids)}, got={reported_total}",
                )

                # Verify JSON and TXT files written cleanly without TypeError
                json_files = list(Path(out_dir).glob("geometry_report_*.json"))
                txt_files = list(Path(out_dir).glob("geometry_report_*.txt"))
                self.assertEqual(len(json_files), 1)
                self.assertEqual(len(txt_files), 1)

                rep_data = json.loads(json_files[0].read_text(encoding="utf-8"))
                for sk in expected_skipped:
                    self.assertIn("skipped", rep_data["results"][sk])
                for ck, cnt in expected_counts.items():
                    self.assertNotIn("skipped", rep_data["results"][ck])
                    self.assertEqual(len(rep_data["results"][ck]), cnt)

                txt_content = txt_files[0].read_text(encoding="utf-8")
                for sk in expected_skipped:
                    self.assertIn(f"--- {sk} (跳过:", txt_content)


class TestCheckNarrowPartProperties(unittest.TestCase):
    """Property 4: check_narrow_part.py always exits non-zero without --min-width."""

    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module(
            "prop_check_narrow_part",
            SCRIPTS_DIR / "geometry" / "check_narrow_part.py",
            {"arcpy": _make_arcpy_stub()},
        )

    def test_fuzz_omitting_min_width_always_exits_nonzero(self):
        rng = random.Random(SEED + 401)
        for i in range(15):
            argv = [
                "check_narrow_part.py",
                "--gdb", f"D:/g_{i}.gdb",
                "--layer", f"layer_{rng.randint(1, 999)}",
                "--out", f"D:/out_{i}",
            ]
            if rng.random() < 0.5:
                argv.append("--force-fallback")
            if rng.random() < 0.5:
                argv.extend(["--fallback-index", f"{rng.uniform(0.05, 0.95):.2f}"])

            err_buf = io.StringIO()
            with mock.patch.object(sys, "argv", argv), contextlib.redirect_stderr(err_buf):
                with self.assertRaises(SystemExit) as cm:
                    self.mod.main()
            self.assertNotEqual(cm.exception.code, 0)
            self.assertIn("--min-width", err_buf.getvalue())

        # Non-positive --min-width must also exit non-zero cleanly
        for bad_w in ("0", "-0.5", "-100"):
            err_buf = io.StringIO()
            with mock.patch.object(
                sys,
                "argv",
                ["check_narrow_part.py", "--gdb", "g.gdb", "--layer", "L", "--out", "o", "--min-width", bad_w],
            ), contextlib.redirect_stderr(err_buf):
                with self.assertRaises(SystemExit) as cm:
                    self.mod.main()
            self.assertNotEqual(cm.exception.code, 0)


class TestFeatureclassToTxtProperties(unittest.TestCase):
    """Property 5: featureclass_to_txt.py zone extraction & zf geographic header."""

    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module(
            "prop_featureclass_to_txt",
            SCRIPTS_DIR / "baopi" / "featureclass_to_txt.py",
        )

    def test_fuzz_zone_prefixed_8digit_unprefixed_6digit_lonlat_and_zf_header(self):
        rng = random.Random(SEED + 501)

        # 1. Fuzz 100 8-digit zone-prefixed eastings across ALL CGCS2000 3-deg zones 25..45
        for i in range(100):
            zone = 25 + (i % 21) if i < 21 else rng.randint(25, 45)
            easting = zone * 1_000_000.0 + rng.uniform(100_000.0, 899_999.0)
            northing = rng.uniform(2_000_000.0, 5_500_000.0)
            rings = [[(easting, northing), (easting + 10.0, northing), (easting + 10.0, northing + 10.0)]]

            got_zone = self.mod.get_zone_no(rings, "yx", sr=None)
            self.assertEqual(got_zone, str(zone), f"easting={easting}: expected {zone}, got {got_zone!r}")

            meta = self.mod.build_header_meta("gd", sr=None, zone_override="", rings=rings, xy_order="yx", digit=3)
            self.assertEqual(meta["zone"], str(zone))
            self.assertEqual(meta["unit"], "米")

        # 2. Fuzz 50 unprefixed 6-digit eastings -> NEVER blindly slice 2-digit zone or return "38"
        for _ in range(50):
            x6 = rng.uniform(100_000.0, 999_999.0)
            y = rng.uniform(2_000_000.0, 5_500_000.0)
            rings = [[(x6, y), (x6 + 10.0, y), (x6, y + 10.0)]]
            self.assertEqual(self.mod.get_zone_no(rings, "yx", sr=None), "")

        # 3. Fuzz 50 geographic (lon, lat) coords -> NEVER blindly slice bogus zone or return "38"
        for _ in range(50):
            lon = rng.uniform(-180.0, 180.0)
            lat = rng.uniform(-90.0, 90.0)
            rings = [[(lon, lat), (lon + 0.01, lat), (lon, lat + 0.01)]]
            self.assertEqual(self.mod.get_zone_no(rings, "xy", sr=None), "")
            geo_sr = types.SimpleNamespace(type="Geographic", name="GCS_China_2000", factoryCode=4490)
            self.assertEqual(self.mod.get_zone_no(rings, "xy", sr=geo_sr), "")

        # 4. Projected CRS central meridian derivation (3-deg zones 25..45 & 6-deg zones 13..23)
        for z3 in range(25, 46):
            sr3 = types.SimpleNamespace(type="Projected", name="CGCS2000_3_Degree_GK", factoryCode=4513 + (z3 - 25), centralMeridian=z3 * 3.0)
            self.assertEqual(self.mod.get_zone_no([], "yx", sr=sr3), str(z3))
        for z6 in range(13, 24):
            sr6 = types.SimpleNamespace(type="Projected", name="CGCS2000_6_Degree_GK", factoryCode=4491 + (z6 - 13), centralMeridian=z6 * 6.0 - 3.0)
            self.assertEqual(self.mod.get_zone_no([], "yx", sr=sr6), str(z6))

        # 5. zf geographic format NEVER outputs Gauss-Kruger / meters header erroneously
        for sr in (None, types.SimpleNamespace(type="Geographic", name="GCS_China_2000", factoryCode=4490)):
            rings = [[(114.305, 30.592), (114.306, 30.592), (114.306, 30.593)]]
            meta = self.mod.build_header_meta("zf", sr=sr, zone_override="", rings=rings, xy_order="xy", digit=6)
            self.assertEqual(meta["proj"], "无")
            self.assertEqual(meta["unit"], "度")
            self.assertEqual(meta["band"], "")
            self.assertEqual(meta["zone"], "")
            rendered = self.mod.PROPERTY_DESC["zf"].format(today="2026/12/10", **meta)
            self.assertNotIn("高斯克吕格", rendered)
            self.assertNotIn("计量单位=米", rendered)
            self.assertIn("计量单位=度", rendered)
            self.assertIn("投影类型=无", rendered)


class TestHuituiBackwardProperties(unittest.TestCase):
    """Property 6: huitui/backward.py classification invariants, fallback_year fuzz, test_classify.py."""

    @classmethod
    def setUpClass(cls):
        cls.pd_stub = _make_pandas_stub()
        cls.arcpy_stub = _make_arcpy_stub()
        cls.mod = _load_module(
            "prop_huitui_backward",
            SCRIPTS_DIR / "huitui" / "backward.py",
            {"arcpy": cls.arcpy_stub, "pandas": cls.pd_stub},
        )

    def test_classification_invariants_and_test_classify_suite_pass(self):
        rng = random.Random(SEED + 601)

        # 1. Run ALL 4 official regression tests in scripts/huitui/test_classify.py
        class _ReconfigurableStringIO(io.StringIO):
            def reconfigure(self, **_kw):
                pass

        huitui_dir = str(SCRIPTS_DIR / "huitui")
        tc_stubs = {"arcpy": self.arcpy_stub}
        if "pandas" not in sys.modules:
            tc_stubs["pandas"] = self.pd_stub
        buf = _ReconfigurableStringIO()
        with mock.patch.dict(sys.modules, tc_stubs), contextlib.redirect_stdout(buf):
            sys.path.insert(0, huitui_dir)
            try:
                tc_mod = _load_module("prop_huitui_test_classify", SCRIPTS_DIR / "huitui" / "test_classify.py", tc_stubs)
                for fn in tc_mod.TESTS:
                    fn()
            finally:
                if huitui_dir in sys.path:
                    sys.path.remove(huitui_dir)
                sys.modules.pop("backward", None)

        # 2. Fuzz whitespace padding on known codes & unknown codes
        all_pairs = [(cat, code) for cat, codes in self.mod.DLBM_DICT.items() for code in codes]
        with mock.patch.dict(sys.modules, {"pandas": self.pd_stub}):
            for _ in range(60):
                cat, code = rng.choice(all_pairs)
                padded = (" " * rng.randint(0, 3)) + code + (" " * rng.randint(0, 3))
                self.assertEqual(self.mod.classify_dlbm(padded), cat)
            for _ in range(20):
                unknown = f"99{rng.randint(10, 99)}"
                self.assertEqual(self.mod.classify_dlbm(unknown), "未分类")
            self.assertIsNone(self.mod.classify_dlbm(None))
            self.assertIsNone(self.mod.classify_dlbm(""))
            self.assertIsNone(self.mod.classify_dlbm(float("nan")))

    def test_fuzz_custom_fallback_year_in_rules_and_cli_config(self):
        rng = random.Random(SEED + 602)

        # Fuzz 15 custom fallback_year values through apply_backward_rules AND _cli(--config)
        years_to_test = ["2005", "2008", "2009", "2010", "2015"] + [
            str(rng.randint(1995, 2020)) for _ in range(10)
        ]

        with tempfile.TemporaryDirectory() as tmp:
            for idx, fb_year in enumerate(years_to_test):
                hist_years = ["2023", "2021", fb_year] if fb_year not in ("2023", "2021") else ["2023", "2021", "2019"]
                # Ensure descending order & uniqueness
                hist_years = sorted(set(hist_years), key=int, reverse=True)

                # Build in-memory fake skeleton rows:
                # Row 0: construction land ('0501') across ALL years -> MUST fall back to fb_year
                # Row 1: cultivated land ('0101') in B -> stays B
                field_names = ["YB_DLBM", "YB_DLMC"]
                for y in hist_years:
                    field_names.extend([f"Y{y}_DLBM", f"Y{y}_DLMC"])
                field_names.extend(["DLBM_FINAL", "DLMC_FINAL", "FINAL_YEAR"])

                row0 = ["0501", "商服"]
                row1 = ["0101", "水田"]
                for y in hist_years:
                    # Distinct construction code for fb_year so we prove exact fb_year selection!
                    row0.extend(["0701" if y == fb_year else "0501", f"地类_{y}"])
                    row1.extend(["0101", f"水田_{y}"])
                row0.extend([None, None, None])
                row1.extend([None, None, None])
                rows_store = [row0, row1]

                class _FakeUpdateCursor:
                    def __init__(self, _lyr, flds):
                        self.fields = list(flds)
                        self._idx = [field_names.index(f) for f in self.fields]

                    def __enter__(self):
                        return self

                    def __exit__(self, *a):
                        return False

                    def __iter__(self):
                        for ri, raw in enumerate(rows_store):
                            self._cur_ri = ri
                            yield [raw[i] for i in self._idx]

                    def updateRow(self, updated):
                        for pos, orig_i in enumerate(self._idx):
                            rows_store[self._cur_ri][orig_i] = updated[pos]

                fake_arcpy = _make_arcpy_stub()
                fake_arcpy.ListFields = lambda _lyr: [types.SimpleNamespace(name=n) for n in field_names]
                fake_arcpy.da = types.SimpleNamespace(UpdateCursor=_FakeUpdateCursor)
                fake_arcpy.management = types.SimpleNamespace(AddField=lambda *a, **kw: None)

                out_buf = io.StringIO()
                with mock.patch.dict(sys.modules, {"arcpy": fake_arcpy, "pandas": self.pd_stub}), \
                     contextlib.redirect_stdout(out_buf):
                    self.mod.apply_backward_rules(
                        "fake_skeleton",
                        hist_years,
                        farm_plan="A",
                        fallback_year=fb_year,
                    )

                fi_dlbm = field_names.index("DLBM_FINAL")
                fi_dlmc = field_names.index("DLMC_FINAL")
                fi_year = field_names.index("FINAL_YEAR")

                self.assertEqual(rows_store[0][fi_year], fb_year)
                self.assertEqual(rows_store[0][fi_dlbm], "0701")
                self.assertEqual(rows_store[0][fi_dlmc], f"地类_{fb_year}")
                self.assertEqual(rows_store[1][fi_year], "B")
                self.assertEqual(rows_store[1][fi_dlbm], "0101")

                # Missing fb_year in history_years MUST raise ValueError
                with mock.patch.dict(sys.modules, {"arcpy": fake_arcpy, "pandas": self.pd_stub}):
                    with self.assertRaises(ValueError):
                        self.mod.apply_backward_rules(
                            "fake_skeleton",
                            [y for y in hist_years if y != fb_year],
                            farm_plan="A",
                            fallback_year=fb_year,
                        )

                # Verify --config JSON override passes custom fallback_year into main(cfg)
                cfg_file = Path(tmp) / f"cfg_{idx}.json"
                cfg_file.write_text(
                    json.dumps({"fallback_year": fb_year, "history_layers": [[fb_year, "L"]]}),
                    encoding="utf-8",
                )
                captured = {}

                def _spy_main(cfg, validate_first=True):
                    captured["cfg"] = cfg

                with mock.patch.object(self.mod, "main", _spy_main), \
                     mock.patch.object(sys, "argv", ["backward.py", "--config", str(cfg_file), "--skip-validate"]):
                    self.mod._cli()
                self.assertEqual(captured["cfg"]["fallback_year"], fb_year)
                self.assertEqual(captured["cfg"]["history_layers"], [(fb_year, "L")])


class TestAuditTopologyProperties(unittest.TestCase):
    """Property 7: audit_topology.py 8 threshold CLI overrides & no C:\\Temp hardcode."""

    def test_fuzz_8_threshold_cli_overrides_and_tempdir_logic(self):
        rng = random.Random(SEED + 701)
        script_path = SCRIPTS_DIR / "gdb_audit" / "audit_topology.py"
        src = script_path.read_text(encoding="utf-8")
        self.assertNotIn(r"C:\Temp", src)
        self.assertNotIn("C:/Temp", src)
        self.assertIn("tempfile.gettempdir()", src)

        expected_tmp_dir = os.path.normcase(os.path.abspath(tempfile.gettempdir()))

        for trial in range(15):
            vals = {
                "AREA_REL_TOL": round(rng.uniform(0.0001, 0.1), 6),
                "AREA_ABS_TOL": round(rng.uniform(0.01, 50.0), 4),
                "THREE_LINE_TOL": round(rng.uniform(0.01, 50.0), 4),
                "SLIVER_AREA": round(rng.uniform(1.0, 5000.0), 3),
                "SLIVER_TINY": round(rng.uniform(0.01, 100.0), 4),
                "SLIVER_RATIO": round(rng.uniform(0.01, 2.0), 4),
                "SHORT_LINE": round(rng.uniform(0.01, 10.0), 4),
                "REDLINE_AREA": round(rng.uniform(1000.0, 5_000_000.0), 2),
            }
            created_gdbs: list[tuple[str, str]] = []

            fake_arcpy = _make_arcpy_stub()
            fake_arcpy.Exists = lambda p: p == "mock_input.gdb"
            fake_arcpy.ListFeatureClasses = lambda: []
            fake_arcpy.management = types.SimpleNamespace(
                CreateFileGDB=lambda parent, name: created_gdbs.append((parent, name)),
                Delete=lambda _p: None,
            )

            argv = [
                "audit_topology.py",
                "--gdb", "mock_input.gdb",
                "--skip-slow",
                "--area-rel-tol", str(vals["AREA_REL_TOL"]),
                "--area-abs-tol", str(vals["AREA_ABS_TOL"]),
                "--three-line-tol", str(vals["THREE_LINE_TOL"]),
                "--sliver-area", str(vals["SLIVER_AREA"]),
                "--sliver-tiny", str(vals["SLIVER_TINY"]),
                "--sliver-ratio", str(vals["SLIVER_RATIO"]),
                "--short-line", str(vals["SHORT_LINE"]),
                "--redline-area", str(vals["REDLINE_AREA"]),
            ]

            out_buf = io.StringIO()
            with mock.patch.dict(sys.modules, {"arcpy": fake_arcpy}), \
                 mock.patch.object(sys, "argv", argv), \
                 contextlib.redirect_stdout(out_buf):
                ns = runpy.run_path(str(script_path), run_name="__main__")

            for k, expected in vals.items():
                self.assertAlmostEqual(ns[k], expected, places=6, msg=f"Trial {trial}: {k} mismatch")

            self.assertEqual(len(created_gdbs), 1)
            parent_dir, _gdb_name = created_gdbs[0]
            self.assertEqual(os.path.normcase(os.path.abspath(parent_dir)), expected_tmp_dir)
            self.assertNotIn("c:\\temp", os.path.normcase(parent_dir))


class TestBuildDictsAndPhTxtConvertProperties(unittest.TestCase):
    """Property 8: build_dicts.py & ph_txt_convert.py clean missing-input errors & parent auto-creation."""

    def test_build_dicts_clean_error_no_assertion_and_auto_parent_dir(self):
        mod = _load_module("prop_build_dicts", SCRIPTS_DIR / "gdb_audit" / "build_dicts.py")
        src = (SCRIPTS_DIR / "gdb_audit" / "build_dicts.py").read_text(encoding="utf-8")
        self.assertNotRegex(src, r"^\s*assert\b", "build_dicts.py must not use raw assert")

        with tempfile.TemporaryDirectory() as tmp:
            # 1. Normal run with deeply nested non-existent output parent dir -> auto-created & succeeds
            nested_out = os.path.join(tmp, "deep_a", "deep_b", "dicts.json")
            self.assertFalse(os.path.exists(os.path.dirname(nested_out)))
            out_buf = io.StringIO()
            with mock.patch.object(sys, "argv", ["build_dicts.py", nested_out]), \
                 contextlib.redirect_stdout(out_buf):
                mod.main()
            self.assertTrue(os.path.isfile(nested_out))
            data = json.loads(Path(nested_out).read_text(encoding="utf-8"))
            self.assertEqual(set(data.keys()), {"GHFQDM", "DLBM", "YDYHFL", "XZQDM"})

            # 2. Missing dict inputs -> fails cleanly with SystemExit(1) and [ERR], NEVER AssertionError
            fail_out = os.path.join(tmp, "missing_src_dir", "sub", "dicts.json")
            out_buf, err_buf = io.StringIO(), io.StringIO()
            with mock.patch.object(mod, "DLBM", {}), \
                 mock.patch.object(mod, "XZQDM", {}), \
                 mock.patch.object(sys, "argv", ["build_dicts.py", fail_out]), \
                 contextlib.redirect_stdout(out_buf), \
                 contextlib.redirect_stderr(err_buf):
                with self.assertRaises(SystemExit) as cm:
                    mod.main()
            self.assertEqual(cm.exception.code, 1)
            self.assertIn("[ERR]", err_buf.getvalue())
            self.assertNotIn("AssertionError", err_buf.getvalue())
            self.assertTrue(os.path.isdir(os.path.dirname(fail_out)))

    def test_ph_txt_convert_clean_missing_input_and_auto_parent_dir(self):
        mod = _load_module("prop_ph_txt_convert", SCRIPTS_DIR / "baopi" / "ph_txt_convert.py")

        with tempfile.TemporaryDirectory() as tmp:
            # 1. txt2shp with missing --txt -> clean exit 4, no raw FileNotFoundError/AssertionError
            err_buf = io.StringIO()
            with contextlib.redirect_stderr(err_buf):
                with self.assertRaises(SystemExit) as cm:
                    mod.txt2shp(os.path.join(tmp, "nonexistent.txt"), os.path.join(tmp, "out.shp"))
            self.assertEqual(cm.exception.code, 4)
            self.assertIn("[ERR]", err_buf.getvalue())

            # 2. shp2txt with missing --shp -> clean exit 4
            fake_arcpy_miss = _make_arcpy_stub()
            fake_arcpy_miss.Exists = lambda _p: False
            err_buf = io.StringIO()
            with mock.patch.dict(sys.modules, {"arcpy": fake_arcpy_miss}), contextlib.redirect_stderr(err_buf):
                with self.assertRaises(SystemExit) as cm:
                    mod.shp2txt(os.path.join(tmp, "missing.shp"), os.path.join(tmp, "out.txt"), "areaName", "areaAtt", 3)
            self.assertEqual(cm.exception.code, 4)
            self.assertIn("[ERR]", err_buf.getvalue())

            # 3. shp2txt auto-creates missing parent directory for output txt
            class _EmptyCursor:
                def __enter__(self):
                    return iter([])

                def __exit__(self, *a):
                    return False

            fake_arcpy_ok = _make_arcpy_stub()
            fake_arcpy_ok.Exists = lambda _p: True
            fake_arcpy_ok.ListFields = lambda _p: []
            fake_arcpy_ok.da = types.SimpleNamespace(
                SearchCursor=lambda *_a: _EmptyCursor(),
                InsertCursor=lambda *_a: _EmptyCursor(),
            )
            fake_arcpy_ok.SpatialReference = lambda wkid: types.SimpleNamespace(factoryCode=wkid)
            fake_arcpy_ok.CreateFeatureclass_management = lambda *a, **kw: None
            fake_arcpy_ok.AddField_management = lambda *a, **kw: None

            nested_txt = os.path.join(tmp, "out_a", "out_b", "result.txt")
            self.assertFalse(os.path.exists(os.path.dirname(nested_txt)))
            out_buf = io.StringIO()
            with mock.patch.dict(sys.modules, {"arcpy": fake_arcpy_ok}), contextlib.redirect_stdout(out_buf):
                mod.shp2txt("dummy.shp", nested_txt, "", "", 3)
            self.assertTrue(os.path.isfile(nested_txt))

            # 4. txt2shp auto-creates missing parent directory for output shp
            in_txt = Path(tmp) / "in.txt"
            in_txt.write_text("[地块坐标]\r\n", encoding="utf-8")
            nested_shp = os.path.join(tmp, "shp_a", "shp_b", "out.shp")
            self.assertFalse(os.path.exists(os.path.dirname(nested_shp)))
            out_buf, err_buf = io.StringIO(), io.StringIO()
            with mock.patch.dict(sys.modules, {"arcpy": fake_arcpy_ok}), \
                 contextlib.redirect_stdout(out_buf), \
                 contextlib.redirect_stderr(err_buf):
                mod.txt2shp(str(in_txt), nested_shp)
            self.assertTrue(os.path.isdir(os.path.dirname(nested_shp)))


class TestStatutoryBsmExemptRedline(unittest.TestCase):
    """Property 9: Statutory redline BSM_EXEMPT_BASES invariant."""

    def test_bsm_exempt_bases_invariant_in_audit_values_and_fix_common(self):
        required = {"CZKFBJ", "YJJBNT", "YJJBNTBHHX", "DLCZJSYD"}
        stub = {"arcpy": _make_arcpy_stub()}

        audit_values = _load_module("prop_audit_values", SCRIPTS_DIR / "gdb_audit" / "audit_values.py", stub)
        fix_common = _load_module("prop_fix_common", SCRIPTS_DIR / "gdb_audit" / "fix_common.py", stub)

        self.assertTrue(
            required.issubset(audit_values.BSM_EXEMPT_BASES),
            f"audit_values.BSM_EXEMPT_BASES missing statutory bases: {required - set(audit_values.BSM_EXEMPT_BASES)}",
        )
        self.assertTrue(
            required.issubset(fix_common.BSM_EXEMPT_BASES),
            f"fix_common.BSM_EXEMPT_BASES missing statutory bases: {required - set(fix_common.BSM_EXEMPT_BASES)}",
        )
        self.assertEqual(set(audit_values.BSM_EXEMPT_BASES), set(fix_common.BSM_EXEMPT_BASES))


class TestRound2BaopiAndJiezhidianProperties(unittest.TestCase):
    """Round-2 properties: CE-3/4/20 (baopi round-trip), CE-5 (ph_txt), CE-6/#23 (jzd), CE-25 (reorder)."""

    def _make_regular_polygon(self, cx, cy, r, n_verts, angle_offset=0.0, ccw=False):
        pts = []
        for i in range(n_verts):
            ang = angle_offset + (2.0 * math.pi * i / n_verts) * (1.0 if ccw else -1.0)
            pts.append((round(cx + r * math.cos(ang), 4), round(cy + r * math.sin(ang), 4)))
        return pts

    def test_ce3_ce4_ce20_baopi_txt_roundtrip_holes_at_names_and_digit0(self):
        """CE-3/CE-4/CE-20: vertex preservation, NW CW/hole CCW, @ in names, zf vs yzt, zjgg j_prefix=False, --digit 0."""
        rng = random.Random(SEED + 901)
        fc2txt = _load_module("prop_r2_fc2txt", SCRIPTS_DIR / "baopi" / "featureclass_to_txt.py")
        txt2fc = _load_module("prop_r2_txt2fc", SCRIPTS_DIR / "baopi" / "txt_to_featureclass.py")

        # 1. Fuzz 24 polygons (3..12 verts, CW & CCW, with & without holes) across all formats
        for trial in range(24):
            n_outer = rng.randint(3, 12)
            ccw_in = bool(trial % 2)
            outer = self._make_regular_polygon(38500500.0, 3400500.0, 200.0, n_outer, rng.uniform(0, 6.28), ccw=ccw_in)
            rings_in = [outer + [outer[0]]]  # closed input like ArcPy
            has_hole = (trial % 3 == 0)
            if has_hole:
                n_hole = rng.randint(3, 6)
                hole = self._make_regular_polygon(38500500.0, 3400500.0, 50.0, n_hole, rng.uniform(0, 6.28), ccw=not ccw_in)
                rings_in.append(hole + [hole[0]])

            reshot = fc2txt.reshot_northwest(rings_in)
            self.assertEqual(len(reshot[0]), n_outer)
            # Outer MUST be CW (signed_area2 < 0) and start at NW vertex (min X, max Y)
            self.assertLess(fc2txt._signed_area2(reshot[0]), 0.0)
            min_x = min(p[0] for p in reshot[0])
            self.assertAlmostEqual(reshot[0][0][0], min_x, places=6)
            if has_hole:
                self.assertGreater(fc2txt._signed_area2(reshot[1]), 0.0, "Hole must be CCW")
                h_min_x = min(p[0] for p in reshot[1])
                self.assertAlmostEqual(reshot[1][0][0], h_min_x, places=6)

            fmt = ("gd", "jsydbp", "bptxt", "zjgg")[trial % 4]
            j_prefix = False if (fmt == "zjgg" and trial % 8 == 3) else True
            parcel_name = f"地块A@B_{trial}"
            feat_fields = {"area": "1.234500", "code": f"BH{trial}", "name": parcel_name, "type": "面", "map": "H50", "dlmc": "水田", "dlbm": "0101"}
            title_line = fc2txt.build_title_line(fmt, feat_fields, 0, reshot)
            coord_lines = fc2txt.build_coord_lines(fmt, reshot, "yx", j_prefix, 3)

            expected_rows = sum(len(r) + 1 for r in reshot)
            self.assertEqual(len(coord_lines), expected_rows, "Closing row must be appended, not overwrite last vertex")
            self.assertEqual(int(title_line.split(",")[0]), expected_rows)
            if fmt == "zjgg" and not j_prefix:
                self.assertTrue(coord_lines[-1].startswith(f"{len(reshot[0]) + 1 if has_hole else 1},"))
                self.assertFalse(coord_lines[0].startswith("J"))

            # Full TXT serialize -> parse round-trip
            meta = fc2txt.build_header_meta(fmt, None, "", reshot, "yx", 3)
            head = fc2txt.BPTXT_PROJECT_INFO.format(**{k: "" for k in (
                "p_name", "p_kcdj", "p_code", "p_county", "p_cat", "p_invest", "p_use",
                "p_total", "p_farmland", "p_nong", "p_geng", "p_yuan", "p_lin", "p_yang",
                "p_qtn", "p_k", "p_jianshe", "p_weili", "p_weitianhai", "p_zjgg",
                "p_zjgg_xz", "p_zhibiao", "p_remark",
            )}) if fmt == "bptxt" else ""
            txt = head + fc2txt.PROPERTY_DESC[fmt].format(today="2026/12/10", **meta) + "[地块坐标]\r\n" + title_line + "\r\n" + "\r\n".join(coord_lines) + "\r\n"

            norm = txt2fc.change_symbol(txt)
            blocks = txt2fc.parse_blocks(norm, fmt)
            self.assertEqual(len(blocks), 1, f"@ inside parcel name broke block splitting for {fmt}")
            attrs = txt2fc.title_to_attributes(fmt, blocks[0]["title"], "test", {})
            self.assertEqual(attrs["名称"], parcel_name, "@ inside parcel name was stripped/corrupted")
            if fmt in ("gd", "jsydbp"):
                self.assertIsInstance(attrs["界址点数量"], int)
                self.assertEqual(attrs["界址点数量"], expected_rows - 1)

            # Verify exact vertex count & area conservation on outer ring
            parsed_outer = blocks[0]["rings"][0]
            self.assertEqual(len(parsed_outer), n_outer + 1)
            self.assertEqual(parsed_outer[0], parsed_outer[-1])
            orig_area = abs(fc2txt._signed_area2(reshot[0])) * 0.5
            parsed_area = abs(fc2txt._signed_area2(parsed_outer[:-1])) * 0.5
            self.assertAlmostEqual(parsed_area, orig_area, delta=0.5)

        # 2. auto_detect_format distinguishes zf vs yzt vs bptxt
        zf_rings = [[(114.301, 30.591), (114.305, 30.591), (114.305, 30.595)]]
        zf_meta = fc2txt.build_header_meta("zf", None, "", zf_rings, "xy", 6)
        zf_txt = (
            fc2txt.PROPERTY_DESC["zf"].format(today="2026/12/10", **zf_meta)
            + "[地块坐标]\r\n"
            + fc2txt.build_title_line("zf", {"name": "A@B", "type": "面", "yt": "住宅"}, 0, zf_rings) + "\r\n"
            + "\r\n".join(fc2txt.build_coord_lines("zf", zf_rings, "xy", True, 6)) + "\r\n"
        )
        self.assertEqual(txt2fc.auto_detect_format(zf_txt), "zf")
        zf_attrs = txt2fc.title_to_attributes("zf", txt2fc.parse_blocks(txt2fc.change_symbol(zf_txt), "zf")[0]["title"], "zf", {})
        self.assertEqual(zf_attrs["地块名称"], "A@B")
        self.assertEqual(zf_attrs["界址点数量"], 3)
        self.assertIsNone(txt2fc._parse_point_count(""))

        yzt_rings = [[(38500100.0, 3400100.0), (38500200.0, 3400100.0), (38500200.0, 3400200.0)]]
        yzt_meta = fc2txt.build_header_meta("yzt", None, "38", yzt_rings, "yx", 3)
        yzt_txt = (
            fc2txt.PROPERTY_DESC["yzt"].format(today="2026/12/10", **yzt_meta)
            + "[地块坐标]\r\n"
            + fc2txt.build_title_line("yzt", {"code": "Y01", "name": "一张图地块", "type": "面"}, 0, yzt_rings) + "\r\n"
            + "\r\n".join(fc2txt.build_coord_lines("yzt", yzt_rings, "yx", True, 3)) + "\r\n"
        )
        self.assertEqual(txt2fc.auto_detect_format(yzt_txt), "yzt")

        # 3. --digit 0 is honored (not falsy-overridden to default 3)
        with tempfile.TemporaryDirectory() as tmp:
            gdb_dir = os.path.join(tmp, "g.gdb")
            os.makedirs(gdb_dir, exist_ok=True)
            out_dir = os.path.join(tmp, "out")
            fake_pt = lambda x, y: types.SimpleNamespace(X=x, Y=y)
            fake_poly = _IterGeom(
                [[fake_pt(38500100.4, 3400100.6), fake_pt(38500200.4, 3400100.6), fake_pt(38500200.4, 3400200.6), fake_pt(38500100.4, 3400100.6)]],
                area=5000.0,
                spatialReference=types.SimpleNamespace(type="Projected", factoryCode=4526, centralMeridian=114.0),
            )

            class _Cur:
                def __enter__(self):
                    return iter([(fake_poly,)])

                def __exit__(self, *a):
                    return False

            fake_arcpy = _make_arcpy_stub()
            fake_arcpy.Exists = lambda _p: True
            fake_arcpy.Describe = lambda _p: types.SimpleNamespace(shapeType="Polygon", spatialReference=fake_poly.spatialReference)
            fake_arcpy.GetCount_management = lambda _p: types.SimpleNamespace(getOutput=lambda _i: "1")
            fake_arcpy.da = types.SimpleNamespace(SearchCursor=lambda *_a: _Cur())

            out_buf = io.StringIO()
            with mock.patch.dict(sys.modules, {"arcpy": fake_arcpy}), \
                 mock.patch.object(sys, "argv", ["featureclass_to_txt.py", "--gdb", gdb_dir, "--layer", "L", "--format", "gd", "--out", out_dir, "--digit", "0"]), \
                 contextlib.redirect_stdout(out_buf):
                fc2txt.main()
            txt_content = Path(os.path.join(out_dir, "地块1.txt")).read_text(encoding="utf-8")
            self.assertIn("J1,1,3400101,38500100", txt_content)
            self.assertIn("J2,1,3400201,38500200", txt_content)

    def test_ce5_ph_txt_convert_holes_total_pts_and_omitted_field_name(self):
        """CE-5: multi-ring/hole round-trip, total_pts == len(coord_lines), omitted field_name preserves attr."""
        mod = _load_module("prop_r2_ph_txt", SCRIPTS_DIR / "baopi" / "ph_txt_convert.py")

        pt = lambda x, y: types.SimpleNamespace(X=x, Y=y)
        # Outer ring + None separator + interior hole (closed like ArcPy)
        holed_poly = [[
            pt(0.0, 0.0), pt(0.0, 100.0), pt(100.0, 100.0), pt(100.0, 0.0), pt(0.0, 0.0),
            None,
            pt(20.0, 20.0), pt(80.0, 20.0), pt(80.0, 80.0), pt(20.0, 80.0), pt(20.0, 20.0),
        ]]
        inserted_rows: list[tuple] = []

        class _SearchCur:
            def __enter__(self):
                return iter([(holed_poly, "耕地@A")])

            def __exit__(self, *a):
                return False

        class _InsertCur:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def insertRow(self, row):
                inserted_rows.append(row)

        class _FakeArray(list):
            def add(self, item):
                self.append(item)

        fake_arcpy = _make_arcpy_stub()
        fake_arcpy.Exists = lambda _p: True
        fake_arcpy.ListFields = lambda _p: [types.SimpleNamespace(name="areaAtt")]
        fake_arcpy.SpatialReference = lambda wkid: types.SimpleNamespace(factoryCode=wkid)
        fake_arcpy.CreateFeatureclass_management = lambda *a, **kw: None
        fake_arcpy.AddField_management = lambda *a, **kw: None
        fake_arcpy.Point = lambda x, y: types.SimpleNamespace(X=x, Y=y)
        fake_arcpy.Array = lambda items=None: _FakeArray(items or [])
        fake_arcpy.Polygon = lambda arrays, sr=None: arrays
        fake_arcpy.da = types.SimpleNamespace(
            SearchCursor=lambda *_a: _SearchCur(),
            InsertCursor=lambda *_a: _InsertCur(),
        )

        with tempfile.TemporaryDirectory() as tmp:
            txt_out = os.path.join(tmp, "ph.txt")
            shp_out = os.path.join(tmp, "ph.shp")
            out_buf, err_buf = io.StringIO(), io.StringIO()
            with mock.patch.dict(sys.modules, {"arcpy": fake_arcpy}), \
                 contextlib.redirect_stdout(out_buf), \
                 contextlib.redirect_stderr(err_buf):
                # field_name omitted (""), field_attr present ("areaAtt")
                mod.shp2txt("in.shp", txt_out, "", "areaAtt", 2)

            lines = [l for l in Path(txt_out).read_text(encoding="utf-8").splitlines() if l.strip()]
            title_parts = lines[1].split(",")
            coord_lines = lines[2:]
            # 2 rings × (4 unique + 1 closing) = 10 coord lines
            self.assertEqual(len(coord_lines), 10)
            self.assertEqual(int(title_parts[0]), len(coord_lines))
            self.assertEqual(title_parts[1], "")
            self.assertEqual(title_parts[3], "耕地@A")

            # Round-trip back via txt2shp
            with mock.patch.dict(sys.modules, {"arcpy": fake_arcpy}), \
                 contextlib.redirect_stdout(out_buf), \
                 contextlib.redirect_stderr(err_buf):
                mod.txt2shp(txt_out, shp_out)

            self.assertEqual(len(inserted_rows), 1)
            geom_arrays, name_out, attr_out = inserted_rows[0]
            self.assertEqual(len(geom_arrays), 2, "Outer ring and interior hole must remain separate rings")
            self.assertEqual(len(geom_arrays[0]), 5)
            self.assertEqual(len(geom_arrays[1]), 5)
            self.assertEqual(attr_out, "耕地@A")

    def test_ce6_export_boundary_points_xy_order_omitted_label_and_on_point_table(self):
        """CE-6 & #23 P0 #4: write_excel_simple xy fidelity, omitted --label-field, single-pass O(N) load_point_table."""
        rng = random.Random(SEED + 902)
        written_cells: dict[tuple[int, int], object] = {}

        class _Cell:
            def __init__(self, r, c, val=None):
                self.font = None
                self.alignment = None
                if val is not None:
                    written_cells[(r, c)] = val

        from collections import defaultdict

        class _WS:
            title = ""

            def __init__(self):
                self.column_dimensions = defaultdict(lambda: types.SimpleNamespace(width=0))

            def cell(self, r, c, value=None):
                return _Cell(r, c, value)

        class _WB:
            def __init__(self):
                self.active = _WS()

            def save(self, _p):
                pass

        opxl = types.ModuleType("openpyxl")
        opxl.Workbook = _WB
        styles = types.ModuleType("openpyxl.styles")
        styles.Alignment = lambda **_kw: None
        styles.Font = lambda **_kw: None
        opxl.styles = styles

        fake_arcpy = _make_arcpy_stub()
        mod = _load_module(
            "prop_r2_jzd",
            SCRIPTS_DIR / "jiezhidian" / "export_boundary_points.py",
            {"arcpy": fake_arcpy, "openpyxl": opxl, "openpyxl.styles": styles},
        )

        # 1. write_excel_simple coord_order="xy" vs "yx"
        rows = [{"no": 1, "seq": 1, "x": 38500123.45, "y": 3400678.90, "dist": 12.34, "remark": "J"}]
        written_cells.clear()
        mod.write_excel_simple("dummy.xlsx", 1, "ZD01", "张三", 1.5, "公顷", rows, "xy", j_prefix=True)
        self.assertEqual((written_cells[(3, 2)], written_cells[(3, 3)]), ("横坐标", "纵坐标"))
        self.assertEqual((written_cells[(4, 2)], written_cells[(4, 3)]), (38500123.45, 3400678.90))

        written_cells.clear()
        mod.write_excel_simple("dummy.xlsx", 1, "ZD01", "张三", 1.5, "公顷", rows, "yx", j_prefix=True)
        self.assertEqual((written_cells[(3, 2)], written_cells[(3, 3)]), ("纵坐标", "横坐标"))
        self.assertEqual((written_cells[(4, 2)], written_cells[(4, 3)]), (3400678.90, 38500123.45))

        # 2. O(N) load_point_table opens SearchCursor ONCE over 200 fuzzed points
        pts_data = [
            ((rng.uniform(1000.0, 2000.0), rng.uniform(3000.0, 4000.0)), rng.choice(["J", "Z", None]))
            for _ in range(200)
        ] + [(None, "J")]
        cursor_opens = [0]

        class _PtCur:
            def __enter__(self):
                cursor_opens[0] += 1
                return iter(pts_data)

            def __exit__(self, *a):
                return False

        fake_arcpy.ListFields = lambda _fc: [types.SimpleNamespace(name="JZXZL")]
        fake_arcpy.da = types.SimpleNamespace(SearchCursor=lambda _fc, _flds: _PtCur())
        out_buf = io.StringIO()
        with mock.patch.object(mod, "arcpy", fake_arcpy), contextlib.redirect_stdout(out_buf):
            lut, all_pts = mod.load_point_table("pts.fc", coord_digit=3)
        self.assertEqual(cursor_opens[0], 1, "load_point_table must be single-pass O(N)")
        self.assertEqual(len(all_pts), 200)
        for (x, y), z in pts_data[:-1]:
            self.assertEqual(lut[(round(x, 3), round(y, 3))], z or "J")

        # 3. Omitted --label-field with --qlr-field & --area-field aligns cursor indices properly
        captured_meta = {}
        orig_write = mod.write_excel_simple

        def _spy_write(out_path, oid, label, qlr, area_val, unit, point_rows, coord_order, j_prefix=False):
            captured_meta.update({"label": label, "qlr": qlr, "area_val": area_val})

        pt = lambda x, y: types.SimpleNamespace(X=x, Y=y)
        poly = _IterGeom(
            [[pt(0, 0), pt(0, 10), pt(10, 10), pt(10, 0), pt(0, 0)]],
            area=100.0,
        )

        class _PolyCur:
            def __enter__(self):
                return iter([(1, poly, "李四", 25000.0)])

            def __exit__(self, *a):
                return False

        fake_arcpy2 = _make_arcpy_stub()
        fake_arcpy2.Exists = lambda _p: True
        fake_arcpy2.Describe = lambda _p: types.SimpleNamespace(
            shapeType="Polygon",
            OIDFieldName="OBJECTID",
            spatialReference=types.SimpleNamespace(type="Projected", name="CGCS2000"),
        )
        fake_arcpy2.ListFields = lambda _p: [types.SimpleNamespace(name="QLR"), types.SimpleNamespace(name="MJ")]
        fake_arcpy2.da = types.SimpleNamespace(SearchCursor=lambda _fc, _flds: _PolyCur())

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(mod, "arcpy", fake_arcpy2), \
                 mock.patch.object(mod, "write_excel_simple", _spy_write), \
                 mock.patch.object(sys, "argv", [
                     "export_boundary_points.py", "--polygons", "p.fc", "--out", tmp,
                     "--label-field", "", "--qlr-field", "QLR", "--area-field", "MJ", "--unit", "公顷",
                 ]), contextlib.redirect_stdout(io.StringIO()):
                mod.main()
        self.assertEqual(captured_meta["qlr"], "李四")
        self.assertEqual(captured_meta["area_val"], 2.5)

    def test_ce25_reorder_boundary_points_rotation_invariant_nw_start(self):
        """CE-25: Cyclic rotations and reversals of symmetric shapes yield identical canonical NW start."""
        mod = _load_module("prop_r2_reorder", SCRIPTS_DIR / "jiezhidian" / "reorder_boundary_points.py")
        shapes = [
            [(0.0, 10.0), (10.0, 0.0), (0.0, -10.0), (-10.0, 0.0)],  # symmetric diamond
            [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)],    # square
            [(0.0, 10.0), (7.0, 7.0), (10.0, 0.0), (7.0, -7.0), (0.0, -10.0), (-7.0, -7.0), (-10.0, 0.0), (-7.0, 7.0)],
        ]
        for pts in shapes:
            canonical = mod.reorder_ring(pts, want_clockwise=True, close=True)
            for shift in range(len(pts)):
                rotated = pts[shift:] + pts[:shift]
                self.assertEqual(mod.reorder_ring(rotated, want_clockwise=True, close=True), canonical)
                self.assertEqual(mod.reorder_ring(list(reversed(rotated)), want_clockwise=True, close=True), canonical)


class TestRound2YdyhSandiaoVillageProperties(unittest.TestCase):
    """Round-2 properties: CE-7/27 (ydyh), CE-8 (old_to_new), CE-9 (village_build),
    CE-15/#23 (summary), CE-16 (area_stats), CE-17/#27 (huitui/sandiao)."""

    def test_ce7_ce27_ydyh_sea_category_and_normalize_code(self):
        """CE-7 & CE-27: 23xx is NEVER Sea; only {18..22, 24} are Sea; normalize_code strips trailing 00."""
        mod = _load_module("prop_r2_ydyh_dict", SCRIPTS_DIR / "ydyh" / "build_ydyh_dict.py")
        sea_prefixes = {"18", "19", "20", "21", "22", "24"}
        for p in range(1, 25):
            pref = f"{p:02d}"
            expected_sea = pref in sea_prefixes
            self.assertEqual(mod.is_sea_category(pref), expected_sea, f"prefix={pref}")
            self.assertEqual(mod.is_sea_category(pref + "01"), expected_sea, f"code={pref}01")
            self.assertEqual(mod.is_sea_category(pref + "0100"), expected_sea, f"code={pref}0100")
        for c23 in ("23", "2301", "2302", "2303", "2304", "2305", "2306", "2307", "230100", "230300"):
            self.assertFalse(mod.is_sea_category(c23), f"Land code {c23} misclassified as Sea!")

        # CE-27: normalize_code strips trailing 00 / 0000
        self.assertEqual(mod.normalize_code("010100"), "0101")
        self.assertEqual(mod.normalize_code("010000"), "01")
        self.assertEqual(mod.normalize_code("060300"), "0603")
        self.assertEqual(mod.normalize_code("060102"), "060102")

    def test_ce8_old_to_new_mapping_validation_and_inplace_unique_fields(self):
        """CE-8: 2302->2303, 2303->060102, 060300->060202, invalid->None, --inplace unique cursor fields."""
        mod = _load_module("prop_r2_old2new", SCRIPTS_DIR / "ydyh" / "old_to_new.py")
        self.assertEqual(mod.convert_code("2302"), ("2303", False))
        self.assertEqual(mod.convert_code("2303"), ("060102", False))
        self.assertEqual(mod.convert_code("060300"), ("060202", False))
        self.assertEqual(mod.convert_code("060400"), ("060203", False))
        self.assertEqual(mod.convert_code("010100"), ("0101", False))
        self.assertEqual(mod.convert_code("0204"), ("0205", True))

        for bad in ("01XXXX", "999999", "123", "1234567", "ABCD", "", "   ", "0101XX"):
            self.assertEqual(mod.convert_code(bad), (None, False), f"Invalid code {bad!r} accepted")

        # --inplace must NOT pass duplicate [DLBM, DLBM] to UpdateCursor
        seen_cursor_fields: list[list[str]] = []
        updated_rows: list[list] = []

        class _UpdCur:
            def __init__(self, _fc, flds):
                seen_cursor_fields.append(list(flds))
                self._flds = list(flds)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def __iter__(self):
                yield ["2302", ""] if len(self._flds) == 2 else ["2302"]

            def updateRow(self, r):
                updated_rows.append(list(r))

        fake_arcpy = _make_arcpy_stub()
        fake_arcpy.ListFields = lambda _fc: [types.SimpleNamespace(name="DLBM"), types.SimpleNamespace(name="DLMC_NEW")]
        fake_arcpy.da = types.SimpleNamespace(UpdateCursor=_UpdCur)
        with mock.patch.dict(sys.modules, {"arcpy": fake_arcpy}), \
             mock.patch.object(sys, "argv", ["old_to_new.py", "--fc", "f.fc", "--old-field", "DLBM", "--inplace"]), \
             contextlib.redirect_stdout(io.StringIO()):
            mod.main()
        self.assertEqual(len(seen_cursor_fields), 1)
        self.assertEqual(len(seen_cursor_fields[0]), len(set(seen_cursor_fields[0])), f"Duplicate fields: {seen_cursor_fields[0]}")
        self.assertEqual(updated_rows[0][0], "2303")

    def test_ce9_village_build_indicator_partition_disjoint_complete_and_monotonic(self):
        """CE-9: INDICATOR_ROWS is disjoint & complete over all 4-digit YDYH codes; build monotonicity holds."""
        rng = random.Random(SEED + 903)
        ydyh = _load_module("prop_r2_ydyh_for_ce9", SCRIPTS_DIR / "ydyh" / "build_ydyh_dict.py")
        stubs = {"arcpy": _make_arcpy_stub()}
        stubs.update(_make_openpyxl_stub())
        mod = _load_module("prop_r2_ind", SCRIPTS_DIR / "village_build" / "build_indicator_tables.py", stubs)

        codes_4 = sorted(c for c in ydyh.YDYH_NEW if len(c) == 4)
        self.assertIn("2301", codes_4)
        self.assertIn("0701", codes_4)
        self.assertIn("0702", codes_4)

        # Every 4-digit YDYH code matches EXACTLY ONE row in INDICATOR_ROWS
        for code in codes_4:
            hits = [name for name, prefixes, _lvl in mod.INDICATOR_ROWS if mod._code_match(code, prefixes)]
            self.assertEqual(len(hits), 1, f"Code {code} matched {len(hits)} rows: {hits}")

        # Fuzz 40 area distributions -> sum(rows) == total AND village_build <= urban_rural_build <= village_build_total
        for _ in range(40):
            stats = {c: rng.uniform(0.0, 50000.0) for c in codes_4}
            total = sum(stats.values())
            row_sum = sum(mod.aggregate(stats, prefixes) for _name, prefixes, _lvl in mod.INDICATOR_ROWS)
            self.assertAlmostEqual(row_sum, total, delta=1e-6)

            vb = mod._calc_indicator("village_build", stats, {})
            urb = mod._calc_indicator("urban_rural_build", stats, {})
            vbt = mod._calc_indicator("village_build_total", stats, {})
            self.assertLessEqual(vb, urb + 1e-9)
            self.assertLessEqual(urb, vbt + 1e-9)

    def test_ce15_summary_no_prerounding_kcxs_cropland_only_and_aggregate_equivalence(self):
        """CE-15 & #23 P1 #10: 1000x40m2 == 4.00ha, KCXS cropland-only clamped [0,1], include_sea label, O(A*C) eq."""
        rng = random.Random(SEED + 904)
        sd_mod = _load_module("prop_r2_sd_sum", SCRIPTS_DIR / "sandiao" / "summary_statistics.py")
        yd_mod = _load_module("prop_r2_yd_sum", SCRIPTS_DIR / "ydyh" / "summary_ydyh.py")

        # 1. summary_statistics: 1000 x 40 m2 cropland (KCXS=0) -> 4.00 ha; non-cropland KCXS=0.5 ignored; KCXS clamped
        sd_rows = [(40.0, "耕地", 0.0, "村A") for _ in range(1000)] + [
            (10000.0, "林地", 0.5, "村A"),      # Non-cropland: KCXS MUST NOT deduct!
            (10000.0, "耕地", 1.5, "村B"),      # Out-of-range >1 -> clamped to 1.0 (net=0, tk=1.0)
            (10000.0, "耕地", -0.3, "村C"),     # Negative -> clamped to 0.0 (net=1.0, tk=0)
        ]

        class _SdCur:
            def __enter__(self):
                return iter(sd_rows)

            def __exit__(self, *a):
                return False

        fake_arcpy_sd = _make_arcpy_stub()
        fake_arcpy_sd.ListFields = lambda _fc: [types.SimpleNamespace(name=n) for n in ("TBMJ", "YJL", "KCXS", "ZLDWMC")]
        fake_arcpy_sd.da = types.SimpleNamespace(SearchCursor=lambda _fc, _flds: _SdCur())
        with mock.patch.dict(sys.modules, {"arcpy": fake_arcpy_sd}), contextlib.redirect_stderr(io.StringIO()):
            stats, tk_stats, total_area, _unk = sd_mod.collect_stats("fc", "TBMJ", "YJL", "KCXS", "ZLDWMC", 10000.0, 2, False)

        self.assertAlmostEqual(stats["村A"]["耕地"], 4.0, places=6)
        self.assertAlmostEqual(stats["村A"]["林地"], 1.0, places=6)
        self.assertAlmostEqual(tk_stats["村A"], 0.0, places=6)
        self.assertAlmostEqual(stats["村B"]["耕地"], 0.0, places=6)
        self.assertAlmostEqual(tk_stats["村B"], 1.0, places=6)
        self.assertAlmostEqual(stats["村C"]["耕地"], 1.0, places=6)
        self.assertAlmostEqual(tk_stats["村C"], 0.0, places=6)

        # 2. summary_ydyh: 1000 x 40 m2 + 2301 land retained when include_sea=False + Excel label check
        yd_rows = [(40.0, "0101", "村A") for _ in range(1000)] + [(5000.0, "2301", "村A"), (5000.0, "1801", "村A")]

        class _YdCur:
            def __enter__(self):
                return iter(yd_rows)

            def __exit__(self, *a):
                return False

        fake_arcpy_yd = _make_arcpy_stub()
        fake_arcpy_yd.ListFields = lambda _fc: [types.SimpleNamespace(name=n) for n in ("MJ", "DLBM", "XZQMC")]
        fake_arcpy_yd.da = types.SimpleNamespace(SearchCursor=lambda _fc, _flds: _YdCur())
        with mock.patch.dict(sys.modules, {"arcpy": fake_arcpy_yd}):
            y_stats, admins, seen, sea_ex, unk = yd_mod.collect_stats("fc", "DLBM", "MJ", "XZQMC", 10000.0, 2, False, False, "new")
        self.assertAlmostEqual(y_stats["村A"]["0101"], 4.0, places=6)
        self.assertAlmostEqual(y_stats["村A"]["2301"], 0.5, places=6)
        self.assertEqual(sea_ex, 1)

        # Verify write_excel row 3 header says "排除" when include_sea=False
        cells = {}

        class _WS:
            title = ""

            def cell(self, row, column, value=None):
                cells[(row, column)] = value
                return types.SimpleNamespace(font=None, alignment=None)

        class _WB:
            def __init__(self):
                self.active = _WS()

            def save(self, _p):
                pass

        opxl = types.ModuleType("openpyxl")
        opxl.Workbook = _WB
        st = types.ModuleType("openpyxl.styles")
        st.Font = lambda **_kw: None
        st.Alignment = lambda **_kw: None
        opxl.styles = st
        with mock.patch.dict(sys.modules, {"openpyxl": opxl, "openpyxl.styles": st}):
            yd_mod.write_excel("out.xlsx", y_stats, admins, ["01", "23"], 1, "公顷", 2, "new", seen, include_sea=False)
        self.assertIn("海域类:排除", cells[(3, 1)])

        # 3. Fuzz O(A*C) aggregate_by_level equivalence vs naive reference across levels 1/2/3
        sample_codes = ["0101", "0102", "0201", "070101", "070102", "1207", "2301", "2303"]
        fuzz_admins = [f"区{i}" for i in range(15)]
        fuzz_stats = {
            a: {c: rng.uniform(0.0, 1000.0) for c in rng.sample(sample_codes, rng.randint(2, len(sample_codes)))}
            for a in fuzz_admins
        }
        for lvl in (1, 2, 3):
            admin_agg, col_totals = yd_mod.aggregate_by_level(fuzz_stats, fuzz_admins, lvl, "new")
            gorder = yd_mod.build_group_order({c for m in fuzz_stats.values() for c in m}, lvl, "new")
            for a in fuzz_admins:
                for g in gorder:
                    naive = sum(v for c, v in fuzz_stats[a].items() if yd_mod.decompose_to_level(c, lvl, "new") == g)
                    self.assertAlmostEqual(admin_agg[a].get(g, 0.0), naive, delta=1e-10)
            for g in gorder:
                naive_col = sum(
                    v for a in fuzz_admins for c, v in fuzz_stats[a].items()
                    if yd_mod.decompose_to_level(c, lvl, "new") == g
                )
                self.assertAlmostEqual(col_totals.get(g, 0.0), naive_col, delta=1e-10)

    def test_ce16_area_stats_conservation_across_all_three_csvs_with_unclassified(self):
        """CE-16: sum(rows) == 总计 across detail, level-1, and 4-category CSVs including None/未分类."""
        rng = random.Random(SEED + 905)
        mod = _load_module("prop_r2_area_stats", SCRIPTS_DIR / "village_map" / "area_stats.py")

        mapping = {
            "0101": {"二级类代码": "0101", "二级类名称": "水田", "一级类代码": "01", "一级类名称": "耕地", "土地大类": "农用地"},
            "0703": {"二级类代码": "0703", "二级类名称": "农村宅基地", "一级类代码": "07", "一级类名称": "居住用地", "土地大类": "建设用地"},
            "1105": {"二级类代码": "1105", "二级类名称": "沿海滩涂", "一级类代码": "17", "一级类名称": "陆地水域", "土地大类": "未利用地"},
        }
        cursor_rows = [
            ("0101", rng.uniform(500.0, 5000.0)),
            ("0703", rng.uniform(500.0, 5000.0)),
            ("1105", rng.uniform(500.0, 5000.0)),
            (None, rng.uniform(200.0, 1500.0)),      # NULL -> 未分类
            ("9999", rng.uniform(200.0, 1500.0)),    # unknown DLBM -> 未分类
        ]
        expected_total = sum(a for _, a in cursor_rows)

        class _Cur:
            def __enter__(self):
                return iter(cursor_rows)

            def __exit__(self, *a):
                return False

        fake_arcpy = _make_arcpy_stub()
        fake_arcpy.ListFields = lambda _fc: [types.SimpleNamespace(name="DLBM"), types.SimpleNamespace(name="Shape_Area")]
        fake_arcpy.da = types.SimpleNamespace(
            Describe=lambda _fc: {"spatialReference": types.SimpleNamespace(type="Projected", name="CGCS2000")},
            SearchCursor=lambda _fc, _flds: _Cur(),
        )

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(sys.modules, {"arcpy": fake_arcpy}), contextlib.redirect_stdout(io.StringIO()):
                area_dict = mod.compute_layer_areas("fc", mapping)
                detail_rows = mod.summarize_with_template(area_dict, mapping)
                csv_paths = mod.export_three_summaries(detail_rows, tmp)

            self.assertIn("未分类", area_dict)
            for p, m2_col in zip(csv_paths, (6, 4, 2)):
                with open(p, encoding="utf-8-sig", newline="") as f:
                    rows = list(csv.reader(f))
                data_sum = sum(float(r[m2_col]) for r in rows[1:-1])
                total_row = float(rows[-1][m2_col])
                self.assertAlmostEqual(data_sum, total_row, delta=0.05, msg=f"Conservation broken in {os.path.basename(p)}")
                self.assertAlmostEqual(total_row, round(expected_total, 2), delta=0.05)

    def test_ce17_and_27_huitui_and_sandiao_dict_edge_cases(self):
        """CE-17 & #27: whitespace-only->None, lowercase K/H, 1208 present, None-safe sort, int JSON year, {fb_year} log."""
        pd_stub = _make_pandas_stub()
        arcpy_stub = _make_arcpy_stub()
        bw = _load_module("prop_r2_backward", SCRIPTS_DIR / "huitui" / "backward.py", {"arcpy": arcpy_stub, "pandas": pd_stub})
        sd = _load_module("prop_r2_sd_dict", SCRIPTS_DIR / "sandiao" / "build_dlbm_dict.py")

        # 1. Sandiao 1208 & case-insensitive lookup
        self.assertIn("1208", sd.SDL3_DLBM["未利用地"])
        self.assertIsNotNone(sd.dlbm_to_name("0201k"))
        self.assertEqual(sd.dlbm_to_name("0201k"), sd.dlbm_to_name("0201K"))

        # 2. Backward whitespace-only -> None, lowercase -> matched
        with mock.patch.dict(sys.modules, {"pandas": pd_stub}):
            for ws in ("   ", "\t\n ", ""):
                self.assertIsNone(bw.classify_dlbm(ws))
            self.assertEqual(bw.classify_dlbm("0201k"), "其他农用地")
            self.assertEqual(bw.classify_dlbm("05h1"), "建设用地")
            self.assertEqual(bw.classify_dlbm("1202k"), "建设用地")

        # 3. _compute_area_stats handles None keys without TypeError on sort
        class _Cur:
            def __enter__(self):
                return iter([(None, None, 100.0), ("0101", "水田", 200.0)])

            def __exit__(self, *a):
                return False

        fake_arcpy = _make_arcpy_stub()
        fake_arcpy.Describe = lambda _fc: types.SimpleNamespace(name="fc", spatialReference=types.SimpleNamespace(type="Projected", name="CGCS2000"))
        fake_arcpy.ListFields = lambda _fc: [types.SimpleNamespace(name="DLBM_FINAL"), types.SimpleNamespace(name="DLMC_FINAL")]
        fake_arcpy.da = types.SimpleNamespace(SearchCursor=lambda _fc, _flds: _Cur())
        with mock.patch.dict(sys.modules, {"arcpy": fake_arcpy}):
            res = bw._compute_area_stats("fc", ["DLBM_FINAL", "DLMC_FINAL"])
        self.assertEqual(len(res), 2)

        # 4. #27: custom fallback_year log prints {fb_year}, NOT literal "2009"
        fields = ["YB_DLBM", "YB_DLMC", "Y2015_DLBM", "Y2015_DLMC", "DLBM_FINAL", "DLMC_FINAL", "FINAL_YEAR"]
        store = [["0501", "商服", "0701", "住宅", None, None, None]]

        class _UpdCur:
            def __init__(self, _lyr, flds):
                self.fields = list(flds)
                self._idx = [fields.index(f) for f in self.fields]

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def __iter__(self):
                yield [store[0][i] for i in self._idx]

            def updateRow(self, u):
                for p, oi in enumerate(self._idx):
                    store[0][oi] = u[p]

        fake_arcpy.ListFields = lambda _lyr: [types.SimpleNamespace(name=n) for n in fields]
        fake_arcpy.da = types.SimpleNamespace(UpdateCursor=_UpdCur)
        fake_arcpy.management = types.SimpleNamespace(AddField=lambda *a, **kw: None)
        out_buf = io.StringIO()
        with mock.patch.dict(sys.modules, {"arcpy": fake_arcpy, "pandas": pd_stub}), contextlib.redirect_stdout(out_buf):
            bw.apply_backward_rules("skel", ["2015"], farm_plan="A", fallback_year="2015")
        self.assertIn("2015 年地类", out_buf.getvalue())
        self.assertNotIn("2009 年地类", out_buf.getvalue())

        # 5. Integer JSON years normalized to str in _cli
        with tempfile.TemporaryDirectory() as tmp:
            cfg_p = Path(tmp) / "c.json"
            cfg_p.write_text(json.dumps({"b_year": 2024, "fallback_year": 2015, "history_layers": [[2023, "L1"], [2015, "L2"]]}), encoding="utf-8")
            cap = {}
            with mock.patch.object(bw, "main", lambda cfg, validate_first=True: cap.update(cfg)), \
                 mock.patch.object(sys, "argv", ["backward.py", "--config", str(cfg_p), "--skip-validate"]):
                bw._cli()
            self.assertEqual(cap["history_layers"], [("2023", "L1"), ("2015", "L2")])
            self.assertEqual(str(cap["fallback_year"]), "2015")


class TestRound2AuditGeometryOccupancyBsmCadProperties(unittest.TestCase):
    """Round-2 properties: CE-10 (audit_topology), CE-11 (fix_common), CE-18 (occupancy),
    CE-19/#23 (geometry), CE-21 (build_bsm), CE-22 (symbology), CE-26 (audit_values), #23 (export_by_symbols)."""

    def test_ce10_audit_topology_no_early_return_gap_extraction_and_has_curves(self):
        """CE-10 & #23: check_geometry_table runs topology on 0 CG errors; _extract_gap_stats odd-depth; hasCurves."""
        fake_arcpy = _make_arcpy_stub()
        mod = _load_module("prop_r2_audit_topo", SCRIPTS_DIR / "gdb_audit" / "audit_topology.py", {"arcpy": fake_arcpy})

        # 1. check_geometry_table with CheckGeometry count == 0 STILL invokes check_polygon_topology
        topo_called = [0]
        fake_arcpy.Exists = lambda _p: False
        fake_arcpy.management = types.SimpleNamespace(
            CheckGeometry=lambda *a, **kw: None,
            Delete=lambda _p: None,
        )
        fake_arcpy.GetCount_management = lambda _p: types.SimpleNamespace(getOutput=lambda _i: "0")
        rep: list = []
        with mock.patch.object(mod, "arcpy", fake_arcpy), \
             mock.patch.object(mod, "check_polygon_topology", lambda *a, **kw: topo_called.__setitem__(0, topo_called[0] + 1)):
            mod.check_geometry_table("g.gdb", "WHH_FC", "tmp.gdb", rep, skip_slow=False, shape="Polygon", sr="SR")
        self.assertEqual(topo_called[0], 1, "check_polygon_topology was skipped after CheckGeometry==0!")

        # 2. _extract_gap_stats: outer ring (depth 0) + inner gap (depth 1, 60x60=3600) + island (depth 2, 10x10=100)
        class _BoxPoly:
            def __init__(self, pts, _sr=None):
                xs = [p.X for p in pts]
                ys = [p.Y for p in pts]
                self.x0, self.x1, self.y0, self.y1 = min(xs), max(xs), min(ys), max(ys)
                self.area = (self.x1 - self.x0) * (self.y1 - self.y0)
                self.length = 2.0 * ((self.x1 - self.x0) + (self.y1 - self.y0))
                self.labelPoint = types.SimpleNamespace(X=(self.x0 + self.x1) / 2, Y=(self.y0 + self.y1) / 2)

            def contains(self, pt):
                return self.x0 < pt.X < self.x1 and self.y0 < pt.Y < self.y1

        def _box_line(x0, y0, x1, y1):
            pts = [types.SimpleNamespace(X=x, Y=y) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0))]
            return _IterGeom([pts])

        outer_only = [(_box_line(0, 0, 200, 200), "esriTRTAreaNoGaps")]
        with_gap = outer_only + [(_box_line(50, 50, 110, 110), "esriTRTAreaNoGaps")]
        with_island = with_gap + [(_box_line(70, 70, 80, 80), "esriTRTAreaNoGaps")]

        for rows_in, exp_cnt, exp_area in (
            (outer_only, 0, 0.0),
            (with_gap, 1, 3600.0),
            (with_island, 1, 3500.0),
        ):
            class _GapCur:
                def __enter__(self):
                    return iter(rows_in)

                def __exit__(self, *a):
                    return False

            gap_arcpy = _make_arcpy_stub()
            gap_arcpy.Exists = lambda _p: True
            gap_arcpy.ListFields = lambda _p: [types.SimpleNamespace(name="RULETYPE")]
            gap_arcpy.Array = lambda pts: list(pts)
            gap_arcpy.Polygon = _BoxPoly
            gap_arcpy.da = types.SimpleNamespace(SearchCursor=lambda _fc, _flds: _GapCur())
            with mock.patch.object(mod, "arcpy", gap_arcpy):
                cnt, area, _perim = mod._extract_gap_stats("err_line", None)
            self.assertEqual(cnt, exp_cnt)
            self.assertAlmostEqual(area, exp_area, places=4)

        # 3. check_polygon_attrs_and_curves detects geom.hasCurves == True
        curve_rows = [
            (types.SimpleNamespace(hasCurves=True), 500.0, 100.0),
            (types.SimpleNamespace(hasCurves=False), 500.0, 100.0),
        ]

        class _CurveCur:
            def __enter__(self):
                return iter(curve_rows)

            def __exit__(self, *a):
                return False

        curve_arcpy = _make_arcpy_stub()
        curve_arcpy.ListFields = lambda _p: []
        curve_arcpy.da = types.SimpleNamespace(SearchCursor=lambda _fc, _flds: _CurveCur())
        rep_c: list = []
        with mock.patch.object(mod, "arcpy", curve_arcpy):
            mod.check_polygon_geometry_metrics_single_pass("g.gdb/WHH_TEST", "WHH_TEST", rep_c)
        curve_entries = [r for r in rep_c if "非简单几何" in r[1]]
        self.assertEqual(len(curve_entries), 1)
        self.assertEqual(curve_entries[0][4], "ERR")

    def test_ce11_fix_common_case_insensitive_alias_exempt_and_no_420984(self):
        """CE-11: case-insensitive + YJJBNTBHHX exemption, zero 420984 hardcode, empty XZQDM requires --prefix6."""
        src = (SCRIPTS_DIR / "gdb_audit" / "fix_common.py").read_text(encoding="utf-8")
        self.assertNotIn("420984", src)

        fake_arcpy = _make_arcpy_stub()
        mod = _load_module("prop_r2_fix_common", SCRIPTS_DIR / "gdb_audit" / "fix_common.py", {"arcpy": fake_arcpy})

        # Protected layers rejected before touching ListFields/cursors
        for exempt_fc in ("WHHYJJBNTBHHX", "WHHczkfbj", "whhyjjbnt", "WhhDlczjsyd", "WHQOTHER"):
            with mock.patch.object(mod, "arcpy", fake_arcpy), contextlib.redirect_stdout(io.StringIO()):
                self.assertFalse(mod.recode_bsm("g.gdb", exempt_fc), f"{exempt_fc} was not rejected!")

        # Non-exempt WHH layer with empty XZQDM fails cleanly without --prefix6, succeeds with --prefix6
        class _EmptyXzCur:
            def __enter__(self):
                return iter([(None,), ("",)])

            def __exit__(self, *a):
                return False

        fake_arcpy.ListFields = lambda _p: [types.SimpleNamespace(name="BSM"), types.SimpleNamespace(name="XZQDM")]
        fake_arcpy.GetCount_management = lambda _p: types.SimpleNamespace(getOutput=lambda _i: "2")
        fake_arcpy.da = types.SimpleNamespace(SearchCursor=lambda _fc, _flds: _EmptyXzCur())

        with mock.patch.object(mod, "arcpy", fake_arcpy), contextlib.redirect_stdout(io.StringIO()):
            self.assertFalse(mod.recode_bsm("g.gdb", "WHHLSWHBHX", dry_run=True, prefix6=None))
            self.assertFalse(mod.recode_bsm("g.gdb", "WHHLSWHBHX", dry_run=True, prefix6="abc"))
            self.assertTrue(mod.recode_bsm("g.gdb", "WHHLSWHBHX", dry_run=True, prefix6="110101"))

    def test_ce18_occupancy_shp_stem_and_none_safe_kcxs(self):
        """CE-18: .shp uses stem basename (not shp_ix); None/empty KCXS rows retained; add_overlap_fields no 标记 leak."""
        fake_arcpy = _make_arcpy_stub()
        mod = _load_module("prop_r2_occ_line", SCRIPTS_DIR / "occupancy" / "calc_line_occupancy.py", {"arcpy": fake_arcpy})

        ix_outputs: list[str] = []
        rows = [
            ("分区A", 10000.0, None),   # NULL KCXS -> 0.0 deduction (1.0 ha)
            ("分区A", 10000.0, ""),     # empty string -> 0.0 deduction (1.0 ha)
            ("分区A", 10000.0, 0.2),    # 20% deduction (0.8 ha)
            ("分区B", 10000.0, 1.5),    # clamped to 1.0 (0.0 ha)
        ]

        class _Cur:
            def __enter__(self):
                return iter(rows)

            def __exit__(self, *a):
                return False

        fake_arcpy.Exists = lambda p: p in ix_outputs
        fake_arcpy.ListFields = lambda p: [types.SimpleNamespace(name=n) for n in ("MC", "KCXS")]
        fake_arcpy.analysis = types.SimpleNamespace(Intersect=lambda inputs, out: ix_outputs.append(out))
        fake_arcpy.management = types.SimpleNamespace(
            GetCount=lambda _p: types.SimpleNamespace(getOutput=lambda _i: str(len(rows))),
            Delete=lambda _p: None,
        )
        fake_arcpy.da = types.SimpleNamespace(SearchCursor=lambda _fc, _flds: _Cur())

        with mock.patch.object(mod, "arcpy", fake_arcpy):
            res = mod.calc_one_line(
                r"D:\data\jbnt_layer.shp",
                r"D:\data\zone.shp",
                "MC",
                "投影面积",
                10000.0,
                True,
                None,
                "in_memory",
                logger=lambda _m: None,
            )
        self.assertEqual(len(ix_outputs), 1)
        self.assertTrue(ix_outputs[0].endswith("jbnt_layer_ix"), f"Got bad ix name: {ix_outputs[0]}")
        self.assertFalse(ix_outputs[0].endswith("shp_ix"))
        self.assertAlmostEqual(res["分区A"], 2.8, places=6)
        self.assertAlmostEqual(res["分区B"], 0.0, places=6)

        # Verify add_overlap_fields.add_one_overlap never creates temp field "标记" and guards zero-area rows
        add_arcpy = _make_arcpy_stub()
        add_mod = _load_module("prop_r2_add_ov", SCRIPTS_DIR / "occupancy" / "add_overlap_fields.py", {"arcpy": add_arcpy})
        added_field_names: list[str] = []
        written_rows: list[list] = []

        class _IxCur:
            def __enter__(self):
                return iter([(1, 2500.0), (1, 2500.0)])

            def __exit__(self, *a):
                return False

        class _UpdCur:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def __iter__(self):
                yield [1, 10000.0, None, None]
                yield [2, 0.0, None, None]  # zero-area parcel -> must not ZeroDivisionError!

            def updateRow(self, r):
                written_rows.append(list(r))

        add_arcpy.Exists = lambda _p: True
        add_arcpy.ListFields = lambda p: (
            [types.SimpleNamespace(name="FID_origin"), types.SimpleNamespace(name="FID_ov")]
            if "intersect_" in p else [types.SimpleNamespace(name="OBJECTID")]
        )
        add_arcpy.analysis = types.SimpleNamespace(Intersect=lambda *a, **kw: None)
        add_arcpy.management = types.SimpleNamespace(
            DeleteField=lambda *a, **kw: None,
            Delete=lambda *a, **kw: None,
            GetCount=lambda _p: types.SimpleNamespace(getOutput=lambda _i: "2"),
            AddFields=lambda _fc, defs: added_field_names.extend(d[0] for d in defs),
            AddField=lambda _fc, name, *_a, **_kw: added_field_names.append(name),
        )
        add_arcpy.da = types.SimpleNamespace(
            SearchCursor=lambda *_a: _IxCur(),
            UpdateCursor=lambda *_a: _UpdCur(),
        )
        with mock.patch.object(add_mod, "arcpy", add_arcpy):
            add_mod.add_one_overlap("origin.fc", "ov.fc", "ST", 10000.0, 100.0, 4, 2, "in_memory", logger=lambda _m: None)
        self.assertEqual(added_field_names, ["STMJ", "STZB"])
        self.assertNotIn("标记", added_field_names)
        self.assertEqual(written_rows[0][2:], [0.5, 50.0])
        self.assertEqual(written_rows[1][2:], [0.0, 0.0])

    def test_ce19_check_and_fix_geometry_open_polylines_2pt_overlap_and_hole_preservation(self):
        """CE-19 & #23: straight open polylines never 0° acute; 2-vertex overlap caught; fix_geometry preserves holes & no-op."""
        rng = random.Random(SEED + 906)
        fake_arcpy = _make_arcpy_stub()
        chk = _load_module("prop_r2_chk_geom", SCRIPTS_DIR / "geometry" / "check_geometry_all.py", {"arcpy": fake_arcpy})
        fix = _load_module("prop_r2_fix_geom", SCRIPTS_DIR / "geometry" / "fix_geometry.py", {"arcpy": fake_arcpy})

        pt = lambda x, y: types.SimpleNamespace(X=x, Y=y)

        # 1. Fuzz 20 straight open polylines -> NEVER flagged as acute; sharp interior bend IS flagged
        line_rows = []
        for i in range(1, 21):
            n_pts = rng.randint(3, 10)
            x0, y0 = rng.uniform(0, 100), rng.uniform(0, 100)
            dx, dy = rng.uniform(1, 10), rng.uniform(-5, 5)
            pts = [pt(x0 + k * dx, y0 + k * dy) for k in range(n_pts)]
            line_rows.append((i, _IterGeom([pts], pointCount=n_pts)))
        # OID 99 has a genuine 5° interior bend
        sharp_pts = [pt(0.0, 0.0), pt(100.0, 0.0), pt(0.0, 5.0)]
        line_rows.append((99, _IterGeom([sharp_pts], pointCount=3)))

        class _LineCur:
            def __enter__(self):
                return iter(line_rows)

            def __exit__(self, *a):
                return False

        fake_arcpy.da = types.SimpleNamespace(SearchCursor=lambda _fc, _flds: _LineCur())
        with mock.patch.object(chk, "arcpy", fake_arcpy):
            acute = chk.check_acute_angle("line.fc", 15.0, is_polygon=False, log=lambda _m: None)
        self.assertEqual(set(acute.keys()), {99})

        # 2. 2-vertex polyline with duplicate vertices IS detected by check_overlap_point
        dup2 = [pt(10.0, 20.0), pt(10.0, 20.0)]
        dup_rows = [(7, _IterGeom([dup2], pointCount=2, type="polyline"))]

        class _DupCur:
            def __enter__(self):
                return iter(dup_rows)

            def __exit__(self, *a):
                return False

        fake_arcpy.da = types.SimpleNamespace(SearchCursor=lambda _fc, _flds: _DupCur())
        with mock.patch.object(chk, "arcpy", fake_arcpy):
            ov = chk.check_overlap_point("line.fc", 3, log=lambda _m: None)
        self.assertIn(7, ov)

        # 3. fix_geometry.dedup_points_in_geom: clean geom returned unchanged (is geom); holed geom keeps 2 rings
        fake_arcpy.Point = lambda x, y: types.SimpleNamespace(X=x, Y=y)
        fake_arcpy.Array = lambda items: list(items)
        fake_arcpy.Polygon = lambda rings, sr=None: types.SimpleNamespace(rings=rings, spatialReference=sr)

        clean_ring = [pt(0, 0), pt(0, 100), pt(100, 100), pt(100, 0), pt(0, 0)]
        clean_geom = _IterGeom([clean_ring], pointCount=5, type="polygon", spatialReference="SR")
        with mock.patch.object(fix, "arcpy", fake_arcpy):
            self.assertIs(fix.dedup_points_in_geom(clean_geom, 0.01), clean_geom)

        # Holed polygon with one duplicate point in outer ring + None separator + hole ring
        holed_part = [
            pt(0, 0), pt(0, 0.0001), pt(0, 100), pt(100, 100), pt(100, 0), pt(0, 0),
            None,
            pt(20, 20), pt(80, 20), pt(80, 80), pt(20, 80), pt(20, 20),
        ]
        holed_geom = _IterGeom([holed_part], pointCount=11, type="polygon", spatialReference="SR")
        with mock.patch.object(fix, "arcpy", fake_arcpy):
            fixed_geom = fix.dedup_points_in_geom(holed_geom, 0.01)
        self.assertIsNot(fixed_geom, holed_geom)
        self.assertEqual(len(fixed_geom.rings), 2, "Interior hole must be preserved as separate ring")
        self.assertEqual(len(fixed_geom.rings[0]), 5)  # 4 unique + closing
        self.assertEqual(len(fixed_geom.rings[1]), 5)  # 4 unique + closing

    def test_ce21_build_bsm_strict_oid_and_12digit_village_validation(self):
        """CE-21: negative/zero/float/bool OIDs and non-12-digit village codes rejected consistently."""
        rng = random.Random(SEED + 907)
        mod = _load_module("prop_r2_bsm", SCRIPTS_DIR / "admin_code" / "build_bsm.py")

        # Valid round-trips
        for _ in range(30):
            vc = "".join(str(rng.randint(0, 9)) for _ in range(12))
            oid = rng.randint(1, 99_999_999)
            bsm = mod.build_bsm(vc, oid)
            self.assertEqual(len(bsm), 20)
            dec = mod.decode_bsm(bsm)
            self.assertEqual(dec["village_code"], vc)
            self.assertEqual(dec["oid"], oid)

        # Fuzz invalid OIDs -> ValueError
        for bad_oid in (-1, -5, "-5", 0, "0", 1.5, "1.5", True, False, None, "", "12a", 100_000_000):
            with self.assertRaises(ValueError, msg=f"Invalid OID accepted: {bad_oid!r}"):
                mod.build_bsm("420921102200", bad_oid)

        # Fuzz invalid village codes -> ValueError
        for bad_vc in ("420921102", "42092110220", "4209211022001", "42092110220A", "", None, True):
            with self.assertRaises(ValueError, msg=f"Invalid village_code accepted: {bad_vc!r}"):
                mod.build_bsm(bad_vc, 1)

    def test_ce22_symbology_helpers_split_top_level_json_with_braces_and_escapes(self):
        """CE-22: _split_top_level_json preserves objects containing '{'/'}'/'\\\"' inside strings."""
        rng = random.Random(SEED + 908)
        mod = _load_module("prop_r2_sym", SCRIPTS_DIR / "village_map" / "symbology_helpers.py", {"arcpy": _make_arcpy_stub()})
        tricky = ['{inner}', 'a } b { c', 'escaped \\" quote {x}', 'slash \\\\', '水田 {0101} "ok"']
        for _ in range(30):
            k = rng.randint(1, 5)
            objs = [{"name": rng.choice(tricky), "idx": j, "sub": {"txt": rng.choice(tricky)}} for j in range(k)]
            blob = "".join(json.dumps(o, ensure_ascii=False) for o in objs)
            parts = mod._split_top_level_json(blob)
            self.assertEqual(len(parts), k)
            self.assertEqual([json.loads(p) for p in parts], objs)

    def test_ce26_audit_values_decimal_places_nan_inf_and_scientific_notation(self):
        """CE-26: _decimal_places handles NaN/Inf safely and detects scientific-notation tiny floats accurately."""
        mod = _load_module("prop_r2_av", SCRIPTS_DIR / "gdb_audit" / "audit_values.py", {"arcpy": _make_arcpy_stub()})
        for bad in (None, float("nan"), float("inf"), float("-inf"), "not_a_num"):
            self.assertIsNone(mod._decimal_places(bad))
        self.assertEqual(mod._decimal_places(0.0), 0)
        self.assertEqual(mod._decimal_places(123.0), 0)
        self.assertEqual(mod._decimal_places(1.25), 2)
        self.assertEqual(mod._decimal_places(1.2500), 2)
        self.assertEqual(mod._decimal_places(0.00001), 5)
        self.assertEqual(mod._decimal_places(1e-5), 5)
        self.assertEqual(mod._decimal_places(2.5e-6), 7)
        self.assertEqual(mod._decimal_places(1e-8), 8)

    def test_23_p1_export_by_symbols_class_breaks_maps_floats_to_break_labels(self):
        """#23 P1: cb_name maps floats to class-break labels (inclusive <= upperBound), not unique float layers."""
        rng = random.Random(SEED + 909)
        ezdxf_mod = types.ModuleType("ezdxf")
        ezdxf_colors = types.ModuleType("ezdxf.colors")
        ezdxf_colors.RGB = lambda r, g, b: (r, g, b)
        ezdxf_mod.colors = ezdxf_colors
        gpd_mod = types.ModuleType("geopandas")
        shp_mod = types.ModuleType("shapely")
        shp_geom = types.ModuleType("shapely.geometry")
        shp_geom.Polygon = object
        shp_geom.MultiPolygon = object
        shp_mod.geometry = shp_geom
        mod = _load_module(
            "prop_r2_cad_sym",
            SCRIPTS_DIR / "cad_export" / "export_by_symbols.py",
            {
                "ezdxf": ezdxf_mod,
                "ezdxf.colors": ezdxf_colors,
                "geopandas": gpd_mod,
                "shapely": shp_mod,
                "shapely.geometry": shp_geom,
            },
        )
        renderer = {
            "type": "CIMClassBreaksRenderer",
            "breaks": [
                {"upperBound": 10.0, "label": "低坡度_0_10"},
                {"upperBound": 25.0, "label": "中坡度_10_25"},
                {"upperBound": 45.0, "label": "高坡度_25_45"},
            ],
        }
        fn = mod.build_layer_name_getter(renderer, "坡度", {}, "SLOPE", {})
        self.assertEqual(fn(0.0, None), "低坡度_0_10")
        self.assertEqual(fn(10.0, None), "低坡度_0_10")
        self.assertEqual(fn(10.0001, None), "中坡度_10_25")
        self.assertEqual(fn(25.0, None), "中坡度_10_25")
        self.assertEqual(fn(45.0, None), "高坡度_25_45")
        self.assertEqual(fn(60.0, None), "坡度")
        self.assertEqual(fn(None, None), "坡度")

        # Fuzz 60 distinct floats -> all map into the 4 bounded layer names (never 60 unique layers!)
        mapped = {fn(rng.uniform(0.0, 55.0), None) for _ in range(60)}
        self.assertTrue(mapped.issubset({"低坡度_0_10", "中坡度_10_25", "高坡度_25_45", "坡度"}))


class TestRound3AuditAndOldToNewProperties(unittest.TestCase):
    """Round-3 properties (#48/#49): audit_topology geodesic dispatch, audit_values lowercase BSM, old_to_new bogus 6-digit."""

    def test_round3_audit_topology_geographic_geodesic_dispatch(self):
        """#48 P1: Geographic SR dispatches to getArea('GEODESIC','SQUAREMETERS') & getLength('GEODESIC','METERS'); Projected uses planar."""
        fake_arcpy = _make_arcpy_stub()
        mod = _load_module("prop_r3_topo", SCRIPTS_DIR / "gdb_audit" / "audit_topology.py", {"arcpy": fake_arcpy})

        geo_sr = types.SimpleNamespace(type="Geographic", name="GCS_China_2000", factoryCode=4490)
        proj_sr = types.SimpleNamespace(type="Projected", name="CGCS2000_3_Degree_GK_Zone_38", factoryCode=4526)
        self.assertTrue(mod._is_geographic_sr(geo_sr))
        self.assertFalse(mod._is_geographic_sr(proj_sr))
        self.assertFalse(mod._is_geographic_sr(None))

        calls: list[tuple[str, str, str]] = []

        class _SpyGeom:
            area = 1e-6       # square degrees (must NOT be used when is_geo=True)
            length = 0.004    # degrees (must NOT be used when is_geo=True)

            def getArea(self, method, units):
                calls.append(("area", method, units))
                return 10695.69

            def getLength(self, method, units):
                calls.append(("length", method, units))
                return 414.7

        g = _SpyGeom()
        # Geographic CRS -> MUST call GEODESIC SQUAREMETERS / METERS
        self.assertAlmostEqual(mod._geom_area_m2(g, True), 10695.69, places=4)
        self.assertAlmostEqual(mod._geom_length_m(g, True), 414.7, places=4)
        self.assertEqual(calls, [("area", "GEODESIC", "SQUAREMETERS"), ("length", "GEODESIC", "METERS")])

        # Projected CRS -> MUST use planar .area / .length without calling getArea/getLength
        calls.clear()
        proj_g = types.SimpleNamespace(area=2500.0, length=200.0)
        self.assertAlmostEqual(mod._geom_area_m2(proj_g, False), 2500.0, places=4)
        self.assertAlmostEqual(mod._geom_length_m(proj_g, False), 200.0, places=4)
        self.assertEqual(mod._geom_area_m2(None, True), 0.0)
        self.assertEqual(mod._geom_length_m(None, True), 0.0)

        # _sum_fc_area_m2 dispatches SearchCursor field & geodesic calculation by SR type
        seen_fields: list[list[str]] = []

        class _GeoCur:
            def __enter__(self):
                return iter([(g,), (g,)])

            def __exit__(self, *a):
                return False

        class _ProjCur:
            def __enter__(self):
                return iter([(1234.5,), (565.5,)])

            def __exit__(self, *a):
                return False

        def _make_cur(_fc, flds):
            seen_fields.append(list(flds))
            return _GeoCur() if flds == ["SHAPE@"] else _ProjCur()

        fake_arcpy.da = types.SimpleNamespace(SearchCursor=_make_cur)
        with mock.patch.object(mod, "arcpy", fake_arcpy):
            geo_sum = mod._sum_fc_area_m2("fc_4490", sr=geo_sr)
            proj_sum = mod._sum_fc_area_m2("fc_4526", sr=proj_sr)
        self.assertAlmostEqual(geo_sum, 21391.38, places=4)
        self.assertAlmostEqual(proj_sum, 1800.0, places=4)
        self.assertEqual(seen_fields, [["SHAPE@"], ["SHAPE@AREA"]])

    def test_round3_audit_values_bsm_lowercase_whq_whh_base_checks(self):
        """#48 P2: audit_values.audit_bsm checks [6][7] run case-insensitively on whq*/whh* layers."""
        fake_arcpy = _make_arcpy_stub()
        mod = _load_module("prop_r3_av_bsm", SCRIPTS_DIR / "gdb_audit" / "audit_values.py", {"arcpy": fake_arcpy})

        rows_by_fc = {
            os.path.join("main.gdb", "whqLSWHBHX"): [("110101000000000099", "110101")],  # missing from base -> whq_in
            os.path.join("main.gdb", "whhLSWHBHX"): [("110101000000000001", "110101")],  # collides with base -> whh_notin
        }

        class _Cur:
            def __init__(self, fc):
                self._rows = rows_by_fc[fc]

            def __enter__(self):
                return iter(self._rows)

            def __exit__(self, *a):
                return False

        fake_arcpy.ListFeatureClasses = lambda feature_dataset=None: (
            ["whqLSWHBHX", "whhLSWHBHX"] if feature_dataset is None else []
        )
        fake_arcpy.ListDatasets = lambda *_a: []
        fake_arcpy.ListFields = lambda _fc: [types.SimpleNamespace(name="BSM"), types.SimpleNamespace(name="XZQDM")]
        fake_arcpy.GetCount_management = lambda _fc: types.SimpleNamespace(getOutput=lambda _i: "1")
        fake_arcpy.da = types.SimpleNamespace(SearchCursor=lambda fc, _flds: _Cur(fc))

        base_map = {"LSWHBHX": {"110101000000000001"}}
        with mock.patch.object(mod, "arcpy", fake_arcpy), contextlib.redirect_stdout(io.StringIO()):
            issues = mod.audit_bsm("main.gdb", base_map=base_map)

        self.assertEqual(len(issues["whq_in"]), 1)
        self.assertEqual(issues["whq_in"][0][0], "whqLSWHBHX")
        self.assertEqual(len(issues["whh_notin"]), 1)
        self.assertEqual(issues["whh_notin"][0][0], "whhLSWHBHX")

    def test_round3_old_to_new_rejects_bogus_6digit_under_changed_prefixes(self):
        """#48 P2: Fuzz bogus 6-digit codes under changed 4-digit prefixes -> (None, False); valid padded codes still work."""
        rng = random.Random(SEED + 1001)
        mod = _load_module("prop_r3_old2new", SCRIPTS_DIR / "ydyh" / "old_to_new.py")

        changed_4 = [k for k in mod.OLD2NEW_CODE if len(k) == 4]
        self.assertGreaterEqual(len(changed_4), 10)

        # Explicit counterexamples + 40 fuzzed bogus 6-digit codes
        bogus = ["060399", "060499", "020499", "220299", "230299", "230399", "131199"]
        while len(bogus) < 47:
            p4 = rng.choice(changed_4)
            suf = f"{rng.randint(1, 99):02d}"
            cand = p4 + suf
            if cand not in mod.YDYH_OLD and cand not in mod.YDYH_NEW and cand not in mod.OLD2NEW_CODE:
                bogus.append(cand)

        for code in bogus:
            self.assertEqual(mod.convert_code(code), (None, False), f"Bogus 6-digit code {code!r} was not rejected!")

        # Valid padded & genuine old 6-digit codes still convert cleanly
        self.assertEqual(mod.convert_code("060300"), ("060202", False))
        self.assertEqual(mod.convert_code("060400"), ("060203", False))
        self.assertEqual(mod.convert_code("230200"), ("2303", False))
        self.assertEqual(mod.convert_code("230300"), ("060102", False))
        self.assertEqual(mod.convert_code("090301"), ("0903", False))
        self.assertEqual(mod.convert_code("090302"), ("0903", False))


if __name__ == "__main__":
    unittest.main()
