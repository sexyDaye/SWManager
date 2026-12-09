$ErrorActionPreference='Stop'
$dailyRoot=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$dailyPython=Join-Path $dailyRoot '.venv\Scripts\python.exe'
$dailyArgs=@('-B','-X','utf8',('"'+(Join-Path $dailyRoot 'tools\daily_startup.py')+'"'),'--now')
$dailyStamp=Get-Date -Format 'yyyyMMdd-HHmmss-ffff'
$dailyOut=Join-Path $dailyRoot ('data-runtime\daily-startup-'+$dailyStamp+'.stdout.log')
$dailyErr=Join-Path $dailyRoot ('data-runtime\daily-startup-'+$dailyStamp+'.stderr.log')
Start-Process -FilePath $dailyPython -ArgumentList $dailyArgs -WorkingDirectory $dailyRoot -WindowStyle Hidden `
    -RedirectStandardOutput $dailyOut -RedirectStandardError $dailyErr
@{stdout=$dailyOut;stderr=$dailyErr;started=(Get-Date).ToString('o')} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $dailyRoot 'data-runtime\daily-startup-last-launch.json') -Encoding UTF8
