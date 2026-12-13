import os
import time
import hmac
import hashlib
import base64
import uuid
import csv
import math
from datetime import datetime, timezone, timedelta
import requests

TOKEN = os.environ["SWITCHBOT_TOKEN"].strip()
SECRET = os.environ["SWITCHBOT_SECRET"].strip()

# 브라우저가 URL을 임의로 수정하지 못하도록 문자열 결합으로 생성
BASE_URL = "https://" + "api." + "switch-bot.com" + "/v1.1"
WEATHER_URL = "https://" + "api." + "open-meteo" + ".com/v1/forecast"

# 치바현 후나바시시 좌표 (일본 기상청 JMA 모델 연동)
FUNABASHI_LAT = 35.6947
FUNABASHI_LON = 139.9826

EXPECTED_HEADER = [
    "timestamp_jst",
    "temperature_c",
    "humidity_pct",
    "co2_ppm",
    "plug_state",
    "power_w",
    "voltage_v",
    "current_a",
    "apparent_va",
    "reactive_var",
    "power_factor",
    "outdoor_temp_c",
    "outdoor_humidity_pct",
]

def get_headers():
    nonce = str(uuid.uuid4())
    t = int(round(time.time() * 1000))
    string_to_sign = f"{TOKEN}{t}{nonce}".encode("utf-8")
    sign = base64.b64encode(
        hmac.new(SECRET.encode("utf-8"), msg=string_to_sign, digestmod=hashlib.sha256).digest()
    ).decode("utf-8")
    return {
        "Authorization": TOKEN,
        "Content-Type": "application/json",
        "charset": "utf8",
        "t": str(t),
        "sign": sign,
        "nonce": nonce,
    }

def get_outdoor_weather():
    """후나바시시 외기 온습도 조회 (3회 재시도 + hourly 폴백 포함)"""
    params = {
        "latitude": FUNABASHI_LAT,
        "longitude": FUNABASHI_LON,
        "current": "temperature_2m,relative_humidity_2m",
        "hourly": "temperature_2m,relative_humidity_2m",
        "forecast_days": 1,
        "models": "jma_seamless",
        "timezone": "Asia/Tokyo",
    }
    for attempt in range(3):
        try:
            resp = requests.get(WEATHER_URL, params=params, timeout=15)
            resp.raise_for_status()
            data = resp.json()

            cur = data.get("current", {})
            t_val = cur.get("temperature_2m")
            h_val = cur.get("relative_humidity_2m")

            # current가 null일 경우 현재 시각(JST)의 hourly 데이터로 대체
            if t_val is None or h_val is None:
                jst = timezone(timedelta(hours=9))
                now_hour = datetime.now(jst).strftime("%Y-%m-%dT%H:00")
                hourly = data.get("hourly", {})
                times = hourly.get("time", [])
                if now_hour in times:
                    idx = times.index(now_hour)
                    t_val = hourly.get("temperature_2m", [None])[idx]
                    h_val = hourly.get("relative_humidity_2m", [None])[idx]

            if t_val is not None and h_val is not None:
                return t_val, h_val
        except Exception as e:
            print(f"외기 기상 API 조회 재시도 ({attempt + 1}/3): {e}")
            time.sleep(2)

    print("외기 기상 API 최종 조회 실패 (빈칸으로 기록)")
    return None, None

def normalize_csv_schema(file_path):
    """기존 farm_data.csv의 컬럼 수를 13컬럼 표준 스키마로 깔끔하게 정렬"""
    if not os.path.isfile(file_path):
        return

    with open(file_path, mode="r", newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))

    if not rows or rows[0] == EXPECTED_HEADER:
        return

    normalized_rows = [EXPECTED_HEADER]
    for r in rows[1:]:
        padded = r + [""] * max(0, len(EXPECTED_HEADER) - len(r))
        normalized_rows.append(padded[:len(EXPECTED_HEADER)])

    with open(file_path, mode="w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerows(normalized_rows)
        
def main():
    headers = get_headers()
    res = requests.get(f"{BASE_URL}/devices", headers=headers).json()

    if res.get("statusCode") != 100:
        raise RuntimeError(f"SwitchBot API 오류: {res}")

    devices = res.get("body", {}).get("deviceList", [])
    temp, humidity, co2 = None, None, None
    power_w, plug_state, voltage_v, current_ma = None, None, None, None

    for dev in devices:
        dev_id = dev["deviceId"]
        dev_type = dev.get("deviceType", "")
        status = requests.get(f"{BASE_URL}/devices/{dev_id}/status", headers=headers).json().get("body", {})

        if "CO2" in dev_type or "Meter" in dev_type:
            temp = status.get("temperature")
            humidity = status.get("humidity")
            co2 = status.get("CO2")
        elif "Plug" in dev_type:
            power_w = status.get("weight")
            plug_state = status.get("power")
            voltage_v = status.get("voltage")
            current_ma = status.get("electricCurrent")

    # 전기 품질 지표 계산 (전류 A, 피상전력 VA, 무효전력 var, 역률 PF)
    current_a = round(float(current_ma) / 1000.0, 4) if current_ma is not None else None
    apparent_va, reactive_var, power_factor = None, None, None

    if voltage_v is not None and current_a is not None and power_w is not None:
        v = float(voltage_v)
        p = float(power_w)
        s = v * current_a
        apparent_va = round(s, 3)
        if s > 0:
            pf = min(1.0, max(0.0, p / s))
            power_factor = round(pf, 4)
            q = math.sqrt(max(0.0, s**2 - p**2))
            reactive_var = round(q, 3)
        else:
            power_factor = 0.0
            reactive_var = 0.0

    # 후나바시시 외기 온습도 조회
    outdoor_temp, outdoor_humidity = get_outdoor_weather()

    file_path = "farm_data.csv"
    normalize_csv_schema(file_path)

    jst = timezone(timedelta(hours=9))
    now_str = datetime.now(jst).strftime("%Y-%m-%d %H:%M:%S")

    file_exists = os.path.isfile(file_path)
    with open(file_path, mode="a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if not file_exists:
            writer.writerow(EXPECTED_HEADER)
        writer.writerow([
            now_str,
            temp,
            humidity,
            co2,
            plug_state,
            power_w,
            voltage_v,
            current_a,
            apparent_va,
            reactive_var,
            power_factor,
            outdoor_temp,
            outdoor_humidity,
        ])

    print(
        f"[{now_str}] 저장 완료 -> 실내:{temp}°C/{humidity}%, 외기(후나바시):{outdoor_temp}°C/{outdoor_humidity}%, "
        f"CO2:{co2}ppm | 전력:{power_w}W, 전압:{voltage_v}V, 전류:{current_a}A, 역률:{power_factor}"
    )

if __name__ == "__main__":
    main()
