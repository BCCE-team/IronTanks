@echo off
setlocal
set "REPOSITORY_ROOT=%~dp0"
set "GRADLE_ARGS=%*"
if "%~1"=="" set "GRADLE_ARGS=buildAndCollect"

for %%G in (legacy modern 26.X fabric-legacy fabric-modern) do (
    echo ==^> Running %%G Iron Tanks build: %GRADLE_ARGS%
    pushd "%REPOSITORY_ROOT%builds\%%G"
    call gradlew.bat %GRADLE_ARGS%
    if errorlevel 1 (
        popd
        exit /b 1
    )
    popd
)
exit /b 0
