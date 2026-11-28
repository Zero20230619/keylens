# Windows.Media.Ocr bridge for KeyLens.
# Usage: powershell.exe -NoProfile -ExecutionPolicy Bypass -File windows_ocr.ps1 -ImagePath file.png -Language zh-Hans -OutputPath result.json
# Output JSON: {"ok":true,"text":"...","lines":[{"text":"...","words":[...]}],"language":"zh-Hans-CN"}
# This script intentionally has no third-party dependencies; it uses the offline
# Windows OCR engine that ships with Windows 10/11 language packs.
param(
    [string]$ImagePath = "",
    [string]$Language = "zh-Hans",
    [string]$OutputPath = "",
    [switch]$ListLanguages
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

Add-Type -AssemblyName System.Runtime.WindowsRuntime
Add-Type -AssemblyName System.Drawing

# Force WinRT type activation (PowerShell 5.1).
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Foundation, ContentType = WindowsRuntime]

function Write-JsonResult($payload) {
    $json = $payload | ConvertTo-Json -Depth 8 -Compress
    if ($OutputPath -ne "") {
        [System.IO.File]::WriteAllText($OutputPath, $json, (New-Object System.Text.UTF8Encoding($false)))
    } else {
        [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
        Write-Output $json
    }
}

if ($ListLanguages) {
    $tags = @([Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | ForEach-Object { $_.LanguageTag })
    Write-JsonResult ([ordered]@{ ok = $true; languages = $tags; engine = "Windows.Media.Ocr" })
    exit 0
}

if ($ImagePath -eq "") {
    Write-JsonResult ([ordered]@{ ok = $false; error = "ImagePath is required unless -ListLanguages is used" })
    exit 2
}

# Generic WinRT IAsyncOperation<T> -> Task<T> bridge.
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and
    $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await-WinRt($operation, [Type]$resultType) {
    $task = $asTaskGeneric.MakeGenericMethod($resultType).Invoke($null, @($operation))
    $task.Wait(-1) | Out-Null
    return $task.Result
}

try {
    $fullPath = (Resolve-Path -LiteralPath $ImagePath).ProviderPath
    if (-not (Test-Path -LiteralPath $fullPath -PathType Leaf)) { throw "image not found" }    $file = Await-WinRt ([Windows.Storage.StorageFile]::GetFileFromPathAsync($fullPath)) ([Windows.Storage.StorageFile])
    $stream = Await-WinRt ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])

    $decoder = Await-WinRt ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Await-WinRt ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])

    $engine = $null
    # Requested language first, then exact/prefix language match, then any available.
    try {
        $lang = [Windows.Globalization.Language]::new($Language)
        $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
    } catch { $engine = $null }

    if ($null -eq $engine) {
        $available = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages
        foreach ($candidate in $available) {
            if ($candidate.LanguageTag -like "$Language*") {
                $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($candidate)
                break
            }
        }
    }
    if ($null -eq $engine) {
        $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    }
    if ($null -eq $engine) {
        throw "No offline Windows OCR recognizer is installed. Install Settings > Language > Chinese/English OCR."
    }

    $result = Await-WinRt ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])

    $lines = New-Object System.Collections.ArrayList
    foreach ($line in $result.Lines) {
        $words = New-Object System.Collections.ArrayList
        foreach ($word in $line.Words) {
            $r = $word.BoundingRect
            [void]$words.Add([ordered]@{
                text = $word.Text
                x = [double]$r.X; y = [double]$r.Y
                width = [double]$r.Width; height = [double]$r.Height
            })
        }
        $rects = @($line.Words | ForEach-Object { $_.BoundingRect })
        $x1 = ($rects | Measure-Object -Property X -Minimum).Minimum
        $y1 = ($rects | Measure-Object -Property Y -Minimum).Minimum
        $x2 = ($rects | ForEach-Object { $_.X + $_.Width } | Measure-Object -Maximum).Maximum
        $y2 = ($rects | ForEach-Object { $_.Y + $_.Height } | Measure-Object -Maximum).Maximum
        [void]$lines.Add([ordered]@{
            text = $line.Text
            x = [double]$x1; y = [double]$y1
            width = [double]($x2 - $x1); height = [double]($y2 - $y1)
            words = @($words)
        })
    }

    $payload = [ordered]@{
        ok = $true
        text = ($result.Text)
        lines = @($lines)
        language = $engine.RecognizerLanguage.LanguageTag
        engine = "Windows.Media.Ocr"
    }
    Write-JsonResult $payload
    $stream.Dispose()
} catch {
    Write-JsonResult ([ordered]@{
        ok = $false
        error = $_.Exception.Message
        type = $_.Exception.GetType().FullName
    })
    exit 1
}
