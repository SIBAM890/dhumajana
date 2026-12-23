param(
    [string]$Sdk = $(if ($env:ANDROID_HOME) { $env:ANDROID_HOME } else {
        Join-Path $env:LOCALAPPDATA 'Android/Sdk'
    })
)

$ErrorActionPreference = 'Stop'
$build = Join-Path $PSScriptRoot 'build'
$classes = Join-Path $build 'classes'
$tests = Join-Path $build 'test-classes'
$platform = Join-Path $Sdk 'platforms/android-36/android.jar'
$tools = Join-Path $Sdk 'build-tools/36.0.0'
$keystore = Join-Path $build 'finder-debug.keystore'
$unsigned = Join-Path $build 'finder-unsigned.apk'
$aligned = Join-Path $build 'finder-aligned.apk'
$apk = Join-Path $build 'strataguard-finder.apk'

function Invoke-BuildTool($command, $arguments) {
    & $command @arguments
    if ($LASTEXITCODE -ne 0) { throw "$command failed with exit code $LASTEXITCODE" }
}

if (!(Test-Path -LiteralPath $platform) -or !(Test-Path -LiteralPath $tools)) {
    throw 'Install Android SDK Platform 36 and Build-Tools 36.0.0.'
}
New-Item -ItemType Directory -Force -Path $classes, $tests | Out-Null
$sources = @(Get-ChildItem -LiteralPath (Join-Path $PSScriptRoot 'src') -Recurse -Filter '*.java' |
    Select-Object -ExpandProperty FullName)
Invoke-BuildTool javac (@('--release', '17', '-encoding', 'UTF-8', '-classpath', $platform, '-d', $classes) + $sources)
Invoke-BuildTool javac @('--release', '17', '-encoding', 'UTF-8', '-classpath', $classes, '-d', $tests,
    (Join-Path $PSScriptRoot 'tests/BeaconPacketTest.java'))
Invoke-BuildTool java @('-ea', '-cp', "$tests;$classes", 'org.dhumajana.beaconfinder.BeaconPacketTest')
$jar = Join-Path $build 'finder.jar'
Invoke-BuildTool jar @('cf', $jar, '-C', $classes, 'org/dhumajana/beaconfinder/BeaconPacket.class',
    '-C', $classes, 'org/dhumajana/beaconfinder/FinderActivity.class',
    '-C', $classes, 'org/dhumajana/beaconfinder/FinderActivity$1.class',
    '-C', $classes, 'org/dhumajana/beaconfinder/FinderActivity$2.class',
    '-C', $classes, 'org/dhumajana/beaconfinder/FinderActivity$SignalRadar.class')
Invoke-BuildTool (Join-Path $tools 'd8.bat') @('--min-api', '31', '--lib', $platform, '--output', $build, $jar)
Invoke-BuildTool (Join-Path $tools 'aapt2.exe') @('link', '-o', $unsigned, '-I', $platform,
    '--manifest', (Join-Path $PSScriptRoot 'AndroidManifest.xml'))

Add-Type -AssemblyName System.IO.Compression.FileSystem
$archive = [System.IO.Compression.ZipFile]::Open($unsigned, 'Update')
try {
    [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
        $archive, (Join-Path $build 'classes.dex'), 'classes.dex') | Out-Null
} finally {
    $archive.Dispose()
}

if (!(Test-Path -LiteralPath $keystore)) {
    Invoke-BuildTool keytool @('-genkeypair', '-keystore', $keystore, '-alias', 'androiddebugkey',
        '-storepass', 'android', '-keypass', 'android', '-dname', 'CN=StrataGuard Debug',
        '-keyalg', 'RSA', '-keysize', '2048', '-validity', '10000')
}
Invoke-BuildTool (Join-Path $tools 'zipalign.exe') @('-f', '4', $unsigned, $aligned)
Invoke-BuildTool (Join-Path $tools 'apksigner.bat') @('sign', '--ks', $keystore, '--ks-pass', 'pass:android',
    '--out', $apk, $aligned)
Invoke-BuildTool (Join-Path $tools 'apksigner.bat') @('verify', $apk)
Write-Output $apk
