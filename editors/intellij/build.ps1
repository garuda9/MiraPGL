param([string]$Java="java")
$ErrorActionPreference = 'Stop'
$build = Join-Path $PSScriptRoot "../../build"
$sdk = "$build/idea-sdk"
$v = "243.28141.41"
New-Item -ItemType Directory -Force $sdk,"$build/idea/META-INF" | Out-Null
foreach ($a in 'core','core-ui','ide','ide-core','editor','util','util-base','util-rt','extensions','project-model','analysis','lang','execution','execution-impl') {
    if (!(Test-Path "$sdk/$a.jar")) {
        Invoke-WebRequest "https://www.jetbrains.com/intellij-repository/releases/com/jetbrains/intellij/platform/$a/$v/$a-$v.jar" -OutFile "$sdk/$a.jar"
    }
}
$cp = (Get-ChildItem $sdk -Filter "*.jar").FullName -join ';'
& $Java -m jdk.compiler/com.sun.tools.javac.Main -encoding UTF-8 -proc:none -classpath $cp -d "$build/idea" "$PSScriptRoot/Tools.java"
if ($LASTEXITCODE) {throw "Compilation failed"}
Copy-Item "$PSScriptRoot/plugin.xml" "$build/idea/META-INF"
Compress-Archive "$build/idea/*" "$build/idea.jar.zip" -Force
Copy-Item "$build/idea.jar.zip" "$build/MiraPGL-IntelliJ.jar" -Force
