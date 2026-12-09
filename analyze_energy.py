import csv
import json
import math
import os
from collections import defaultdict
from datetime import datetime, timezone, timedelta

FARM_DATA_FILE = "farm_data.csv"
GROWTH_METRICS_FILE = "growth_metrics.csv"
DAILY_OUTPUT_CSV = "daily_energy_metrics.csv"
REPORT_OUTPUT_JSON = "energy_report.json"

RATE_JPY_KWH = 36.4
V_MIN_SPEC = 95.0
V_MAX_SPEC = 107.0
LED_RATED_HOURS = 30000
STATUS_WINDOW_DAYS = 3

def to_float(val):
    if val is None:
        return None
    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "inf", "-inf"):
        return None
    try:
        v = float(s)
        return v if math.isfinite(v) else None
    except ValueError:
        return None

def mean_std(vals):
    n = len(vals)
    if n == 0:
        return None, None
    mu = sum(vals) / n
    if n < 2:
        return mu, 0.0
    var = sum((x - mu) ** 2 for x in vals) / (n - 1)
    return mu, math.sqrt(var)

def clean_3sigma_baseline(vals):
    """1차 3-Sigma로 이상치를 제외한 순수 정상 데이터만으로 2차 기준선(평균, 표준편차) 산출"""
    mu1, sd1 = mean_std(vals)
    if mu1 is None:
        return None, None
    if sd1 == 0 or len(vals) < 10:
        return mu1, sd1
    inliers = [x for x in vals if abs(x - mu1) <= 3.0 * sd1]
    if len(inliers) < 5:
        return mu1, sd1
    return mean_std(inliers)

def calc_vpd(t, rh):
    if t is None or rh is None:
        return None
    svp = 0.61078 * math.exp((17.27 * t) / (t + 237.3))
    return round(max(0.0, svp * (1.0 - rh / 100.0)), 3)

def avg_valid(arr):
    valid = [x for x in arr if x is not None]
    return round(sum(valid) / len(valid), 3) if valid else ""

def main():
    if not os.path.isfile(FARM_DATA_FILE):
        raise FileNotFoundError(f"{FARM_DATA_FILE} 없음")

    farm_rows = []
    with open(FARM_DATA_FILE, "r", encoding="utf-8-sig", newline="") as f:
        for raw_r in csv.DictReader(f):
            r = {(k or "").strip(): v for k, v in raw_r.items()}
            ts = (r.get("timestamp_jst") or "").strip()
            if not ts:
                continue
            try:
                dt = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue
            farm_rows.append({
                "dt": dt,
                "ts": ts,
                "date": dt.strftime("%Y-%m-%d"),
                "temp": to_float(r.get("temperature_c")),
                "rh": to_float(r.get("humidity_pct")),
                "co2": to_float(r.get("co2_ppm")),
                "state": (r.get("plug_state") or "").strip().lower(),
                "pw": to_float(r.get("power_w")) or 0.0,
                "v": to_float(r.get("voltage_v")),
                "a": to_float(r.get("current_a")),
                "va": to_float(r.get("apparent_va")),
                "var": to_float(r.get("reactive_var")),
                "pf": to_float(r.get("power_factor")),
            })
    farm_rows.sort(key=lambda x: x["dt"])

    growth_by_date = {}
    if os.path.isfile(GROWTH_METRICS_FILE):
        with open(GROWTH_METRICS_FILE, "r", encoding="utf-8-sig", newline="") as f:
            for raw_r in csv.DictReader(f):
                r = {(k or "").strip(): v for k, v in raw_r.items()}
                ts = (r.get("timestamp") or "").strip()
                t_cm2 = to_float(r.get("total_cm2"))
                if not ts or t_cm2 is None:
                    continue
                d = ts.split("_")[0]
                if d not in growth_by_date or ts > growth_by_date[d]["ts"]:
                    growth_by_date[d] = {
                        "ts": ts,
                        "total_cm2": t_cm2,
                        "mean_cm2": to_float(r.get("mean_cm2")),
                    }

    # 2단계 반복 3-Sigma 클리핑으로 순수 정상 구간 기준선 학습
    on_rows = [r for r in farm_rows if r["state"] == "on" and r["pw"] > 0]
    pw_vals = [r["pw"] for r in on_rows]
    cur_vals = [r["a"] for r in on_rows if r["a"] is not None]
    pf_vals = [r["pf"] for r in on_rows if r["pf"] is not None and r["pf"] > 0]
    v_vals = [r["v"] for r in farm_rows if r["v"] is not None]

    pw_mu, pw_sd = clean_3sigma_baseline(pw_vals)
    cur_mu, cur_sd = clean_3sigma_baseline(cur_vals)
    pf_mu, pf_sd = clean_3sigma_baseline(pf_vals)
    v_mu, v_sd = clean_3sigma_baseline(v_vals)

    total_wh = 0.0
    on_hours = 0
    switches = 0
    max_cont_on = 0
    cur_cont_on = 0
    prev_state = None
    v_spec_violations = 0
    anomalies = []
    daily_map = defaultdict(list)

    for r in farm_rows:
        daily_map[r["date"]].append(r)
        st, pw, v, a, pf = r["state"], r["pw"], r["v"], r["a"], r["pf"]
        total_wh += pw

        if prev_state in ("on", "off") and st in ("on", "off") and st != prev_state:
            switches += 1
        if st in ("on", "off"):
            prev_state = st

        if st == "on":
            on_hours += 1
            cur_cont_on += 1
            max_cont_on = max(max_cont_on, cur_cont_on)

            if pw_mu is not None and pw_sd is not None and len(pw_vals) >= 10:
                tol_pw = max(3.0 * pw_sd, 0.5)
                if abs(pw - pw_mu) > tol_pw:
                    anomalies.append({"dt": r["dt"], "ts": r["ts"], "method": "Calibrated-3Sigma", "metric": "power_w", "val": pw})
            if cur_mu is not None and cur_sd is not None and a is not None and len(cur_vals) >= 10:
                tol_cur = max(3.0 * cur_sd, 0.01)
                if abs(a - cur_mu) > tol_cur:
                    anomalies.append({"dt": r["dt"], "ts": r["ts"], "method": "Calibrated-3Sigma", "metric": "current_a", "val": a})
            if pf_mu is not None and pf_sd is not None and pf is not None and pf > 0 and len(pf_vals) >= 10:
                tol_pf = max(3.0 * pf_sd, 0.02)
                if pf < pf_mu - tol_pf:
                    anomalies.append({"dt": r["dt"], "ts": r["ts"], "method": "Calibrated-3Sigma", "metric": "power_factor", "val": pf})
        else:
            cur_cont_on = 0
            if pw > 1.0:
                anomalies.append({"dt": r["dt"], "ts": r["ts"], "method": "Rule", "metric": "standby_power_w", "val": pw})

        if v is not None and (v < V_MIN_SPEC or v > V_MAX_SPEC):
            v_spec_violations += 1
            anomalies.append({"dt": r["dt"], "ts": r["ts"], "method": "Rule(Law)", "metric": "voltage_v", "val": v})
    headers = [
        "date", "on_hours", "energy_wh", "energy_kwh", "cost_jpy",
        "avg_temp_c", "avg_humidity_pct", "avg_co2_ppm", "avg_vpd_kpa",
        "avg_voltage_v", "avg_current_a", "avg_power_factor",
        "total_leaf_cm2", "mean_leaf_cm2", "daily_growth_cm2",
        "eue_wh_per_cm2", "growth_cm2_per_kwh",
    ]
    prev_cm2 = None
    with open(DAILY_OUTPUT_CSV, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=headers)
        writer.writeheader()
        for d in sorted(daily_map.keys()):
            items = daily_map[d]
            on_it = [x for x in items if x["state"] == "on"]
            env_it = on_it if on_it else items

            d_wh = round(sum(x["pw"] for x in items), 2)
            d_kwh = round(d_wh / 1000.0, 4)
            d_cost = round(d_kwh * RATE_JPY_KWH, 2)

            g = growth_by_date.get(d)
            t_cm2 = round(g["total_cm2"], 3) if g else None
            m_cm2 = round(g["mean_cm2"], 3) if (g and g["mean_cm2"] is not None) else ""
            d_cm2, eue, g_kwh = "", "", ""
            if t_cm2 is not None:
                if prev_cm2 is not None:
                    diff = round(t_cm2 - prev_cm2, 3)
                    d_cm2 = diff
                    if diff > 0 and d_wh > 0:
                        eue = round(d_wh / diff, 3)
                    if d_kwh > 0:
                        g_kwh = round(diff / d_kwh, 2)
                prev_cm2 = t_cm2

            writer.writerow({
                "date": d,
                "on_hours": len(on_it),
                "energy_wh": d_wh,
                "energy_kwh": d_kwh,
                "cost_jpy": d_cost,
                "avg_temp_c": avg_valid([x["temp"] for x in env_it]),
                "avg_humidity_pct": avg_valid([x["rh"] for x in env_it]),
                "avg_co2_ppm": avg_valid([x["co2"] for x in env_it]),
                "avg_vpd_kpa": avg_valid([calc_vpd(x["temp"], x["rh"]) for x in env_it]),
                "avg_voltage_v": avg_valid([x["v"] for x in items]),
                "avg_current_a": avg_valid([x["a"] for x in on_it]),
                "avg_power_factor": avg_valid([x["pf"] for x in on_it if x["pf"] and x["pf"] > 0]),
                "total_leaf_cm2": "" if t_cm2 is None else t_cm2,
                "mean_leaf_cm2": m_cm2,
                "daily_growth_cm2": d_cm2,
                "eue_wh_per_cm2": eue,
                "growth_cm2_per_kwh": g_kwh,
            })

    # 최근 3일(72시간) 롤링 윈도우 기준 실시간 설비 상태(NORMAL / WARNING) 판정
    latest_dt = farm_rows[-1]["dt"] if farm_rows else datetime.now()
    window_start = latest_dt - timedelta(days=STATUS_WINDOW_DAYS)
    recent_3d_anomalies = [
        {k: v for k, v in a.items() if k != "dt"}
        for a in anomalies if a["dt"] >= window_start
    ]
    historical_recent_10 = [
        {k: v for k, v in a.items() if k != "dt"}
        for a in anomalies[-10:]
    ]

    total_kwh = round(total_wh / 1000.0, 4)
    total_cost = round(total_kwh * RATE_JPY_KWH, 2)
    eue_cum = round(total_wh / prev_cm2, 3) if (prev_cm2 and prev_cm2 > 0) else None
    jst_now = datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M:%S")

    report = {
        "generated_at_jst": jst_now,
        "detection_methodology": "2-Stage Calibrated 3-Sigma SPC + Japanese Electricity Business Act Rule-based",
        "predictive_maintenance": {
            "status": "WARNING" if recent_3d_anomalies else "NORMAL",
            "status_window_days": STATUS_WINDOW_DAYS,
            "recent_window_anomaly_count": len(recent_3d_anomalies),
            "recent_window_anomalies": recent_3d_anomalies,
            "total_on_hours": on_hours,
            "led_remaining_life_pct": round(max(0.0, (1 - on_hours / LED_RATED_HOURS) * 100), 3),
            "relay_switching_cycles": switches,
            "max_continuous_on_hours": max_cont_on,
            "calibrated_3sigma_baselines": {
                "power_w": {"mean": round(pw_mu, 3) if pw_mu is not None else None, "std": round(pw_sd, 4) if pw_sd is not None else None},
                "current_a": {"mean": round(cur_mu, 4) if cur_mu is not None else None, "std": round(cur_sd, 5) if cur_sd is not None else None},
                "power_factor": {"mean": round(pf_mu, 4) if pf_mu is not None else None, "std": round(pf_sd, 5) if pf_sd is not None else None},
                "voltage_v": {"mean": round(v_mu, 2) if v_mu is not None else None, "std": round(v_sd, 3) if v_sd is not None else None},
            },
            "legal_voltage_violations": v_spec_violations,
            "historical_anomaly_count": len(anomalies),
            "historical_recent_anomalies": historical_recent_10,
        },
        "energy_efficiency": {
            "total_energy_wh": round(total_wh, 2),
            "total_energy_kwh": total_kwh,
            "total_cost_jpy": total_cost,
            "cost_per_plant_jpy": round(total_cost / 3.0, 2),
            "latest_total_leaf_cm2": prev_cm2,
            "cumulative_eue_wh_per_cm2": eue_cum,
        },
    }

    with open(REPORT_OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print("완료:", json.dumps(report["energy_efficiency"], ensure_ascii=False))

if __name__ == "__main__":
    main()
