import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

# 1. 데이터 불러오기
farm_df = pd.read_csv("farm_data.csv")
growth_df = pd.read_csv("growth_metrics.csv")

# 2. 시간 컬럼 자동 인식 및 datetime 변환 (.jpg 확장자 제거 처리 추가)
farm_time_col = farm_df.columns[0]
farm_df["dt"] = pd.to_datetime(farm_df[farm_time_col])

clean_ts = growth_df["timestamp"].astype(str).str.replace(r"\.[^.]+$", "", regex=True)
growth_df["dt"] = pd.to_datetime(clean_ts, format="%Y-%m-%d_%H%M", errors="coerce")

# 카메라 구도가 최종 고정된 11월 28일 20시 이후 데이터만 필터링 (깔끔한 연속 성장 곡선용)
start_dt = pd.to_datetime("2026-11-28 20:00")
farm_df = farm_df[farm_df["dt"] >= start_dt].sort_values("dt")
growth_df = growth_df[growth_df["dt"] >= start_dt].sort_values("dt")

# 3. 4단 대시보드 레이아웃 생성
fig, axes = plt.subplots(4, 1, figsize=(14, 16), sharex=True)
plt.subplots_adjust(hspace=0.25)

# 주요 재배 이벤트 세로선 표시용 날짜
thinning_dt = pd.to_datetime("2026-12-01 20:00")     # 솎아내기
water_change_dt = pd.to_datetime("2026-12-05 14:00") # 첫 전체 물갈이

# [1단] 상추 잎 면적 성장 곡선 & 평균/표준편차 (cm²)
ax1 = axes[0]
ax1.plot(growth_df["dt"], growth_df["top_left_cm2"], marker="o", alpha=0.7, label="Top Left (cm2)")
ax1.plot(growth_df["dt"], growth_df["top_right_cm2"], marker="s", alpha=0.7, label="Top Right (cm2)")
ax1.plot(growth_df["dt"], growth_df["bottom_center_cm2"], marker="^", alpha=0.7, label="Bottom Center (cm2)")
ax1.plot(growth_df["dt"], growth_df["mean_cm2"], color="black", linewidth=2.5, label="Mean Area (cm2)")
ax1.fill_between(growth_df["dt"],
                 growth_df["mean_cm2"] - growth_df["std_cm2"],
                 growth_df["mean_cm2"] + growth_df["std_cm2"],
                 color="gray", alpha=0.2, label="Mean ± Std Dev")

ax1.axvline(thinning_dt, color="red", linestyle=":", alpha=0.8, label="Thinning (12/01)")
ax1.axvline(water_change_dt, color="blue", linestyle=":", alpha=0.8, label="Water Change (12/05)")
ax1.set_title("1. Lettuce Leaf Area Growth: Individual, Mean & Std Dev (cm2)", fontsize=13, fontweight="bold")
ax1.set_ylabel("Area (cm2)")
ax1.legend(loc="upper left", ncol=3)
ax1.grid(True, alpha=0.3)

# [2단] 온도 (°C) & 습도 (%)
ax2 = axes[1]
temp_col = [c for c in farm_df.columns if "temp" in c.lower()][0]
hum_col = [c for c in farm_df.columns if "hum" in c.lower()][0]

ax2_twin = ax2.twinx()
p1 = ax2.plot(farm_df["dt"], farm_df[temp_col], color="tab:red", label="Temperature (C)")
p2 = ax2_twin.plot(farm_df["dt"], farm_df[hum_col], color="tab:blue", alpha=0.7, label="Humidity (%)")
ax2.axhspan(18, 24, color="green", alpha=0.1, label="Optimal Temp (18-24C)")

ax2.set_title("2. Temperature & Humidity", fontsize=13, fontweight="bold")
ax2.set_ylabel("Temperature (C)", color="tab:red")
ax2_twin.set_ylabel("Humidity (%)", color="tab:blue")
lines = p1 + p2
ax2.legend(lines, [l.get_label() for l in lines], loc="upper left")
ax2.grid(True, alpha=0.3)

# [3단] CO2 농도 (ppm)
ax3 = axes[2]
co2_cols = [c for c in farm_df.columns if "co2" in c.lower()]
if co2_cols:
    ax3.plot(farm_df["dt"], farm_df[co2_cols[0]], color="tab:purple", label="CO2 (ppm)")
    ax3.axhline(400, color="gray", linestyle="--", alpha=0.5, label="Outdoor Baseline (~400ppm)")
ax3.set_title("3. CO2 Concentration (ppm)", fontsize=13, fontweight="bold")
ax3.set_ylabel("CO2 (ppm)")
ax3.legend(loc="upper left")
ax3.grid(True, alpha=0.3)

# [4단] LED 조명 및 팬 가동 상태
ax4 = axes[3]
device_cols = [c for c in farm_df.columns if any(k in c.lower() for k in ["led", "light", "fan", "plug"])]
for idx, col in enumerate(device_cols):
    vals = farm_df[col].apply(lambda x: 1 if str(x).lower() in ["on", "1", "true"] else 0)
    ax4.step(farm_df["dt"], vals + idx * 1.2, where="post", label=col)

ax4.set_title("4. Actuator Status (LED / Fan)", fontsize=13, fontweight="bold")
ax4.set_ylabel("State (ON/OFF)")
ax4.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d %H:%M"))
plt.xticks(rotation=30)
ax4.legend(loc="upper left")
ax4.grid(True, alpha=0.3)

plt.tight_layout()
plt.savefig("growth_dashboard.png", dpi=150)
print("✅ 대시보드 생성 완료: growth_dashboard.png")
