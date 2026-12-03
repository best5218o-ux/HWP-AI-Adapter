"""시험끼리 민감정보 확인 결과가 섞이지 않게, 공용 확인 저장소를 시험마다 빈 임시 폴더로 돌린다."""
import pytest


@pytest.fixture(autouse=True)
def _isolated_sens_store(tmp_path, monkeypatch):
    monkeypatch.setenv("HWPAI_SENS_STORE", str(tmp_path / "_공용확인"))
