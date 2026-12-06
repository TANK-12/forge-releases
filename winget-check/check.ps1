# Real-Windows check of Forge's winget manifests (Relay task 1831): winget validate,
# install the older release by manifest, start Forge, upgrade to the newest while
# Forge runs and again after closing it, start the new copy, then the self-update
# case (Forge's own version written into the uninstall entry, so winget offers no
# reinstall), and uninstall. Results: out/results.txt (PASS/FAIL/INFO), screenshots
# out/*.png, winget logs out/*.log.
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
$out = Join-Path $PWD 'out'
New-Item -ItemType Directory -Force $out | Out-Null
$res = Join-Path $out 'results.txt'
function Note($t) { Add-Content -Path $res -Value $t; Write-Host $t }
$versions = @(Get-Content winget-check/versions.txt | Where-Object { $_.Trim() })
$old, $new = $versions[0].Trim(), $versions[1].Trim()
$oldDir = (Resolve-Path "winget-check/manifests/$old").Path
$newDir = (Resolve-Path "winget-check/manifests/$new").Path
$os = Get-CimInstance Win32_OperatingSystem
Note "INFO $($os.Caption) $($os.Version); manifests $old and $new"

$key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\local.forge.Forge_is1'
$dest = Join-Path $env:LOCALAPPDATA 'Programs\Forge'
function Entry { Get-ItemProperty -Path $key -ErrorAction SilentlyContinue }
function Shot($name) {
  Add-Type -AssemblyName System.Windows.Forms, System.Drawing
  $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
  $bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
  $g = [System.Drawing.Graphics]::FromImage($bmp)
  $g.CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size)
  $bmp.Save((Join-Path $out "$name.png"), [System.Drawing.Imaging.ImageFormat]::Png)
  $g.Dispose(); $bmp.Dispose()
  Note "INFO screenshot $name.png ($($b.Width)x$($b.Height))"
}
function RunWinget($name, [string[]]$wargs, [int]$minutes = 12) {
  # winget's own output and exit code, kept per step; a step that hangs is
  # stopped after $minutes (exit 'timeout') and the logs are kept to say why
  Note "INFO $(Get-Date -Format HH:mm:ss) winget $($wargs[0]) ($name)"
  $stdout = Join-Path $out "$name.stdout"
  $quoted = $wargs | ForEach-Object { if ($_ -match '\s') { "`"$_`"" } else { $_ } }
  $p = Start-Process -FilePath winget -ArgumentList $quoted -NoNewWindow -PassThru -RedirectStandardOutput $stdout -RedirectStandardError "$stdout.err"
  if ($p.WaitForExit($minutes * 60000)) { $code = $p.ExitCode } else {
    $code = 'timeout'
    Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId, Name, CommandLine | Format-Table -AutoSize -Wrap | Out-String -Width 400 | Set-Content (Join-Path $out "$name-processes.txt")
    & taskkill.exe /PID $p.Id /T /F 2>&1 | Out-Null
  }
  $text = (Get-Content $stdout -Raw -ErrorAction SilentlyContinue) + (Get-Content "$stdout.err" -Raw -ErrorAction SilentlyContinue)
  Set-Content -Path (Join-Path $out "$name.txt") -Value "> winget $($wargs -join ' ')`r`n$text`r`nexit $code"
  return $code
}
function KeepLogs {
  # winget's diagnostic logs and Inno Setup's own, for a step that failed
  $diag = Join-Path $env:LOCALAPPDATA 'Packages\Microsoft.DesktopAppInstaller_8wekyb3d8bbwe\LocalState\DiagOutputDir'
  New-Item -ItemType Directory -Force (Join-Path $out 'logs') | Out-Null
  Get-ChildItem $diag, $env:TEMP -Filter '*.log' -ErrorAction SilentlyContinue | Copy-Item -Destination (Join-Path $out 'logs') -ErrorAction SilentlyContinue
  Get-ChildItem $env:TEMP -Filter 'Setup Log*.txt' -ErrorAction SilentlyContinue | Copy-Item -Destination (Join-Path $out 'logs') -ErrorAction SilentlyContinue
}
function StartForge($name) {
  $p = Start-Process -FilePath (Join-Path $dest 'runtime\pythonw.exe') -ArgumentList @('-B', "`"$(Join-Path $dest 'forge_portable.py')`"") -WorkingDirectory $dest -PassThru
  $up = $false
  foreach ($i in 1..90) {
    Start-Sleep 2
    try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 'http://127.0.0.1:8400/' | Out-Null; $up = $true; break } catch { }
  }
  if ($up) { Note "PASS $name (hub answers on 127.0.0.1:8400, pid $($p.Id))" } else { Note "FAIL $name (hub never answered in 3 min)" }
  Start-Sleep 25  # the window draws its first page
  return $p
}
function StopForge {
  # every process started from the install folder or its Edge window, by PID
  $procs = Get-CimInstance Win32_Process | Where-Object { ($_.ExecutablePath -and $_.ExecutablePath.StartsWith($dest, 'OrdinalIgnoreCase')) -or ($_.CommandLine -and $_.CommandLine -like '*Forge*' -and $_.Name -eq 'msedge.exe') }
  foreach ($proc in $procs) { Stop-Process -Id $proc.ProcessId -Force -ErrorAction SilentlyContinue }
  Start-Sleep 5
  Note "INFO stopped $(@($procs).Count) Forge processes"
}

# 0. winget itself and unattended CI policy for Forge's unsigned setup
New-Item -Path 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\System' -Force | Out-Null
Set-ItemProperty -Path 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\System' -Name 'EnableSmartScreen' -Type DWord -Value 0 -Force
Set-ItemProperty -Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer' -Name 'SmartScreenEnabled' -Value 'Off' -Force
New-Item -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Policies\Attachments' -Force | Out-Null
Set-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Policies\Attachments' -Name 'SaveZoneInformation' -Type DWord -Value 1 -Force
New-Item -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\AppHost' -Force | Out-Null
Set-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\AppHost' -Name 'EnableWebContentEvaluation' -Type DWord -Value 0 -Force
if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
  Install-PackageProvider -Name NuGet -Force | Out-Null
  Install-Module Microsoft.WinGet.Client -Force -Repository PSGallery | Out-Null
  Repair-WinGetPackageManager -AllUsers -Latest | Out-Null
}
Note "INFO winget $(winget --version)"
winget settings --enable LocalManifestFiles 2>&1 | Out-Null
$common = @('--accept-package-agreements', '--accept-source-agreements', '--disable-interactivity')

# 1. validate both manifests
foreach ($pair in @(@($old, $oldDir), @($new, $newDir))) {
  $code = RunWinget "validate-$($pair[0])" @('validate', '--manifest', $pair[1])
  $text = Get-Content (Join-Path $out "validate-$($pair[0]).txt") -Raw
  if ("$code" -eq '0') { Note "PASS winget validate $($pair[0]) ($(($text -split "`n" | Where-Object { $_ -match 'valid' }) -join ' ' ))" } else { Note "FAIL winget validate $($pair[0]) (exit $code)" }
}

# 2. install the older release by manifest
$code = RunWinget 'install-old' (@('install', '--manifest', $oldDir, '--log', (Join-Path $out 'install-old.log')) + $common)
$e = Entry
if ("$code" -eq '0' -and $e.DisplayVersion -eq $old -and (Test-Path (Join-Path $dest 'forge_portable.py'))) { Note "PASS winget install $old (exit 0, entry $($e.DisplayVersion), $dest)" } else { Note "FAIL winget install $old (exit $code, entry '$($e.DisplayVersion)')"; KeepLogs }
$code = RunWinget 'list-old' (@('list', '--id', 'TANK-12.Forge') + @('--accept-source-agreements', '--disable-interactivity'))
Note "INFO winget list after install: exit $code"

# 3. start it, then upgrade while it runs (what a user who forgets to close it sees)
$forge = StartForge "start $old"
Shot "1-forge-$old-running"
$code = RunWinget 'upgrade-running' (@('upgrade', '--manifest', $newDir) + $common) 4
Note "INFO winget upgrade while Forge runs: exit $code, entry now $((Entry).DisplayVersion)"
StopForge

# 4. upgrade in a visible console (the screenshot), Forge closed
$cmdProc = $null
if ((Entry).DisplayVersion -ne $new) {
  $codeFile = Join-Path $out 'upgrade.code'
  $line = "winget upgrade --manifest `"$newDir`" --accept-package-agreements --accept-source-agreements --disable-interactivity"
  $listLine = "winget list --id TANK-12.Forge --accept-source-agreements --disable-interactivity"
  $cmdProc = Start-Process -FilePath cmd.exe -ArgumentList "/v:on /k title winget && echo ^> $line && $line & set ec=!errorlevel!& echo. & echo ^> $listLine && $listLine & echo !ec!> `"$codeFile`"" -PassThru
  foreach ($i in 1..180) { Start-Sleep 5; if (Test-Path $codeFile) { break } }
  Start-Sleep 3
  Shot "2-winget-console-$new"
  $code = if (Test-Path $codeFile) { (Get-Content $codeFile -TotalCount 1).Trim() } else { 'timeout' }
} else { $code = 'done while running' }
$e = Entry
$shipped = (Get-Content (Join-Path $dest 'release\release.json') -Raw | ConvertFrom-Json).version
if ($e.DisplayVersion -eq $new -and $shipped -eq $new) { Note "PASS winget upgrade $old -> $new (exit $code, entry $($e.DisplayVersion), release.json $shipped)" } else { Note "FAIL winget upgrade (exit $code, entry '$($e.DisplayVersion)', release.json '$shipped')" }
$forge = StartForge "start $new"
Shot "3-winget-upgrade-and-forge-$new"
StopForge
if ($cmdProc) { & taskkill.exe /PID $cmdProc.Id /T /F 2>&1 | Out-Null }

# 5. Forge updated itself past winget's newest (a drop): the entry follows, winget offers nothing
$sync = & (Join-Path $dest 'runtime\python.exe') -B winget-check/sync_entry.py $dest "$new.1" 2>&1 | Out-String
$code = RunWinget 'upgrade-after-self-update' (@('upgrade', '--manifest', $newDir) + $common)
$e = Entry
if ($sync.Trim() -eq 'True' -and $e.DisplayVersion -eq "$new.1" -and "$code" -ne '0' -and "$code" -ne 'timeout') { Note "PASS self-update keeps winget quiet (entry $($e.DisplayVersion), winget upgrade exit ${code}: $((Get-Content (Join-Path $out 'upgrade-after-self-update.txt') | Select-String -Pattern 'newer|applicable|upgrade' | Select-Object -First 1)))" } else { Note "FAIL self-update case (sync '$($sync.Trim())', entry '$($e.DisplayVersion)', winget upgrade exit $code)" }
$wrong = & (Join-Path $dest 'runtime\python.exe') -B winget-check/sync_entry.py (Join-Path $env:TEMP 'elsewhere') "$new.2" 2>&1 | Out-String
if ($wrong.Trim() -eq 'False' -and (Entry).DisplayVersion -eq "$new.1") { Note "PASS a copy elsewhere leaves the entry alone" } else { Note "FAIL copy elsewhere ('$($wrong.Trim())', entry '$((Entry).DisplayVersion)')" }
$code = RunWinget 'list-final' (@('list', '--id', 'TANK-12.Forge') + @('--accept-source-agreements', '--disable-interactivity'))
Note "INFO winget list after self-update: exit $code"

# 6. uninstall: program and entry gone, the user's settings kept
$code = RunWinget 'uninstall' (@('uninstall', '--manifest', $newDir) + @('--accept-source-agreements', '--disable-interactivity'))
if ("$code" -ne '0') {
  $code = RunWinget 'uninstall-by-code' (@('uninstall', '--product-code', 'local.forge.Forge_is1') + @('--accept-source-agreements', '--disable-interactivity'))
  Note "INFO uninstall by manifest did not match; by product code: exit $code"
}
Start-Sleep 5
$kept = @("$env:APPDATA\Forge", "$env:LOCALAPPDATA\Forge") | Where-Object { Test-Path $_ }
if ("$code" -eq '0' -and -not (Test-Path (Join-Path $dest 'forge_portable.py')) -and -not (Entry)) { Note "PASS winget uninstall (exit 0; settings kept: $($kept -join ', '))" } else { Note "FAIL winget uninstall (exit $code, files left: $(Test-Path (Join-Path $dest 'forge_portable.py')), entry left: $([bool](Entry)))" }
if (Select-String -Path $res -Pattern '^FAIL' -Quiet) { KeepLogs; exit 1 }
