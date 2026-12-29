param(
    [switch]$OneDir
)

$ErrorActionPreference = "Stop"
$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$PythonExe = Join-Path $ProjectDir ".venv\Scripts\python.exe"
$PyInstallerExe = Join-Path $ProjectDir ".venv\Scripts\pyinstaller.exe"

Push-Location $ProjectDir
try {
    Write-Host "[1/3] 生成应用图标 assets\app.ico ..." -ForegroundColor Cyan
    & $PythonExe (Join-Path $ProjectDir "make_icon.py")
    if ($LASTEXITCODE -ne 0) { throw "生成图标失败" }

    Write-Host "[2/3] 使用 PyInstaller 打包 DouyinSpark.exe ..." -ForegroundColor Cyan
    $modeFlag = if ($OneDir) { "--onedir" } else { "--onefile" }
    $args = @(
        "--noconfirm",
        "--clean",
        $modeFlag,
        "--noconsole",
        "--name", "DouyinSpark",
        "--icon", "assets\app.ico",
        "--add-data", "web;web",
        "--add-data", "assets;assets",
        "--collect-all", "playwright",
        "--collect-all", "webview",
        "--collect-all", "clr_loader",
        "--collect-all", "pythonnet",
        "gui_app.py"
    )
    & $PyInstallerExe @args
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller 打包失败" }

    Write-Host "[3/3] 整理输出文件 ..." -ForegroundColor Cyan
    if (-not $OneDir) {
        $BuiltExe = Join-Path $ProjectDir "dist\DouyinSpark.exe"
        $TargetExe = Join-Path $ProjectDir "DouyinSpark.exe"
        Copy-Item -Path $BuiltExe -Destination $TargetExe -Force
        $sizeMB = [Math]::Round((Get-Item $TargetExe).Length / 1MB, 1)
        Write-Host "打包成功！单文件程序位于: $TargetExe ($sizeMB MB)" -ForegroundColor Green
    } else {
        Write-Host "打包成功！目录程序位于: $(Join-Path $ProjectDir 'dist\DouyinSpark\DouyinSpark.exe')" -ForegroundColor Green
    }
} finally {
    Pop-Location
}
