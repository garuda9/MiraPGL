$ErrorActionPreference = "Stop"
$build = (Resolve-Path "$PSScriptRoot/../../build").Path
$payload = Join-Path $build windows
New-Item -ItemType Directory -Force $payload | Out-Null
foreach ($name in "Install.cmd","install.py","welcome.mj") {
    Copy-Item "$PSScriptRoot/$name" $payload
}
foreach ($name in "mirapgl-1.2.2-py3-none-any.whl","org.mirapgl_1.2.2.jar","mirapgl.vsix","MiraPGL-IntelliJ.jar") {
    Copy-Item "$build/$name" $payload
}
Copy-Item "$PSScriptRoot/../../LICENSE" $payload
Copy-Item "$PSScriptRoot/../../editors/notepadpp/mirapgl-udl.xml" $payload
$files = foreach ($name in "Install.cmd","install.py","welcome.mj","mirapgl-1.2.2-py3-none-any.whl","org.mirapgl_1.2.2.jar","mirapgl.vsix","MiraPGL-IntelliJ.jar","LICENSE","mirapgl-udl.xml") {Join-Path $payload $name}
Compress-Archive $files "$build/MiraPGL-Windows.zip" -Force
& "$env:windir\Microsoft.NET\Framework\v4.0.30319\csc.exe" /nologo /platform:anycpu /r:System.IO.Compression.dll /r:System.IO.Compression.FileSystem.dll "/resource:$build\MiraPGL-Windows.zip,payload" "/out:$build\MiraPGL-Setup.exe" "$PSScriptRoot\Setup.cs"
if ($LASTEXITCODE) {throw "Setup compile failed"}
