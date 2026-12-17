"""Disable or restore CookWhat task triggers while retaining their registrations."""
import argparse
import json
from pathlib import Path

from scripts.vision_siglip_expansion import write
from scripts.vision_supervisor_jobs import powershell
from scripts.vision_windows_background import BACKGROUND_POWERSHELL

COMMON = r'''
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:LOCALAPPDATA 'CookWhat'
$checkpoint = Join-Path $root 'vision-research-task-pause.json'
$tasks = @(Get-ScheduledTask | Where-Object { $_.TaskName -like 'CookWhat*' })
'''

PAUSE = r'''
if (@($tasks | Where-Object { $_.State -in @('Running','Queued') }).Count) {
    throw 'CookWhat still has running or queued tasks; inspect them before pausing.'
}
New-Item -ItemType Directory -Force $root | Out-Null
if (!(Test-Path -LiteralPath $checkpoint)) {
    $backup = @($tasks | Select-Object TaskName,TaskPath,@{N='Enabled'; E={[bool]$_.Settings.Enabled}})
    $temporary = "$checkpoint.tmp"
    ConvertTo-Json -InputObject $backup -Depth 3 | Set-Content -LiteralPath $temporary -Encoding UTF8
    Move-Item -LiteralPath $temporary -Destination $checkpoint
}
foreach ($t in $tasks) {
    if ($t.Settings.Enabled) {
        Disable-ScheduledTask -InputObject $t | Out-Null
    }
}
$verified = @(Get-ScheduledTask | Where-Object { $_.TaskName -like 'CookWhat*' })
$result = [ordered]@{
    mode='pause'; checkpoint=$checkpoint; registered=$verified.Count;
    enabled=@($verified | Where-Object { $_.Settings.Enabled }).Count;
    active=@($verified | Where-Object { $_.State -in @('Running','Queued') }).Count
}
if ($result.enabled -or $result.active) { throw 'Some CookWhat tasks remained enabled or active.' }
ConvertTo-Json -InputObject $result -Compress
'''

RESUME = r'''
if (!(Test-Path -LiteralPath $checkpoint)) { throw 'No CookWhat pause checkpoint was found.' }
$backup = Get-Content -LiteralPath $checkpoint -Raw | ConvertFrom-Json
Install-CookWhatTaskHost
$originals = Join-Path $root 'vision-task-original-registrations'
New-Item -ItemType Directory -Force $originals | Out-Null
$service = New-Object -ComObject 'Schedule.Service'
$service.Connect()
$folders = @{}
$restored = 0
$migrated = 0
foreach ($item in $backup) {
    if (!$item.Enabled -or $item.TaskName -notlike 'CookWhat*') { continue }
    $folderPath = $item.TaskPath.TrimEnd([char]92)
    if (!$folderPath) { $folderPath = '\' }
    if (!$folders.ContainsKey($folderPath)) { $folders[$folderPath] = $service.GetFolder($folderPath) }
    $folder = $folders[$folderPath]
    $current = $folder.GetTask($item.TaskName)
    $d = $current.Definition
    if ($d.Actions.Count -ne 1) { throw "Unexpected action count for $($item.TaskName)" }
    $action = $d.Actions.Item(1)
    if ([IO.Path]::GetFileName($action.Path) -ieq 'wsl.exe') {
        $xmlName = (($item.TaskPath + $item.TaskName) -replace '[^a-zA-Z0-9._-]', '_') + '.xml'
        $original = Join-Path $originals $xmlName
        if (!(Test-Path -LiteralPath $original)) {
            Set-Content -LiteralPath $original -Value $current.Xml -Encoding Unicode
        }
        $hidden = New-CookWhatHiddenAction $action.Path $action.Arguments $action.WorkingDirectory
        $action.Path = $hidden.Execute
        $action.Arguments = $hidden.Arguments
        # The Pi checkpoint owns recovery. Do not start the old catalog on logon.
        for ($i=1; $i -le $d.Triggers.Count; $i++) { $d.Triggers.Item($i).Enabled = $false }
        $d.Settings.Hidden = $true
        $d.Settings.Enabled = $true
        $current = $folder.RegisterTaskDefinition($item.TaskName, $d, 36, $d.Principal.UserId,
                                                   $null, [int]$d.Principal.LogonType)
        $migrated++
    } elseif ([IO.Path]::GetFileName($action.Path) -ine 'wscript.exe') {
        throw "Unexpected Windows task action for $($item.TaskName)"
    } elseif (!$current.Enabled) {
        $current.Enabled = $true
    }
    if (!$current.Enabled) { throw "Failed to enable $($item.TaskName)" }
    $restored++
}
$verified = @(Get-ScheduledTask | Where-Object { $_.TaskName -like 'CookWhat*' -and $_.Settings.Enabled })
$unwrapped = @($verified | Where-Object { @($_.Actions | Where-Object {
    [IO.Path]::GetFileName($_.Execute) -ine 'wscript.exe'
}).Count })
if ($unwrapped.Count) { throw "$($unwrapped.Count) enabled CookWhat tasks are not using the background host." }
$archive = "$checkpoint.restored-$(Get-Date -Format yyyyMMddTHHmmss)"
Move-Item -LiteralPath $checkpoint -Destination $archive
ConvertTo-Json -InputObject @{mode='resume'; restored=$restored; migrated=$migrated;
                              enabled=$verified.Count; unwrapped=$unwrapped.Count;
                              checkpoint=$archive; previous_actions=$originals} -Compress
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("pause", "resume"))
    args = parser.parse_args()
    command = COMMON + (PAUSE if args.mode == "pause" else BACKGROUND_POWERSHELL + RESUME)
    data = json.loads(powershell(command, timeout=600))
    directory = Path("data/staging/vision-100/supervisor")
    write(directory / f"windows-task-{args.mode}-receipt.json", data)
    print(json.dumps(data, ensure_ascii=False))


if __name__ == "__main__":
    main()
