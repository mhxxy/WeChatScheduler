# Exercise the real Windows OCR and title checks on an in-memory image only.
$ErrorActionPreference='Stop'
$source=Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot 'wechat_vision.ps1')
$source=$source.Substring(0,$source.IndexOf('$sendAttempted ='))
$start=$source.IndexOf('        $captured = $false')
$end=$source.IndexOf('        $resize.InterpolationMode',$start)
if ($start -lt 0 -or $end -lt $start) { throw 'capture stub' }
$source=$source.Substring(0,$start)+'        $capture.DrawImageUnscaled($fixture,0,0)'+"`n"+$source.Substring($end)
. ([scriptblock]::Create($source))
. (Join-Path $PSScriptRoot 'wechat_background.ps1')
function Assert-Background {}
function Click-Local { throw 'no clicks in tests' }
$request=@{background=$true}
$rect=[WeChatScreen+RECT]::new()
$rect.Right=$width=1094
$rect.Bottom=$height=820
$scale=1
$ocr=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
$fixture=[Drawing.Bitmap]::new($width,$height)
$draw=[Drawing.Graphics]::FromImage($fixture)
$draw.TextRenderingHint=[Drawing.Text.TextRenderingHint]::AntiAliasGridFit
$font=[Drawing.Font]::new('Microsoft YaHei UI',13)
function Test-Rejected([scriptblock]$Block){
    $blocked=$false
    try { & $Block | Out-Null } catch { $blocked=$true }
    if (-not $blocked) { throw 'expected refusal' }
}
try {
    $draw.Clear([Drawing.Color]::White)
    Test-Rejected { Get-CurrentTitle }
    $draw.DrawString('模拟好友',$font,[Drawing.Brushes]::Black,264,40)
    $a=Get-CurrentTitle
    if ($a.target -cne '模拟好友' -or $a.titleKey.Length -ne 64 -or -not $a.png.StartsWith('iVBOR')) { throw 'bad preview' }
    Confirm-Chat $a.target
    $request.titleKey=$a.titleKey
    Confirm-Chat $a.target
    Test-Rejected { Confirm-Chat '模拟朋友' }
    $draw.FillRectangle([Drawing.Brushes]::Blue,300,380,25,25)
    Confirm-Chat $a.target
    $draw.FillEllipse([Drawing.Brushes]::Orange,354,46,12,12)
    Test-Rejected { Confirm-Chat $a.target }
    $draw.Clear([Drawing.Color]::White)
    $draw.DrawString('模拟好友 (12)',$font,[Drawing.Brushes]::Black,264,40)
    Test-Rejected { Get-CurrentTitle }
    $draw.Clear([Drawing.Color]::White)
    $draw.DrawString(('模拟好友'*8),$font,[Drawing.Brushes]::Black,264,40)
    Test-Rejected { Get-CurrentTitle }
    'PASS real OCR, header-only hash, label mismatch, graphic mismatch, empty, group and clipped titles'
} finally { $font.Dispose(); $draw.Dispose(); $fixture.Dispose() }
