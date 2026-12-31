param([string]$Root = "$env:LOCALAPPDATA\MiraPGL", [switch]$NoPath, [switch]$NoEditors)
$ErrorActionPreference = 'Stop'
$start = Get-Date
function Find-PythonRuntime {
    foreach ($name in @("python.exe","python3.exe","py.exe","$env:LOCALAPPDATA\Programs\Python\Python312\python.exe")) {
        if (!(Get-Command $name -ErrorAction SilentlyContinue)) {continue}
        $path = & $name -c "import sys; print(sys.executable if sys.version_info >= (3,10) else '')"
        if ($LASTEXITCODE -eq 0 -and $path -and (Test-Path -LiteralPath $path)) {return $path}
    }
}
$python = Find-PythonRuntime
if (!$python) {
    if (!(Get-Command winget.exe -ErrorAction SilentlyContinue)) {throw "Install Python 3.10+ or Windows App Installer and retry."}
    winget.exe install --id Python.Python.3.12 -e --scope user --source winget
    $python = Find-PythonRuntime
    if (!$python) {throw "Python installation failed. Restart and try again."}
}
$runtime = Join-Path $Root runtime
$bin = Join-Path $runtime Scripts
$exe = Join-Path $bin python.exe
& $python -m venv $runtime
if ($LASTEXITCODE) {throw "Could not create the private environment"}
& $exe -m pip install --no-index --no-deps --force-reinstall "$PSScriptRoot\mirapgl-1.1.0-py3-none-any.whl"
if ($LASTEXITCODE) {throw "Runtime installation failed"}
$sample = Join-Path $Root hello.mj
if (!(Test-Path -LiteralPath $sample)) {Set-Content $sample 'print("Hello, World!")' -Encoding ascii}
& "$bin\mirapgl.exe" run $sample
if ($LASTEXITCODE) {throw "Runtime smoke test failed"}
if (!$NoPath) {
    $old = [Environment]::GetEnvironmentVariable("Path","User")
    if (($old -split ';') -notcontains $bin) {
        [Environment]::SetEnvironmentVariable("Path",("$bin;" + $old),"User")
    }
}
if (!$NoEditors) {
    if (Get-Command code.cmd -ErrorAction SilentlyContinue) {
        & code.cmd --install-extension "$PSScriptRoot\mirapgl.vsix"
        if ($LASTEXITCODE) {Write-Warning "Install the bundled VSIX manually."}
    }
    foreach ($drop in Get-Item "$HOME\eclipse\*\eclipse\dropins" -ErrorAction SilentlyContinue) {
        Copy-Item "$PSScriptRoot\org.mirapgl_1.1.0.jar" $drop.FullName
    }
}
Write-Host "Ready in $([int]((Get-Date)-$start).TotalSeconds) seconds. Restart your editor and open $sample"
