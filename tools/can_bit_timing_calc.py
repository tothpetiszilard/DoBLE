#!/usr/bin/env python3
"""CAN & CAN FD Bit Timing Calculator (CLI + Tkinter GUI).

Usage:
  python3 tools/can_bit_timing_calc.py                  # Launch GUI
  python3 tools/can_bit_timing_calc.py --gui            # Launch GUI
  python3 tools/can_bit_timing_calc.py canfd --help     # CAN FD CLI
  python3 tools/can_bit_timing_calc.py can --help       # Standard CAN CLI
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import io
import json
import math
import sys
from typing import Dict, List, Optional, Sequence, Tuple
from urllib.parse import parse_qs, urlencode, urlparse


def _js_round(value: float) -> int:
    """Match JavaScript Math.round() (round half toward +infinity)."""
    return int(math.floor(value + 0.5))


def _format_thousands(value: int) -> str:
    return f"{value:,}".replace(",", " ")


def _gcd_list(values: Sequence[int]) -> int:
    if not values:
        return -1
    result = values[0]
    for v in values[1:]:
        result = math.gcd(result, v)
    return result


# ---------------------------------------------------------------------------
# CAN FD Data Models & Calculation Engine
# ---------------------------------------------------------------------------

@dataclasses.dataclass
class DeviceSpec:
    """Single CAN FD device clock/delay specification."""

    freq_khz: int
    tolerance_ppm: int
    node_delay_ns: int
    nominal_prescaler: int = 1
    data_prescaler: int = 1


@dataclasses.dataclass
class BitTimingConfig:
    """Bit timing parameters for one phase (nominal or data)."""

    freq_khz: int
    tolerance_ppm: int
    rate_bps: int
    node_delay_ns: int
    prescaler: int = 1
    tq_ns: float = 0.0
    tprop_seg_ns: float = 0.0
    tbus_time_ns: float = 0.0
    tbus_len_m: float = 0.0
    bit_time: float = 0.0
    tsync_seg: int = 1
    tprop_seg: int = 0
    tphase_seg1: int = 0
    tphase_seg2: int = 0
    sjw: int = 0
    sample_point: float = 0.0

    @property
    def tseg1(self) -> int:
        return self.tprop_seg + self.tphase_seg1


@dataclasses.dataclass
class ToleranceResult:
    """The five ISO 11898-1 / Bosch CAN FD oscillator tolerance limits (2*df, ppm)."""

    df1: int = 0
    df2: int = 0
    df3: int = 0
    df4: int = 0
    df5: int = 0

    def as_dict(self) -> Dict[str, int]:
        return {
            "df1": self.df1,
            "df2": self.df2,
            "df3": self.df3,
            "df4": self.df4,
            "df5": self.df5,
        }


@dataclasses.dataclass
class DeviceTimingResult:
    """Per-device transformed nominal/data timing parameters and tolerances."""

    device: DeviceSpec
    nominal: BitTimingConfig
    data: BitTimingConfig
    valid_nominal_prescalers: List[int]
    valid_data_prescalers: List[int]
    tolerances: ToleranceResult
    system_tolerance_ppm: int

    @property
    def tolerance_ok(self) -> bool:
        t = self.tolerances
        s = self.system_tolerance_ppm
        return min(t.df1, t.df2, t.df3, t.df4, t.df5) >= s


@dataclasses.dataclass
class CanFdSystemResult:
    """Full CAN FD system calculation result."""

    base_freq_khz: int
    system_tolerance_ppm: int
    system_node_delay_ns: int
    nominal: Optional[BitTimingConfig]
    data: Optional[BitTimingConfig]
    tolerances: ToleranceResult
    devices: List[DeviceTimingResult]
    errors: Dict[str, List[str]]
    ok_messages: List[str]

    @property
    def is_valid(self) -> bool:
        return not any(self.errors.values())

    def all_errors(self) -> List[str]:
        out: List[str] = []
        for key in ("devices", "inputs", "nominal", "data"):
            out.extend(self.errors.get(key, []))
        return out


def _init_btc(
    freq_khz: int, tolerance_ppm: int, rate_bps: int, node_delay_ns: int
) -> BitTimingConfig:
    bit_time = freq_khz / (rate_bps / 1000.0)
    tq_ns = (1.0 / freq_khz) * 1_000_000.0
    return BitTimingConfig(
        freq_khz=freq_khz,
        tolerance_ppm=tolerance_ppm,
        rate_bps=rate_bps,
        node_delay_ns=node_delay_ns,
        prescaler=1,
        tq_ns=tq_ns,
        bit_time=bit_time,
        tsync_seg=1,
    )


def _calc_tprop_seg(btc: BitTimingConfig) -> BitTimingConfig:
    btc.tprop_seg = int(btc.bit_time) - btc.tsync_seg - btc.tphase_seg1 - btc.tphase_seg2
    btc.tprop_seg_ns = btc.tprop_seg * btc.tq_ns
    btc.tbus_time_ns = (btc.tprop_seg_ns - btc.node_delay_ns) / 2.0
    btc.tbus_len_m = btc.tbus_time_ns / 5.0
    return btc


def _calc_sample_point(btc: BitTimingConfig) -> BitTimingConfig:
    btc.sjw = min(btc.tphase_seg1, btc.tphase_seg2)
    total = btc.tsync_seg + btc.tprop_seg + btc.tphase_seg1 + btc.tphase_seg2
    if total > 0:
        sp = (btc.tsync_seg + btc.tprop_seg + btc.tphase_seg1) / total * 100.0
        btc.sample_point = _js_round(sp * 100.0) / 100.0
    else:
        btc.sample_point = 0.0
    return btc


def _calc_tphase_from_df2(btc_n: BitTimingConfig) -> BitTimingConfig:
    df = btc_n.tolerance_ppm / 1_000_000.0
    if df <= 0.0:
        tphase_seg = 2.0
    else:
        tphase_seg = (13.0 * btc_n.bit_time * df) / (1.0 + df)
        if 0.0 < tphase_seg < 2.0:
            tphase_seg = 2.0
    btc_n.tphase_seg1 = int(math.ceil(tphase_seg))
    btc_n.tphase_seg2 = btc_n.tphase_seg1
    return btc_n


def _calc_tphase_from_df4(btc_n: BitTimingConfig, btc_d: BitTimingConfig) -> int:
    df = btc_n.tolerance_ppm / 1_000_000.0
    if df <= 0.0:
        return 0
    d_n_ratio = btc_d.prescaler / btc_n.prescaler
    min_tphase_n = min(btc_n.tphase_seg1, btc_n.tphase_seg2)
    val = (7.0 * btc_n.bit_time + 6.0 * btc_d.bit_time - (min_tphase_n / df)) / d_n_ratio
    return int(math.ceil(val))


def _calc_tphase_from_df5(btc_n: BitTimingConfig, btc_d: BitTimingConfig) -> int:
    df = btc_d.tolerance_ppm / 1_000_000.0
    if df >= 1.0:
        return int(btc_d.bit_time)
    n_d_ratio = btc_n.prescaler / btc_d.prescaler
    max_r = max(0.0, n_d_ratio - 1.0)
    val = (
        df * ((2.0 * btc_n.bit_time - btc_n.tphase_seg2) * n_d_ratio + 4.0 * btc_d.bit_time)
        + max_r
    ) / (1.0 - df)
    return int(math.ceil(val))


def calculate_canfd_tolerances(
    btc_n: BitTimingConfig,
    btc_d: BitTimingConfig,
    *,
    strict_prescaler_ratio: bool = False,
) -> ToleranceResult:
    """Compute the 5 CAN FD oscillator tolerance limits (2*df1..2*df5) in ppm."""
    min_tphase_n = min(btc_n.tphase_seg1, btc_n.tphase_seg2)

    df1 = btc_n.sjw / (10.0 * btc_n.bit_time) if btc_n.bit_time > 0 else 0.0
    denom2 = 13.0 * btc_n.bit_time - btc_n.tphase_seg2
    df2 = min_tphase_n / denom2 if denom2 > 0 else 0.0
    df3 = btc_d.sjw / (10.0 * btc_d.bit_time) if btc_d.bit_time > 0 else 0.0

    if strict_prescaler_ratio:
        d_n_ratio = 1.0
        n_d_ratio = 1.0
    else:
        d_n_ratio = btc_d.prescaler / btc_n.prescaler
        n_d_ratio = btc_n.prescaler / btc_d.prescaler

    denom4 = 6.0 * btc_d.bit_time - btc_d.tphase_seg2 * d_n_ratio + 7.0 * btc_n.bit_time
    df4 = min_tphase_n / denom4 if denom4 > 0 else 0.0

    denom5 = (
        (2.0 * btc_n.bit_time - btc_n.tphase_seg2) * n_d_ratio
        + btc_d.tphase_seg2
        + 4.0 * btc_d.bit_time
    )
    df5 = (btc_d.sjw - max(0.0, n_d_ratio - 1.0)) / denom5 if denom5 > 0 else 0.0

    return ToleranceResult(
        df1=_js_round(df1 * 1_000_000.0),
        df2=_js_round(df2 * 1_000_000.0),
        df3=_js_round(df3 * 1_000_000.0),
        df4=_js_round(df4 * 1_000_000.0),
        df5=_js_round(df5 * 1_000_000.0),
    )


def calculate_valid_prescalers(btc_at_ps1: BitTimingConfig, max_prescaler: int = 32) -> List[int]:
    """Return prescalers in 1..max_prescaler that preserve the exact sample point."""
    tseg1 = btc_at_ps1.tprop_seg + btc_at_ps1.tphase_seg1
    tseg2 = btc_at_ps1.tphase_seg2
    prescalers = [1]
    for ps in range(2, max_prescaler + 1):
        if ps > tseg2:
            break
        if tseg2 % ps == 0:
            num = 1 + tseg1 - ps
            if num > 0 and num % ps == 0:
                prescalers.append(ps)
    return prescalers


def _convert_btc(btc: BitTimingConfig, clk_factor: int, prescaler: int) -> BitTimingConfig:
    new_btc = dataclasses.replace(btc)
    new_btc.freq_khz = btc.freq_khz * clk_factor
    new_btc.prescaler = prescaler
    new_btc.tq_ns = (1.0 / new_btc.freq_khz) * 1_000_000.0 * prescaler
    new_btc.bit_time = (btc.bit_time * clk_factor) / prescaler
    new_btc.tphase_seg2 = int(round((btc.tphase_seg2 * clk_factor) / prescaler))
    new_btc.tphase_seg1 = int(round((btc.tphase_seg1 * clk_factor) / prescaler))
    new_btc.tprop_seg = (
        int(round(new_btc.bit_time))
        - new_btc.tsync_seg
        - new_btc.tphase_seg1
        - new_btc.tphase_seg2
    )
    new_btc.tprop_seg_ns = new_btc.tprop_seg * new_btc.tq_ns
    new_btc.tbus_time_ns = (new_btc.tprop_seg_ns - new_btc.node_delay_ns) / 2.0
    new_btc.tbus_len_m = new_btc.tbus_time_ns / 5.0
    return _calc_sample_point(new_btc)


def _check_minimum_config(
    btc_n: BitTimingConfig, btc_d: BitTimingConfig, errors: Dict[str, List[str]]
) -> bool:
    ok = True
    checks = [
        ("nominal", btc_n.prescaler < 1, f"Nominal prescaler too small ({btc_n.prescaler} < 1)"),
        ("data", btc_d.prescaler < 1, f"Data prescaler too small ({btc_d.prescaler} < 1)"),
        ("nominal", btc_n.tsync_seg < 1, f"Nominal Tsync_seg too small ({btc_n.tsync_seg} < 1)"),
        ("data", btc_d.tsync_seg < 1, f"Data Tsync_seg too small ({btc_d.tsync_seg} < 1)"),
        ("nominal", btc_n.tprop_seg < 1, f"Nominal Tprop_seg too small ({btc_n.tprop_seg} < 1)"),
        ("data", btc_d.tprop_seg < 0, f"Data Tprop_seg too small ({btc_d.tprop_seg} < 0)"),
        ("nominal", btc_n.tphase_seg1 < 1, f"Nominal Tphase_seg1 too small ({btc_n.tphase_seg1} < 1)"),
        ("data", btc_d.tphase_seg1 < 1, f"Data Tphase_seg1 too small ({btc_d.tphase_seg1} < 1)"),
        ("nominal", btc_n.tphase_seg2 < 2, f"Nominal Tphase_seg2 too small ({btc_n.tphase_seg2} < 2)"),
        ("data", btc_d.tphase_seg2 < 2, f"Data Tphase_seg2 too small ({btc_d.tphase_seg2} < 2)"),
        ("nominal", btc_n.sjw < 1, f"Nominal SJW too small ({btc_n.sjw} < 1)"),
        ("data", btc_d.sjw < 1, f"Data SJW too small ({btc_d.sjw} < 1)"),
        ("nominal", btc_n.tbus_time_ns < 0, f"Nominal Tbus_time is negative ({btc_n.tbus_time_ns:g} ns)"),
    ]
    for section, failed, msg in checks:
        if failed:
            errors[section].append(msg)
            ok = False
    return ok


def _check_minimum_tolerance(
    sys_tol: int, tol: ToleranceResult, errors: Dict[str, List[str]]
) -> bool:
    ok = True
    checks = [
        ("nominal", "df1", tol.df1),
        ("nominal", "df2", tol.df2),
        ("data", "df3", tol.df3),
        ("data", "df4", tol.df4),
        ("data", "df5", tol.df5),
    ]
    for section, name, limit in checks:
        if sys_tol > limit:
            errors[section].append(
                f"The system tolerance ({_format_thousands(sys_tol)} ppm) is more than "
                f"2*{name} allows ({limit} ppm)."
            )
            ok = False
    return ok


def calculate_canfd(
    devices: Sequence[DeviceSpec],
    nominal_bitrate: int,
    data_bitrate: int,
    *,
    nominal_sjw: Optional[int] = None,
    data_tphase_seg1: Optional[int] = None,
    strict_prescaler_ratio: bool = False,
) -> CanFdSystemResult:
    """Run the full CAN FD bit timing calculation."""
    errors: Dict[str, List[str]] = {"devices": [], "inputs": [], "nominal": [], "data": []}
    ok_messages: List[str] = []

    if not devices:
        errors["devices"].append("Add at least one CAN device.")
    for idx, dev in enumerate(devices):
        if dev.freq_khz <= 0:
            errors["devices"].append(f"Device #{idx + 1}: clock frequency must be > 0 kHz.")
        if dev.tolerance_ppm < 0:
            errors["devices"].append(f"Device #{idx + 1}: clock tolerance must be >= 0 ppm.")
        if dev.node_delay_ns < 0:
            errors["devices"].append(f"Device #{idx + 1}: node delay must be >= 0 ns.")

    if nominal_bitrate <= 0:
        errors["inputs"].append("Enter a nominal bit rate (> 0 bit/s).")
    if data_bitrate <= 0:
        errors["inputs"].append("Enter a data bit rate (> 0 bit/s).")

    if any(errors.values()):
        return CanFdSystemResult(
            base_freq_khz=-1,
            system_tolerance_ppm=0,
            system_node_delay_ns=0,
            nominal=None,
            data=None,
            tolerances=ToleranceResult(),
            devices=[],
            errors=errors,
            ok_messages=[],
        )

    base_freq = _gcd_list([d.freq_khz for d in devices])
    sys_tol = max(d.tolerance_ppm for d in devices) * 2
    sys_delay = max(d.node_delay_ns for d in devices) * 2

    # --- Nominal phase at base frequency ---
    btc_n = _init_btc(base_freq, sys_tol, nominal_bitrate, sys_delay)
    if btc_n.bit_time != round(btc_n.bit_time):
        errors["inputs"].append(
            f"The nominal bit rate does not give a whole number of time quanta at the "
            f"base frequency ({btc_n.bit_time:g}). Choose a bit rate the base frequency divides evenly."
        )
        return CanFdSystemResult(
            base_freq_khz=base_freq,
            system_tolerance_ppm=sys_tol,
            system_node_delay_ns=sys_delay,
            nominal=btc_n,
            data=None,
            tolerances=ToleranceResult(),
            devices=[],
            errors=errors,
            ok_messages=[],
        )

    if nominal_sjw is not None:
        btc_n.tphase_seg1 = nominal_sjw
        btc_n.tphase_seg2 = nominal_sjw
        _calc_tprop_seg(btc_n)
        _calc_sample_point(btc_n)
    else:
        _calc_tphase_from_df2(btc_n)
        _calc_tprop_seg(btc_n)
        _calc_sample_point(btc_n)
        while btc_n.tbus_time_ns < 5.0 and btc_n.tphase_seg2 > 2:
            btc_n.tphase_seg1 -= 1
            btc_n.tphase_seg2 -= 1
            _calc_tprop_seg(btc_n)
            _calc_sample_point(btc_n)
        _calc_tprop_seg(btc_n)
        _calc_sample_point(btc_n)

    # --- Data phase at base frequency ---
    btc_d = _init_btc(base_freq, sys_tol, data_bitrate, sys_delay)
    if btc_n.rate_bps > btc_d.rate_bps:
        errors["inputs"].append(
            f"The data bit rate must not be lower than the nominal bit rate "
            f"({_format_thousands(btc_d.rate_bps)} < {_format_thousands(btc_n.rate_bps)})."
        )
        return CanFdSystemResult(
            base_freq_khz=base_freq,
            system_tolerance_ppm=sys_tol,
            system_node_delay_ns=sys_delay,
            nominal=btc_n,
            data=btc_d,
            tolerances=ToleranceResult(),
            devices=[],
            errors=errors,
            ok_messages=[],
        )

    if btc_d.bit_time != round(btc_d.bit_time):
        errors["inputs"].append(
            f"The data bit rate does not give a whole number of time quanta at the "
            f"base frequency ({btc_d.bit_time:g}). Choose a bit rate the base frequency divides evenly."
        )
        return CanFdSystemResult(
            base_freq_khz=base_freq,
            system_tolerance_ppm=sys_tol,
            system_node_delay_ns=sys_delay,
            nominal=btc_n,
            data=btc_d,
            tolerances=ToleranceResult(),
            devices=[],
            errors=errors,
            ok_messages=[],
        )

    btc_d.tprop_seg = 0
    if data_tphase_seg1 is not None:
        btc_d.tphase_seg1 = data_tphase_seg1
        btc_d.tphase_seg2 = int(btc_d.bit_time) - btc_d.tsync_seg - btc_d.tprop_seg - btc_d.tphase_seg1
    else:
        min_tphase_seg2 = _calc_tphase_from_df4(btc_n, btc_d)
        if min_tphase_seg2 < 2:
            min_tphase_seg2 = _calc_tphase_from_df5(btc_n, btc_d)
            if min_tphase_seg2 < 2:
                min_tphase_seg2 = 2
        half_tphase2 = int(math.floor((btc_d.bit_time - btc_d.tsync_seg - btc_d.tprop_seg) / 2.0))
        btc_d.tphase_seg2 = max(half_tphase2, min_tphase_seg2)
        btc_d.tphase_seg1 = int(btc_d.bit_time) - btc_d.tsync_seg - btc_d.tprop_seg - btc_d.tphase_seg2
    _calc_sample_point(btc_d)

    tolerances = calculate_canfd_tolerances(
        btc_n, btc_d, strict_prescaler_ratio=strict_prescaler_ratio
    )

    cfg_ok = _check_minimum_config(btc_n, btc_d, errors)
    tol_ok = _check_minimum_tolerance(sys_tol, tolerances, errors)
    if cfg_ok:
        ok_messages.append("Time segments minimum configuration is ok at base frequency.")
    if tol_ok:
        ok_messages.append("Tolerance is within limits at base frequency.")

    # --- Per-device parameter transformation ---
    device_results: List[DeviceTimingResult] = []
    if cfg_ok and tol_ok:
        for dev in devices:
            clk_factor = dev.freq_khz // base_freq
            nom_ps1 = _convert_btc(btc_n, clk_factor, 1)
            dat_ps1 = _convert_btc(btc_d, clk_factor, 1)
            valid_n_ps = calculate_valid_prescalers(nom_ps1)
            valid_d_ps = calculate_valid_prescalers(dat_ps1)
            n_ps = dev.nominal_prescaler if dev.nominal_prescaler in valid_n_ps else valid_n_ps[-1]
            d_ps = dev.data_prescaler if dev.data_prescaler in valid_d_ps else valid_d_ps[-1]
            nom_dev = _convert_btc(btc_n, clk_factor, n_ps)
            dat_dev = _convert_btc(btc_d, clk_factor, d_ps)
            dev_tol = calculate_canfd_tolerances(
                nom_dev, dat_dev, strict_prescaler_ratio=strict_prescaler_ratio
            )
            device_results.append(
                DeviceTimingResult(
                    device=dataclasses.replace(dev, nominal_prescaler=n_ps, data_prescaler=d_ps),
                    nominal=nom_dev,
                    data=dat_dev,
                    valid_nominal_prescalers=valid_n_ps,
                    valid_data_prescalers=valid_d_ps,
                    tolerances=dev_tol,
                    system_tolerance_ppm=sys_tol,
                )
            )

    return CanFdSystemResult(
        base_freq_khz=base_freq,
        system_tolerance_ppm=sys_tol,
        system_node_delay_ns=sys_delay,
        nominal=btc_n,
        data=btc_d,
        tolerances=tolerances,
        devices=device_results,
        errors=errors,
        ok_messages=ok_messages,
    )


# ---------------------------------------------------------------------------
# Standard CAN (Classical CAN) Calculation Engine 
# ---------------------------------------------------------------------------

STANDARD_CAN_CONTROLLERS: Dict[str, Dict[str, object]] = {
    "sja1000": {
        "label": "SJA1000 (clock/2)",
        "clock_div": 2,
        "max_prescaler": 64,
        "reg_cols": ("BTR0", "BTR1"),
    },
    "82527": {
        "label": "Intel 82527 (clock/2)",
        "clock_div": 2,
        "max_prescaler": 64,
        "reg_cols": ("BTR0", "BTR1"),
    },
    "mcp2510": {
        "label": "MCP2510 / MCP2515 (clock/2)",
        "clock_div": 2,
        "max_prescaler": 64,
        "reg_cols": ("CNF1", "CNF2", "CNF3"),
    },
    "m16c": {
        "label": "Renesas M16C (clock/2)",
        "clock_div": 2,
        "max_prescaler": 16,
        "reg_cols": ("CxCONR",),
    },
    "flexcan": {
        "label": "NXP FlexCAN / MKW36 (clock/1)",
        "clock_div": 1,
        "max_prescaler": 256,
        "reg_cols": ("PRESDIV", "PROP", "PSEG1", "PSEG2", "CTRL1"),
    },
}


@dataclasses.dataclass
class StandardCanRow:
    """Single valid Classical CAN bit timing solution."""

    prescaler: int
    t1: int  # Includes Sync_Seg=1
    t2: int
    btq: int
    sample_point_pct: float
    sjw: int
    actual_bitrate_kbps: float
    error_pct: float
    registers: Dict[str, str]


def calculate_standard_can(
    clock_mhz: float,
    bitrate_kbps: float,
    tolerance_pct: float = 0.0,
    controller: str = "sja1000",
    *,
    enforce_sjw_le_t2: bool = False,
) -> List[StandardCanRow]:
    """Calculate Classical CAN bit timing solutions."""
    ctrl_key = controller.lower()
    if ctrl_key not in STANDARD_CAN_CONTROLLERS:
        raise ValueError(
            f"Unknown controller '{controller}'. Choose from: {', '.join(STANDARD_CAN_CONTROLLERS)}"
        )
    if clock_mhz <= 0 or bitrate_kbps <= 0:
        raise ValueError("Clock frequency and bit rate must be > 0.")

    spec = STANDARD_CAN_CONTROLLERS[ctrl_key]
    clock_hz = clock_mhz * 1_000_000.0
    bitrate_bps = bitrate_kbps * 1_000.0
    tolerance = tolerance_pct / 100.0
    max_prescaler = int(spec["max_prescaler"])  # type: ignore[arg-type]
    clock_div = int(spec["clock_div"])  # type: ignore[arg-type]

    tmp = clock_hz / bitrate_bps / clock_div
    rows: List[StandardCanRow] = []

    for presc in range(1, max_prescaler + 1):
        tmp2 = tmp / presc
        btq = _js_round(tmp2)
        if not (4 <= btq <= 32):
            continue
        err = -(tmp2 / btq - 1.0)
        err = _js_round(err * 10_000.0) / 10_000.0
        if abs(err) > tolerance + 1e-12:
            continue

        for t1 in range(3, 18):
            t2 = btq - t1
            if t1 < t2 or t2 > 8 or t2 < 2:
                continue
            max_sjw = min(4, t2) if enforce_sjw_le_t2 else 4
            for sjw in range(1, max_sjw + 1):
                sp = _js_round((t1 / btq) * 10_000.0) / 100.0
                actual_kbps = _js_round(bitrate_bps * (1.0 - err)) / 1000.0
                err_pct = _js_round(-err * 10_000.0) / 100.0

                regs: Dict[str, str]
                if ctrl_key in ("sja1000", "82527"):
                    btr0 = (presc - 1) + (sjw - 1) * 64
                    btr1 = (t1 - 2) + (t2 - 1) * 16
                    regs = {"BTR0": f"{btr0 & 0xFF:02x}", "BTR1": f"{btr1 & 0xFF:02x}"}
                elif ctrl_key == "mcp2510":
                    prop = _js_round(t1 / 2.0)
                    phase = t1 - prop
                    cnf1 = (presc - 1) + (sjw - 1) * 64
                    cnf2 = (prop - 2) + (phase - 1) * 8 + 128
                    cnf3 = t2 - 1
                    regs = {
                        "CNF1": f"{cnf1 & 0xFF:02x}",
                        "CNF2": f"{cnf2 & 0xFF:02x}",
                        "CNF3": f"{cnf3 & 0xFF:02x}",
                    }
                elif ctrl_key == "m16c":
                    prop = _js_round(t1 / 2.0)
                    phase = t1 - prop
                    btr0 = (presc - 1) + (prop - 1) * 32
                    btr1 = (phase - 2) + (t2 - 1) * 8 + (sjw - 1) * 64
                    cxconr = btr0 + btr1 * 256
                    regs = {"CxCONR": f"{cxconr & 0xFFFF:04x}"}
                else:  # flexcan (1x clock; T1 includes Sync_Seg=1 -> Tseg1 = t1 - 1)
                    tseg1 = t1 - 1
                    prop = max(1, min(8, _js_round(tseg1 / 2.0)))
                    pseg1 = tseg1 - prop
                    if not (1 <= pseg1 <= 8):
                        continue
                    ctrl1 = (
                        ((presc - 1) << 24)
                        | ((sjw - 1) << 22)
                        | ((pseg1 - 1) << 19)
                        | ((t2 - 1) << 16)
                        | (prop - 1)
                    )
                    regs = {
                        "PRESDIV": str(presc - 1),
                        "PROP": str(prop - 1),
                        "PSEG1": str(pseg1 - 1),
                        "PSEG2": str(t2 - 1),
                        "CTRL1": f"0x{ctrl1:08X}",
                    }

                rows.append(
                    StandardCanRow(
                        prescaler=presc,
                        t1=t1,
                        t2=t2,
                        btq=btq,
                        sample_point_pct=sp,
                        sjw=sjw,
                        actual_bitrate_kbps=actual_kbps,
                        error_pct=err_pct,
                        registers=regs,
                    )
                )
    return rows


# ---------------------------------------------------------------------------
# Formatting & CSV Export
# ---------------------------------------------------------------------------

def _format_table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))
    sep = "+-" + "-+-".join("-" * w for w in widths) + "-+"
    fmt = "| " + " | ".join(f"{{:>{w}}}" for w in widths) + " |"
    lines = [sep, fmt.format(*headers), sep]
    for row in rows:
        lines.append(fmt.format(*row))
    lines.append(sep)
    return "\n".join(lines)


def format_canfd_text(result: CanFdSystemResult) -> str:
    lines: List[str] = []
    lines.append("=== CAN FD Bit Timing Summary ===")
    lines.append(f"Base Frequency      : {_format_thousands(result.base_freq_khz)} kHz")
    lines.append(f"System Tolerance    : {_format_thousands(result.system_tolerance_ppm)} ppm")
    lines.append(f"System Node Delay   : {_format_thousands(result.system_node_delay_ns)} ns")

    if result.all_errors():
        lines.append("\n[ERRORS]")
        for msg in result.all_errors():
            lines.append(f"  - {msg}")
    elif result.ok_messages:
        lines.append("\n[OK] " + " ".join(result.ok_messages))

    if result.nominal is not None:
        n = result.nominal
        lines.append(
            f"\n--- Nominal Bit Configuration ({_format_thousands(n.rate_bps)} bit/s @ "
            f"{_format_thousands(n.freq_khz)} kHz) ---"
        )
        lines.append(
            _format_table(
                [
                    "Tq(ns)", "Tprop(ns)", "Tbus(ns)", "Cable(m)", "BRP", "BT(Tq)",
                    "Sync", "Prop", "PS1", "PS2", "SJW", "SP(%)", "2*df1", "2*df2",
                ],
                [[
                    f"{n.tq_ns:g}", f"{n.tprop_seg_ns:g}", f"{n.tbus_time_ns:g}",
                    f"{n.tbus_len_m:g}", str(n.prescaler), f"{n.bit_time:g}",
                    str(n.tsync_seg), str(n.tprop_seg), str(n.tphase_seg1),
                    str(n.tphase_seg2), str(n.sjw), f"{n.sample_point:g}",
                    str(result.tolerances.df1), str(result.tolerances.df2),
                ]],
            )
        )

    if result.data is not None:
        d = result.data
        lines.append(
            f"\n--- Data Bit Configuration ({_format_thousands(d.rate_bps)} bit/s @ "
            f"{_format_thousands(d.freq_khz)} kHz) ---"
        )
        lines.append(
            _format_table(
                [
                    "Tq(ns)", "BRP", "BT(Tq)", "Sync", "Prop", "PS1", "PS2",
                    "SJW", "SP(%)", "2*df3", "2*df4", "2*df5",
                ],
                [[
                    f"{d.tq_ns:g}", str(d.prescaler), f"{d.bit_time:g}",
                    str(d.tsync_seg), str(d.tprop_seg), str(d.tphase_seg1),
                    str(d.tphase_seg2), str(d.sjw), f"{d.sample_point:g}",
                    str(result.tolerances.df3), str(result.tolerances.df4),
                    str(result.tolerances.df5),
                ]],
            )
        )

    if result.devices:
        lines.append("\n--- Individual Device Bus Timing Parameters ---")
        dev_rows = []
        for dr in result.devices:
            n = dr.nominal
            d = dr.data
            t = dr.tolerances
            s = dr.system_tolerance_ppm
            mark = lambda v: f"{v}!" if v < s else str(v)
            dev_rows.append([
                _format_thousands(dr.device.freq_khz),
                f"{n.tprop_seg}+{n.tphase_seg1}={n.tseg1}",
                str(n.tphase_seg2),
                str(n.sjw),
                f"{n.sample_point:g}%",
                f"{n.prescaler} {dr.valid_nominal_prescalers}",
                str(d.tseg1),
                str(d.tphase_seg2),
                str(d.sjw),
                f"{d.sample_point:g}%",
                f"{d.prescaler} {dr.valid_data_prescalers}",
                str(s),
                mark(t.df1),
                mark(t.df2),
                mark(t.df3),
                mark(t.df4),
                mark(t.df5),
            ])
        lines.append(
            _format_table(
                [
                    "Freq(kHz)", "N.Tseg1", "N.Tseg2", "N.SJW", "N.SP", "N.BRP(valid)",
                    "D.Tseg1", "D.Tseg2", "D.SJW", "D.SP", "D.BRP(valid)",
                    "Sys(ppm)", "df1", "df2", "df3", "df4", "df5",
                ],
                dev_rows,
            )
        )
        lines.append(
            "Note: Data prescaler must be 1 or 2 for ISO CAN FD Transmitter Delay Compensation (TDC)."
        )

    return "\n".join(lines)


def format_standard_can_text(rows: Sequence[StandardCanRow], controller: str) -> str:
    reg_cols = STANDARD_CAN_CONTROLLERS[controller.lower()]["reg_cols"]
    headers = ["BRP", "T1", "T2", "BTQ", "SP%", "SJW", "BitRate(kbps)", "Err%"] + list(reg_cols)  # type: ignore[arg-type]
    if not rows:
        return "The desired CAN bus speed is not possible with the specified CAN clock frequency and tolerance."
    table_rows = [
        [
            str(r.prescaler),
            str(r.t1),
            str(r.t2),
            str(r.btq),
            f"{r.sample_point_pct:g}",
            str(r.sjw),
            f"{r.actual_bitrate_kbps:g}",
            f"{r.error_pct:g}",
        ]
        + [r.registers[c] for c in reg_cols]  # type: ignore[index]
        for r in rows
    ]
    out = _format_table(headers, table_rows)
    if not any(r.error_pct == 0 for r in rows):
        out += "\nNote: No exact match for the desired CAN bus speed; check the Err% column."
    return out


def export_canfd_csv(result: CanFdSystemResult) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Base Frequency (kHz)", result.base_freq_khz])
    w.writerow(["System Tolerance (ppm)", result.system_tolerance_ppm])
    w.writerow(["System Node Delay (ns)", result.system_node_delay_ns])
    w.writerow([])
    w.writerow([
        "Freq (kHz)", "N_Tprop", "N_Tphase1", "N_Tseg1", "N_Tseg2", "N_SJW", "N_SP (%)", "N_BRP",
        "D_Tseg1", "D_Tseg2", "D_SJW", "D_SP (%)", "D_BRP",
        "SysTol (ppm)", "2*df1", "2*df2", "2*df3", "2*df4", "2*df5",
    ])
    for dr in result.devices:
        n, d, t = dr.nominal, dr.data, dr.tolerances
        w.writerow([
            dr.device.freq_khz, n.tprop_seg, n.tphase_seg1, n.tseg1, n.tphase_seg2,
            n.sjw, n.sample_point, n.prescaler,
            d.tseg1, d.tphase_seg2, d.sjw, d.sample_point, d.prescaler,
            dr.system_tolerance_ppm, t.df1, t.df2, t.df3, t.df4, t.df5,
        ])
    return buf.getvalue()


def export_standard_can_csv(rows: Sequence[StandardCanRow], controller: str) -> str:
    reg_cols = list(STANDARD_CAN_CONTROLLERS[controller.lower()]["reg_cols"])  # type: ignore[arg-type]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["BRP", "T1", "T2", "BTQ", "SP%", "SJW", "BitRate (kbps)", "Err%"] + reg_cols)
    for r in rows:
        w.writerow(
            [r.prescaler, r.t1, r.t2, r.btq, r.sample_point_pct, r.sjw, r.actual_bitrate_kbps, r.error_pct]
            + [r.registers[c] for c in reg_cols]
        )
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Tkinter GUI
# ---------------------------------------------------------------------------

def launch_gui() -> None:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    class CanBitTimingApp(tk.Tk):
        def __init__(self) -> None:
            super().__init__()
            self.title("CAN / CAN FD Bit Timing Calculator")
            self.geometry("1180x820")
            self.minsize(960, 680)

            self.devices: List[DeviceSpec] = [DeviceSpec(40_000, 5_000, 200, 1, 1)]
            self.nominal_sjw_override: Optional[int] = None
            self.data_tphase1_override: Optional[int] = None
            self.last_canfd_result: Optional[CanFdSystemResult] = None
            self.last_std_rows: List[StandardCanRow] = []

            notebook = ttk.Notebook(self)
            notebook.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

            self.canfd_tab = ttk.Frame(notebook)
            self.std_tab = ttk.Frame(notebook)
            notebook.add(self.canfd_tab, text="CAN FD")
            notebook.add(self.std_tab, text="Standard CAN")

            self._build_canfd_tab()
            self._build_standard_can_tab()
            self._refresh_device_tree()
            self._recalculate_canfd()
            self._recalculate_std()

        # ---------------- CAN FD Tab ----------------
        def _build_canfd_tab(self) -> None:
            canvas = tk.Canvas(self.canfd_tab, highlightthickness=0)
            vscroll = ttk.Scrollbar(self.canfd_tab, orient=tk.VERTICAL, command=canvas.yview)
            body = ttk.Frame(canvas, padding=8)
            body.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
            win_id = canvas.create_window((0, 0), window=body, anchor="nw")
            canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win_id, width=e.width))
            canvas.configure(yscrollcommand=vscroll.set)
            canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            vscroll.pack(side=tk.RIGHT, fill=tk.Y)

            # 1. Device Characteristics
            sec1 = ttk.LabelFrame(body, text="1. Device Characteristics", padding=8)
            sec1.pack(fill=tk.X, pady=(0, 8))

            cols = ("freq", "tol", "delay", "nps", "dps")
            self.dev_tree = ttk.Treeview(sec1, columns=cols, show="headings", height=4)
            for col, heading, w in [
                ("freq", "Frequency (kHz)", 140),
                ("tol", "Tolerance (ppm)", 140),
                ("delay", "Node Delay (ns)", 140),
                ("nps", "Nominal BRP", 110),
                ("dps", "Data BRP", 110),
            ]:
                self.dev_tree.heading(col, text=heading)
                self.dev_tree.column(col, width=w, anchor=tk.E)
            self.dev_tree.pack(fill=tk.X)

            add_bar = ttk.Frame(sec1)
            add_bar.pack(fill=tk.X, pady=(6, 4))
            self.in_freq = tk.StringVar(value="80000")
            self.in_tol = tk.StringVar(value="500")
            self.in_delay = tk.StringVar(value="200")
            for lbl, var in [
                ("Clock (kHz):", self.in_freq),
                ("Tolerance (ppm):", self.in_tol),
                ("Node Delay (ns):", self.in_delay),
            ]:
                ttk.Label(add_bar, text=lbl).pack(side=tk.LEFT, padx=(0, 4))
                ttk.Entry(add_bar, textvariable=var, width=12).pack(side=tk.LEFT, padx=(0, 10))
            ttk.Button(add_bar, text="Add CAN Device", command=self._add_device).pack(side=tk.LEFT, padx=4)
            ttk.Button(add_bar, text="Delete Selected", command=self._delete_device).pack(side=tk.LEFT, padx=4)

            self.base_info_var = tk.StringVar()
            ttk.Label(sec1, textvariable=self.base_info_var, font=("TkDefaultFont", 10, "bold")).pack(
                anchor=tk.W, pady=(4, 0)
            )
            self.msg_devices_var = tk.StringVar()
            ttk.Label(sec1, textvariable=self.msg_devices_var, foreground="#b91c1c").pack(anchor=tk.W)

            # 2. Bitrates
            sec2 = ttk.LabelFrame(body, text="2. Bitrates", padding=8)
            sec2.pack(fill=tk.X, pady=(0, 8))

            br_row = ttk.Frame(sec2)
            br_row.pack(fill=tk.X)
            self.nbr_var = tk.StringVar(value="500000")
            self.dbr_var = tk.StringVar(value="1000000")
            ttk.Label(br_row, text="Nominal Bitrate (bit/s):").pack(side=tk.LEFT, padx=(0, 4))
            nbr_entry = ttk.Entry(br_row, textvariable=self.nbr_var, width=14)
            nbr_entry.pack(side=tk.LEFT, padx=(0, 14))
            ttk.Label(br_row, text="Data Bitrate (bit/s):").pack(side=tk.LEFT, padx=(0, 4))
            dbr_entry = ttk.Entry(br_row, textvariable=self.dbr_var, width=14)
            dbr_entry.pack(side=tk.LEFT, padx=(0, 14))
            ttk.Button(br_row, text="Calculate", command=self._reset_and_recalc_canfd).pack(side=tk.LEFT, padx=4)

            nbr_entry.bind("<Return>", lambda e: self._reset_and_recalc_canfd())
            dbr_entry.bind("<Return>", lambda e: self._reset_and_recalc_canfd())

            self.msg_inputs_var = tk.StringVar()
            ttk.Label(sec2, textvariable=self.msg_inputs_var, foreground="#b91c1c").pack(anchor=tk.W, pady=(4, 0))

            # 3. System Parameters
            sec3 = ttk.LabelFrame(body, text="3. System Parameters (at Base Frequency)", padding=8)
            sec3.pack(fill=tk.X, pady=(0, 8))

            self.summary_label = ttk.Label(sec3, text="", font=("TkDefaultFont", 10, "bold"))
            self.summary_label.pack(anchor=tk.W, pady=(0, 4))

            # 3.1 Nominal
            nom_hdr = ttk.Frame(sec3)
            nom_hdr.pack(fill=tk.X)
            ttk.Label(nom_hdr, text="3.1 Nominal Bit Calculations", font=("TkDefaultFont", 10, "bold")).pack(
                side=tk.LEFT
            )
            ttk.Button(nom_hdr, text="SP -", width=5, command=lambda: self._adjust_nom_sp(+1)).pack(
                side=tk.RIGHT, padx=2
            )
            ttk.Button(nom_hdr, text="SP +", width=5, command=lambda: self._adjust_nom_sp(-1)).pack(
                side=tk.RIGHT, padx=2
            )
            self.msg_nominal_var = tk.StringVar()
            ttk.Label(sec3, textvariable=self.msg_nominal_var, foreground="#b91c1c").pack(anchor=tk.W)

            nom_cols = (
                "tq", "tprop_ns", "tbus_ns", "cable", "brp", "bt",
                "sync", "prop", "ps1", "ps2", "sjw", "sp", "df1", "df2",
            )
            self.nom_tree = ttk.Treeview(sec3, columns=nom_cols, show="headings", height=1)
            for col, h, w in [
                ("tq", "Tq (ns)", 68), ("tprop_ns", "Tprop (ns)", 76), ("tbus_ns", "Tbus (ns)", 76),
                ("cable", "Cable (m)", 74), ("brp", "BRP", 48), ("bt", "BT (Tq)", 64),
                ("sync", "Sync", 48), ("prop", "Prop", 52), ("ps1", "PS1", 52),
                ("ps2", "PS2", 52), ("sjw", "SJW", 52), ("sp", "SP (%)", 66),
                ("df1", "2*df1 (ppm)", 86), ("df2", "2*df2 (ppm)", 86),
            ]:
                self.nom_tree.heading(col, text=h)
                self.nom_tree.column(col, width=w, anchor=tk.E)
            self.nom_tree.pack(fill=tk.X, pady=(2, 8))

            # 3.2 Data
            dat_hdr = ttk.Frame(sec3)
            dat_hdr.pack(fill=tk.X)
            ttk.Label(dat_hdr, text="3.2 Data Bit Calculations", font=("TkDefaultFont", 10, "bold")).pack(
                side=tk.LEFT
            )
            ttk.Button(dat_hdr, text="SP -", width=5, command=lambda: self._adjust_dat_sp(-1)).pack(
                side=tk.RIGHT, padx=2
            )
            ttk.Button(dat_hdr, text="SP +", width=5, command=lambda: self._adjust_dat_sp(+1)).pack(
                side=tk.RIGHT, padx=2
            )
            self.msg_data_var = tk.StringVar()
            ttk.Label(sec3, textvariable=self.msg_data_var, foreground="#b91c1c").pack(anchor=tk.W)

            dat_cols = ("tq", "brp", "bt", "sync", "prop", "ps1", "ps2", "sjw", "sp", "df3", "df4", "df5")
            self.dat_tree = ttk.Treeview(sec3, columns=dat_cols, show="headings", height=1)
            for col, h, w in [
                ("tq", "Tq (ns)", 68), ("brp", "BRP", 52), ("bt", "BT (Tq)", 64),
                ("sync", "Sync", 52), ("prop", "Prop", 52), ("ps1", "PS1", 52),
                ("ps2", "PS2", 52), ("sjw", "SJW", 52), ("sp", "SP (%)", 68),
                ("df3", "2*df3 (ppm)", 90), ("df4", "2*df4 (ppm)", 90), ("df5", "2*df5 (ppm)", 90),
            ]:
                self.dat_tree.heading(col, text=h)
                self.dat_tree.column(col, width=w, anchor=tk.E)
            self.dat_tree.pack(fill=tk.X, pady=(2, 0))

            # 4. Individual Device Bus Timing Parameters
            sec4 = ttk.LabelFrame(body, text="4. Individual Bus Timing Parameters", padding=8)
            sec4.pack(fill=tk.BOTH, expand=True)

            act_bar = ttk.Frame(sec4)
            act_bar.pack(fill=tk.X, pady=(0, 6))
            ttk.Label(act_bar, text="Selected Device Nominal BRP:").pack(side=tk.LEFT, padx=(0, 4))
            self.sel_nps_var = tk.StringVar()
            self.sel_nps_combo = ttk.Combobox(act_bar, textvariable=self.sel_nps_var, width=6, state="readonly")
            self.sel_nps_combo.pack(side=tk.LEFT, padx=(0, 10))
            self.sel_nps_combo.bind("<<ComboboxSelected>>", self._on_prescaler_change)

            ttk.Label(act_bar, text="Data BRP:").pack(side=tk.LEFT, padx=(0, 4))
            self.sel_dps_var = tk.StringVar()
            self.sel_dps_combo = ttk.Combobox(act_bar, textvariable=self.sel_dps_var, width=6, state="readonly")
            self.sel_dps_combo.pack(side=tk.LEFT, padx=(0, 14))
            self.sel_dps_combo.bind("<<ComboboxSelected>>", self._on_prescaler_change)

            ttk.Button(act_bar, text="Export CSV...", command=self._export_canfd_csv).pack(side=tk.RIGHT, padx=4)

            ind_cols = (
                "freq", "nt1", "nt2", "nsjw", "nsp", "nbrp",
                "dt1", "dt2", "dsjw", "dsp", "dbrp",
                "sys", "df1", "df2", "df3", "df4", "df5",
            )
            self.ind_tree = ttk.Treeview(sec4, columns=ind_cols, show="headings", height=6)
            for col, h, w in [
                ("freq", "Freq (kHz)", 82), ("nt1", "N.Tseg1", 92), ("nt2", "N.Tseg2", 58),
                ("nsjw", "N.SJW", 52), ("nsp", "N.SP", 60), ("nbrp", "N.BRP", 52),
                ("dt1", "D.Tseg1", 58), ("dt2", "D.Tseg2", 58), ("dsjw", "D.SJW", 52),
                ("dsp", "D.SP", 60), ("dbrp", "D.BRP", 52),
                ("sys", "Sys (ppm)", 72), ("df1", "df1", 62), ("df2", "df2", 62),
                ("df3", "df3", 62), ("df4", "df4", 62), ("df5", "df5", 62),
            ]:
                self.ind_tree.heading(col, text=h)
                self.ind_tree.column(col, width=w, anchor=tk.E)
            self.ind_tree.tag_configure("tol_fail", background="#fecaca")
            self.ind_tree.bind("<<TreeviewSelect>>", self._on_ind_select)
            self.ind_tree.pack(fill=tk.BOTH, expand=True)

            ttk.Label(
                sec4,
                text="Note: Data prescaler must be 1 or 2 for ISO CAN FD Transmitter Delay Compensation (TDC). "
                "Rows highlighted in red have a tolerance limit (2*df_i) below the System Tolerance.",
            ).pack(anchor=tk.W, pady=(4, 0))

        def _parse_int(self, text: str) -> Optional[int]:
            cleaned = text.replace(" ", "").replace(",", "").strip()
            if not cleaned:
                return None
            try:
                return int(cleaned)
            except ValueError:
                return None

        def _refresh_device_tree(self) -> None:
            self.dev_tree.delete(*self.dev_tree.get_children())
            for i, d in enumerate(self.devices):
                self.dev_tree.insert(
                    "",
                    tk.END,
                    iid=str(i),
                    values=(
                        _format_thousands(d.freq_khz),
                        _format_thousands(d.tolerance_ppm),
                        _format_thousands(d.node_delay_ns),
                        d.nominal_prescaler,
                        d.data_prescaler,
                    ),
                )

        def _add_device(self) -> None:
            f = self._parse_int(self.in_freq.get())
            t = self._parse_int(self.in_tol.get())
            d = self._parse_int(self.in_delay.get())
            if f is None or f <= 0 or t is None or t < 0 or d is None or d < 0:
                self.msg_devices_var.set("Enter valid frequency (>0 kHz), tolerance (>=0 ppm), and delay (>=0 ns).")
                return
            self.msg_devices_var.set("")
            self.devices.append(DeviceSpec(f, t, d, 1, 1))
            self.nominal_sjw_override = None
            self.data_tphase1_override = None
            self._refresh_device_tree()
            self._recalculate_canfd()

        def _delete_device(self) -> None:
            sel = self.dev_tree.selection()
            if not sel:
                return
            idx = int(sel[0])
            del self.devices[idx]
            self.nominal_sjw_override = None
            self.data_tphase1_override = None
            self._refresh_device_tree()
            self._recalculate_canfd()

        def _reset_and_recalc_canfd(self) -> None:
            self.nominal_sjw_override = None
            self.data_tphase1_override = None
            for d in self.devices:
                d.nominal_prescaler = 1
                d.data_prescaler = 1
            self._recalculate_canfd()

        def _adjust_nom_sp(self, sjw_delta: int) -> None:
            if not self.last_canfd_result or not self.last_canfd_result.nominal:
                return
            self.nominal_sjw_override = self.last_canfd_result.nominal.sjw + sjw_delta
            self._recalculate_canfd()

        def _adjust_dat_sp(self, ps1_delta: int) -> None:
            if not self.last_canfd_result or not self.last_canfd_result.data:
                return
            self.data_tphase1_override = self.last_canfd_result.data.tphase_seg1 + ps1_delta
            self._recalculate_canfd()

        def _recalculate_canfd(self) -> None:
            nbr = self._parse_int(self.nbr_var.get()) or 0
            dbr = self._parse_int(self.dbr_var.get()) or 0
            res = calculate_canfd(
                self.devices,
                nbr,
                dbr,
                nominal_sjw=self.nominal_sjw_override,
                data_tphase_seg1=self.data_tphase1_override,
            )
            self.last_canfd_result = res

            if res.base_freq_khz > 0:
                self.base_info_var.set(
                    f"Base Frequency: {_format_thousands(res.base_freq_khz)} kHz   |   "
                    f"System Tolerance: {_format_thousands(res.system_tolerance_ppm)} ppm   |   "
                    f"System Node Delay: {_format_thousands(res.system_node_delay_ns)} ns"
                )
            else:
                self.base_info_var.set("Base Frequency: -   |   System Tolerance: -   |   System Node Delay: -")

            self.msg_devices_var.set("\n".join(res.errors["devices"]))
            self.msg_inputs_var.set("\n".join(res.errors["inputs"]))
            self.msg_nominal_var.set("\n".join(res.errors["nominal"]))
            self.msg_data_var.set("\n".join(res.errors["data"]))

            err_count = len(res.all_errors())
            if err_count:
                self.summary_label.configure(
                    text=f"{err_count} problem(s): see messages next to the relevant section.",
                    foreground="#b91c1c",
                )
            else:
                self.summary_label.configure(text=" ".join(res.ok_messages), foreground="#15803d")

            self.nom_tree.delete(*self.nom_tree.get_children())
            if res.nominal is not None:
                n = res.nominal
                self.nom_tree.insert(
                    "",
                    tk.END,
                    values=(
                        f"{n.tq_ns:g}", f"{n.tprop_seg_ns:g}", f"{n.tbus_time_ns:g}",
                        f"{n.tbus_len_m:g}", n.prescaler, f"{n.bit_time:g}",
                        n.tsync_seg, n.tprop_seg, n.tphase_seg1, n.tphase_seg2,
                        n.sjw, f"{n.sample_point:g}", res.tolerances.df1, res.tolerances.df2,
                    ),
                )

            self.dat_tree.delete(*self.dat_tree.get_children())
            if res.data is not None:
                d = res.data
                self.dat_tree.insert(
                    "",
                    tk.END,
                    values=(
                        f"{d.tq_ns:g}", d.prescaler, f"{d.bit_time:g}",
                        d.tsync_seg, d.tprop_seg, d.tphase_seg1, d.tphase_seg2,
                        d.sjw, f"{d.sample_point:g}",
                        res.tolerances.df3, res.tolerances.df4, res.tolerances.df5,
                    ),
                )

            self.ind_tree.delete(*self.ind_tree.get_children())
            for i, dr in enumerate(res.devices):
                self.devices[i].nominal_prescaler = dr.device.nominal_prescaler
                self.devices[i].data_prescaler = dr.device.data_prescaler
                n, d, t = dr.nominal, dr.data, dr.tolerances
                tags = () if dr.tolerance_ok else ("tol_fail",)
                self.ind_tree.insert(
                    "",
                    tk.END,
                    iid=str(i),
                    tags=tags,
                    values=(
                        _format_thousands(dr.device.freq_khz),
                        f"{n.tprop_seg} + {n.tphase_seg1} = {n.tseg1}",
                        n.tphase_seg2, n.sjw, f"{n.sample_point:g}%", n.prescaler,
                        d.tseg1, d.tphase_seg2, d.sjw, f"{d.sample_point:g}%", d.prescaler,
                        dr.system_tolerance_ppm, t.df1, t.df2, t.df3, t.df4, t.df5,
                    ),
                )
            self._refresh_device_tree()
            if res.devices:
                self.ind_tree.selection_set("0")
                self._on_ind_select()
            else:
                self.sel_nps_combo["values"] = []
                self.sel_dps_combo["values"] = []
                self.sel_nps_var.set("")
                self.sel_dps_var.set("")

        def _on_ind_select(self, _event: object = None) -> None:
            sel = self.ind_tree.selection()
            if not sel or not self.last_canfd_result:
                return
            idx = int(sel[0])
            if idx >= len(self.last_canfd_result.devices):
                return
            dr = self.last_canfd_result.devices[idx]
            self.sel_nps_combo["values"] = [str(x) for x in dr.valid_nominal_prescalers]
            self.sel_dps_combo["values"] = [str(x) for x in dr.valid_data_prescalers]
            self.sel_nps_var.set(str(dr.device.nominal_prescaler))
            self.sel_dps_var.set(str(dr.device.data_prescaler))

        def _on_prescaler_change(self, _event: object = None) -> None:
            sel = self.ind_tree.selection()
            if not sel:
                return
            idx = int(sel[0])
            nps = self._parse_int(self.sel_nps_var.get())
            dps = self._parse_int(self.sel_dps_var.get())
            if nps:
                self.devices[idx].nominal_prescaler = nps
            if dps:
                self.devices[idx].data_prescaler = dps
            self._recalculate_canfd()
            if str(idx) in self.ind_tree.get_children():
                self.ind_tree.selection_set(str(idx))
                self._on_ind_select()

        def _export_canfd_csv(self) -> None:
            if not self.last_canfd_result:
                return
            path = filedialog.asksaveasfilename(
                defaultextension=".csv",
                filetypes=[("CSV files", "*.csv")],
                initialfile="canfd_bit_timing.csv",
            )
            if not path:
                return
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(export_canfd_csv(self.last_canfd_result))
            messagebox.showinfo("Exported", f"Saved CAN FD bit timing table to:\n{path}")

        # ---------------- Standard CAN Tab ----------------
        def _build_standard_can_tab(self) -> None:
            frame = ttk.Frame(self.std_tab, padding=10)
            frame.pack(fill=tk.BOTH, expand=True)

            inp = ttk.LabelFrame(frame, text="Standard CAN Parameters", padding=8)
            inp.pack(fill=tk.X, pady=(0, 8))

            self.std_clock_var = tk.StringVar(value="16")
            self.std_rate_var = tk.StringVar(value="250")
            self.std_tol_var = tk.StringVar(value="0")
            self.std_ctrl_var = tk.StringVar(value="sja1000")

            row1 = ttk.Frame(inp)
            row1.pack(fill=tk.X)
            ttk.Label(row1, text="Clock Frequency (MHz):").pack(side=tk.LEFT, padx=(0, 4))
            ttk.Entry(row1, textvariable=self.std_clock_var, width=10).pack(side=tk.LEFT, padx=(0, 12))
            ttk.Label(row1, text="Bit Rate (kbit/s):").pack(side=tk.LEFT, padx=(0, 4))
            ttk.Entry(row1, textvariable=self.std_rate_var, width=10).pack(side=tk.LEFT, padx=(0, 12))
            ttk.Label(row1, text="Allowed Tolerance (%):").pack(side=tk.LEFT, padx=(0, 4))
            ttk.Combobox(
                row1, textvariable=self.std_tol_var, values=("0", "0.5", "1", "5"), width=6
            ).pack(side=tk.LEFT, padx=(0, 12))
            ttk.Label(row1, text="Controller:").pack(side=tk.LEFT, padx=(0, 4))
            ttk.Combobox(
                row1,
                textvariable=self.std_ctrl_var,
                values=list(STANDARD_CAN_CONTROLLERS.keys()),
                width=12,
                state="readonly",
            ).pack(side=tk.LEFT, padx=(0, 12))
            ttk.Button(row1, text="Calculate", command=self._recalculate_std).pack(side=tk.LEFT, padx=4)
            ttk.Button(row1, text="Export CSV...", command=self._export_std_csv).pack(side=tk.RIGHT, padx=4)

            self.std_status_var = tk.StringVar()
            ttk.Label(frame, textvariable=self.std_status_var, font=("TkDefaultFont", 10, "bold")).pack(
                anchor=tk.W, pady=(0, 4)
            )

            tree_frame = ttk.Frame(frame)
            tree_frame.pack(fill=tk.BOTH, expand=True)
            self.std_tree = ttk.Treeview(tree_frame, show="headings")
            ysb = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=self.std_tree.yview)
            self.std_tree.configure(yscrollcommand=ysb.set)
            self.std_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            ysb.pack(side=tk.RIGHT, fill=tk.Y)

        def _recalculate_std(self) -> None:
            try:
                clk = float(self.std_clock_var.get())
                rate = float(self.std_rate_var.get())
                tol = float(self.std_tol_var.get())
                ctrl = self.std_ctrl_var.get()
                rows = calculate_standard_can(clk, rate, tol, ctrl)
            except ValueError as exc:
                self.std_status_var.set(f"Input error: {exc}")
                return

            self.last_std_rows = rows
            reg_cols = list(STANDARD_CAN_CONTROLLERS[ctrl]["reg_cols"])  # type: ignore[arg-type]
            cols = ["BRP", "T1", "T2", "BTQ", "SP%", "SJW", "BitRate", "Err%"] + reg_cols
            self.std_tree.delete(*self.std_tree.get_children())
            self.std_tree["columns"] = cols
            for c in cols:
                self.std_tree.heading(c, text=c)
                self.std_tree.column(c, width=85, anchor=tk.E)
            for r in rows:
                self.std_tree.insert(
                    "",
                    tk.END,
                    values=(
                        r.prescaler, r.t1, r.t2, r.btq,
                        f"{r.sample_point_pct:g}", r.sjw,
                        f"{r.actual_bitrate_kbps:g}", f"{r.error_pct:g}",
                        *[r.registers[c] for c in reg_cols],
                    ),
                )
            exact = sum(1 for r in rows if r.error_pct == 0)
            if not rows:
                self.std_status_var.set(
                    "No valid bit timing found for this clock, bit rate, and tolerance."
                )
            elif exact == 0:
                self.std_status_var.set(
                    f"{len(rows)} solution(s) found (none exact; check Err% column)."
                )
            else:
                self.std_status_var.set(f"{len(rows)} solution(s) found ({exact} exact).")

        def _export_std_csv(self) -> None:
            if not self.last_std_rows:
                return
            path = filedialog.asksaveasfilename(
                defaultextension=".csv",
                filetypes=[("CSV files", "*.csv")],
                initialfile="standard_can_bit_timing.csv",
            )
            if not path:
                return
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(export_standard_can_csv(self.last_std_rows, self.std_ctrl_var.get()))
            messagebox.showinfo("Exported", f"Saved Standard CAN bit timing table to:\n{path}")

    app = CanBitTimingApp()
    app.mainloop()


# ---------------------------------------------------------------------------
# CLI Entry Point
# ---------------------------------------------------------------------------

def _parse_device_arg(spec: str) -> DeviceSpec:
    parts = [p.strip() for p in spec.split(":")]
    if len(parts) not in (3, 4, 5):
        raise argparse.ArgumentTypeError(
            "Device format must be FREQ_KHZ:TOL_PPM:DELAY_NS[:NOM_BRP[:DATA_BRP]]"
        )
    vals = [int(p) for p in parts]
    return DeviceSpec(
        freq_khz=vals[0],
        tolerance_ppm=vals[1],
        node_delay_ns=vals[2],
        nominal_prescaler=vals[3] if len(vals) >= 4 else 1,
        data_prescaler=vals[4] if len(vals) >= 5 else 1,
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="CAN & CAN FD Bit Timing Calculator (CLI + Tkinter GUI)."
    )
    parser.add_argument("--gui", action="store_true", help="Launch Tkinter GUI (default when no subcommand).")
    sub = parser.add_subparsers(dest="mode")

    # CAN FD subcommand
    p_fd = sub.add_parser("canfd", help="Calculate CAN FD bit timing and oscillator tolerances.")
    p_fd.add_argument(
        "--device",
        "-d",
        action="append",
        type=_parse_device_arg,
        help="Device spec FREQ_KHZ:TOL_PPM:DELAY_NS[:NPS[:DPS]] (repeatable; default 40000:5000:200).",
    )
    p_fd.add_argument("--nbr", type=int, default=500_000, help="Nominal bit rate in bit/s (default: 500000).")
    p_fd.add_argument("--dbr", type=int, default=1_000_000, help="Data bit rate in bit/s (default: 1000000).")
    p_fd.add_argument("--nsjw", type=int, default=None, help="Override nominal SJW (= Tphase_seg1 = Tphase_seg2).")
    p_fd.add_argument("--dtps1", type=int, default=None, help="Override data Tphase_seg1.")
    p_fd.add_argument(
        "--strict-ratio",
        action="store_true",
        help="Force df4/df5 keep BRP ratio 1:1 on per-device rows.",
    )
    p_fd.add_argument("--json", action="store_true", dest="as_json", help="Output JSON.")
    p_fd.add_argument("--csv", action="store_true", dest="as_csv", help="Output CSV.")

    # Standard CAN subcommand
    p_can = sub.add_parser("can", help="Calculate Classical (Standard) CAN bit timing and registers.")
    p_can.add_argument("--clock", "-c", type=float, default=16.0, help="Clock frequency in MHz (default: 16).")
    p_can.add_argument("--bitrate", "-b", type=float, default=250.0, help="Bit rate in kbit/s (default: 250).")
    p_can.add_argument("--tolerance", "-t", type=float, default=0.0, help="Allowed bit rate error in %% (default: 0).")
    p_can.add_argument(
        "--controller",
        choices=list(STANDARD_CAN_CONTROLLERS.keys()),
        default="sja1000",
        help="Target CAN controller (default: sja1000).",
    )
    p_can.add_argument("--enforce-sjw", action="store_true", help="Restrict SJW <= T2 (ISO 11898).")
    p_can.add_argument("--json", action="store_true", dest="as_json", help="Output JSON.")
    p_can.add_argument("--csv", action="store_true", dest="as_csv", help="Output CSV.")

    args = parser.parse_args(argv)

    if args.gui or args.mode is None:
        launch_gui()
        return 0

    if args.mode == "canfd":
        devices = args.device or [DeviceSpec(40_000, 5_000, 200, 1, 1)]
        nbr, dbr, nsjw, dtps1 = args.nbr, args.dbr, args.nsjw, args.dtps1

        res = calculate_canfd(
            devices,
            nbr,
            dbr,
            nominal_sjw=nsjw,
            data_tphase_seg1=dtps1,
            strict_prescaler_ratio=args.strict_ratio,
        )
        if args.as_json:
            print(json.dumps(dataclasses.asdict(res), indent=2))
        elif args.as_csv:
            sys.stdout.write(export_canfd_csv(res))
        else:
            print(format_canfd_text(res))
        return 0 if res.is_valid else 1

    if args.mode == "can":
        rows = calculate_standard_can(
            args.clock,
            args.bitrate,
            args.tolerance,
            args.controller,
            enforce_sjw_le_t2=args.enforce_sjw,
        )
        if args.as_json:
            print(json.dumps([dataclasses.asdict(r) for r in rows], indent=2))
        elif args.as_csv:
            sys.stdout.write(export_standard_can_csv(rows, args.controller))
        else:
            print(format_standard_can_text(rows, args.controller))
        return 0 if rows else 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
