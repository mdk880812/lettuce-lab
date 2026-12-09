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
    "switch_event",
    "continuous_on_hours",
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


def migrate_csv_if_needed(file_path):
    """기존 6컬럼 farm_data.csv를 손실 없이 13컬럼 헤더로 자동 확장하고 직전 상태를 반환"""
    if not os.path.isfile(file_path):
        return None, 0.0

    with open(file_path, mode="r", newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))

    if not rows:
        return None, 0.0

    header = rows[0]
    data_rows = rows[1:]

    # 기존 6컬럼 포맷인 경우 헤더와 과거 행의 빈 컬럼 자동 확장
    if len(header) < len(EXPECTED_HEADER):
        migrated_rows = [EXPECTED_HEADER]
        for r in data_rows:
            padded = r + [""] * (len(EXPECTED_HEADER) - len(r))
            migrated_rows.append(padded)
        with open(file_path, mode="w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerows(migrated_rows)
        data_rows = migrated_rows[1:]

    if not data_rows:
        return None, 0.0

    last_row = data_rows[-1]
    prev_state = last_row[4].strip().lower() if len(last_row) > 4 else None
    try:
        prev_on_hours = float(last_row[12]) if len(last_row) > 12 and last_row[12] != "" else 0.0
    except ValueError:
        prev_on_hours = 0.0

    return prev_state, prev_on_hours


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

    file_path = "farm_data.csv"
    prev_state, prev_on_hours = migrate_csv_if_needed(file_path)

    # 스위칭 이력 및 연속 가동 시간 계산 (예지보전용)
    curr_state_norm = str(plug_state).strip().lower() if plug_state is not None else None
    if prev_state is not None and curr_state_norm is not None and prev_state != curr_state_norm:
        switch_event = 1
    else:
        switch_event = 0

    if curr_state_norm == "on":
        continuous_on_hours = round(prev_on_hours + 1.0, 1)
    else:
        continuous_on_hours = 0.0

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
            switch_event,
            continuous_on_hours,
        ])

    print(
        f"[{now_str}] 저장 완료 -> 온도:{temp}°C, 습도:{humidity}%, CO2:{co2}ppm | "
        f"전력:{power_w}W, 전압:{voltage_v}V, 전류:{current_a}A, 역률:{power_factor}, "
        f"스위칭:{switch_event}, 연속가동:{continuous_on_hours}h"
    )


if __name__ == "__main__":
    main()
