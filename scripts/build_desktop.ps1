[CmdletBinding()]
param(
    [switch]$InstallShortcut
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$root = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$source = Join-Path $PSScriptRoot 'LexBriefDesktop.cs'
$executable = Join-Path $root 'LexBrief.exe'
$compiler = 'C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe'

if (-not (Test-Path -LiteralPath $compiler -PathType Leaf)) {
    throw "The .NET Framework C# compiler is missing: $compiler"
}
if (-not (Test-Path -LiteralPath $source -PathType Leaf)) {
    throw "The desktop launcher source is missing: $source"
}

function Install-DesktopShortcut {
    param(
        [Parameter(Mandatory = $true)][string]$Target,
        [Parameter(Mandatory = $true)][string]$WorkingDirectory
    )

    $desktop = [Environment]::GetFolderPath('Desktop')
    if ([string]::IsNullOrWhiteSpace($desktop) -or
        -not (Test-Path -LiteralPath $desktop -PathType Container)) {
        throw 'The current user desktop folder is unavailable. No shortcut was installed.'
    }

    $shortcutPath = Join-Path $desktop 'LexBrief.lnk'
    $shell = $null
    $shortcut = $null
    try {
        $exists = Test-Path -LiteralPath $shortcutPath
        if ($exists -and -not (Test-Path -LiteralPath $shortcutPath -PathType Leaf)) {
            throw "An unrelated item already exists at $shortcutPath. It was not changed."
        }
        $shell = New-Object -ComObject WScript.Shell
        $shortcut = $shell.CreateShortcut($shortcutPath)
        if ($exists) {
            $existingTarget = [string]$shortcut.TargetPath
            if ([string]::IsNullOrWhiteSpace($existingTarget)) {
                throw "The existing shortcut has no verifiable target: $shortcutPath. It was not changed."
            }
            $expandedTarget = [Environment]::ExpandEnvironmentVariables($existingTarget)
            if (-not [System.IO.Path]::IsPathRooted($expandedTarget)) {
                throw "The existing shortcut has an unverifiable relative target: $shortcutPath. It was not changed."
            }
            $normalizedTarget = [System.IO.Path]::GetFullPath($expandedTarget)
            $expectedTarget = [System.IO.Path]::GetFullPath($Target)
            if (-not [string]::Equals($normalizedTarget, $expectedTarget, [StringComparison]::OrdinalIgnoreCase) -or
                -not [string]::IsNullOrWhiteSpace([string]$shortcut.Arguments)) {
                throw "An unrelated LexBrief.lnk already exists at $shortcutPath. Rename it manually; it was not changed."
            }
        }

        $shortcut.TargetPath = $Target
        $shortcut.Arguments = ''
        $shortcut.WorkingDirectory = $WorkingDirectory
        $shortcut.Description = 'Open the LexBrief local dashboard launcher'
        $shortcut.IconLocation = "$Target,0"
        $shortcut.WindowStyle = 1
        $shortcut.Save()
        Write-Host "Desktop shortcut installed: $shortcutPath"
    }
    finally {
        if ($null -ne $shortcut) {
            [void][System.Runtime.InteropServices.Marshal]::FinalReleaseComObject($shortcut)
        }
        if ($null -ne $shell) {
            [void][System.Runtime.InteropServices.Marshal]::FinalReleaseComObject($shell)
        }
    }
}

# Compile only with the installed framework and standard assemblies. No elevation,
# downloads, execution-policy changes, package restore, or external build tools.
$compilerArguments = @(
    '/nologo',
    '/target:winexe',
    '/langversion:5',
    '/platform:anycpu',
    '/optimize+',
    '/reference:System.dll',
    '/reference:System.Core.dll',
    '/reference:System.Drawing.dll',
    '/reference:System.Windows.Forms.dll',
    "/out:$executable",
    $source
)
& $compiler @compilerArguments
if ($LASTEXITCODE -ne 0) {
    throw "Desktop compilation failed (exit $LASTEXITCODE). If LexBrief is open, use its Quit command and wait for safe shutdown before rebuilding."
}

# The GUI-subsystem executable needs an explicit wait to collect its exit code.
# --diagnose checks file existence only: no UI, helper, server, or credential reads.
$diagnosis = Start-Process -FilePath $executable -ArgumentList '--diagnose' `
    -WorkingDirectory $root -Wait -PassThru
try {
    if ($diagnosis.ExitCode -ne 0) {
        throw "The launcher was built, but installation validation failed. Ensure $root\.venv\Scripts\python.exe and $root\scripts\desktop_app.py exist. No shortcut was installed."
    }
}
finally {
    $diagnosis.Dispose()
}

Write-Host "Built and validated: $executable"
if ($InstallShortcut) {
    Install-DesktopShortcut -Target $executable -WorkingDirectory $root
}
