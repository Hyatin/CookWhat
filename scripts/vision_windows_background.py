"""Generate the shared, synchronous hidden Windows task action."""
BACKGROUND_POWERSHELL = r'''
function Install-CookWhatTaskHost {
    $hostDir = Join-Path $env:LOCALAPPDATA 'CookWhat'
    New-Item -ItemType Directory -Force $hostDir | Out-Null
    $script:CookWhatTaskHost = Join-Path $hostDir 'vision-task-host.vbs'
    $source = @'
Option Explicit
Dim shell, executable, result
Set shell = CreateObject("WScript.Shell")
If WScript.Arguments.Count <> 1 Then WScript.Quit 2
executable = shell.ExpandEnvironmentStrings("%SystemRoot%") & "\System32\WindowsPowerShell\v1.0\powershell.exe"
result = shell.Run(Chr(34) & executable & Chr(34) & " -NoProfile -NonInteractive -EncodedCommand " & WScript.Arguments(0), 0, True)
WScript.Quit result
'@
    if (!(Test-Path -LiteralPath $script:CookWhatTaskHost) -or
        (Get-Content -Raw -LiteralPath $script:CookWhatTaskHost).Trim() -ne $source.Trim()) {
        Set-Content -LiteralPath "$script:CookWhatTaskHost.tmp" -Value $source -Encoding ASCII
        Move-Item -LiteralPath "$script:CookWhatTaskHost.tmp" -Destination $script:CookWhatTaskHost -Force
    }
}
function New-CookWhatHiddenAction([string]$exe, [string]$arguments, [string]$workingDirectory) {
    $escapedExe = $exe.Replace("'", "''")
    $escapedArgs = $arguments.Replace("'", "''")
    $command = "$" + "ErrorActionPreference='Stop'; $" +
        "process=Start-Process -FilePath '$escapedExe' -ArgumentList '$escapedArgs' -WindowStyle Hidden -Wait -PassThru; exit $" +
        "process.ExitCode"
    $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($command))
    $params = @{
        Execute = (Join-Path $env:SystemRoot 'System32\wscript.exe')
        Argument = ('//B //Nologo "' + $script:CookWhatTaskHost + '" ' + $encoded)
    }
    if ($workingDirectory) { $params['WorkingDirectory'] = $workingDirectory }
    New-ScheduledTaskAction @params
}
'''
