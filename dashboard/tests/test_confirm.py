"""미확인 그룹 확정: 기존 전차 연결 / 새 전차 추가 (SQLite 데모 DB 에 tank_specs 를 만들어 확인)."""
import re
from pathlib import Path

import pytest

import threat_db as tdb
from dashboard import unknown_registry as reg

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def db():
    create = re.search(r"CREATE TABLE IF NOT EXISTS tank_specs.*?;", (ROOT / "schema.sql").read_text(encoding="utf-8"), re.S).group()
    tdb.execute(re.sub(r"\) DEFAULT CHARSET.*;", ")", re.sub(r"--[^\n]*", "", create)))
    tdb.execute("INSERT INTO tank_specs (tank_id, canonical_name) VALUES ('TANK_0369', 'K2')")
    reg.ensure_schema()
    for gid in ("UNK-G0001", "UNK-G0002"):
        tdb.execute("INSERT INTO unknown_group (group_id, status) VALUES (%s, 'open')", (gid,))


def test_confirm_new_and_existing(db):
    tid, new = reg.confirm("UNK-G0001", "tester", spec={"canonical_name": "T-90M", "main_gun_caliber_mm": "125"})
    assert (tid, new) == ("TANK_0370", True)
    row = tdb.query("SELECT * FROM tank_specs WHERE tank_id = 'TANK_0370'")[0]
    assert row["main_gun_caliber_mm"] == 125 and row["sources"].startswith(reg.SOURCE_MARK) and row["spec_coverage_%"] > 0
    assert tdb.query("SELECT status, confirmed_tank_id FROM unknown_group WHERE group_id = 'UNK-G0001'")[0] == \
        {"status": "confirmed", "confirmed_tank_id": "TANK_0370"}
    with pytest.raises(ValueError):                                     # 이미 확정
        reg.confirm("UNK-G0001", "tester", tank_id="TANK_0369")
    assert reg.confirm("UNK-G0002", "tester", tank_id="TANK_0369") == ("TANK_0369", False)
    assert len(tdb.query("SELECT * FROM unknown_action WHERE action = 'confirm'")) == 2


def test_confirm_rejects_bad_input(db):
    with pytest.raises(ValueError):
        reg.confirm("UNK-G0001", "t", spec={"canonical_name": ""})
    with pytest.raises(ValueError):
        reg.confirm("UNK-G0001", "t", spec={"canonical_name": "X", "crew": "셋"})
    with pytest.raises(LookupError):
        reg.confirm("UNK-G0001", "t", tank_id="TANK_9999")
    assert tdb.query("SELECT COUNT(*) AS n FROM tank_specs")[0]["n"] == 1   # 실패하면 아무것도 안 들어감


def test_match_skips_other_dimension(db):
    """mock(16차원) 그룹이 있어도 실제 모델(128차원) 임베딩 매칭이 터지지 않고 새 그룹이 된다."""
    import json
    tdb.execute("UPDATE unknown_group SET centroid = %s WHERE group_id = 'UNK-G0001'", (json.dumps([1.0] * 16),))
    assert reg._match([1.0] * 128) == (None, None, [])
    assert reg._match([1.0] * 16)[0] == "UNK-G0001"
