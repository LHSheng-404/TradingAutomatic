"""
SHL TW v3.43.0 — Grok Profitable Strategy & Walk-Forward OOS Engine
Integrated from T-20261201-01-system (breakout OOS +21.64% PF 1.52, ma_cross OOS +34.66% PF 1.65,
pullback OOS +5.11% WR 53.5%) with Taiwan Stock Exchange tick/fee/tax rules, Long+Short support,
Gap-Up anti-chasing filter (gap_max_pct=4%), 2.0x ATR(14) stop, and rolling Walk-Forward OOS selection.
"""

from __future__ import annotations

import math
from itertools import product
from typing import Any, Optional


# ---------------------------------------------------------------------------
# Pure-Python Technical Indicators (from twpaper/indicators.py)
# ---------------------------------------------------------------------------
def sma(x: list[float], n: int) -> list[Optional[float]]:
    out: list[Optional[float]] = [None] * len(x)
    if n <= 0 or len(x) < n:
        return out
    s = 0.0
    for i, v in enumerate(x):
        s += v
        if i >= n:
            s -= x[i - n]
        if i >= n - 1:
            out[i] = s / n
    return out


def rsi(x: list[float], n: int) -> list[Optional[float]]:
    out: list[Optional[float]] = [None] * len(x)
    if n <= 0 or len(x) <= n:
        return out
    g = l = 0.0
    for i in range(1, n + 1):
        d = x[i] - x[i - 1]
        g += max(d, 0.0)
        l += max(-d, 0.0)
    g /= n
    l /= n
    out[n] = 100.0 - 100.0 / (1.0 + g / l) if l > 0 else 100.0
    for i in range(n + 1, len(x)):
        d = x[i] - x[i - 1]
        g = (g * (n - 1) + max(d, 0.0)) / n
        l = (l * (n - 1) + max(-d, 0.0)) / n
        out[i] = 100.0 - 100.0 / (1.0 + g / l) if l > 0 else 100.0
    return out


def atr(h: list[float], l: list[float], c: list[float], n: int = 14) -> list[Optional[float]]:
    if not c:
        return []
    tr = [h[0] - l[0]] + [
        max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
        for i in range(1, len(c))
    ]
    return sma(tr, n)


def highest(x: list[float], n: int) -> list[Optional[float]]:
    return [None if i < n else max(x[i - n : i]) for i in range(len(x))]


def lowest(x: list[float], n: int) -> list[Optional[float]]:
    return [None if i < n else min(x[i - n : i]) for i in range(len(x))]


# ---------------------------------------------------------------------------
# Taiwan Stock Exchange Tick / Fee / Tax Rules
# ---------------------------------------------------------------------------
def tw_tick_size(price: float, code: str = "") -> float:
    p = float(price or 0)
    if code.startswith("00"):
        return 0.01 if p < 50 else 0.05
    if p < 10:
        return 0.01
    if p < 50:
        return 0.05
    if p < 100:
        return 0.1
    if p < 500:
        return 0.5
    if p < 1000:
        return 1.0
    return 5.0


def tw_fee(notional: float, discount: float = 0.25) -> float:
    return max(20.0, math.floor(notional * 0.001425 * discount))


def tw_tax(notional: float, code: str = "") -> float:
    rate = 0.001 if str(code).startswith("00") else 0.003
    return float(math.floor(notional * rate))


# ---------------------------------------------------------------------------
# Proven Strategy Families (Grok v3/v4 Winners: ma_cross, breakout, pullback)
# ---------------------------------------------------------------------------
COMMON_GRID = {
    "stop_atr": [1.5, 2.0, 3.0],
    "max_hold": [10, 20],
    "max_positions": [2, 3],
}

FAMILIES: dict[str, dict[str, Any]] = {
    "ma_cross": {
        "name": "均線黃金／死亡交叉 (Grok OOS +34.66% · PF 1.65)",
        "grid": {"fast": [5, 10], "slow": [20, 60]},
        "default": {"fast": 5, "slow": 20, "stop_atr": 2.0, "max_hold": 20, "max_positions": 2},
    },
    "breakout": {
        "name": "20日量價突破 (Grok v4 OOS +21.64% · PF 1.52)",
        "grid": {"n": [20, 55], "vr": [1.0, 1.5], "exit_n": [10, 20]},
        "default": {"n": 20, "vr": 1.5, "exit_n": 20, "stop_atr": 2.0, "max_hold": 20, "max_positions": 2},
    },
    "pullback": {
        "name": "趨勢回檔 RSI 抄底 (Grok OOS +5.11% · 勝率 53.5%)",
        "grid": {"trend_n": [50], "rsi_n": [2, 3], "rsi_entry": [10, 20], "rsi_exit": [60, 75]},
        "default": {"trend_n": 50, "rsi_n": 3, "rsi_entry": 20, "rsi_exit": 75, "stop_atr": 2.0, "max_hold": 10, "max_positions": 2},
    },
}


def iter_grid(family: str):
    if family not in FAMILIES:
        return
    g = dict(FAMILIES[family]["grid"])
    g.update(COMMON_GRID)
    keys = sorted(g)
    for combo in product(*(g[k] for k in keys)):
        p = dict(zip(keys, combo))
        if family == "ma_cross" and p["fast"] >= p["slow"]:
            continue
        yield p


def _norm_bars(raw_bars: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for b in raw_bars or []:
        c = float(b.get("c") if b.get("c") is not None else b.get("close", 0) or 0)
        if c <= 0:
            continue
        o = float(b.get("o") if b.get("o") is not None else b.get("open", c) or c)
        h = float(b.get("h") if b.get("h") is not None else b.get("high", max(o, c)) or max(o, c))
        l = float(b.get("l") if b.get("l") is not None else b.get("low", min(o, c)) or min(o, c))
        v = float(b.get("v") if b.get("v") is not None else b.get("volume", 0) or 0)
        t = str(b.get("t") or b.get("date") or b.get("time") or "")[:10]
        out.append({"t": t, "o": o, "h": h, "l": l, "c": c, "v": v})
    return out


def prepare_signals(bars: list[dict[str, Any]], family: str, p: dict[str, Any], allow_short: bool = True):
    """Return (long_entry, short_entry, score, long_exit, short_exit, atr14)."""
    n = len(bars)
    c = [b["c"] for b in bars]
    h = [b["h"] for b in bars]
    l = [b["l"] for b in bars]
    v = [b["v"] for b in bars]
    a = atr(h, l, c, 14)

    l_ent = [False] * n
    s_ent = [False] * n
    score = [0.0] * n
    l_ex = [False] * n
    s_ex = [False] * n

    if family == "breakout":
        win = int(p.get("n", 20))
        vr = float(p.get("vr", 1.5))
        ex_n = int(p.get("exit_n", 20))
        hh = highest(c, win)
        ll = lowest(c, win)
        vm = sma(v, 20)
        ma = sma(c, ex_n)
        for i in range(n):
            if hh[i] and ll[i] and vm[i] and ma[i]:
                vol_ok = v[i] > vm[i] * vr if vm[i] > 0 else True
                if c[i] > hh[i] and vol_ok:
                    l_ent[i] = True
                    score[i] = c[i] / hh[i]
                elif allow_short and c[i] < ll[i] and vol_ok:
                    s_ent[i] = True
                    score[i] = -(ll[i] / max(c[i], 0.01))
                l_ex[i] = c[i] < ma[i]
                s_ex[i] = c[i] > ma[i]

    elif family == "ma_cross":
        fast_n = int(p.get("fast", 5))
        slow_n = int(p.get("slow", 20))
        f = sma(c, fast_n)
        s = sma(c, slow_n)
        for i in range(1, n):
            if s[i - 1] and f[i - 1] and s[i] and f[i]:
                if f[i - 1] <= s[i - 1] and f[i] > s[i]:
                    l_ent[i] = True
                    score[i] = f[i] / s[i]
                elif allow_short and f[i - 1] >= s[i - 1] and f[i] < s[i]:
                    s_ent[i] = True
                    score[i] = -(s[i] / max(f[i], 0.01))
                l_ex[i] = f[i] < s[i]
                s_ex[i] = f[i] > s[i]

    elif family == "pullback":
        tr_n = int(p.get("trend_n", 50))
        r_n = int(p.get("rsi_n", 3))
        r_ent = float(p.get("rsi_entry", 20))
        r_ex = float(p.get("rsi_exit", 75))
        tr = sma(c, tr_n)
        rv = rsi(c, r_n)
        for i in range(n):
            if tr[i] and rv[i] is not None:
                if c[i] > tr[i] and rv[i] < r_ent:
                    l_ent[i] = True
                    score[i] = (100.0 - rv[i]) / 100.0
                elif allow_short and c[i] < tr[i] and rv[i] > (100.0 - r_ent):
                    s_ent[i] = True
                    score[i] = -(rv[i] / 100.0)
                l_ex[i] = rv[i] > r_ex
                s_ex[i] = rv[i] < (100.0 - r_ex)

    return l_ent, s_ent, score, l_ex, s_ex, a


def evaluate_grok_signal(
    symbol: str,
    raw_bars: list[dict[str, Any]],
    quote: Optional[dict[str, Any]] = None,
    family: str = "breakout",
    params: Optional[dict[str, Any]] = None,
    gap_max_pct: float = 4.0,
    allow_short: bool = True,
) -> dict[str, Any]:
    """Evaluate single-symbol Grok signal with Gap-Up anti-chasing filter & 2.0x ATR(14) stop."""
    sym = str(symbol or "").strip().upper()
    fam = family if family in FAMILIES else "breakout"
    p = dict(FAMILIES[fam]["default"])
    if isinstance(params, dict):
        p.update(params)

    bars = _norm_bars(raw_bars)
    if len(bars) < 25:
        return {
            "symbol": sym,
            "family": fam,
            "action": "HOLD",
            "score": 0.0,
            "atr14": 0.0,
            "stop_price": 0.0,
            "gap_pct": 0.0,
            "gap_blocked": False,
            "reason": f"日 K 資料不足 ({len(bars)} 根，至少需 25 根)",
        }

    l_ent, s_ent, sc, l_ex, s_ex, a = prepare_signals(bars, fam, p, allow_short=allow_short)
    last_bar = bars[-1]
    px = float((quote or {}).get("price") or last_bar["c"] or 0.0)
    prev_c = float((quote or {}).get("prev_close") or (bars[-2]["c"] if len(bars) >= 2 else last_bar["c"]) or px)
    open_px = float((quote or {}).get("open") or last_bar["o"] or px)
    gap_pct = round(((open_px / prev_c) - 1.0) * 100.0, 2) if prev_c > 0 else 0.0

    atr_val = float(a[-1] or (px * 0.025))
    stop_mult = float(p.get("stop_atr", 2.0))

    # Check latest signal (last bar or previous bar for next-day open execution)
    is_long = bool(l_ent[-1] or (len(bars) >= 2 and l_ent[-2] and not l_ex[-1]))
    is_short = bool(allow_short and (s_ent[-1] or (len(bars) >= 2 and s_ent[-2] and not s_ex[-1])))
    sig_score = float(sc[-1] if sc[-1] != 0 else (sc[-2] if len(sc) >= 2 else 0.0))

    action = "HOLD"
    gap_blocked = False
    stop_px = 0.0
    reason = f"Grok {fam} 觀望（未達進場條件）"

    if is_long:
        if gap_pct > gap_max_pct:
            gap_blocked = True
            reason = f"🛑 跳空開高 +{gap_pct}% > {gap_max_pct}% 防追高略過"
        else:
            action = "BUY"
            stop_px = round(max(0.01, px - stop_mult * atr_val), 2)
            reason = f"Grok {fam} 多單進場 (score {sig_score:.3f} · 2×ATR停損 {stop_px})"
    elif is_short:
        if gap_pct < -gap_max_pct:
            gap_blocked = True
            reason = f"🛑 跳空開低 {gap_pct}% < -{gap_max_pct}% 防追殺略過"
        else:
            action = "SHORT_SELL"
            stop_px = round(px + stop_mult * atr_val, 2)
            reason = f"Grok {fam} 空單進場 (score {sig_score:.3f} · 2×ATR停損 {stop_px})"
    elif l_ex[-1]:
        reason = f"Grok {fam} 觸發多單出場線（跌破均線／RSI達標）"

    return {
        "symbol": sym,
        "family": fam,
        "action": action,
        "score": round(sig_score, 4),
        "price": round(px, 2),
        "atr14": round(atr_val, 3),
        "stop_price": stop_px,
        "gap_pct": gap_pct,
        "gap_blocked": gap_blocked,
        "exit_long_flag": bool(l_ex[-1]),
        "exit_short_flag": bool(s_ex[-1]),
        "reason": reason,
    }


def _simulate_portfolio(
    series: dict[str, list[dict[str, Any]]],
    family: str,
    p: dict[str, Any],
    d0: int,
    d1: int,
    cal: list[str],
    capital: float = 1_000_000.0,
    lot: int = 1000,
) -> dict[str, Any]:
    idx = {c: {b["t"]: i for i, b in enumerate(bars)} for c, bars in series.items()}
    prep = {c: prepare_signals(bars, family, p, allow_short=False) for c, bars in series.items()}
    cash = float(capital)
    pos: dict[str, dict[str, Any]] = {}
    pnls: list[float] = []
    pending: list[tuple[float, str]] = []
    peak = capital
    mdd = 0.0
    max_pos = int(p.get("max_positions", 2))
    stop_atr_m = float(p.get("stop_atr", 2.0))
    max_hold = int(p.get("max_hold", 20))
    eq = capital

    for di in range(d0, d1):
        day = cal[di]
        eq_prev = eq
        for sc_val, code in sorted(pending, reverse=True):
            if len(pos) >= max_pos or code in pos:
                continue
            i = idx[code].get(day)
            if i is None or i == 0:
                continue
            b = series[code][i]
            prev = series[code][i - 1]["c"]
            if prev <= 0 or b["o"] >= prev * 1.098:
                continue
            tk = tw_tick_size(b["o"], code)
            px = b["o"] + tk  # +1 tick slippage
            budget = min(cash, eq_prev / max_pos)
            lots = int(budget // (px * lot * 1.001))
            if lots < 1:
                continue
            qty = lots * lot
            notional = qty * px
            fee = tw_fee(notional)
            if cash < notional + fee:
                continue
            cash -= notional + fee
            a_val = prep[code][5][i - 1] or (px * 0.03)
            pos[code] = {
                "entry_day": day,
                "entry_i": di,
                "px": px,
                "qty": qty,
                "fee": fee,
                "stop": px - stop_atr_m * a_val,
            }
        pending = []

        for code in list(pos):
            ps = pos[code]
            i = idx[code].get(day)
            if i is None or ps["entry_day"] == day:
                continue
            b = series[code][i]
            reason = None
            exit_px = b["c"]
            if b["l"] <= ps["stop"]:
                reason = "stop"
                exit_px = min(b["o"], ps["stop"])
            elif prep[code][3][i]:
                reason = "signal"
                exit_px = b["c"]
            elif di - ps["entry_i"] >= max_hold:
                reason = "max_hold"
                exit_px = b["c"]
            if reason:
                tk = tw_tick_size(exit_px, code)
                exit_px = max(0.01, exit_px - tk)
                notional = ps["qty"] * exit_px
                fee = tw_fee(notional)
                tax = tw_tax(notional, code)
                cash += notional - fee - tax
                pnl = notional - fee - tax - ps["qty"] * ps["px"] - ps["fee"]
                pnls.append(pnl)
                del pos[code]

        mv = 0.0
        for code, ps in pos.items():
            i = idx[code].get(day)
            last = series[code][i]["c"] if i is not None else ps["px"]
            mv += ps["qty"] * last
        eq = cash + mv
        peak = max(peak, eq)
        if peak > 0:
            mdd = max(mdd, (peak - eq) / peak)

        for code in series:
            i = idx[code].get(day)
            if i is not None and prep[code][0][i] and code not in pos:
                pending.append((prep[code][2][i], code))

    # Close remaining positions at end of fold for consistent OOS accounting
    if d1 > d0:
        end_day = cal[d1 - 1]
        for code, ps in list(pos.items()):
            i = idx[code].get(end_day)
            px = series[code][i]["c"] if i is not None else ps["px"]
            notional = ps["qty"] * px
            fee = tw_fee(notional)
            tax = tw_tax(notional, code)
            cash += notional - fee - tax
            pnl = notional - fee - tax - ps["qty"] * ps["px"] - ps["fee"]
            pnls.append(pnl)
        eq = cash
        peak = max(peak, eq)
        if peak > 0:
            mdd = max(mdd, (peak - eq) / peak)

    wins = [x for x in pnls if x > 0]
    losses = [x for x in pnls if x <= 0]
    pf = round(sum(wins) / -sum(losses), 2) if losses and sum(losses) < 0 else (99.0 if wins else 0.0)
    return {
        "ret_pct": round((eq / capital - 1.0) * 100.0, 2),
        "trades": len(pnls),
        "win_rate": round(len(wins) / len(pnls) * 100.0, 1) if pnls else 0.0,
        "pf": pf,
        "mdd_pct": round(mdd * 100.0, 2),
        "pnls": pnls,
    }


def _score_fold(m: dict[str, Any]) -> float:
    if m["trades"] < 2:
        return -1e9
    return m["ret_pct"] - 0.5 * m["mdd_pct"]


def run_walk_forward(
    raw_series: dict[str, list[dict[str, Any]]],
    families: Optional[list[str]] = None,
    train: int = 90,
    test: int = 30,
    warmup: int = 60,
    capital: float = 1_000_000.0,
) -> dict[str, Any]:
    """Run rolling Walk-Forward OOS optimization across Grok winning families."""
    series = {k: _norm_bars(v) for k, v in raw_series.items() if len(_norm_bars(v)) >= 60}
    if not series:
        return {"ok": False, "mode": "cash", "reason": "可用日 K 標的不足（至少需 60 根日 K）", "families": {}}

    cnt: dict[str, int] = {}
    for bars in series.values():
        for b in bars:
            if b["t"]:
                cnt[b["t"]] = cnt.get(b["t"], 0) + 1
    need = max(1, len(series) // 2)
    cal = sorted(d for d, k in cnt.items() if k >= need)
    if len(cal) < warmup + 30:
        return {"ok": False, "mode": "cash", "reason": f"共同交易日不足 ({len(cal)} 天)", "families": {}}

    # Adapt train/test windows gracefully if history is shorter than 180 days
    eff_train = min(train, max(30, (len(cal) - warmup) * 2 // 3))
    eff_test = min(test, max(15, (len(cal) - warmup - eff_train)))
    folds: list[tuple[int, int, int]] = []
    d = warmup
    while d + eff_train + eff_test <= len(cal):
        folds.append((d, d + eff_train, d + eff_train + eff_test))
        d += eff_test
    if not folds and len(cal) > warmup + 25:
        split = warmup + (len(cal) - warmup) * 2 // 3
        folds.append((warmup, split, len(cal)))

    fams = [f for f in (families or ["ma_cross", "breakout", "pullback"]) if f in FAMILIES]
    fam_results: dict[str, Any] = {}
    best_fam: Optional[str] = None
    best_score = -1e9

    for fam in fams:
        chain = 1.0
        total_trades = 0
        total_wins = 0
        gross_w = 0.0
        gross_l = 0.0
        worst_mdd = 0.0
        latest_params = dict(FAMILIES[fam]["default"])

        for (a, b, e) in folds:
            best_m = None
            best_p = dict(FAMILIES[fam]["default"])
            for p in iter_grid(fam):
                m = _simulate_portfolio(series, fam, p, a, b, cal, capital=capital)
                if best_m is None or _score_fold(m) > _score_fold(best_m):
                    best_m, best_p = m, p
            oos = _simulate_portfolio(series, fam, best_p, b, e, cal, capital=capital)
            chain *= 1.0 + oos["ret_pct"] / 100.0
            latest_params = best_p
            for pnl in oos["pnls"]:
                total_trades += 1
                if pnl > 0:
                    total_wins += 1
                    gross_w += pnl
                else:
                    gross_l += -pnl
            worst_mdd = max(worst_mdd, oos["mdd_pct"])

        oos_ret = round((chain - 1.0) * 100.0, 2)
        oos_pf = round(gross_w / gross_l, 2) if gross_l > 0 else (99.0 if gross_w > 0 else 0.0)
        oos_wr = round(total_wins / total_trades * 100.0, 1) if total_trades > 0 else 0.0
        fam_results[fam] = {
            "name": FAMILIES[fam]["name"],
            "oos_ret_pct": oos_ret,
            "oos_trades": total_trades,
            "oos_win_rate": oos_wr,
            "oos_pf": oos_pf,
            "oos_worst_mdd_pct": round(worst_mdd, 2),
            "latest_params": latest_params,
        }
        fam_sc = oos_ret - 0.5 * worst_mdd
        if oos_ret > 0 and oos_pf >= 1.05 and fam_sc > best_score:
            best_score = fam_sc
            best_fam = fam

    return {
        "ok": True,
        "mode": "trade" if best_fam else "cash",
        "chosen_family": best_fam or "breakout",
        "chosen_params": fam_results[best_fam]["latest_params"] if best_fam else FAMILIES["breakout"]["default"],
        "folds_count": len(folds),
        "symbols_count": len(series),
        "calendar_days": len(cal),
        "families": fam_results,
        "summary": (
            f"Walk-Forward OOS 勝出：{best_fam} ({fam_results[best_fam]['oos_ret_pct']:+.2f}%, PF {fam_results[best_fam]['oos_pf']}, 勝率 {fam_results[best_fam]['oos_win_rate']}%)"
            if best_fam
            else "所有家族 OOS 未達正報酬門檻 → 建議空手觀望 (cash) 保護本金"
        ),
    }
