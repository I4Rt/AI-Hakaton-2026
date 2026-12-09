[CmdletBinding()]
param(
    [string]$IdentityFile = 'C:\Users\Alexander\.ssh\hserv'
)

$ErrorActionPreference = 'Stop'
$backendPath = Split-Path -Parent $PSScriptRoot
$server = 'root@mine.cringes.ru'
$sshOptions = @('-i', $IdentityFile, '-o', 'IdentitiesOnly=yes', '-o', 'BatchMode=yes',
    '-o', 'ConnectTimeout=15', '-o', 'StrictHostKeyChecking=yes')
$archive = Join-Path ([System.IO.Path]::GetTempPath()) ("ai-hakaton-" + [guid]::NewGuid() + ".tar.gz")
$staging = $null

try {
    & tar.exe -czf $archive --exclude=__pycache__ -C $backendPath main.py requirements.txt src tests deploy
    if ($LASTEXITCODE -ne 0) { throw 'Could not archive backend.' }

    $staging = & ssh.exe @sshOptions -p 6649 $server 'mktemp -d /tmp/ai-hakaton-backend.XXXXXXXX'
    if ($LASTEXITCODE -ne 0 -or $staging -cnotmatch '^/tmp/ai-hakaton-backend\.[a-zA-Z0-9]{8}$') {
        throw 'Could not create deployment staging directory.'
    }

    & scp.exe @sshOptions -P 6649 $archive "${server}:${staging}/backend.tar.gz"
    if ($LASTEXITCODE -ne 0) { throw 'Could not upload backend.' }

    $deployCommand = "cd '$staging' && tar -xzf backend.tar.gz && sed -i 's/\r$//' deploy/deploy.sh && bash deploy/deploy.sh"
    & ssh.exe @sshOptions -p 6649 $server $deployCommand
    if ($LASTEXITCODE -ne 0) { throw 'Server deployment failed.' }
}
finally {
    if ($staging -cmatch '^/tmp/ai-hakaton-backend\.[a-zA-Z0-9]{8}$') {
        & ssh.exe @sshOptions -p 6649 $server "rm -rf -- '$staging'"
        if ($LASTEXITCODE -ne 0) { Write-Warning "Could not remove staging directory $staging." }
    }
    if (Test-Path -LiteralPath $archive) {
        Remove-Item -LiteralPath $archive
    }
}
