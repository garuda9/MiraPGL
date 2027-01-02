param([string]$Plugins="$HOME\.p2\pool\plugins")
$ErrorActionPreference = "Stop"
$java = (Get-Item "$Plugins\*justj*\jre\bin\java.exe" | Select-Object -Last 1).FullName
if (!$java) { $java = "java" }
$dest = Join-Path $PSScriptRoot "../../build/eclipse"
New-Item -ItemType Directory -Force "$dest/META-INF" | Out-Null
$classpath = (Get-ChildItem $Plugins -Filter "*.jar" | Group-Object {($_.Name -split '_')[0]} | ForEach-Object { $_.Group[-1].FullName }) -join ';'
$arguments = "-proc:none --release 17 -classpath """ + $classpath.Replace('\','/') + """ -d """ + $dest.Replace('\','/') + """"
Set-Content "$dest/compiler.args" $arguments -Encoding ascii
& $java -m jdk.compiler/com.sun.tools.javac.Main "@$dest/compiler.args" "$PSScriptRoot/Action.java" "$PSScriptRoot/ProjectWizard.java"
if ($LASTEXITCODE) { throw "Eclipse compile failed" }
Copy-Item "$PSScriptRoot/plugin.xml" $dest
Copy-Item "$PSScriptRoot/MANIFEST.MF" "$dest/META-INF"
Compress-Archive -Path "$dest/META-INF","$dest/plugin.xml","$dest/org" -DestinationPath "$dest/../org.mirapgl_1.2.2.zip" -Force
Copy-Item "$dest/../org.mirapgl_1.2.2.zip" "$dest/../org.mirapgl_1.2.2.jar" -Force
