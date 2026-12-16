<#
  md.ps1 - Local document harness on top of Ollama.

  Tasks:
    summarize   : خلاصه کردن متن (فایل‌های بلند به‌صورت تکه‌تکه + جمع‌بندی نهایی)
    outline     : استخراج ساختار و فهرست بخش‌ها
    rewrite     : بازنویسی روان‌تر و منظم‌تر با حفظ معنا
        draft      : نوشتن پیش‌نویس داکیومنت از یک موضوع/بریف
    translate  : ترجمه به فارسی (یا -To en)
    explain    : توضیح مفاهیم/کد به فارسی ساده
    review     : بررسی و نقد متن/کد
    fix-grammar: اصلاح نگارش فارسی
    explain     : توضیح مفاهیم/کد به فارسی ساده و قابل فهم
    review      : بررسی و نقد متن/کد: نقاط قوت، ضعف، پیشنهادات
    fix-grammar : اصلاح نگارش و دستور زبان فارسی

  Examples:
    powershell -ExecutionPolicy Bypass -File md.ps1 summarize .\note.md
    powershell -ExecutionPolicy Bypass -File md.ps1 rewrite .\report.md -Model qwen2.5:7b
    powershell -ExecutionPolicy Bypass -File md.ps1 draft -Text "گزارش ماهانه فروش، سه بخش" -OutFile out\gozaresh.md
    powershell -ExecutionPolicy Bypass -File md.ps1 explain .\code.py
    powershell -ExecutionPolicy Bypass -File md.ps1 review .\report.md
    powershell -ExecutionPolicy Bypass -File md.ps1 fix-grammar .\note.md
#>
[CmdletBinding()]
param(
  [Parameter(Mandatory = $true, Position = 0)]
  [ValidateSet('summarize', 'outline', 'rewrite', 'draft', 'translate', 'explain', 'review', 'fix-grammar')]
  [string]$Task,

  [Parameter(Position = 1)]
  [string]$Path,

  [string]$Text,
  [string]$Model,
  [string]$OutFile,
  [string]$To = 'fa',
  [int]$ChunkChars = 5000,
  [int]$NumCtx = 4096,
  [double]$Temperature = 0.4
)

$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }

$Base = 'http://127.0.0.1:11434'
$ScriptDir = if ($PSScriptRoot) { $PSScriptRoot } else { (Get-Location).Path }
$OutDir = Join-Path (Split-Path $ScriptDir -Parent) 'out'

function Get-InstalledModels {
  try {
    $tags = Invoke-RestMethod -Uri "$Base/api/tags" -TimeoutSec 10
    return @($tags.models | ForEach-Object { $_.name })
  } catch {
    throw "سرور Ollama پاسخ نداد. مطمئن شوید Ollama در حال اجراست ($Base)."
  }
}

function Resolve-ModelName {
  param([string]$Wanted)
  $installed = Get-InstalledModels
  if (-not $installed -or $installed.Count -eq 0) { throw "هیچ مدلی نصب نیست. مثلاً: ollama pull qwen2.5:3b" }
  if ($Wanted) {
    $hit = $installed | Where-Object { $_ -eq $Wanted -or $_ -like "$Wanted*" } | Select-Object -First 1
    if (-not $hit) { throw "مدل '$Wanted' نصب نیست. نصب‌شده‌ها: $($installed -join ', ')" }
    return $hit
  }
      foreach ($preferred in @('nanbeige/Nanbeige4.3-3B', 'qwen2.5:7b', 'qwen2.5:3b', 'llama3.2:3b')) {
    $hit = $installed | Where-Object { $_ -eq $preferred -or $_ -like "$preferred*" } | Select-Object -First 1
    if ($hit) { return $hit }
  }
  return $installed[0]
}

function Invoke-Model {
  param([string]$Prompt, [string]$System)

  $messages = @()
  if ($System) { $messages += @{ role = 'system'; content = $System } }
  $messages += @{ role = 'user'; content = $Prompt }

  $body = @{
    model    = $script:ModelName
    messages = $messages
    stream   = $false
    options  = @{ num_ctx = $NumCtx; temperature = $Temperature; num_predict = 1024 }
  }
  if ($script:ModelName -like 'nanbeige*') { $body.think = $false }

  $json = $body | ConvertTo-Json -Depth 8
  $bytes = [System.Text.Encoding]::UTF8.GetBytes($json)

  $resp = Invoke-RestMethod -Uri "$Base/api/chat" -Method Post `
    -ContentType 'application/json; charset=utf-8' -Body $bytes -TimeoutSec 3600

  $seconds = if ($resp.eval_duration) { [math]::Round($resp.eval_duration / 1e9, 1) } else { 0 }
  Write-Host ("    ↳ {0} توکن در {1} ثانیه" -f $resp.eval_count, $seconds) -ForegroundColor DarkGray
  return ([string]$resp.message.content).Trim()
}

function Split-Text {
  param([string]$Content, [int]$Size)
  $paragraphs = $Content -split '(?:\r?\n){2,}'
  $chunks = New-Object System.Collections.Generic.List[string]
  $current = ''
  foreach ($p in $paragraphs) {
    $p = $p.Trim()
    if (-not $p) { continue }
    if ($p.Length -gt $Size) {
      if ($current) { $chunks.Add($current); $current = '' }
      $i = 0
      while ($i -lt $p.Length) {
        $len = [Math]::Min($Size, $p.Length - $i)
        $chunks.Add($p.Substring($i, $len))
        $i += $len
      }
      continue
    }
    if ($current -and (($current.Length + $p.Length + 2) -gt $Size)) {
      $chunks.Add($current); $current = ''
    }
    $current = if ($current) { "$current`n`n$p" } else { $p }
  }
  if ($current) { $chunks.Add($current) }
  return $chunks
}

# ---------- input ----------
if ($Task -eq 'draft') {
  if (-not $Text) { throw "برای draft باید -Text (موضوع یا بریف) بدهید." }
  $source = $Text
} elseif ($Path) {
  if (-not (Test-Path -LiteralPath $Path)) { throw "فایل پیدا نشد: $Path" }
  $source = [System.IO.File]::ReadAllText((Resolve-Path -LiteralPath $Path).Path, [System.Text.Encoding]::UTF8)
} elseif ($Text) {
  $source = $Text
} else {
  throw "مسیر فایل یا -Text لازم است."
}

$script:ModelName = Resolve-ModelName -Wanted $Model
Write-Host "مدل: $script:ModelName   کار: $Task" -ForegroundColor Cyan

$systemFa = "شما یک نویسنده و ویراستار حرفه‌ای فارسی هستید. وظیفه‌ای که به شما داده می‌شود را دقیقاً انجام می‌دهید و فقط خروجی خواسته‌شده را می‌نویسید. فارسی روان و درست می‌نویسید، بدون مقدمه‌چینی، بدون توضیح درباره خودتان و بدون تکرار عین متن ورودی. برای ساختار از Markdown استفاده می‌کنید."

# ---------- run ----------
$sw = [System.Diagnostics.Stopwatch]::StartNew()
$result = ''

switch ($Task) {
  'summarize' {
    $chunks = Split-Text -Content $source -Size $ChunkChars
    Write-Host "متن به $($chunks.Count) بخش تقسیم شد." -ForegroundColor DarkGray
    if ($chunks.Count -le 1) {
      $result = Invoke-Model -System $systemFa -Prompt ($source + "`n`n---`n`nمتن بالا را در قالب Markdown خلاصه کن: ابتدا ۳ تا ۵ نکته کلیدی، سپس یک جمع‌بندی کوتاه. فقط خلاصه را بنویس و متن اصلی را تکرار نکن.")
    } else {
      $partials = New-Object System.Collections.Generic.List[string]
      for ($i = 0; $i -lt $chunks.Count; $i++) {
        Write-Host ("  بخش {0}/{1}" -f ($i + 1), $chunks.Count) -ForegroundColor Yellow
        $partials.Add((Invoke-Model -System $systemFa -Prompt ($chunks[$i] + "`n`n---`n`nاین بخش از یک متن بلند است. آن را فشرده و دقیق خلاصه کن و همه نکات کلیدی‌اش را نگه دار. فقط خلاصه را بنویس.")))
      }
      $joined = ($partials -join "`n`n")
      Write-Host "  جمع‌بندی نهایی" -ForegroundColor Yellow
      $result = Invoke-Model -System $systemFa -Prompt ($joined + "`n`n---`n`nاین‌ها خلاصه بخش‌های مختلف یک متن است. از آن‌ها یک خلاصه یکپارچه و منظم Markdown با عنوان، نکات کلیدی و جمع‌بندی بساز و تکرارها را حذف کن.")
    }
  }
  'outline' {
    $result = Invoke-Model -System $systemFa -Prompt ($source + "`n`n---`n`nساختار و فهرست مطالب متن بالا را به شکل فهرست شماره‌دار Markdown بنویس و برای هر بخش یک خط توضیح کوتاه اضافه کن.")
  }
  'rewrite' {
    $chunks = Split-Text -Content $source -Size $ChunkChars
    if ($chunks.Count -le 1) {
      $result = Invoke-Model -System $systemFa -Prompt ($source + "`n`n---`n`nمتن بالا را بازنویسی کن: روان‌تر، منظم‌تر و با نگارش فارسی درست، اما معنی و اطلاعات تغییر نکند. خروجی Markdown باشد و فقط متن بازنویسی‌شده را بنویس.")
    } else {
      $parts = New-Object System.Collections.Generic.List[string]
      for ($i = 0; $i -lt $chunks.Count; $i++) {
        Write-Host ("  بخش {0}/{1}" -f ($i + 1), $chunks.Count) -ForegroundColor Yellow
        $parts.Add((Invoke-Model -System $systemFa -Prompt ($chunks[$i] + "`n`n---`n`nاین بخش از یک متن بلند را بازنویسی کن: روان‌تر و منظم‌تر، با حفظ کامل معنا و اطلاعات. خروجی Markdown و فقط متن بازنویسی‌شده.")))
      }
      $result = ($parts -join "`n`n")
    }
  }
  'draft' {
    $result = Invoke-Model -System $systemFa -Prompt ("بر اساس این بریف، یک پیش‌نویس داکیومنت فارسی بنویس. ساختار Markdown با عنوان، بخش‌های منطقی و جمع‌بندی داشته باشد. اگر اطلاعاتی در بریف نیست، آن را از خودت نساز؛ جایش را با [نیاز به اطلاعات] علامت بزن.`n`nبریف:`n" + $source)
  }
  'translate' {
    $chunks = Split-Text -Content $source -Size $ChunkChars
    $parts = New-Object System.Collections.Generic.List[string]
    for ($i = 0; $i -lt $chunks.Count; $i++) {
      if ($chunks.Count -gt 1) { Write-Host ("  بخش {0}/{1}" -f ($i + 1), $chunks.Count) -ForegroundColor Yellow }
      if ($To -eq 'fa') {
        $prompt = $chunks[$i] + "`n`n---`n`nمتن بالا را به فارسی روان و دقیق ترجمه کن. ساختار Markdown را حفظ کن، فقط ترجمه را بنویس و چیزی اضافه نکن."
      } else {
        $prompt = $chunks[$i] + "`n`n---`n`nTranslate the text above into $To, keeping the Markdown structure. Output only the translation."
      }
      $parts.Add((Invoke-Model -Prompt $prompt))
    }
    $result = ($parts -join "`n`n")
  }
  'explain' {
    $result = Invoke-Model -System $systemFa -Prompt ($source + "`n`n---`n`nمتن بالا را به فارسی ساده و قابل فهم توضیح بده. ساختار Markdown داشته باشد: عنوان، توضیح کلی، سپس توضیح بخش‌به‌بخش. اگر کد است، هر خط را توضیح بده. فقط توضیح را بنویس و متن اصلی را تکرار نکن.")
  }
  'review' {
    $result = Invoke-Model -System $systemFa -Prompt ($source + "`n`n---`n`nمتن/کد بالا را به‌صورت حرفه‌ای بررسی و نقد کن. خروجی Markdown با این ساختار باشد:`n## نقاط قوت`n## نقاط ضعف و مشکلات`n## پیشنهادات بهبود`n## جمع‌بندی`nفقط بررسی را بنویس و از تکرار متن خودداری کن.")
  }
  'fix-grammar' {
    $chunks = Split-Text -Content $source -Size $ChunkChars
    if ($chunks.Count -le 1) {
      $result = Invoke-Model -System $systemFa -Prompt ($source + "`n`n---`n`nمتن بالا را از نظر نگارش، دستور زبان، املاء و علامت‌گذاری فارسی اصلاح کن. معنی، اطلاعات و ساختار را کاملاً حفظ کن. فقط متن اصلاح‌شده را بنویس و چیزی اضافه نکن.")
    } else {
      $parts = New-Object System.Collections.Generic.List[string]
      for ($i = 0; $i -lt $chunks.Count; $i++) {
        Write-Host ("  بخش {0}/{1}" -f ($i + 1), $chunks.Count) -ForegroundColor Yellow
        $parts.Add((Invoke-Model -System $systemFa -Prompt ($chunks[$i] + "`n`n---`n`nاین بخش از یک متن بلند را از نظر نگارش، دستور زبان، املاء و علامت‌گذاری فارسی اصلاح کن. معنی، اطلاعات و ساختار را کاملاً حفظ کن. فقط متن اصلاح‌شده را بنویس و چیزی اضافه نکن.")))
      }
      $result = ($parts -join "`n`n")
    }
  }
}

$sw.Stop()

# ---------- output ----------
$header = @(
  "<!-- تولیدشده توسط md.ps1 | مدل: $script:ModelName | کار: $Task | $([DateTime]::Now.ToString('yyyy-MM-dd HH:mm')) -->",
  ''
) -join "`n"

if (-not $OutFile) {
  $name = if ($Path) { [System.IO.Path]::GetFileNameWithoutExtension($Path) } else { 'draft' }
  $stamp = [DateTime]::Now.ToString('yyyyMMdd-HHmmss')
  $OutFile = Join-Path $OutDir ("{0}-{1}-{2}.md" -f $name, $Task, $stamp)
}
if (-not [System.IO.Path]::IsPathRooted($OutFile)) { $OutFile = Join-Path (Get-Location).Path $OutFile }
$outFolder = Split-Path $OutFile -Parent
if (-not (Test-Path -LiteralPath $outFolder)) { New-Item -ItemType Directory -Path $outFolder -Force | Out-Null }

[System.IO.File]::WriteAllText($OutFile, ($header + $result + "`n"), (New-Object System.Text.UTF8Encoding($false)))

Write-Host ""
Write-Host "خروجی ذخیره شد: $OutFile" -ForegroundColor Green
Write-Host ("زمان کل: {0} ثانیه" -f [math]::Round($sw.Elapsed.TotalSeconds, 1)) -ForegroundColor DarkGray
$result
