# What can ffrec use on this PC? Lists its cameras, microphones, screens and graphics cards, and tries each of them for a few seconds.
# Writes ffrec_check.txt beside this file. No picture and no sound is kept, and nothing is sent anywhere.
# The camera light goes on for a moment. Close other programs that use the camera.
#   -Ffmpeg PATH   use this ffmpeg.exe, instead of the one that is downloaded into the folder "ffmpeg" (109 MB, only the first time)
# (Plain ASCII, and only what PowerShell 5.1 knows: that is the one in Windows.)
param([string]$Ffmpeg = "", [string]$Out = "")

$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $Out) { $Out = Join-Path $Here "ffrec_check.txt" }
$Url = "https://github.com/GyanD/codexffmpeg/releases/download/9.0.2/ffmpeg-9.0.2-essentials_build.zip"
$Sum = "60f467265b1e312373dbcd92200c2618a74850f98d3d078e94296bb3fa2047ba"
$Lines = New-Object System.Collections.Generic.List[string]
$Verdicts = New-Object System.Collections.Generic.List[string]

function Clean([string]$text) {
    foreach ($name in @($env:USERNAME, $env:COMPUTERNAME, $(if ($env:USERPROFILE) { Split-Path -Leaf $env:USERPROFILE }))) {          # nobody needs to know these
        if ($name -and $name.Length -gt 2) { $text = $text -replace [regex]::Escape($name), "***" }
    }
    return $text
}

function Say([string]$text) { $Lines.Add((Clean $text)) }

function Head([string]$text) {
    Write-Host $text
    Say ""
    Say "=== $text"
}

function Verdict([string]$name, [bool]$good, [string]$more = "") {
    $line = "{0,-6} {1}  {2}" -f $(if ($good) { "OK" } else { "FAILED" }), $name, $more
    Write-Host "   $line"
    $Verdicts.Add((Clean $line))
    Say "--> $line"
}

# One argument of a command line, the way Windows programs read it.
function Quote([string]$a) {
    if ($a -ne "" -and $a -notmatch '[\s"]') { return $a }
    return '"' + (($a -replace '(\\*)"', '$1$1\"') -replace '(\\+)$', '$1$1') + '"'
}

function Launch([string[]]$arguments) {
    $i = New-Object System.Diagnostics.ProcessStartInfo
    $i.FileName = $script:Ffmpeg
    $i.Arguments = (@($arguments | ForEach-Object { Quote $_ }) -join " ")
    $i.UseShellExecute = $false
    $i.CreateNoWindow = $true
    $i.RedirectStandardInput = $true
    $i.RedirectStandardError = $true
    $i.RedirectStandardOutput = $true
    $i.StandardErrorEncoding = [System.Text.Encoding]::UTF8
    $i.StandardOutputEncoding = [System.Text.Encoding]::UTF8
    $p = [System.Diagnostics.Process]::Start($i)
    return @{ P = $p; Err = $p.StandardError.ReadToEndAsync(); Out = $p.StandardOutput.ReadToEndAsync(); T = [System.Diagnostics.Stopwatch]::StartNew() }
}

function Finish($r, [int]$seconds = 25) {
    $late = -not $r.P.WaitForExit($seconds * 1000)
    if ($late) { try { $r.P.Kill() } catch { } }
    $r.P.WaitForExit()
    $text = $r.Err.Result + $r.Out.Result
    if ($late) { $text += "`n(it did not end by itself after $seconds s and was stopped)" }
    return @{ Code = $(if ($late) { -999 } else { $r.P.ExitCode }); Text = $text; Seconds = [math]::Round($r.T.Elapsed.TotalSeconds, 2) }
}

# Runs ffmpeg and writes down the command and the last $keep lines of what it said.
function Run([string[]]$arguments, [int]$keep = 40, [int]$seconds = 25) {
    Say ("> ffmpeg " + (@($arguments | ForEach-Object { Quote $_ }) -join " "))
    $r = Finish (Launch $arguments) $seconds
    $all = @($r.Text -split "[\r\n]+" | Where-Object { $_.Trim() -and $_ -notmatch "^\s*(configuration:|lib(av|sw|post)|built with|ffmpeg version)" })
    if ($all.Count -gt $keep) { Say "   (...)"; $all = $all[($all.Count - $keep)..($all.Count - 1)] }
    foreach ($l in $all) { Say "   $l" }
    Say "   exit code $($r.Code), $($r.Seconds) s"
    return $r
}

function Frames([string]$text) {
    $m = [regex]::Matches($text, "frame=\s*(\d+)")
    if ($m.Count) { return [int]$m[$m.Count - 1].Groups[1].Value } else { return 0 }
}

function Attempt([string]$name, [scriptblock]$work) {
    try { & $work } catch { Verdict $name $false "(this script: $($_.Exception.Message))" }
}

try {
    # ---- ffmpeg
    if (-not $Ffmpeg) {
        $folder = Join-Path $Here "ffmpeg"
        $Ffmpeg = Join-Path $folder "ffmpeg.exe"
        if (-not (Test-Path -LiteralPath $Ffmpeg)) {
            Write-Host "Downloading ffmpeg (109 MB)..."
            [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
            $ProgressPreference = "SilentlyContinue"                    # (the progress bar of PowerShell 5.1 makes it many times slower)
            New-Item -ItemType Directory -Force $folder | Out-Null
            $zip = Join-Path $folder "download.zip"
            Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $zip
            if ((Get-FileHash -Algorithm SHA256 -LiteralPath $zip).Hash -ne $Sum) { Remove-Item -LiteralPath $zip; throw "The download of ffmpeg is damaged. Try again." }
            Add-Type -AssemblyName System.IO.Compression.FileSystem
            $z = [System.IO.Compression.ZipFile]::OpenRead($zip)
            try {
                $e = $z.Entries | Where-Object { $_.FullName -like "*/bin/ffmpeg.exe" } | Select-Object -First 1
                [System.IO.Compression.ZipFileExtensions]::ExtractToFile($e, $Ffmpeg, $true)
            } finally { $z.Dispose() }
            Remove-Item -LiteralPath $zip
        }
    }
    Say "ffrec: what this PC can record with. $(Get-Date -Format 'yyyy-MM-dd HH:mm')"

    # ---- the PC
    Head "The PC"
    Attempt "PC" {
        $os = Get-CimInstance Win32_OperatingSystem
        Say "$($os.Caption) $($os.Version), $([math]::Round($os.TotalVisibleMemorySize / 1MB, 1)) GB of memory, PowerShell $($PSVersionTable.PSVersion)"
        Say "Code pages: $([Console]::OutputEncoding.WebName), $([System.Text.Encoding]::Default.WebName)"
        foreach ($c in @(Get-CimInstance Win32_Processor)) { Say "Processor: $($c.Name.Trim()), $($c.NumberOfCores) cores, $($c.NumberOfLogicalProcessors) threads" }
        foreach ($g in @(Get-CimInstance Win32_VideoController)) {
            Say "Graphics: $($g.Name), driver $($g.DriverVersion), $($g.CurrentHorizontalResolution)x$($g.CurrentVerticalResolution) at $($g.CurrentRefreshRate) Hz"
        }
    }
    Attempt "Screens" {
        Add-Type -AssemblyName System.Windows.Forms
        Say "Used from another computer (remote session): $([System.Windows.Forms.SystemInformation]::TerminalServerSession)"
        foreach ($s in [System.Windows.Forms.Screen]::AllScreens) { Say "Screen: $($s.DeviceName) $($s.Bounds) main: $($s.Primary)" }
        $k = Get-ItemProperty "HKCU:\Control Panel\Desktop\WindowMetrics" -ErrorAction SilentlyContinue
        if ($k) { Say "Scale: $($k.AppliedDPI) dots per inch (96 is 100%)" }
    }
    $v = Finish (Launch @("-version"))
    Say (@($v.Text -split "[\r\n]+")[0])

    # ---- what ffmpeg can find
    Head "Cameras and microphones"
    $r = Run @("-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy") 80
    $cams = @(); $mics = @(); $last = $null
    foreach ($l in ($r.Text -split "[\r\n]+")) {
        if ($l -match '"(.+)"\s+\((video|audio|none|audio, video|video, audio)\)') {
            $last = @{ Name = $Matches[1]; Id = $Matches[1] }
            if ($Matches[2] -like "*video*") { $cams += $last } elseif ($Matches[2] -like "*audio*") { $mics += $last }
        } elseif ($last -and $l -match 'Alternative name "(.+)"') { $last.Id = $Matches[1] }
    }
    Verdict "The list" ($cams.Count + $mics.Count -gt 0) "$($cams.Count) cameras, $($mics.Count) microphones"
    foreach ($c in $cams) { Attempt $c.Name { [void](Run @("-hide_banner", "-list_options", "true", "-f", "dshow", "-i", "video=$($c.Id)") 150) } }
    foreach ($m in $mics) { Attempt $m.Name { [void](Run @("-hide_banner", "-list_options", "true", "-f", "dshow", "-i", "audio=$($m.Id)") 12) } }

    # ---- recording with them
    foreach ($c in $cams) {
        Head "Camera: $($c.Name)"
        foreach ($how in @(@(), @("-vcodec", "mjpeg", "-video_size", "1280x720", "-framerate", "30"))) {
            $label = "Camera $($c.Name), " + $(if ($how.Count) { "MJPEG 1280x720 at 30" } else { "as it comes" })
            Attempt $label {
                $r = Run (@("-hide_banner", "-f", "dshow", "-rtbufsize", "200M") + $how + @("-i", "video=$($c.Id)", "-t", "4", "-f", "null", "-"))
                $n = Frames $r.Text
                Verdict $label ($r.Code -eq 0 -and $n -gt 10) "$n pictures in 4 s, $($r.Seconds) s in all"
            }
        }
    }
    foreach ($m in $mics) {
        Head "Microphone: $($m.Name)"
        Attempt $m.Name {
            $r = Run @("-hide_banner", "-f", "dshow", "-audio_buffer_size", "50", "-i", "audio=$($m.Id)", "-t", "3", "-af", "volumedetect", "-f", "null", "-") 25
            $loud = [regex]::Match($r.Text, "max_volume: (\S+ dB)").Groups[1].Value
            Verdict "Microphone $($m.Name)" ($r.Code -eq 0 -and $loud) "loudest: $loud"
        }
    }
    if ($cams.Count -and $mics.Count) {
        Head "Camera and microphone together: the times that they give"
        Attempt "Together" {
            $r = Run @("-hide_banner", "-copyts", "-f", "dshow", "-rtbufsize", "200M", "-i", "video=$($cams[0].Id)", "-f", "dshow", "-audio_buffer_size", "50", "-i", "audio=$($mics[0].Id)",
                       "-map", "0:v", "-map", "1:a", "-vf", "showinfo=checksum=0", "-af", "ashowinfo", "-t", "2", "-f", "null", "-") 6
            $times = @($r.Text -split "[\r\n]+" | Where-Object { $_ -match "start: |pts_time:" })
            foreach ($l in @($times | Select-Object -First 16)) { Say "   $($l.Substring(0, [math]::Min(170, $l.Length)))" }
            Verdict "Camera and microphone together" ($r.Code -eq 0)
        }
    }

    # ---- the screen
    Head "Screens"
    foreach ($n in 0, 1) {
        Attempt "ddagrab $n" {
            $r = Run @("-hide_banner", "-f", "lavfi", "-i", "ddagrab=output_idx=${n}:framerate=30", "-vf", "hwdownload,format=bgra", "-t", "3", "-f", "null", "-") 15
            Verdict "ddagrab, screen $($n + 1)" ($r.Code -eq 0 -and (Frames $r.Text) -gt 60) "$(Frames $r.Text) pictures in 3 s, $($r.Seconds) s in all"
        }
    }
    foreach ($t in @(@("gfxcapture", @("-f", "lavfi", "-i", "gfxcapture=monitor_idx=0:max_framerate=30", "-vf", "hwdownload,format=bgra")),
                     @("gdigrab", @("-f", "gdigrab", "-framerate", "30", "-i", "desktop")))) {
        Attempt $t[0] {
            $r = Run (@("-hide_banner") + $t[1] + @("-t", "3", "-f", "null", "-")) 15
            Verdict $t[0] ($r.Code -eq 0 -and (Frames $r.Text) -gt 30) "$(Frames $r.Text) pictures in 3 s, $($r.Seconds) s in all"
        }
    }

    # ---- the encoders
    Head "Encoders"
    $temp = Join-Path ([System.IO.Path]::GetTempPath()) "ffrec_check.mp4"
    foreach ($enc in "libx264", "h264_amf", "h264_qsv", "h264_nvenc", "h264_mf", "hevc_amf", "hevc_qsv", "hevc_nvenc", "hevc_mf", "av1_amf", "av1_qsv", "av1_nvenc") {
        Attempt $enc {
            $pix = $(if ($enc -eq "libx264") { "yuv420p" } else { "nv12" })
            $more = $(if ($enc -like "*_mf") { @("-hw_encoding", "1") } else { @() })
            $r = Run (@("-hide_banner", "-y", "-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=30:d=4", "-pix_fmt", $pix, "-c:v", $enc) + $more + @("-b:v", "6M", $temp)) 10 40
            Verdict $enc ($r.Code -eq 0 -and (Frames $r.Text) -eq 120) "$(Frames $r.Text) of 120 pictures, $($r.Seconds) s"
        }
    }

    # ---- a PC can have two graphics cards: the first one is what ffmpeg takes when it is not told
    Head "Each graphics card"
    foreach ($n in 0, 1) {
        $card = @("-hide_banner", "-init_hw_device", "d3d11va=d:$n")
        $test = @("-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=2")
        Attempt "Card $n" {
            $r = Run (@("-v", "verbose") + $card + @("-f", "lavfi", "-i", "color=d=0.1", "-f", "null", "-")) 25
            Verdict "Card $($n + 1) can be used" ($r.Code -eq 0)
        }
        Attempt "Card $n, ddagrab" {
            $r = Run ($card + @("-filter_hw_device", "d", "-filter_complex", "ddagrab=output_idx=0:framerate=30,hwdownload,format=bgra", "-t", "3", "-f", "null", "-")) 12
            Verdict "Card $($n + 1), ddagrab" ($r.Code -eq 0 -and (Frames $r.Text) -gt 60) "$(Frames $r.Text) pictures in 3 s"
        }
        Attempt "Card $n, h264_amf" {
            $r = Run ($card + @("-filter_hw_device", "d") + $test + @("-vf", "format=nv12,hwupload", "-c:v", "h264_amf", "-f", "null", "-")) 12
            Verdict "Card $($n + 1), h264_amf" ($r.Code -eq 0 -and (Frames $r.Text) -eq 60) "$(Frames $r.Text) of 60 pictures"
        }
        Attempt "Card $n, h264_qsv" {
            $r = Run ($card + @("-init_hw_device", "qsv=q@d") + $test + @("-pix_fmt", "nv12", "-c:v", "h264_qsv", "-f", "null", "-")) 12
            Verdict "Card $($n + 1), h264_qsv" ($r.Code -eq 0 -and (Frames $r.Text) -eq 60) "$(Frames $r.Text) of 60 pictures"
        }
    }

    # ---- what the program needs
    Head "Stopping with the key q"
    Attempt "Stop" {
        $r = Launch @("-hide_banner", "-y", "-re", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30", "-c:v", "libx264", "-preset", "ultrafast", $temp)
        Start-Sleep -Seconds 3
        $r.P.StandardInput.Write("q"); $r.P.StandardInput.Flush()
        $end = Finish $r 10
        $again = Finish (Launch @("-hide_banner", "-i", $temp, "-f", "null", "-"))
        Verdict "q ends a recording, and the file is good" ($end.Code -eq 0 -and $again.Code -eq 0 -and (Frames $again.Text) -gt 30) "$(Frames $again.Text) pictures"
    }
    Head "Pictures from one ffmpeg to another through a local socket"
    Attempt "Socket" {
        $free = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Loopback, 0)
        $free.Start(); $port = $free.LocalEndpoint.Port; $free.Stop()
        $raw = @("-f", "rawvideo", "-pix_fmt", "yuv420p", "-video_size", "1920x1080", "-framerate", "30")
        $a = Launch (@("-hide_banner") + $raw + @("-i", "tcp://127.0.0.1:${port}?listen=1", "-f", "null", "-"))
        Start-Sleep -Milliseconds 1500
        $b = Launch @("-hide_banner", "-f", "lavfi", "-i", "color=s=1920x1080:r=30:d=10,format=yuv420p", "-f", "rawvideo", "tcp://127.0.0.1:${port}")
        $sent = Finish $b 40; $got = Finish $a 10
        $n = Frames $got.Text
        if ($n -ne 300) { Say $sent.Text; Say $got.Text }
        Verdict "Socket, 1080p" ($n -eq 300) "$n of 300 pictures, $([math]::Round($n / [math]::Max(0.1, $sent.Seconds))) per second"
    }
    if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp }
} catch {
    Write-Host "It stopped: $($_.Exception.Message)" -ForegroundColor Red
    Say "It stopped: $($_.Exception.Message) $($_.InvocationInfo.PositionMessage)"
} finally {
    $text = (@("SUMMARY") + $Verdicts + @("") + $Lines) -join "`r`n"
    [System.IO.File]::WriteAllText($Out, $text, (New-Object System.Text.UTF8Encoding($true)))
    Write-Host ""
    Write-Host "Done. The result is in $Out"
}
