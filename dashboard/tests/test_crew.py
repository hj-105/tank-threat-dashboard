"""전차 위 승무원: 전차 박스 안 인원 트랙은 인원에서 빠지고 부모 전차 crew 로, 옆을 지나는 보병은 그대로."""
from dashboard.threat import track as TR


def _frame(i, dets):
    return {"frame_idx": i, "t_sec": i / 24, "detections": dets}


def _det(tid, cat, x, y, w, h):
    return {"tracking_id": tid, "category": cat, "det_confidence": 0.9, "bbox_px": {"x": x, "y": y, "w": w, "h": h}}


def test_drop_crew():
    tank = lambda: _det("tank-01", "전차", 100, 100, 300, 150)
    frames = [_frame(i, [tank(),
                         _det("person-01", "인원", 200, 105, 30, 40),                 # 해치 위 (전차 박스 안)
                         _det("person-02", "인원", 500 if i else 380, 200, 30, 60)])  # 첫 프레임만 전차 가장자리, 나머진 밖
              for i in range(4)]
    p = {"source": {"frame_size": {"w": 1920, "h": 1080}}, "frames": frames}
    out = TR.drop_crew(p)
    ids = {d["tracking_id"] for f in out["frames"] for d in f["detections"]}
    assert ids == {"tank-01", "person-02"}
    assert all(f["detections"][0]["crew"] == 1 for f in out["frames"])
    assert len(p["frames"][0]["detections"]) == 3                                     # 원본은 그대로 (재분석 때 다시 씀)
