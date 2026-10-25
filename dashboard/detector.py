"""영상 → v2 탐지 입력 (threat/contract.md). 이미지 분석 모델 3개를 묶는다.

  Model 1 (model1_new_final)  전차·기갑차·포병·인원 탐지 + ByteTrack → tracking_id, sample_every 프레임마다 원본 저장
  안테나 (antenna_model)       원본 프레임 전체 (imgsz 1024) → frames[].parts. 전차 연결은 track.attach_parts (안테나 밑변 기준)
  cope cage (cope_cage_model)  전차 bbox crop (imgsz 640)    → 그 전차의 detections[].parts (전체 프레임에서는 거의 못 잡음)
  세부종 분류 (model_dip)        전차 bbox crop (pad 10%, 224)  → detections[].classification (classifier.py, label_map.json)

ultralytics 는 대시보드(Flask) 환경이 아니라 model1_new_final/.venv 에 있다. 그래서 이 파일은 패키지 import 없이 혼자 돈다:
    ..\\model1_new_final\\.venv\\Scripts\\python dashboard\\detector.py static\\videos\\sample_1.mp4
→ static/model_runs/<영상 이름>/payload.json (POST /api/analyze 본문 그대로). 대시보드는 run() 으로 부른다.
"""
import argparse
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]                     # 5_final
DATA = ROOT.parent                                             # 5_data
STATIC = ROOT / "static"
VIDEO_EXT = {".mp4", ".avi", ".mov", ".mkv", ".wmv", ".m4v", ".webm"}  # 화면에서 올릴 수 있는 영상 (model1 VIDEO_EXT 와 같은 범위)
VIDEOS = STATIC / "videos"                                     # 대시보드가 분석할 수 있는 영상은 여기 있는 것만 (외부 입력)
RUNS = STATIC / "model_runs"                                   # 모델 출력 (프레임·payload.json). 화면이 static 기준으로 읽음
MODEL1 = DATA / "model1_new_final"
PYTHON = MODEL1 / ".venv" / "Scripts" / "python.exe"           # ultralytics 가 깔린 환경
ANTENNA = (DATA / "antenna_model" / "best.pt", 1024, 0.25)     # 가중치, imgsz (학습 args.yaml), conf
COPE = (DATA / "cope_cage_model" / "best.pt", 640, 0.25)       # 셀지 말지는 대시보드 PART_CONF_MIN 이 정함 → 여기선 낮게 기록
DEPS = [ANTENNA[0], COPE[0], MODEL1 / "weights" / "model1_best.pt", *sorted((DATA / "model_dip" / "models").glob("*")),
        MODEL1 / "code" / "track.py", MODEL1 / "code" / "count_policy.py",
        Path(__file__), Path(__file__).with_name("classifier.py")]  # 이 중 하나라도 payload 보다 새로우면 다시 분석
MODEL1_IMGSZ = 1280  # 납품 640 → 1280: 화면 뒤쪽 작은 전차까지 잡음 (improve/out/stage1, 속도 약 2.2배). 바꾸면 payload 를 지워야 다시 분석
COPE_PAD = 0.1                                                # cope cage crop 여유 (bbox 가로·세로의 10%). 포탑 위 철골이 잘리지 않게
OBSERVER = {"lat": 48.6, "lon": 38.0, "heading_deg": 90}       # ponytail: 관측 위치 = mock 값. 실제 카메라 위치가 생기면 --lat/--lon 으로
# 시연 영상마다 다른 관측 지점 (mock, 서로 몇 km 떨어진 감시 초소). 통합 지도에서 영상끼리 겹치지 않게.
# payload 를 읽을 때 덮어써서 모델을 다시 돌리지 않아도 바뀐다. 여기 없는 영상(화면에서 올린 영상)은 OBSERVER.
OBSERVERS = {"sample_1": {"lat": 48.600, "lon": 37.950, "heading_deg": 90},
             "sample_2": {"lat": 48.660, "lon": 38.060, "heading_deg": 135},
             "sample_3": {"lat": 48.545, "lon": 38.090, "heading_deg": 60},
             "sample_4": {"lat": 48.700, "lon": 37.880, "heading_deg": 110}}
CATEGORY = {"tank": "전차", "ifv": "기갑차", "apc": "기갑차", "sph": "포병", "person": "인원"}  # truck 은 대시보드 분류에 없어 뺌


def video_path(name):
    """API 본문의 영상 이름 → static/videos 안의 파일 (밖이거나 없으면 ValueError → 400)."""
    p = (VIDEOS / str(name)).resolve()
    if not (p.is_relative_to(VIDEOS) and p.is_file()):
        raise ValueError(f"static/videos 에 없는 영상: {name}")
    return p


def run(video, timeout=3600):
    """대시보드에서 호출: model1 .venv 파이썬으로 이 파일을 돌리고 payload 를 읽는다.
    영상보다 새 payload.json 이 있으면 다시 돌리지 않는다 (프레임마다 재분석해도 모델은 한 번).
    ponytail: 요청 안에서 동기 실행 (CPU 로 수 분). 화면이 멈추는 게 문제면 백그라운드 작업 + 진행률 API 로."""
    video = Path(video)
    cached = RUNS / video.stem / "payload.json"
    newest = max(p.stat().st_mtime for p in [video, *DEPS] if p.exists())
    if not (cached.is_file() and cached.stat().st_mtime > newest):
        p = subprocess.run([str(PYTHON), __file__, str(video)], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout)
        if p.returncode:
            raise RuntimeError(f"탐지 모델 실행 실패: {p.stderr[-1500:]}")
    payload = json.loads(cached.read_text(encoding="utf-8"))
    payload["source"]["video_path"] = video.resolve().relative_to(STATIC).as_posix()  # 화면이 이미지 대신 이 영상을 재생
    payload["source"]["observer"] = OBSERVERS.get(video.stem, payload["source"]["observer"])
    return payload


def _xywh(x1, y1, x2, y2):
    return {"x": round(x1, 1), "y": round(y1, 1), "w": round(x2 - x1, 1), "h": round(y2 - y1, 1)}


def _parts(model, img, cls, dx=0, dy=0):
    """YOLO 부품 모델 1개 → [{"cls", "conf", "bbox_px"}]. dx, dy = crop 시작점 (원본 좌표로 되돌림)."""
    m, size, conf = model
    r = m.predict(img, imgsz=size, conf=conf, verbose=False)[0]
    return [{"cls": cls, "conf": round(c, 3), "bbox_px": _xywh(x1 + dx, y1 + dy, x2 + dx, y2 + dy)}
            for (x1, y1, x2, y2), c in zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist())]


def _cope_parts(cope, img, b):
    """전차 bbox 를 COPE_PAD 만큼 넓혀 crop → cope cage 모델."""
    h, w = img.shape[:2]
    px, py = b["w"] * COPE_PAD, b["h"] * COPE_PAD
    x1, y1 = max(int(b["x"] - px), 0), max(int(b["y"] - py), 0)
    x2, y2 = min(int(b["x"] + b["w"] + px), w), min(int(b["y"] + b["h"] + py), h)
    return _parts(cope, img[y1:y2, x1:x2], "cope_cage", x1, y1) if x2 > x1 and y2 > y1 else []


def build(video, sample_every=6, observer=None, captured_at=None):
    """영상 1개 → v2 payload (저장도 함). model1 .venv 에서만 돈다 (cv2, ultralytics)."""
    import cv2
    from ultralytics import YOLO
    sys.path.insert(0, str(MODEL1 / "code"))
    from model1_interface import Model1Analyzer
    import classifier as K                                          # 같은 폴더 (keras 도 model1 .venv 에 있음)

    video = Path(video).resolve()
    out = RUNS / video.stem
    dash = Model1Analyzer(imgsz=MODEL1_IMGSZ).predict_video(video, out_dir=out, sample_every=sample_every, save_video=False,
                                          return_frames=False)["dashboard"]
    # 개수 검토(count_policy)가 보류한 트랙: 다른 트랙들을 계속 감싼 박스 (중복 의심). 빼지 않고 표시만 한다 (오판일 수 있음)
    held = {t["track_id"] for t in json.loads((out / "tracks.json").read_text(encoding="utf-8"))["tracks"]
            if t.get("count_status") == "held"}
    antenna, cope = ((YOLO(str(w)), size, conf) for w, size, conf in (ANTENNA, COPE))
    frames = []
    for f in dash["frames"]:                                             # sample_every 프레임마다 (원본이 저장된 프레임)
        if not f.get("image_path"):
            continue
        img = cv2.imread(str(out / f["image_path"]))
        rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        dets = []
        for d in f["detections"]:
            cls = d.get("track_class") or d["category"]                  # 트랙 최종 클래스 → 프레임마다 같은 ID·분류
            if d["tracking_id"] is None or cls not in CATEGORY:          # 트래커가 ID 를 못 붙인 탐지, truck 은 뺌
                continue
            det = {"tracking_id": f"{cls}-{d['tracking_id']:02d}", "category": CATEGORY[cls],
                   "det_confidence": d["det_confidence"], "bbox_px": d["bbox_px"],
                   "parts": _cope_parts(cope, img, d["bbox_px"]) if cls == "tank" else [],
                   "count_held": d["tracking_id"] in held}
            c = K.crop(rgb, d["bbox_px"]) if cls == "tank" else None
            if c is not None:
                det["classification"] = K.classify(c)                    # top_k → 대시보드 judge (Known/계열/Unknown)
            dets.append(det)
        frames.append({"frame_idx": f["frame_idx"], "t_sec": f["t_sec"],
                       "image_path": (out / f["image_path"]).relative_to(STATIC).as_posix(),
                       "parts": _parts(antenna, img, "antenna"), "detections": dets})
    payload = {"source": {"video": video.name, "captured_at": captured_at or date.today().isoformat(),
                          "source": "Model1+antenna+cope_cage+model_dip", "observer": observer or OBSERVER,
                          "frame_size": dash["frame_size"]},
               "frames": frames}
    (out / "payload.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    return payload


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="영상 → v2 탐지 입력 (static/model_runs/<영상>/payload.json)")
    ap.add_argument("video")
    ap.add_argument("--sample-every", type=int, default=6, help="이 간격의 프레임만 대시보드로 보냄")
    ap.add_argument("--lat", type=float, default=OBSERVER["lat"])
    ap.add_argument("--lon", type=float, default=OBSERVER["lon"])
    ap.add_argument("--heading", type=float, default=OBSERVER["heading_deg"])
    a = ap.parse_args()
    build(a.video, a.sample_every, {"lat": a.lat, "lon": a.lon, "heading_deg": a.heading})
    print(RUNS / Path(a.video).stem / "payload.json")
