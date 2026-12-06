import cv2
import numpy as np
import pandas as pd
import json
import glob
import os
import re

with open("roi_config.json", "r", encoding="utf-8") as f:
    roi_dict = json.load(f)

os.makedirs("debug_masks", exist_ok=True)

# 채도(S) 하한선 75 설정으로 뚜껑 위 조명 반사광 노이즈 제거
LOWER_GREEN = np.array([25, 75, 45])
UPPER_GREEN = np.array([85, 255, 255])

# 육묘 컵 상단 외경(약 5.0cm) 기준 cm² 환산 계수
PIXEL_TO_CM = 0.03125
PIXEL_AREA_TO_CM2 = PIXEL_TO_CM ** 2

# 150px 미만의 자잘한 점 노이즈 무시 기준
MIN_CONTOUR_AREA = 150

records = []
image_files = sorted(glob.glob("photo/*.*"))

for img_path in image_files:
    filename = os.path.basename(img_path)
    img = cv2.imread(img_path)
    if img is None:
        continue

    # 세로로 누워 찍힌 사진 자동 보정
    if img.shape[0] > img.shape[1]:
        img = cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)

    ts_match = re.search(r"(\d{8}_\d{4,6}|\d{4}-\d{2}-\d{2}_\d{2}-\d{2})", filename)
    timestamp = ts_match.group(1) if ts_match else filename

    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, LOWER_GREEN, UPPER_GREEN)

    kernel = np.ones((3, 3), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)

    row = {"timestamp": timestamp, "filename": filename}
    debug_vis = img.copy()
    total_px = 0

    for name, box in roi_dict.items():
        x, y, w, h = box["x"], box["y"], box["w"], box["h"]
        roi_mask = mask[y:y+h, x:x+w]

        # 150px 이상인 실제 상추 잎 윤곽선만 필터링
        contours, _ = cv2.findContours(roi_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        valid_contours = [c for c in contours if cv2.contourArea(c) >= MIN_CONTOUR_AREA]

        green_px = int(sum(cv2.contourArea(c) for c in valid_contours))
        area_cm2 = round(green_px * PIXEL_AREA_TO_CM2, 3)

        row[f"{name}_px"] = green_px
        row[f"{name}_cm2"] = area_cm2
        total_px += green_px

        cv2.drawContours(debug_vis[y:y+h, x:x+w], valid_contours, -1, (0, 0, 255), 2)
        cv2.rectangle(debug_vis, (x, y), (x+w, y+h), (0, 255, 0), 2)
        cv2.putText(debug_vis, f"{name}: {area_cm2}cm2", (x, max(y - 8, 15)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 0), 2)

    row["total_px"] = total_px
    row["total_cm2"] = round(total_px * PIXEL_AREA_TO_CM2, 3)
    records.append(row)

    # 최근 8장(이틀치 데이터)을 debug_masks 폴더에 저장하여 인식 상태 검증
    if img_path in image_files[-8:]:
        cv2.imwrite(os.path.join("debug_masks", f"debug_{filename}"), debug_vis)

df = pd.DataFrame(records)

# 3개 컵 면적의 평균(mean_cm2) 및 표준편차(std_cm2) 계산
cup_cols = ["top_left_cm2", "top_right_cm2", "bottom_center_cm2"]
df["mean_cm2"] = df[cup_cols].mean(axis=1).round(3)
df["std_cm2"] = df[cup_cols].std(axis=1).round(3)

# 각 컵, 합계, 평균, 표준편차의 직전 촬영 대비 변화율(%) 계산
target_cols = ["top_left_cm2", "top_right_cm2", "bottom_center_cm2", "total_cm2", "mean_cm2", "std_cm2"]
for col in target_cols:
    base_name = col.replace("_cm2", "")
    df[f"{base_name}_growth_pct"] = (df[col].pct_change() * 100).round(2)

df.to_csv("growth_metrics.csv", index=False, encoding="utf-8-sig")
print("✅ 분석 완료! 평균(mean_cm2), 표준편차(std_cm2) 및 변화율까지 저장됨.")
print(df[["timestamp", "mean_cm2", "std_cm2", "mean_growth_pct", "std_growth_pct"]].tail(5))
