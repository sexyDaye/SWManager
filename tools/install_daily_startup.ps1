param([switch]$Remove)
$ErrorActionPreference='Stop'
$dailyRoot=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$dailyTaskPath='\Summoners\';$dailyTaskName='DailyStartup'
$dailyBackup=Join-Path $dailyRoot 'qa-native\daily-startup-20261117\windows'
New-Item -ItemType Directory -Path $dailyBackup -Force | Out-Null
$dailyOld=Get-ScheduledTask -TaskPath $dailyTaskPath -TaskName $dailyTaskName -ErrorAction SilentlyContinue
if($dailyOld){Export-ScheduledTask -TaskPath $dailyTaskPath -TaskName $dailyTaskName | Set-Content -LiteralPath (Join-Path $dailyBackup ('task-before-'+(Get-Date -Format 'yyyyMMdd-HHmmss')+'.xml')) -Encoding UTF8}
if($Remove){if($dailyOld){Unregister-ScheduledTask -TaskPath $dailyTaskPath -TaskName $dailyTaskName -Confirm:$false};Write-Output 'Daily startup task removed';exit 0}
$dailyIdentity=[Security.Principal.WindowsIdentity]::GetCurrent()
$dailySid=$dailyIdentity.User.Value
$dailyCommand=[Security.SecurityElement]::Escape('powershell.exe')
$dailyArguments=[Security.SecurityElement]::Escape('-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "'+(Join-Path $dailyRoot 'tools\launch-daily-startup.ps1')+'"')
$dailyWorking=[Security.SecurityElement]::Escape($dailyRoot)
# An explicit UTC offset preserves 08:00 Korea time in the daily trigger.
$dailyDate=[TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTimeOffset]::UtcNow,'Korea Standard Time').ToString('yyyy-MM-dd')
$dailyXml=@"
<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
 <RegistrationInfo><Description>08:00 KST MuMu 3-device game startup. Explicit user and emergency stops are preserved.</Description></RegistrationInfo>
 <Triggers>
  <CalendarTrigger><StartBoundary>${dailyDate}T08:00:00+09:00</StartBoundary><Enabled>true</Enabled><ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay></CalendarTrigger>
  <LogonTrigger><Enabled>true</Enabled><UserId>$dailySid</UserId><Delay>PT20S</Delay></LogonTrigger>
  <SessionStateChangeTrigger><Enabled>true</Enabled><StateChange>SessionUnlock</StateChange><UserId>$dailySid</UserId></SessionStateChangeTrigger>
 </Triggers>
 <Principals><Principal id="Author"><UserId>$dailySid</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
 <Settings>
  <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy><DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries><StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
  <StartWhenAvailable>true</StartWhenAvailable><RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
  <AllowHardTerminate>false</AllowHardTerminate><Enabled>true</Enabled><WakeToRun>true</WakeToRun><ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
  <RestartOnFailure><Interval>PT2M</Interval><Count>3</Count></RestartOnFailure>
 </Settings>
 <Actions Context="Author"><Exec><Command>$dailyCommand</Command><Arguments>$dailyArguments</Arguments><WorkingDirectory>$dailyWorking</WorkingDirectory></Exec></Actions>
</Task>
"@
Register-ScheduledTask -TaskPath $dailyTaskPath -TaskName $dailyTaskName -Xml $dailyXml -Force | Out-Null
Export-ScheduledTask -TaskPath $dailyTaskPath -TaskName $dailyTaskName | Set-Content -LiteralPath (Join-Path $dailyBackup 'task-installed.xml') -Encoding UTF8
# This is a fallback for S3/hibernate. S5 still requires the BIOS RTC alarm.
powercfg /SETACVALUEINDEX SCHEME_CURRENT SUB_SLEEP RTCWAKE 1
powercfg /SETACTIVE SCHEME_CURRENT
$dailyPower='HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Power'
$dailyFast=(Get-ItemProperty -LiteralPath $dailyPower -Name HiberbootEnabled -ErrorAction SilentlyContinue).HiberbootEnabled
$dailyPowerBackup=Join-Path $dailyBackup 'power-before.json'
if(-not (Test-Path -LiteralPath $dailyPowerBackup)){@{HiberbootEnabled=$dailyFast} | ConvertTo-Json | Set-Content -LiteralPath $dailyPowerBackup -Encoding UTF8}
$dailyAdmin=([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if($dailyAdmin){Set-ItemProperty -LiteralPath $dailyPower -Name HiberbootEnabled -Type DWord -Value 0}
$dailyInfo=Get-ScheduledTaskInfo -TaskPath $dailyTaskPath -TaskName $dailyTaskName
@{windows_task_registered=$true;next_run=$dailyInfo.NextRunTime.ToString('o');rtc_verified=$false;autologon_verified=$false;fast_startup_disabled=($dailyAdmin -or $dailyFast -eq 0);admin_required=(-not $dailyAdmin)} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $dailyRoot 'data-runtime\daily-startup-host.json') -Encoding UTF8
Get-ScheduledTask -TaskPath $dailyTaskPath -TaskName $dailyTaskName | Select-Object TaskPath,TaskName,State
Write-Output '08:00 Korea daily/logon/unlock task installed. BIOS RTC and protected automatic logon require separate completed setup.'
if(-not $dailyAdmin){Write-Output 'Power registry changes deferred: Windows administrator token is required.'}
