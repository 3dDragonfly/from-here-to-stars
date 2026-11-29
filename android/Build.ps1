param([string]$JavaHome,[string]$SdkRoot,[string]$OutputDir)
$ErrorActionPreference='Stop'
if(-not $OutputDir){$OutputDir=Join-Path $PSScriptRoot 'build'}
$OutputDir=[IO.Path]::GetFullPath($OutputDir)
$toolManifest=Join-Path (Split-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) -Parent) 'work\android-tools\tools.json'
if(Test-Path -LiteralPath $toolManifest){$tools=Get-Content -LiteralPath $toolManifest -Raw|ConvertFrom-Json;if(-not $JavaHome){$JavaHome=$tools.java_home};if(-not $SdkRoot){$SdkRoot=$tools.sdk_root}}
if(-not $JavaHome){$JavaHome=$env:JAVA_HOME}
if(-not $SdkRoot){$SdkRoot=$env:ANDROID_SDK_ROOT}
$java=Join-Path $JavaHome 'bin\java.exe';$javac=Join-Path $JavaHome 'bin\javac.exe';$keytool=Join-Path $JavaHome 'bin\keytool.exe';$jar=Join-Path $JavaHome 'bin\jar.exe'
$platform=Join-Path $SdkRoot 'platforms\android-35\android.jar';$buildTools=Join-Path $SdkRoot 'build-tools\35.0.0'
foreach($file in @($java,$javac,$keytool,$jar,$platform,(Join-Path $buildTools 'aapt2.exe'))){if(-not(Test-Path -LiteralPath $file)){throw "Build tool missing: $file"}}
$classes=Join-Path $OutputDir 'classes';$dex=Join-Path $OutputDir 'dex';$temporary=Join-Path $OutputDir 'tmp';$buildHome=Join-Path $OutputDir 'home'
foreach($folder in @($OutputDir,$classes,$dex,$temporary,$buildHome)){New-Item -ItemType Directory -Path $folder -Force|Out-Null}
$env:TEMP=$temporary;$env:TMP=$temporary;$env:TMPDIR=$temporary
$env:JAVA_TOOL_OPTIONS='-Djava.io.tmpdir="'+$temporary+'" -Duser.home="'+$buildHome+'"'
$sources=@(Get-ChildItem -LiteralPath (Join-Path $PSScriptRoot 'src') -Filter '*.java' -Recurse|ForEach-Object FullName)
& $javac --release 8 -encoding UTF-8 -classpath $platform -d $classes @sources
if($LASTEXITCODE -ne 0){throw 'Java compilation failed'}
$classFiles=@(Get-ChildItem -LiteralPath $classes -Filter '*.class' -Recurse|ForEach-Object FullName)
& $java -cp (Join-Path $buildTools 'lib\d8.jar') com.android.tools.r8.D8 --min-api 26 --lib $platform --output $dex @classFiles
if($LASTEXITCODE -ne 0){throw 'DEX compilation failed'}
$unsigned=Join-Path $OutputDir 'unsigned.apk';$aligned=Join-Path $OutputDir 'aligned.apk';$apk=Join-Path $OutputDir 'FromHereToStars.apk';$signed=Join-Path $OutputDir 'signed-next.apk'
& (Join-Path $buildTools 'aapt2.exe') link -I $platform --manifest (Join-Path $PSScriptRoot 'AndroidManifest.xml') --min-sdk-version 26 --target-sdk-version 35 -o $unsigned
if($LASTEXITCODE -ne 0){throw 'Android packaging failed'}
& $jar uf $unsigned -C $dex classes.dex
if($LASTEXITCODE -ne 0){throw 'Adding DEX failed'}
& (Join-Path $buildTools 'zipalign.exe') -p -f 4 $unsigned $aligned
if($LASTEXITCODE -ne 0){throw 'APK alignment failed'}
$keystore=Join-Path $OutputDir 'astrocam-debug.p12'
if(-not(Test-Path -LiteralPath $keystore)){
 & $keytool -genkeypair -keystore $keystore -storetype PKCS12 -storepass android -keypass android -alias astrocam-debug -keyalg RSA -keysize 2048 -validity 10000 -dname 'CN=From Here to Stars Debug, O=From Here to Stars, C=DK'
 if($LASTEXITCODE -ne 0){throw 'Debug key creation failed'}
}
& $java -jar (Join-Path $buildTools 'lib\apksigner.jar') sign --ks $keystore --ks-key-alias astrocam-debug --ks-pass pass:android --key-pass pass:android --out $signed $aligned
if($LASTEXITCODE -ne 0){throw 'APK signing failed'}
& $java -jar (Join-Path $buildTools 'lib\apksigner.jar') verify --verbose $signed
if($LASTEXITCODE -ne 0){throw 'APK signature verification failed'}
Move-Item -LiteralPath $signed -Destination $apk -Force
$hash=(Get-FileHash -LiteralPath $apk -Algorithm SHA256).Hash.ToLowerInvariant()
($hash+'  FromHereToStars.apk')|Set-Content -LiteralPath ($apk+'.sha256') -Encoding ascii
Write-Output ('Built: '+$apk)
