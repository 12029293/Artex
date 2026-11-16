$ErrorActionPreference='Continue'
$exe = 'D:\Artex\tools\range\crackme\crackme.exe'
$key = 'ARTXylenp$:tA436'
Write-Output "key=[$key] len=$($key.Length)"

$p = Start-Process -FilePath $exe -ArgumentList '-check', $key -NoNewWindow -Wait -PassThru -RedirectStandardOutput "$env:TEMP\ck.out"
Write-Output "check stdout: $(Get-Content "$env:TEMP\ck.out" -Raw)"
Write-Output "check exit: $($p.ExitCode)"

$in = "$env:TEMP\ck.in"
[IO.File]::WriteAllText($in, $key + "`r`n", (New-Object Text.UTF8Encoding($false)))
$p2 = Start-Process -FilePath $exe -NoNewWindow -Wait -PassThru -RedirectStandardInput $in -RedirectStandardOutput "$env:TEMP\ck2.out"
Write-Output "interactive stdout: $(Get-Content "$env:TEMP\ck2.out" -Raw)"
Write-Output "interactive exit: $($p2.ExitCode)"

$p3 = Start-Process -FilePath $exe -ArgumentList '-check','ARTX00000000ZZZZ' -NoNewWindow -Wait -PassThru -RedirectStandardOutput "$env:TEMP\ck3.out"
Write-Output "negative stdout: $(Get-Content "$env:TEMP\ck3.out" -Raw)"
Write-Output "negative exit: $($p3.ExitCode)"
