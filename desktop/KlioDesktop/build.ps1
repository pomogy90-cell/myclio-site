$ErrorActionPreference='Stop'
$root=(Resolve-Path "$PSScriptRoot/../..").Path
Set-Location $root
$out=Join-Path $root 'desktop-dist'
if(Test-Path $out){Remove-Item $out -Recurse -Force}
New-Item -ItemType Directory -Path $out | Out-Null
dotnet publish desktop/KlioDesktop/KlioDesktop.csproj -c Release -r win-x64 --self-contained true -o $out
if($LASTEXITCODE -ne 0){throw 'dotnet publish failed'}
$phpExe=(& php -r 'echo PHP_BINARY;').Trim()
$phpRoot=Split-Path $phpExe -Parent
if(!(Test-Path "$phpRoot/ext/php_mbstring.dll") -or !(Test-Path "$phpRoot/ext/php_pdo_sqlite.dll")){throw 'Windows PHP extensions missing'}
New-Item -ItemType Directory -Path "$out/php" | Out-Null
Get-ChildItem $phpRoot -File | Where-Object {$_.Extension -in '.exe','.dll','.txt' -or $_.Name -match '^LICENSE|^NEWS'} | Copy-Item -Destination "$out/php"
Copy-Item "$phpRoot/ext" "$out/php/ext" -Recurse
$phpCheck=& "$out/php/php.exe" -n -d "extension_dir=$out/php/ext" -d extension=mbstring -d extension=pdo_sqlite -r 'echo (extension_loaded("mbstring") && extension_loaded("pdo_sqlite")) ? "OK" : "FAIL";'
if($phpCheck -ne 'OK'){throw "Packaged PHP runtime: $phpCheck"}
New-Item -ItemType Directory -Path "$out/site","$out/local" | Out-Null
foreach($name in @('admin','api','manage','comms','app','img','account','employee')){
    if(Test-Path "$root/$name"){Copy-Item "$root/$name" "$out/site/$name" -Recurse}
}
foreach($name in @('index.html','booking-catalog.js','favicon.ico','favicon-32.png','apple-touch-icon.png')){
    if(Test-Path "$root/$name"){Copy-Item "$root/$name" "$out/site/$name"}
}
# Never package hosting state, private account data or customer content.
foreach($p in @("$out/site/api/data","$out/site/api/content.json","$out/site/api/rating.json")){
    if(Test-Path $p){throw "Unexpected state in checkout: $p"}
}
Copy-Item desktop/KlioDesktop/router.php,desktop/KlioDesktop/seed.php "$out/local"
Copy-Item desktop/KlioDesktop/README.txt "$out/README.txt"
$sha=(& git rev-parse HEAD).Trim()
Set-Content "$out/source-revision.txt" $sha -Encoding ascii
$proof=Join-Path $root 'desktop-smoke.txt'
$process=Start-Process -FilePath "$out/KlioDesktop.exe" -ArgumentList @('--self-test',('"' + $proof + '"')) -PassThru -Wait
if($process.ExitCode -ne 0){if(Test-Path $proof){Get-Content $proof};throw 'Windows smoke test failed'}
Get-Content $proof
if(!(Get-Content $proof -Raw).StartsWith('PASS')){throw 'Missing smoke proof'}
# Artifact contains a complete portable directory; an installer is built from same files.
Compress-Archive -Path "$out/*" -DestinationPath "$root/KlioDesktop-5.3-win-x64.zip" -CompressionLevel Optimal
$iscc=Join-Path "${env:ProgramFiles(x86)}" 'Inno Setup 6/ISCC.exe'
if(!(Test-Path $iscc)){$iscc=(Get-Command ISCC.exe -ErrorAction Stop).Source}
& $iscc "/DPackageDir=$out" "/DOutputDir=$root" "$root/desktop/KlioDesktop/setup.iss"
if($LASTEXITCODE -ne 0){throw 'Installer build failed'}
Get-FileHash "$root/KlioDesktop-5.3-win-x64.zip","$root/KlioDesktop-5.3-Setup.exe" -Algorithm SHA256 | Format-Table -AutoSize
