param(
    [string]$Time = "22:00",
    [int]$JitterMinutes = 5,
    [string]$EarliestTime = "21:55",
    [switch]$Remove
)

$ErrorActionPreference = "Stop"
$TaskName = "DouyinAutoSpark"
$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$PackagedExe = Join-Path $ProjectDir "DouyinSpark.exe"

if ($Remove) {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "已删除定时任务: $TaskName" -ForegroundColor Green
    } else {
        Write-Host "未找到定时任务: $TaskName" -ForegroundColor Yellow
    }
    exit 0
}

if (Test-Path $PackagedExe) {
    $ExecutePath = $PackagedExe
    $Arguments = "run --jitter-minutes $JitterMinutes --earliest-time $EarliestTime"
} else {
    $ExecutePath = Join-Path $ProjectDir ".venv\Scripts\pythonw.exe"
    if (-not (Test-Path $ExecutePath)) {
        $ExecutePath = Join-Path $ProjectDir ".venv\Scripts\python.exe"
    }
    if (-not (Test-Path $ExecutePath)) {
        throw "未找到 DouyinSpark.exe 或 Python 解释器"
    }
    $ScriptPath = Join-Path $ProjectDir "douyin_spark.py"
    $Arguments = "`"$ScriptPath`" run --jitter-minutes $JitterMinutes --earliest-time $EarliestTime"
}

$Action = New-ScheduledTaskAction -Execute $ExecutePath -Argument $Arguments -WorkingDirectory $ProjectDir
$Trigger = New-ScheduledTaskTrigger -Daily -At $Time
$Settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 45)

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "每天晚上定时检查并自动给抖音好友续火花（已点亮或今天聊过则跳过）" `
    -Force | Out-Null

Write-Host "已成功注册每日定时任务: $TaskName" -ForegroundColor Green
Write-Host "  执行程序: $ExecutePath"
Write-Host "  触发时间: 每天 $Time（附加 0~${JitterMinutes} 分钟随机延迟）"
Write-Host "  夜间补跑: 已开启（22:00 错过后若当晚开机且 >= $EarliestTime 会自动补跑，隔天白天不打扰）"
Write-Host "  查看日志: $ProjectDir\logs"
Write-Host "  取消任务: powershell -ExecutionPolicy Bypass -File `"$ProjectDir\setup_task.ps1`" -Remove"
