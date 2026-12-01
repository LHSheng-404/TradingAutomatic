# SHL TW — 台股交易日 08:30 自動喚醒排程安裝腳本 (Windows Task Scheduler)
# 週一至週五 08:30 若尚未啟動系統，自動喚醒本機後端 server.py 並開啟 SHL TW 進入自動化交易流程
$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = Split-Path -Parent $ScriptDir
$LauncherPy = Join-Path $ProjectRoot "launcher.py"
$TaskName = "SHL_TW_AutoWakeup_0830"

if (-not (Test-Path $LauncherPy)) {
    Write-Error "找不到 launcher.py：$LauncherPy"
    exit 1
}

$PythonExe = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $PythonExe) { $PythonExe = (Get-Command python3 -ErrorAction SilentlyContinue).Source }
if (-not $PythonExe) {
    Write-Error "找不到 Python 執行檔，請確認已將 Python 加入系統 PATH。"
    exit 1
}

$Action = New-ScheduledTaskAction -Execute $PythonExe -Argument "`"$LauncherPy`"" -WorkingDirectory $ProjectRoot
$Trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At 08:30AM
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -WakeToRun

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Description "SHL TW 台股交易日 08:30~13:30 自動喚醒並啟動全自動量化交易系統" -Force | Out-Null

Write-Host "✅ 已成功建立 Windows 自動喚醒排程：$TaskName（週一～週五 08:30 自動啟動 $LauncherPy）" -ForegroundColor Green
