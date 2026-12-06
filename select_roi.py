import cv2
import json
import glob

# photo 폴더에서 가장 최신 이미지 자동 불러오기
image_files = sorted(glob.glob("photo/*.*"))
if not image_files:
    raise FileNotFoundError("photo/ 폴더에 이미지가 없습니다. 경로를 확인해 주세요.")

latest_img = cv2.imread(image_files[-1])

# 사진이 세로로 누워 찍힌 경우(높이 > 너비) 자동으로 가로 방향 회전 보정
if latest_img.shape[0] > latest_img.shape[1]:
    latest_img = cv2.rotate(latest_img, cv2.ROTATE_90_COUNTERCLOCKWISE)

cup_names = ["top_left", "top_right", "bottom_center"]
roi_dict = {}

print("=== 3구 컵 영역(ROI) 지정 안내 ===")
print("1. 앞으로 상추 잎이 커질 여유 공간까지 포함해 컵 바깥쪽으로 넉넉하게 드래그하세요.")
print("2. 드래그 후 [SPACE] 또는 [ENTER]를 누르면 다음 컵으로 넘어갑니다. (다시 그리기: [C])")

for name in cup_names:
    print(f"\n👉 [{name}] 영역을 드래그한 뒤 Enter를 누르세요...")
    roi = cv2.selectROI(f"Select ROI - {name}", latest_img, fromCenter=False, showCrosshair=True)
    cv2.destroyWindow(f"Select ROI - {name}")
    roi_dict[name] = {"x": int(roi[0]), "y": int(roi[1]), "w": int(roi[2]), "h": int(roi[3])}

with open("roi_config.json", "w", encoding="utf-8") as f:
    json.dump(roi_dict, f, indent=4)

print("\n✅ roi_config.json 저장 완료:", roi_dict)
