Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$v = $s.GetInstalledVoices() | % { $_.VoiceInfo.Name }
Write-Output ($v -join '; ')
$pick = $v | ? { $_ -match 'Aria' } | select -First 1
if (-not $pick) { $pick = $v | ? { $_ -match 'Zira' } | select -First 1 }
if ($pick) { $s.SelectVoice($pick) }
$s.Rate = -1
$segs = Get-Content -Raw -Encoding UTF8 segs.json | ConvertFrom-Json
foreach ($g in $segs) { $s.SetOutputToWaveFile("vo_$($g[0]).wav"); $s.Speak($g[1]) }
$s.SetOutputToNull()
