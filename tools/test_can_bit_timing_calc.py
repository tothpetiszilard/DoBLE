#!/usr/bin/env python3
"""Unit tests for tools/can_bit_timing_calc.py."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))

import can_bit_timing_calc as calc  # noqa: E402


class TestCanFdCalculator(unittest.TestCase):
    def test_default_single_device(self) -> None:
        # default: 40 000 kHz, 5 000 ppm, 200 ns; 500k / 1M
        res = calc.calculate_canfd(
            [calc.DeviceSpec(40_000, 5_000, 200)],
            nominal_bitrate=500_000,
            data_bitrate=1_000_000,
        )
        self.assertTrue(res.is_valid)
        self.assertEqual(res.base_freq_khz, 40_000)
        self.assertEqual(res.system_tolerance_ppm, 10_000)
        self.assertEqual(res.system_node_delay_ns, 400)

        n = res.nominal
        assert n is not None
        self.assertEqual(n.bit_time, 80)
        self.assertEqual(n.tq_ns, 25.0)
        # df = 0.01 -> 13 * 80 / (100 + 1) = 10.297 -> ceil = 11
        self.assertEqual(n.tphase_seg1, 11)
        self.assertEqual(n.tphase_seg2, 11)
        self.assertEqual(n.tprop_seg, 57)
        self.assertEqual(n.sjw, 11)
        self.assertAlmostEqual(n.sample_point, 86.25)
        self.assertAlmostEqual(n.tprop_seg_ns, 1425.0)
        self.assertAlmostEqual(n.tbus_time_ns, 512.5)
        self.assertAlmostEqual(n.tbus_len_m, 102.5)

        d = res.data
        assert d is not None
        self.assertEqual(d.bit_time, 40)
        self.assertEqual(d.tprop_seg, 0)
        self.assertEqual(d.tphase_seg2, 19)
        self.assertEqual(d.tphase_seg1, 20)
        self.assertEqual(d.sjw, 19)
        self.assertAlmostEqual(d.sample_point, 52.5)

        self.assertEqual(res.tolerances.df1, 13750)
        self.assertEqual(res.tolerances.df2, 10690)
        self.assertEqual(res.tolerances.df3, 47500)
        self.assertEqual(res.tolerances.df4, 14085)
        self.assertEqual(res.tolerances.df5, 57927)
        self.assertEqual(len(res.devices), 1)
        self.assertTrue(res.devices[0].tolerance_ok)

    def test_multi_device_gcd_and_prescalers(self) -> None:
        devs = [
            calc.DeviceSpec(40_000, 500, 200),
            calc.DeviceSpec(80_000, 300, 150),
        ]
        res = calc.calculate_canfd(devs, nominal_bitrate=500_000, data_bitrate=2_000_000)
        self.assertTrue(res.is_valid)
        self.assertEqual(res.base_freq_khz, 40_000)
        self.assertEqual(res.system_tolerance_ppm, 1_000)
        self.assertEqual(res.system_node_delay_ns, 400)
        self.assertEqual(len(res.devices), 2)

        dev80 = res.devices[1]
        self.assertEqual(dev80.nominal.bit_time, 160)
        self.assertEqual(dev80.data.bit_time, 40)
        # 80 MHz / 40 MHz = 2x factor, so prescaler 2 must be valid and preserve exact SP
        self.assertIn(2, dev80.valid_nominal_prescalers)
        self.assertIn(2, dev80.valid_data_prescalers)

        # Verify sample point is preserved when selecting prescaler 2 on 80 MHz device
        devs2 = [
            calc.DeviceSpec(40_000, 500, 200, 1, 1),
            calc.DeviceSpec(80_000, 300, 150, 2, 2),
        ]
        res2 = calc.calculate_canfd(devs2, nominal_bitrate=500_000, data_bitrate=2_000_000)
        self.assertEqual(res2.devices[0].nominal.sample_point, res2.devices[1].nominal.sample_point)
        self.assertEqual(res2.devices[0].data.sample_point, res2.devices[1].data.sample_point)

    def test_prescaler_ratio_iso_vs_strict_(self) -> None:
        devs = [calc.DeviceSpec(80_000, 500, 200, nominal_prescaler=2, data_prescaler=1)]
        res_iso = calc.calculate_canfd(
            devs, 500_000, 2_000_000, nominal_sjw=4, strict_prescaler_ratio=False
        )
        res_strict = calc.calculate_canfd(
            devs, 500_000, 2_000_000, nominal_sjw=4, strict_prescaler_ratio=True
        )
        self.assertEqual(res_iso.devices[0].nominal.prescaler, 2)
        self.assertEqual(res_iso.devices[0].data.prescaler, 1)
        # ISO 11898-1 penalizes BRP_N > BRP_D in df5
        self.assertLess(res_iso.devices[0].tolerances.df5, res_strict.devices[0].tolerances.df5)

    def test_zero_tolerance_no_crash(self) -> None:
        res = calc.calculate_canfd([calc.DeviceSpec(40_000, 0, 200)], 500_000, 2_000_000)
        self.assertTrue(res.is_valid)
        assert res.nominal is not None
        self.assertGreaterEqual(res.nominal.tphase_seg2, 2)

    def test_error_conditions(self) -> None:
        # Data bitrate < nominal bitrate
        res1 = calc.calculate_canfd([calc.DeviceSpec(40_000, 500, 200)], 1_000_000, 500_000)
        self.assertFalse(res1.is_valid)
        self.assertTrue(res1.errors["inputs"])

        # Non-integer bit time at base frequency
        res2 = calc.calculate_canfd([calc.DeviceSpec(40_000, 500, 200)], 333_333, 1_000_000)
        self.assertFalse(res2.is_valid)
        self.assertTrue(res2.errors["inputs"])


class TestStandardCanCalculator(unittest.TestCase):
    def test_sja1000_16mhz_250kbps(self) -> None:
        rows = calc.calculate_standard_can(16.0, 250.0, 0.0, "sja1000")
        self.assertTrue(len(rows) > 0)
        # Check known exact SJA1000 solution: BRP=2, BTQ=16, T1=14, T2=2, SJW=1 -> BTR0=01, BTR1=1c
        match = [r for r in rows if r.prescaler == 2 and r.t1 == 14 and r.t2 == 2 and r.sjw == 1]
        self.assertEqual(len(match), 1)
        self.assertEqual(match[0].registers["BTR0"], "01")
        self.assertEqual(match[0].registers["BTR1"], "1c")
        self.assertAlmostEqual(match[0].sample_point_pct, 87.5)
        self.assertEqual(match[0].error_pct, 0.0)

    def test_mcp2510_and_m16c_registers(self) -> None:
        mcp = calc.calculate_standard_can(16.0, 250.0, 0.0, "mcp2510")
        self.assertTrue(any(set(r.registers.keys()) == {"CNF1", "CNF2", "CNF3"} for r in mcp))
        m16c = calc.calculate_standard_can(16.0, 250.0, 0.0, "m16c")
        self.assertTrue(any(len(r.registers["CxCONR"]) == 4 for r in m16c))

    def test_flexcan_40mhz_500kbps(self) -> None:
        rows = calc.calculate_standard_can(40.0, 500.0, 0.0, "flexcan", enforce_sjw_le_t2=True)
        self.assertTrue(len(rows) > 0)
        # 40 MHz / 500 kbps = 80 -> BRP=5, BTQ=16 (or BRP=4, BTQ=20)
        match = [r for r in rows if r.prescaler == 5 and r.btq == 16 and r.t1 == 14 and r.t2 == 2]
        self.assertTrue(len(match) > 0)
        for r in rows:
            self.assertLessEqual(r.sjw, r.t2)


class TestCli(unittest.TestCase):
    def test_cli_canfd_json(self) -> None:
        proc = subprocess.run(
            [
                sys.executable,
                str(TOOLS_DIR / "can_bit_timing_calc.py"),
                "canfd",
                "-d",
                "40000:5000:200",
                "--nbr",
                "500000",
                "--dbr",
                "1000000",
                "--json",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        data = json.loads(proc.stdout)
        self.assertEqual(data["base_freq_khz"], 40_000)
        self.assertEqual(data["tolerances"]["df1"], 13750)

    def test_cli_can_text(self) -> None:
        proc = subprocess.run(
            [
                sys.executable,
                str(TOOLS_DIR / "can_bit_timing_calc.py"),
                "can",
                "--clock",
                "16",
                "--bitrate",
                "250",
                "--controller",
                "sja1000",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("BTR0", proc.stdout)
        self.assertIn("1c", proc.stdout)


if __name__ == "__main__":
    unittest.main()
