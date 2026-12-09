import os
import json
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

# 1. 데이터 불러오기
farm_df = pd.read_csv("farm_data.csv")
growth_df = pd.read_csv("growth_metrics.csv")
daily_df = pd.read_csv("daily_energy_metrics.csv") if os.path.isfile("daily_energy_metrics.csv") else pd.DataFrame()
report = json.load(open("energy_report.json", encoding="utf-8")) if os.path.isfile("energy_report.json") else {}

# 2. 시간 컬럼 정규화 및 datetime 변환
farm_df["dt"] = pd.to_datetime(farm_df["timestamp_jst"])
clean_ts = growth_df["timestamp"].astype(str).str.replace(r"\.[^.]+$", "", regex=True)
growth_df["dt"] = pd.to_datetime(clean_ts, format="%Y-%m-%d_%H%M", errors="coerce")

# 카메라 구도가 최종 고정된 11월 28일 20시 이후 데이터 필터링
start_dt = pd.to_datetime("2026-11-28 20:00")
farm_df = farm_df[farm_df["dt"] >= start_dt].sort_values("dt")
growth_df = growth_df[growth_df["dt"] >= start_dt].sort_values("dt")

if not daily_df.empty:
    daily_df["dt"] = pd.to_datetime(daily_df["date"]) + pd.Timedelta(hours=12)
    daily_df = daily_df[daily_df["dt"] >= start_dt].sort_values("dt")

# 3. 5단 통합 파실리티 & 생장 대시보드 레이아웃 생성
fig, axes = plt.subplots(5, 1, figsize=(14, 20), sharex=True)
plt.subplots_adjust(hspace=0.28)

thinning_dt = pd.to_datetime("2026-12-01 20:00")
water_change_dt = pd.to_datetime("2026-12-05 14:00")

# [1단] 상추 잎 면적 성장 곡선 & 평균/표준편차 (cm2)
ax1 = axes[0]
ax1.plot(growth_df["dt"], growth_df["top_left_cm2"], marker="o", alpha=0.7, label="Top Left (cm2)")
ax1.plot(growth_df["dt"], growth_df["top_right_cm2"], marker="s", alpha=0.7, label="Top Right (cm2)")
ax1.plot(growth_df["dt"], growth_df["bottom_center_cm2"], marker="^", alpha=0.7, label="Bottom Center (cm2)")
ax1.plot(growth_df["dt"], growth_df["mean_cm2"], color="black", linewidth=2.5, label="Mean Area (cm2)")
ax1.fill_between(
    growth_df["dt"],
    growth_df["mean_cm2"] - growth_df["std_cm2"],
    growth_df["mean_cm2"] + growth_df["std_cm2"],
    color="gray", alpha=0.2, label="Mean ± Std Dev"
)
ax1.axvline(thinning_dt, color="red", linestyle=":", alpha=0.8, label="Thinning (12/01)")
ax1.axvline(water_change_dt, color="blue", linestyle=":", alpha=0.8, label="Water Change (12/05)")
ax1.set_title("1. Lettuce Leaf Area Growth: Individual, Mean & Std Dev (cm2)", fontsize=13, fontweight="bold")
ax1.set_ylabel("Area (cm2)")
ax1.legend(loc="upper left", ncol=3, fontsize=9)
ax1.grid(True, alpha=0.3)

# [2단] 실내 vs 후나바시시 외기 온도 (°C) & 습도 (%)
ax2 = axes[1]
ax2_twin = ax2.twinx()
p1 = ax2.plot(farm_df["dt"], farm_df["temperature_c"], color="tab:red", linewidth=1.8, label="Indoor Temp (C)")
lines = list(p1)

if "outdoor_temp_c" in farm_df.columns and farm_df["outdoor_temp_c"].notna().any():
    p_out = ax2.plot(
        farm_df["dt"], farm_df["outdoor_temp_c"],
        color="tab:orange", linestyle="--", alpha=0.85, label="Funabashi Outdoor Temp (C)"
    )
    lines += list(p_out)

p2 = ax2_twin.plot(farm_df["dt"], farm_df["humidity_pct"], color="tab:blue", alpha=0.65, label="Indoor Humidity (%)")
lines += list(p2)

if "outdoor_humidity_pct" in farm_df.columns and farm_df["outdoor_humidity_pct"].notna().any():
    p_out_hum = ax2_twin.plot(
        farm_df["dt"], farm_df["outdoor_humidity_pct"],
        color="deepskyblue", linestyle=":", alpha=0.75, label="Funabashi Outdoor Humidity (%)"
    )
    lines += list(p_out_hum)

ax2.axhspan(18, 24, color="green", alpha=0.1, label="Optimal Indoor Temp (18-24C)")
ax2.set_title("2. Indoor vs Funabashi Outdoor Temperature & Humidity", fontsize=13, fontweight="bold")
ax2.set_ylabel("Temperature (C)", color="tab:red")
ax2_twin.set_ylabel("Humidity (%)", color="tab:blue")
ax2.legend(lines, [l.get_label() for l in lines], loc="upper left", ncol=2, fontsize=9)
ax2.grid(True, alpha=0.3)

# [3단] CO2 농도 (ppm)
ax3 = axes[2]
ax3.plot(farm_df["dt"], farm_df["co2_ppm"], color="tab:purple", label="CO2 (ppm)")
ax3.axhline(400, color="gray", linestyle="--", alpha=0.5, label="Outdoor Baseline (~400ppm)")
ax3.set_title("3. CO2 Concentration (ppm)", fontsize=13, fontweight="bold")
ax3.set_ylabel("CO2 (ppm)")
ax3.legend(loc="upper left", fontsize=9)
ax3.grid(True, alpha=0.3)

# [4단] 실시간 소비전력 (W) & 2단계 3-Sigma 예지보전 이상 감지
ax4 = axes[3]
ax4.plot(farm_df["dt"], farm_df["power_w"], color="tab:green", linewidth=1.5, label="Active Power (W)")

pm = report.get("predictive_maintenance", {})
pw_base = pm.get("calibrated_3sigma_baselines", {}).get("power_w", {})
pw_mu, pw_sd = pw_base.get("mean"), pw_base.get("std")
status_txt = pm.get("status", "N/A")

if pw_mu is not None and pw_sd is not None:
    tol = max(3.0 * pw_sd, 0.5)
    low_b, high_b = pw_mu - tol, pw_mu + tol
    ax4.axhspan(low_b, high_b, color="limegreen", alpha=0.15, label=f"Calibrated 3-Sigma Band ({low_b:.1f}-{high_b:.1f}W)")
    on_mask = (farm_df["plug_state"].astype(str).str.lower() == "on") & (farm_df["power_w"] > 0)
    anom_df = farm_df[on_mask & ((farm_df["power_w"] < low_b) | (farm_df["power_w"] > high_b))]
    if not anom_df.empty:
        ax4.scatter(anom_df["dt"], anom_df["power_w"], color="red", zorder=5, s=45, label=f"3-Sigma Anomaly ({len(anom_df)} pts)")

ax4.set_title(f"4. Power Telemetry & 3-Sigma Predictive Maintenance [Status: {status_txt}]", fontsize=13, fontweight="bold")
ax4.set_ylabel("Power (W)")
ax4.legend(loc="upper left", ncol=3, fontsize=9)
ax4.grid(True, alpha=0.3)

# [5단] 일일 투입 에너지 (Wh) & 생장 에너지 효율 (EUE, Wh/cm2)
ax5 = axes[4]
if not daily_df.empty:
    ax5_twin = ax5.twinx()
    b1 = ax5.bar(daily_df["dt"], daily_df["energy_wh"], width=0.55, color="skyblue", alpha=0.75, label="Daily Energy (Wh)")
    eue_valid = daily_df[daily_df["eue_wh_per_cm2"].notna()]
    l1 = ax5_twin.plot(
        eue_valid["dt"], eue_valid["eue_wh_per_cm2"],
        color="darkblue", marker="D", linewidth=2, label="EUE (Wh / cm2 growth)"
    )
    ax5.set_ylabel("Daily Energy (Wh)", color="steelblue")
    ax5_twin.set_ylabel("EUE (Wh/cm2)", color="darkblue")
    ax5.legend([b1] + l1, ["Daily Energy (Wh)", "EUE (Wh / cm2 growth)"], loc="upper left", fontsize=9)

eff = report.get("energy_efficiency", {})
cum_eue = eff.get("cumulative_eue_wh_per_cm2", "N/A")
tot_jpy = eff.get("total_cost_jpy", "N/A")
ax5.set_title(f"5. Daily Energy Input & Energy Use Effectiveness (Cumulative EUE: {cum_eue} Wh/cm2 | Cost: {tot_jpy} JPY)", fontsize=13, fontweight="bold")
ax5.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d %H:%M"))
plt.xticks(rotation=30)
ax5.grid(True, alpha=0.3)

plt.tight_layout()
plt.savefig("growth_dashboard.png", dpi=150)
print("✅ 5단 통합 대시보드 생성 완료: growth_dashboard.png")
