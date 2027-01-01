# Creates a Windows scheduled task that runs the news bot every 30 minutes
# (at :00 and :30). Run it yourself in PowerShell:  .\install_task.ps1
# Remove it again with:  schtasks /Delete /TN "FootballArcNewsBot" /F
$cmd = Join-Path $PSScriptRoot 'run.cmd'
schtasks /Create /TN "FootballArcNewsBot" /SC MINUTE /MO 30 /ST 00:00 /TR "`"$cmd`"" /F
Write-Host "Scheduled. Check it with: schtasks /Query /TN FootballArcNewsBot"
