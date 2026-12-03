"""0.9.5: 폴더 자동 변환을 계속 켜 두기 — 등록·켤 때 자동 시작·뒤에서 도는 감시·끄기."""
import os
import shutil

import pytest

from hwpai import autowatch as AW

SAMPLE = os.path.join(os.path.dirname(__file__), "..", "sample_data", "sample_plan.hwp")


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HWPAI_WATCH_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HWPAI_AUTOSTART_DIR", str(tmp_path / "startup"))
    d = tmp_path / "받은문서"
    d.mkdir()
    return tmp_path, d


def test_register_sets_autostart_by_default(env):
    tmp, d = env
    c = AW.add(str(d))
    assert [f["path"] for f in c["folders"]] == [str(d)] and c["autostart"] is True
    cmd = tmp / "startup" / (AW.RUN_NAME + ".cmd")
    assert cmd.is_file() and "watch-daemon" in cmd.read_text(encoding="utf-8")
    assert AW.autostart_where() == str(cmd)
    AW.add(str(d), keep_days=90)                       # 같은 폴더를 다시 등록하면 설정만 바뀜
    assert len(AW.load()["folders"]) == 1 and AW.load()["folders"][0]["keep_days"] == 90


def test_off_keeps_list_and_on_restores(env):
    tmp, d = env
    AW.add(str(d))
    AW.off()
    assert AW.autostart_where() is None and AW.load()["folders"]
    AW.on()
    assert AW.autostart_where() and AW.stop()


def test_no_autostart_option(env):
    tmp, d = env
    AW.add(str(d), autostart=False)
    assert AW.autostart_where() is None


def test_remove_last_folder_clears_autostart(env):
    tmp, d = env
    AW.add(str(d))
    AW.remove(str(d))
    assert AW.autostart_where() is None and AW.load()["folders"] == []
    with pytest.raises(SystemExit):
        AW.remove(str(d))
    with pytest.raises(SystemExit):
        AW.add(str(tmp / "없는폴더"))


def test_daemon_round_converts_in_place(env):
    tmp, d = env
    shutil.copy(SAMPLE, d / "a.hwp")
    AW.add(str(d), autostart=False)
    assert AW.daemon(rounds=1) == 0
    assert (d / "a.hwpx").is_file() and not (d / "a.hwp").exists()
    assert (tmp / "받은문서_원본보관" / "a.hwp").is_file()
    st = AW.status()
    assert st["최근"][str(d)]["처리합계"] == 1 and st["도는중"] is False
    assert AW.daemon(rounds=1) == 0                     # 두 번째 바퀴: 새 것 없음
    assert AW.status()["최근"][str(d)]["처리합계"] == 1


def test_single_instance_lock(env):
    tmp, d = env
    lk = AW._Lock()
    assert lk.acquire()
    try:
        assert AW.running() is True
        AW.add(str(d), autostart=False)
        assert AW.daemon(rounds=1) == 0                 # 이미 돌고 있으면 바로 끝남(아무것도 안 함)
        assert not os.path.exists(AW._path(AW.STATUS))
    finally:
        lk.release()
    assert AW.running() is False


def test_background_start_and_stop(env):
    tmp, d = env
    AW.add(str(d), autostart=False, interval=5)
    assert AW.start() is True and AW.running() is True
    shutil.copy(SAMPLE, d / "b.hwp")
    import time
    for _ in range(120):
        if (d / "b.hwpx").is_file():
            break
        time.sleep(0.5)
    assert (d / "b.hwpx").is_file()
    assert AW.stop() is True and AW.running() is False
