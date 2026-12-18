---
name: can-bit-timing
description: CAN and CAN FD bit timing calculation reference derived from Kvaser's Bit Timing Calculators and ISO 11898-1. Covers multi-device base frequency (GCD), worst-case system tolerance and node delay, nominal and data phase segment sizing, all five CAN FD oscillator tolerance conditions (2*df1..2*df5), cable length vs sample point trade-offs, sample-point-preserving prescaler enumeration, TDC prescaler rules, and Classical CAN register encodings (SJA1000, 82527, MCP2510, M16C, NXP FlexCAN). Use when calculating, validating, or debugging CAN or CAN FD bit timing parameters and registers.
---

# CAN & CAN FD Bit Timing Reference (Kvaser Calculator Logic + ISO 11898-1)

Complete bit timing calculation reference faithfully derived from:
- **Kvaser CAN FD Bit Timing Calculator** (`https://kvaser.com/support/calculators/can-fd-bit-timing-calculator/`)
- **Kvaser Standard CAN Bit Timing Calculator** (`https://kvaser.com/bit-timing-calculator/`)
- **ISO 11898-1:2015 / Bosch CAN FD** oscillator tolerance conditions (`df1`–`df5`)

Companion executable tool (CLI + Tkinter GUI): [`tools/can_bit_timing_calc.py`](../../../tools/can_bit_timing_calc.py).

---

## 1. Bit Time Anatomy & Definitions

A single CAN bit time is divided into integer **Time Quanta (`Tq`)**:

```text
|<---------------------------- Bit Time (BT) ---------------------------->|
| Sync_Seg (1 Tq) |   Prop_Seg   |   Phase_Seg1   |      Phase_Seg2       |
|<--------------- Tseg1 = Prop_Seg + Phase_Seg1 ->|<--- Tseg2 = PS2 ----->|
                                                  ^
                                            Sample Point
```

| Symbol | Meaning | Relation |
| --- | --- | --- |
| `f_clk` | CAN protocol clock frequency | In kHz (`f_kHz`) or MHz |
| `BRP` | Baud Rate Prescaler (`>= 1`) | `Tq = BRP / f_clk` (`Tq_ns = 1e6 * BRP / f_kHz`) |
| `BT` (`bit_time`) | Total Time Quanta per bit | `BT = f_clk / (BRP * bitrate) = Tsync + Tprop + Tphase1 + Tphase2` |
| `Tsync_seg` | Synchronization Segment | Always `1 Tq` |
| `Tprop_seg` | Propagation Delay Segment | Compensates round-trip node + bus delay (`>= 1` nominal, `0` in CAN FD data phase) |
| `Tphase_seg1` | Phase Buffer Segment 1 | Compensates positive phase error (`>= 1`) |
| `Tphase_seg2` | Phase Buffer Segment 2 | Compensates negative phase error (`>= 2`) |
| `Tseg1` | Combined pre-sample segment | `Tseg1 = Tprop_seg + Tphase_seg1` (most controllers program `Tseg1 - 1`) |
| `Tseg2` | Post-sample segment | `Tseg2 = Tphase_seg2` (most controllers program `Tseg2 - 1`) |
| `SJW` | Synchronization Jump Width | `1 <= SJW <= min(Tphase_seg1, Tphase_seg2)` (Kvaser sets `SJW = min(PS1, PS2)`) |
| `SP%` | Sample Point (%) | `((Tsync + Tprop + Tphase1) / BT) * 100` |

> **Important naming trap:** Kvaser's **CAN FD** calculator uses `Tseg1 = Tprop_seg + Tphase_seg1` (excluding `Sync_Seg`). Kvaser's **Standard CAN** calculator uses `T1 = Tsync_seg + Tprop_seg + Tphase_seg1` (including `Sync_Seg`), so `BTQ = T1 + T2` and `SP% = T1 / BTQ * 100`.

---

## 2. Multi-Device CAN FD System Model

When designing a CAN FD network with $N$ device types $(f_i, \text{tol}_i, d_i)$:
- `f_i`: Device CAN clock frequency (kHz)
- `tol_i`: Device oscillator deviation (ppm, i.e. $\pm\text{tol}_i$)
- `d_i`: Device total node delay (ns) = TX output delay + RX input delay (transceiver + isolation + controller loop delay)

Kvaser computes the shared **Base / System Parameters**:

| Parameter | Formula | Physical Meaning |
| --- | --- | --- |
| **Base Frequency** (`f_base`, kHz) | `gcd(f_1, f_2, ..., f_N)` | Common clock divisor guaranteeing identical sample points across all devices |
| **System Tolerance** (`tol_sys`, ppm) | `2 * max(tol_1, ..., tol_N)` | Worst-case relative clock drift between two worst-case nodes talking to each other |
| **System Node Delay** (`Tnode_sys`, ns) | `2 * max(d_1, ..., d_N)` | Worst-case round-trip transceiver/node delay (TX node + RX node) |

---

## 3. CAN FD Calculation Algorithm (at Base Frequency, `BRP = 1`)

### 3.1 Preconditions
1. At least one device (`f_i > 0`, `tol_i >= 0`, `d_i >= 0`).
2. `nominal_bitrate > 0`, `data_bitrate > 0`, and `data_bitrate >= nominal_bitrate`.
3. Both `BT_N = f_base / (nominal_bitrate / 1000)` and `BT_D = f_base / (data_bitrate / 1000)` must be **exact integers** at `f_base`.
4. `Tq_ns = 1_000_000 / f_base`, `Tsync_seg = 1`, `BRP = 1`.

### 3.2 Nominal Phase Sizing
1. Compute initial symmetric phase segments from tolerance condition `df2` (`df = tol_sys / 1e6`):
   $$T_{\text{phase}} = \frac{13 \cdot \text{BT}_N \cdot df}{1 + df}$$
   If $0 < T_{\text{phase}} < 2$ (or $df = 0$), clamp to $2$. Set:
   $$T_{\text{phase\_seg1},N} = T_{\text{phase\_seg2},N} = \lceil T_{\text{phase}} \rceil$$
2. Compute propagation segment and approximate maximum cable length (assuming **5 ns/m** one-way bus propagation):
   $$T_{\text{prop\_seg},N} = \text{BT}_N - 1 - T_{\text{phase\_seg1},N} - T_{\text{phase\_seg2},N}$$
   $$T_{\text{prop\_seg\_ns}} = T_{\text{prop\_seg},N} \cdot T_{q,\text{ns}}$$
   $$T_{\text{bus\_time\_ns}} = \frac{T_{\text{prop\_seg\_ns}} - T_{\text{node\_sys}}}{2}, \qquad L_{\text{cable,m}} = \frac{T_{\text{bus\_time\_ns}}}{5}$$
3. **Cable-length adjustment loop**: While `Tbus_time_ns < 5` and `Tphase_seg2 > 2`, decrement both `Tphase_seg1` and `Tphase_seg2` by `1` and recompute `Tprop_seg` and `Tbus_time_ns`.
4. Compute `SJW_N = min(Tphase_seg1, Tphase_seg2)` and `SP_N = round((1 + Tprop + PS1) / BT_N * 100, 2)`.
5. **Manual Nominal Sample Point tuning (`-` / `+`)**:
   - Decreasing SP (`-`): set `PS1 = PS2 = SJW_N + 1` (more oscillator tolerance margin, shorter max cable length).
   - Increasing SP (`+`): set `PS1 = PS2 = SJW_N - 1` (longer max cable length, less tolerance margin).

### 3.3 Data Phase Sizing
1. Set `Tprop_seg_D = 0` (propagation delay is folded into `Tphase_seg1` because arbitration does not occur in the data phase and Transmitter Delay Compensation handles loop delay).
2. Compute lower bound on `Tphase_seg2_D` from `df4`:
   $$r_{d/n} = \frac{\text{BRP}_D}{\text{BRP}_N}, \qquad \text{minPS2}_{df4} = \left\lceil \frac{7 \cdot \text{BT}_N + 6 \cdot \text{BT}_D - \frac{\min(\text{PS1}_N, \text{PS2}_N)}{df}}{r_{d/n}} \right\rceil$$
3. If `minPS2 < 2`, fall back to `df5`:
   $$r_{n/d} = \frac{\text{BRP}_N}{\text{BRP}_D}, \qquad \text{minPS2}_{df5} = \left\lceil \frac{df \cdot \big((2 \cdot \text{BT}_N - \text{PS2}_N) \cdot r_{n/d} + 4 \cdot \text{BT}_D\big) + \max(0, r_{n/d} - 1)}{1 - df} \right\rceil$$
   If still `< 2`, clamp `minPS2 = 2`.
4. Balance near ~50% or higher as allowed:
   $$\text{halfPS2} = \left\lfloor \frac{\text{BT}_D - 1}{2} \right\rfloor, \qquad T_{\text{phase\_seg2},D} = \max(\text{halfPS2}, \text{minPS2})$$
   $$T_{\text{phase\_seg1},D} = \text{BT}_D - 1 - T_{\text{phase\_seg2},D}$$
5. Compute `SJW_D = min(PS1_D, PS2_D)` and `SP_D`.
6. **Manual Data Sample Point tuning (`-` / `+`)**:
   - Decreasing SP (`-`): `PS1_D -= 1`, `PS2_D = BT_D - 1 - PS1_D`.
   - Increasing SP (`+`): `PS1_D += 1`, `PS2_D = BT_D - 1 - PS1_D`.

---

## 4. The Five CAN FD Oscillator Tolerance Conditions (`2*df1` – `2*df5`)

In ISO 11898-1 / Bosch CAN FD, `df` denotes half-tolerance ($\pm df$), so the **total allowable node-to-node tolerance** is `2 * df` (expressed in ppm). Every condition must satisfy `tol_sys <= 2 * df_i`:

Let $P_N = \min(T_{\text{phase\_seg1},N},\; T_{\text{phase\_seg2},N})$, $r_{d/n} = \text{BRP}_D / \text{BRP}_N$, and $r_{n/d} = \text{BRP}_N / \text{BRP}_D$.

| Condition | Formula (`2 * df_i` in ppm, rounded to nearest int) | What It Protects |
| --- | --- | --- |
| **`2*df1`** | $\dfrac{\text{SJW}_N}{10 \cdot \text{BT}_N} \times 10^6$ | Nominal phase resynchronization across 10 bit times (two 5-bit stuff sequences) |
| **`2*df2`** | $\dfrac{P_N}{13 \cdot \text{BT}_N - \text{PS2}_N} \times 10^6$ | Nominal phase margin across 13 bit times (between resync edges + error/ACK) |
| **`2*df3`** | $\dfrac{\text{SJW}_D}{10 \cdot \text{BT}_D} \times 10^6$ | Data phase resynchronization across 10 data bit times |
| **`2*df4`** | $\dfrac{P_N}{6 \cdot \text{BT}_D - \text{PS2}_D \cdot r_{d/n} + 7 \cdot \text{BT}_N} \times 10^6$ | Combined arbitration + data phase drift (e.g., error frame / CRC delimiter transition) |
| **`2*df5`** | $\dfrac{\text{SJW}_D - \max(0,\; r_{n/d} - 1)}{(2 \cdot \text{BT}_N - \text{PS2}_N) \cdot r_{n/d} + \text{PS2}_D + 4 \cdot \text{BT}_D} \times 10^6$ | Bit Rate Switch (`BRS`) transition from nominal to data phase (penalizes `BRP_N > BRP_D`!) |

### Minimum Valid Segment Constraints
- **Nominal**: `BRP >= 1`, `Tsync >= 1`, `Tprop >= 1`, `PS1 >= 1`, `PS2 >= 2`, `SJW >= 1`, `Tbus_time_ns >= 0`
- **Data**: `BRP >= 1`, `Tsync >= 1`, `Tprop >= 0`, `PS1 >= 1`, `PS2 >= 2`, `SJW >= 1`
- **ISO CAN FD TDC Rule**: **Data prescaler (`BRP_D`) must be `1` or `2`** for Transmitter Delay Compensation (TDC) to operate per ISO 11898-1.

---

## 5. Per-Device Scaling & Prescaler Enumeration

For each device with frequency `f_dev` and clock factor `k = f_dev / f_base`:

### 5.1 Scaling (`convertBtc`)
With chosen prescaler `BRP`:
- `BT_dev = BT_base * k / BRP`
- `PS1_dev = PS1_base * k / BRP`
- `PS2_dev = PS2_base * k / BRP`
- `Tprop_dev = BT_dev - 1 - PS1_dev - PS2_dev`
- `SJW_dev = min(PS1_dev, PS2_dev)`

> **Note on Kvaser Web JS quirk:** In Kvaser's inline `convertBtc()`, `new_btc.prescaler` is not updated from `1` to `prescaler`, causing `df4`/`df5` in the web table to evaluate with `r_dn = r_nd = 1` even when `BRP_N != BRP_D`. ISO 11898-1 requires the actual `BRP_N` and `BRP_D` ratio (which penalizes `BRP_N > BRP_D` in `df5`). Our companion tool uses the true ISO prescaler ratio by default and offers `--strict-kvaser-ratio` when matching the web page's quirk.

### 5.2 Valid Sample-Point-Preserving Prescalers
Starting from `BRP = 1` at `f_dev` (`Tseg1 = Tprop + PS1`, `Tseg2 = PS2`), a prescaler `p` in `2..32` preserves the **exact sample point** `(1 + Tseg1) / (1 + Tseg1 + Tseg2)` iff:
1. `p <= Tseg2`
2. `Tseg2 % p == 0`
3. `(1 + Tseg1 - p) > 0` and `(1 + Tseg1 - p) % p == 0`

---

## 6. Classical (Standard) CAN Calculator Logic & Register Encodings

Derived from Kvaser's `bittiming.js`:

1. Compute base divider: `tmp = (ClockFreq_MHz * 1e6) / (BitRate_kbps * 1e3) / clock_div`
   - `clock_div = 2` for **SJA1000**, **Intel 82527**, **MCP2510/2515**, **Renesas M16C** (internal `/2` oscillator prescaler).
   - `clock_div = 1` for **NXP FlexCAN** (MKW36, S32K, i.MX RT).
2. For `presc` in `1..maxPrescaler`:
   - `tmp2 = tmp / presc`, `btq = round(tmp2)`, require `4 <= btq <= 32`.
   - `err = round(-(tmp2 / btq - 1) * 10000) / 10000`, require `|err| <= tolerance`.
   - For `t1` in `3..17`, `t2 = btq - t1`, require `t1 >= t2` and `2 <= t2 <= 8` (`t1` includes `Sync_Seg = 1`).
   - For `sjw` in `1..4` (ISO 11898 additionally requires `sjw <= t2`).
   - `SP% = round(t1 / btq * 10000) / 100`.

### Controller Register Bitfield Formulas

| Controller | Clock Div | Max BRP | Register Encoding |
| --- | --- | --- | --- |
| **SJA1000 / 82527** | `/2` | `64` | `BTR0 = (BRP-1) \| ((SJW-1) << 6)`<br>`BTR1 = (T1-2) \| ((T2-1) << 4)` |
| **MCP2510 / 2515** | `/2` | `64` | `prop = round(T1/2)`, `phase = T1 - prop`<br>`CNF1 = (BRP-1) \| ((SJW-1) << 6)`<br>`CNF2 = (prop-2) \| ((phase-1) << 3) \| 0x80`<br>`CNF3 = T2 - 1` |
| **Renesas M16C** | `/2` | `16` | `prop = round(T1/2)`, `phase = T1 - prop`<br>`CxCONR = ((BRP-1) \| ((prop-1) << 5)) \| (((phase-2) \| ((T2-1) << 3) \| ((SJW-1) << 6)) << 8)` |
| **NXP FlexCAN** (MKW36 / S32K `CTRL1`) | `/1` | `256` | `Tseg1 = T1 - 1`, `prop = clamp(round(Tseg1/2), 1, 8)`, `pseg1 = Tseg1 - prop`<br>`CTRL1 = ((BRP-1) << 24) \| ((SJW-1) << 22) \| ((pseg1-1) << 19) \| ((T2-1) << 16) \| (prop-1)` |

---

## 7. Using the Companion Tool (`tools/can_bit_timing_calc.py`)

```sh
# Launch interactive Tkinter GUI (CAN FD + Standard CAN tabs)
python3 tools/can_bit_timing_calc.py

# CAN FD CLI: single 40 MHz device, 500 kbps nominal / 2 Mbps data
python3 tools/can_bit_timing_calc.py canfd -d 40000:500:200 --nbr 500000 --dbr 2000000

# CAN FD CLI: multi-device system (40 MHz + 80 MHz) with Kvaser bookmark URL
python3 tools/can_bit_timing_calc.py canfd -d 40000:500:200 -d 80000:500:150 --nbr 500000 --dbr 2000000 --print-url

# CAN FD CLI: load directly from a Kvaser web calculator URL and export JSON
python3 tools/can_bit_timing_calc.py canfd --kvaser-url "https://kvaser.com/support/calculators/can-fd-bit-timing-calculator/?v=0.12&nbr=500000&dbr=1000000&f=40000&t=5000&d=200&np=1&dp=1" --json

# Standard CAN CLI: SJA1000 @ 16 MHz, 250 kbps
python3 tools/can_bit_timing_calc.py can --clock 16 --bitrate 250 --tolerance 0 --controller sja1000

# Standard CAN CLI: NXP FlexCAN (MKW36) @ 40 MHz, 500 kbps, strict SJW <= T2
python3 tools/can_bit_timing_calc.py can --clock 40 --bitrate 500 --controller flexcan --enforce-sjw
```
