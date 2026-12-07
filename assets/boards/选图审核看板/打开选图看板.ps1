param(
    [switch]$NoBrowser,
    [switch]$PrintPython
)
$ErrorActionPreference = 'Stop'
$address = 'http://127.0.0.1:48670'
function Get-BoardPython {
    $all = @(Get-AppxPackage -Name 'OpenAI.CodexPrimaryRuntime*' -ErrorAction SilentlyContinue | Sort-Object Version -Descending)
    foreach ($package in $all) {
        $exe = Join-Path $package.InstallLocation 'dependencies\python\python.exe'
        if (Test-Path -LiteralPath $exe -PathType Leaf) { return $exe }
    }
    $bin = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($bin -and $bin.Source -notmatch '\\Microsoft\\WindowsApps\\python.exe$') {
        & $bin.Source -c 'from PIL import Image; import sqlite3' 2>$null
        if ($LASTEXITCODE -eq 0) { return $bin.Source }
    }
    throw '请使用 Python 3.11 或更新版本并安装 Pillow，或用看板指南中的 Python 命令启动。'
}
function Test-Board {
    try {
        $request = [System.Net.HttpWebRequest]::Create($address + '/api/health')
        $request.Proxy = $null
        $request.Timeout = 900
        $response = $request.GetResponse()
        try {
            $reader = New-Object System.IO.StreamReader($response.GetResponseStream())
            try { $reply = $reader.ReadToEnd() | ConvertFrom-Json } finally { $reader.Dispose() }
        } finally { $response.Dispose() }
        return ($reply.app -eq 'kv-review-board' -and $reply.ok -eq $true -and $reply.project -eq (Split-Path -Parent $PSScriptRoot))
    } catch { return $false }
}
try {
    if ($PrintPython) { Get-BoardPython; exit 0 }
    if (-not (Test-Board)) {
        $gate = New-Object System.Threading.Mutex($false, 'Local\DreamKVReferenceBoardLauncher48670')
        $locked = $false
        try {
            try { $locked = $gate.WaitOne(18000) } catch [System.Threading.AbandonedMutexException] { $locked = $true }
            if (-not $locked) { throw '看板正在启动，请稍后再试。' }
            if (-not (Test-Board)) {
                $python = Get-BoardPython
                $entry = Join-Path $PSScriptRoot 'engine.py'
                if (-not (Test-Path -LiteralPath $entry -PathType Leaf)) { throw "缺少看板程序 $entry" }
                $listeners = [System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
                if ($listeners | Where-Object { $_.Port -eq 48670 -and ($_.Address.ToString() -in @('127.0.0.1','0.0.0.0','::')) }) { throw '本机 48670 端口被其他服务占用。请关闭占用该端口的程序后重试。' }
                $start = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow=[uint16]0}
                $command = '"' + $python + '" -X utf8 "' + $entry + '" serve'
                $job = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine=$command;CurrentDirectory=$PSScriptRoot;ProcessStartupInformation=$start}
                if ($job.ReturnValue -ne 0) { throw "未能启动看板，Windows 返回 $($job.ReturnValue)。" }
                $until = [DateTime]::UtcNow.AddSeconds(16)
                do {
                    if (Test-Board) { break }
                    Start-Sleep -Milliseconds 220
                } while ([DateTime]::UtcNow -lt $until)
                if (-not (Test-Board)) { throw '服务未在预期时间内启动。请在终端运行 engine.py serve 查看错误信息。' }
            }
        } finally { if ($locked) { $gate.ReleaseMutex() }; $gate.Dispose() }
    }
    if ($NoBrowser) { Write-Output $address } else { Start-Process $address }
} catch {
    if ($NoBrowser -or $PrintPython) { [Console]::Error.WriteLine($_.Exception.Message) }
    else {
        Add-Type -AssemblyName System.Windows.Forms
        [void][System.Windows.Forms.MessageBox]::Show($_.Exception.Message, '梦手选图审核看板')
    }
    exit 1
}
