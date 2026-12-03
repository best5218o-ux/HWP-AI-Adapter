@echo off
chcp 65001 >nul
set "ROOT=%~dp0"
set "PY=%ROOT%python\python.exe"
set "PYTHONPATH=%ROOT%app"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
if exist "%ROOT%node\node.exe" set "HWPAI_NODE=%ROOT%node\node.exe"
echo ============================================================
echo  AI 앱 연결 - 먼저 읽어 주세요
echo ============================================================
echo  이 프로그램의 변환·검증은 이 컴퓨터 안에서만 하며 AI 를 쓰지 않습니다.
echo  아래 연결은 선택 기능입니다. 연결하면 AI 앱이 허용한 폴더의 문서를 읽을 수 있고,
echo  읽은 내용은 그 AI 서비스(상용 생성형 AI)로 전송됩니다.
echo.
echo   - 기밀·민감등급 업무정보와 개인정보는 AI 에 넣지 않습니다. 공개등급 업무정보만 씁니다.
echo   - 기관이 승인한 AI 서비스에만 연결합니다. 업무망 PC 는 기관 보안 담당의 승인이 먼저입니다.
echo   - 연결한 AI 서비스의 학습 거부(옵트아웃) 설정을 확인합니다.
echo.
echo [현재 상태]
"%PY%" -m hwpai mcp-setup status
echo.
set "RT="
set /p "RT=AI 가 다룰 수 있게 허용할 폴더 경로 (그냥 Enter = 내 문서\hwpai_AI폴더): "
echo.
echo 등급이 적히지 않은 문서를 어떻게 할까요?
echo   1 = 등급 파일에 [공개]로 적어 둔 문서만 AI 가 읽습니다  (기관 PC 권장)
echo   2 = 개인정보 꼴이 없으면 읽고, 있으면 사람이 확인한 뒤에만 읽습니다
set "PL=1"
set /p "PL=번호 (그냥 Enter = 1): "
set "POL=deny"
if "%PL%"=="2" set "POL=review"
echo.
echo 이제 AI 앱별로 등록할지 묻습니다. 등록하면 그 앱의 설정 파일이 바뀌며 기존 설정은 .bak 로 보관됩니다.
if defined RT (
  "%PY%" -m hwpai mcp-setup install --target all --policy %POL% --roots "%RT%"
) else (
  "%PY%" -m hwpai mcp-setup install --target all --policy %POL%
)
echo.
echo 연결을 끊으려면:  hwpai.bat mcp-setup remove
pause
