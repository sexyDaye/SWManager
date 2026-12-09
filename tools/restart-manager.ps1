# Close every running manager (python + its console window), then start exactly one.
# Usage: powershell -ExecutionPolicy Bypass -File tools\restart-manager.ps1 [extra gui args]
param([Parameter(ValueFromRemainingArguments=$true)][string[]]$GuiArgs)
$root = Split-Path -Parent $PSScriptRoot
$managerPattern='rta_local\s+gui|'+[regex]::Escape((Join-Path $root 'tools\daily_startup.py'))
$all = Get-CimInstance Win32_Process
$managers = @($all | Where-Object { $_.Name -eq 'python.exe' -and $_.CommandLine -match $managerPattern })
$consoles = @($all | Where-Object { $_.Name -eq 'cmd.exe' -and ($_.CommandLine -match 'rta_local\s+gui' -or $_.CommandLine -match 'run-manager\.bat|run\.bat') })
$parents = @($managers | ForEach-Object { $_.ParentProcessId })
$consoles += @($all | Where-Object { $_.Name -eq 'cmd.exe' -and $parents -contains $_.ProcessId })
foreach ($p in ($consoles + $managers | Sort-Object ProcessId -Unique)) {
    taskkill /PID $p.ProcessId /T /F 2>$null | Out-Null
}
$deadline = (Get-Date).AddSeconds(15)
while ((Get-Date) -lt $deadline -and (Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match $managerPattern })) {
    Start-Sleep -Milliseconds 300
}
$left = @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match $managerPattern })
if ($left.Count) { Write-Output "old manager still running: $($left.ProcessId -join ',')"; exit 1 }
$GuiArgs = @($GuiArgs | Where-Object { $_ })
if ($GuiArgs.Count) {
    Start-Process -FilePath 'cmd.exe' -ArgumentList @('/c', ('.venv\Scripts\python.exe -X utf8 -m rta_local gui ' + ($GuiArgs -join ' '))) -WorkingDirectory $root -WindowStyle Hidden
} else {
    Start-Process -FilePath (Join-Path $root 'run-manager.bat') -WorkingDirectory $root -WindowStyle Hidden
}
Start-Sleep 3
$now = @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match $managerPattern })
Write-Output "closed $(@($consoles + $managers).Count) old process(es); running manager processes: $($now.Count)"
