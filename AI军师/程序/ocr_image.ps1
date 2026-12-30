param([Parameter(Mandatory=$true)][string]$Path, [string]$OutFile = '')
$ErrorActionPreference='Stop'
trap {
  Write-Host "OCRTRAP: $($_.Exception.Message)"
  if($_.Exception.InnerException){ Write-Host ("INNER: " + $_.Exception.InnerException.Message) }
  Write-Host ($_.ScriptStackTrace)
  exit 3
}
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime]
$null=[Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
$null=[Windows.Storage.Streams.DataWriter,Windows.Storage.Streams,ContentType=WindowsRuntime]
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($WinRtTask, $ResultType) {
  $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
  $netTask = $asTask.Invoke($null, @($WinRtTask))
  $netTask.Wait(-1) | Out-Null
  $netTask.Result
}
$bytes=[IO.File]::ReadAllBytes($Path)
$stream=New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
$writer=New-Object Windows.Storage.Streams.DataWriter($stream)
$writer.WriteBytes($bytes)
$null=Await ($writer.StoreAsync()) ([uint32])
$null=Await ($writer.FlushAsync()) ([bool])
$stream.Seek(0)
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$lang = [Windows.Globalization.Language]::new('zh-Hans-CN')
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
if(-not $engine){ throw 'zh-Hans OCR engine unavailable' }
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$out=@{ text=$result.Text; lines=@() }
foreach($line in $result.Lines){
  $words=@()
  foreach($w in $line.Words){ $words += @{ text=$w.Text; x=[int]$w.BoundingRect.X; y=[int]$w.BoundingRect.Y; w=[int]$w.BoundingRect.Width; h=[int]$w.BoundingRect.Height } }
  $out.lines += @{ text=$line.Text; words=$words }
}
$json = $out | ConvertTo-Json -Depth 6 -Compress
if($OutFile){
  [IO.File]::WriteAllText($OutFile, $json, [Text.Encoding]::UTF8)
} else {
  Write-Output $json
}
