[CmdletBinding()]
param(
    [string]$Python = 'python',
    [string]$InnoCompiler,
    [switch]$PortableOnly,
    [string]$Tag = ''
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Assert-OrdinaryTree([string]$Path) {
    $node = Get-Item -LiteralPath $Path -Force
    if ($node.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Redirected path $Path" }
    if ($node.PSIsContainer) {
        foreach ($child in Get-ChildItem -LiteralPath $Path -Recurse -Force) {
            if ($child.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Unexpected directory link in the bundle.' }
        }
    }
}

function Get-StageDirectory([string]$Parent, [string]$Name) {
    $target = Join-Path $Parent $Name
    if (-not (Test-Path -LiteralPath $target)) {
        New-Item -ItemType Directory -Path $target | Out-Null
    }
    $node = Get-Item -LiteralPath $target -Force
    if (-not $node.PSIsContainer -or ($node.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Unsafe build directory $target"
    }
    return $node.FullName
}

$repo = (Get-Item -LiteralPath (Split-Path -Parent $PSScriptRoot)).FullName
Push-Location -LiteralPath $repo
try {
    $version = & $Python -I -B -c "import tomllib, sys, platform; assert sys.platform=='win32' and platform.machine().upper() in ('AMD64','X86_64') and sys.maxsize>2**32; print(tomllib.load(open('pyproject.toml','rb'))['project']['version'])"
    if ($LASTEXITCODE -or $version -cnotmatch '^\d+\.\d+\.\d+$') { throw 'Expected x64 Windows Python 3.11+ and a numeric project version.' }
    if ($Tag -and $Tag -cne "v$version") { throw 'Release tag and project version differ.' }
    if (-not $PortableOnly) {
        if (-not $InnoCompiler) {
            $InnoCompiler = (Get-Command ISCC.exe -CommandType Application -ErrorAction Stop).Source
        }
        if (-not (Test-Path -LiteralPath $InnoCompiler -PathType Leaf)) { throw 'Inno Setup compiler unavailable.' }
    }

    $dist = Get-StageDirectory $repo 'dist'
    $work = Get-StageDirectory $repo '.build'
    $stage = Get-StageDirectory $work ([guid]::NewGuid().ToString('N'))
    $bundle = Join-Path $stage 'AgentHandoff'
    $entry = Join-Path $bundle 'AgentHandoff.exe'
    $installer = Join-Path $dist "AgentHandoff-$version-setup-x64.exe"
    $zip = Join-Path $dist "AgentHandoff-$version-windows-x64.zip"
    $checks = Join-Path $dist 'SHA256SUMS'
    $licenses = @(Get-ChildItem -LiteralPath 'docs/licenses' -File -Filter '*.txt')
    foreach ($required in @('LICENSE', 'docs/THIRD_PARTY.md', 'docs/licenses/GPL-3.0-only.txt',
                            'docs/licenses/LGPL-3.0-only.txt', 'assets/app.ico', 'tools/launcher.py')) {
        Assert-OrdinaryTree $required
    }
    foreach ($file in @($installer, $zip, $checks)) {
        if (Test-Path -LiteralPath $file) { Assert-OrdinaryTree $file }
    }
    $argsPy = @(
        '-I', '-B', '-m', 'PyInstaller', '--onedir', '--windowed', '--noupx',
        '--name', 'AgentHandoff', '--paths', (Join-Path $repo 'src'), '--icon', (Join-Path $repo 'assets/app.ico'),
        '--workpath', (Join-Path $stage 'work'), '--distpath', $stage, '--specpath', $stage,
        '--add-data', ((Join-Path $repo 'assets/app.ico') + ':assets'),
        '--exclude-module', 'tkinter', '--exclude-module', 'pytest'
    )
    foreach ($locale in @('en', 'ja', 'zh')) {
        $json = Join-Path $repo "src/agenthandoff/locales/$locale.json"
        Assert-OrdinaryTree $json
        $argsPy += @('--add-data', ($json + ':agenthandoff/locales'))
    }
    & $Python @argsPy (Join-Path $repo 'tools/launcher.py')
    if ($LASTEXITCODE -or -not (Test-Path -LiteralPath $entry)) { throw 'Freezing failed.' }

    Copy-Item -LiteralPath 'LICENSE', 'docs/THIRD_PARTY.md' -Destination $bundle
    $notices = Get-StageDirectory $bundle 'licenses'
    foreach ($license in $licenses) {
        Assert-OrdinaryTree $license.FullName
        Copy-Item -LiteralPath $license.FullName -Destination $notices
    }
    Assert-OrdinaryTree $bundle
    foreach ($file in Get-ChildItem -LiteralPath $bundle -File -Recurse -Force) {
        if ($file.Name -match '(?i)^(auth\.json|\.env.*)$|\.(sqlite.*|db|jsonl.*|log|pem|key|pfx|lnk)$') {
            throw 'Unexpected private or runtime file in package.'
        }
    }
    $process = Start-Process -FilePath $entry -ArgumentList '--smoke-test' -PassThru -WindowStyle Hidden
    if (-not $process.WaitForExit(60000)) {
        $process.Kill()
        throw 'Frozen smoke test timed out.'
    }
    if ($process.ExitCode -ne 0) { throw 'Frozen smoke test failed.' }

    # Archive only the fresh application folder. The checkout and user state stay out.
    & $Python -I -B -c "import shutil,sys;shutil.make_archive(sys.argv[1][:-4],'zip',sys.argv[2],'AgentHandoff')" $zip $stage
    if ($LASTEXITCODE) { throw 'Failed to create the portable ZIP.' }
    $assets = @($zip)
    if (-not $PortableOnly) {
        & $InnoCompiler "/DAppVersion=$version" "/DBundleDir=$bundle" "/O$dist" 'tools/setup.iss'
        if ($LASTEXITCODE -or -not (Test-Path -LiteralPath $installer)) { throw 'Installer build failed.' }
        $assets += $installer
    }
    $lines = foreach ($asset in $assets) {
        (Get-FileHash -LiteralPath $asset -Algorithm SHA256).Hash.ToLowerInvariant() + '  ' + (Split-Path -Leaf $asset)
    }
    Set-Content -LiteralPath $checks -Value $lines -Encoding ascii

    # Retain a previous local build without including stale files in this release.
    $installed = Join-Path $dist 'AgentHandoff'
    if (Test-Path -LiteralPath $installed) {
        Assert-OrdinaryTree $installed
        if (-not (Test-Path -LiteralPath (Join-Path $installed 'AgentHandoff.exe') -PathType Leaf)) {
            throw 'The existing dist/AgentHandoff folder is not an application build.'
        }
        $previousBuild = Join-Path $stage 'previous'
        Move-Item -LiteralPath $installed -Destination $previousBuild
    }
    Move-Item -LiteralPath $bundle -Destination $installed
    Write-Output $lines
} finally {
    Pop-Location
}
