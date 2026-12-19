@echo off
chcp 65001 >nul
title Build Gemini PC Workspace Pro v4.0 - Rust Core
where cargo >nul 2>&1
if %errorlevel% neq 0 (
    echo [!] Cargo/Rust is not installed yet. Installing via winget...
    winget install --id Rustlang.Rustup -e --accept-source-agreements --accept-package-agreements
    echo [!] Please restart this terminal after Rustup finishes, then run build_rust.bat again.
    pause
    exit /b 1
)
pushd "%~dp0rust-core"
cargo build --release
if %errorlevel% neq 0 (
    popd
    echo [ERROR] Rust build failed.
    pause
    exit /b 1
)
popd
copy /Y "%~dp0rust-core\target\release\gemini-pc-mcp-core.exe" "%~dp0gemini-pc-mcp-core.exe" >nul
echo [OK] Built gemini-pc-mcp-core.exe (v4.0.0-rust)
pause
