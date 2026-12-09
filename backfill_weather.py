import csv
from datetime import datetime
import requests

CSV_FILE = "farm_data.csv"
ARCHIVE_URL = "https://" + "archive-api." + "open-meteo" + ".com/v1/archive"
FORECAST_URL = "https://" + "api." + "open-meteo" + ".com/v1/forecast"

LAT = 35.6947
LON = 139.9826

def fetch_hourly_map(url, params):
    res = requests.get(url, params=params, timeout=15)
    res.raise_for_status()
    hourly = res.json().get("hourly", {})
    times = hourly.get("time", [])
    temps = hourly.get("temperature_2m", [])
    hums = hourly.get("relative_humidity_2m", [])
    return {
        t: (temps[i], hums[i])
        for i, t in enumerate(times)
        if i < len(temps) and i < len(hums)
    }

def main():
    with open(CSV_FILE, "r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))

    header = rows[0]
    weather_map = {}

    # 1. 과거 실측 아카이브 조회 (2026-11-22 ~ 최근)
    try:
        weather_map.update(fetch_hourly_map(ARCHIVE_URL, {
            "latitude": LAT,
            "longitude": LON,
            "start_date": "2026-11-22",
            "end_date": datetime.now().strftime("%Y-%m-%d"),
            "hourly": "temperature_2m,relative_humidity_2m",
            "timezone": "Asia/Tokyo",
        }))
    except Exception as e:
        print("아카이브 조회 일부 스킵:", e)

    # 2. 최근 5일 이내 최신 시간대 데이터 보완 (Forecast past_days=5)
    weather_map.update(fetch_hourly_map(FORECAST_URL, {
        "latitude": LAT,
        "longitude": LON,
        "past_days": 5,
        "forecast_days": 1,
        "hourly": "temperature_2m,relative_humidity_2m",
        "timezone": "Asia/Tokyo",
    }))

    filled = 0
    for r in rows[1:]:
        if len(r) < 13:
            r.extend([""] * (13 - len(r)))
        if r[11] and r[12]:
            continue
        ts_str = r[0].strip()
        try:
            dt = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S")
            # 분이 30분 이상이면 다음 정각으로 반올림 매칭
            if dt.minute >= 30:
                hour_key = dt.replace(minute=0, second=0)
                from datetime import timedelta
                hour_key = (hour_key + timedelta(hours=1)).strftime("%Y-%m-%dT%H:00")
            else:
                hour_key = dt.strftime("%Y-%m-%dT%H:00")

            if hour_key in weather_map:
                t_val, h_val = weather_map[hour_key]
                if t_val is not None and h_val is not None:
                    r[11] = t_val
                    r[12] = h_val
                    filled += 1
        except ValueError:
            continue

    with open(CSV_FILE, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerows(rows)

    print(f"과거 외기 온습도 소급 채우기 완료: 총 {filled}행 업데이트됨")

if __name__ == "__main__":
    main()
