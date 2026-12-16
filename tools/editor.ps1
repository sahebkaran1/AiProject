# editor.ps1 - Chat + Task Steps (WinForms)
# Run: powershell -ExecutionPolicy Bypass -File editor.ps1

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

$Base = 'http://127.0.0.1:11434'

# ---------- helpers ----------
function Get-InstalledModels {
    try {
        $tags = Invoke-RestMethod -Uri "$Base/api/tags" -TimeoutSec 10
        return @($tags.models | ForEach-Object { $_.name })
    } catch {
        [System.Windows.Forms.MessageBox]::Show("سرور Ollama پاسخ نداد. مطمئن شوید Ollama در حال اجراست ($Base).", "خطا", [System.Windows.Forms.MessageBoxButtons]::OK, [System.Windows.Forms.MessageBoxIcon]::Error) | Out-Null
        return @()
    }
}

function Resolve-ModelName {
    param([string]$Wanted)
    $installed = Get-InstalledModels
    if (-not $installed -or $installed.Count -eq 0) { return $null }
    if ($Wanted) {
        $hit = $installed | Where-Object { $_ -eq $Wanted -or $_ -like "$Wanted*" } | Select-Object -First 1
        if ($hit) { return $hit }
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
        options  = @{ num_ctx = 4096; temperature = 0.4; num_predict = 512 }
    }
    if ($script:ModelName -like 'nanbeige*') { $body.think = $false }
    $json = $body | ConvertTo-Json -Depth 8
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($json)
    try {
        $resp = Invoke-RestMethod -Uri "$Base/api/chat" -Method Post -ContentType 'application/json; charset=utf-8' -Body $bytes -TimeoutSec 3600
        return ([string]$resp.message.content).Trim()
    } catch {
        return "[خطا: $($_.Exception.Message)]"
    }
}

# ---------- form ----------
$form = New-Object System.Windows.Forms.Form
$form.Text = "چت + مراحل کار - Ollama"
$form.Size = New-Object System.Drawing.Size(800, 650)
$form.StartPosition = 'CenterScreen'
$form.RightToLeft = [System.Windows.Forms.RightToLeft]::Yes
$form.RightToLeftLayout = $true

# ---------- model selector (top) ----------
$modelPanel = New-Object System.Windows.Forms.Panel
$modelPanel.Dock = 'Top'
$modelPanel.Height = 40
$modelPanel.BackColor = [System.Drawing.Color]::FromArgb(240, 240, 240)
$form.Controls.Add($modelPanel)

$modelLabel = New-Object System.Windows.Forms.Label
$modelLabel.Text = "مدل اکتیو:"
$modelLabel.Location = New-Object System.Drawing.Point(10, 10)
$modelLabel.AutoSize = $true
$modelLabel.Font = New-Object System.Drawing.Font("Tahoma", 10, [System.Drawing.FontStyle]::Bold)
$modelPanel.Controls.Add($modelLabel)

$modelCombo = New-Object System.Windows.Forms.ComboBox
$modelCombo.Location = New-Object System.Drawing.Point(60, 7)
$modelCombo.Width = 260
$modelCombo.DropDownStyle = 'DropDownList'
$modelCombo.Font = New-Object System.Drawing.Font("Tahoma", 10)
$modelPanel.Controls.Add($modelCombo)

$models = Get-InstalledModels
foreach ($m in $models) { $modelCombo.Items.Add($m) | Out-Null }
$script:ModelName = Resolve-ModelName -Wanted $null
if ($script:ModelName) { $modelCombo.SelectedItem = $script:ModelName }
$modelCombo.Add_SelectedIndexChanged({ $script:ModelName = $modelCombo.SelectedItem })

$statusLabel = New-Object System.Windows.Forms.Label
$statusLabel.Text = "آماده"
$statusLabel.Location = New-Object System.Drawing.Point(340, 10)
$statusLabel.AutoSize = $true
$statusLabel.Font = New-Object System.Drawing.Font("Tahoma", 9)
$statusLabel.ForeColor = [System.Drawing.Color]::DarkGreen
$modelPanel.Controls.Add($statusLabel)

# ---------- main split: chat (left) + steps (right) ----------
$split = New-Object System.Windows.Forms.SplitContainer
$split.Dock = 'Fill'
$split.SplitterDistance = 480
$split.IsSplitterFixed = $false
$form.Controls.Add($split)

# -- chat panel (left) --
$chatPanel = New-Object System.Windows.Forms.Panel
$chatPanel.Dock = 'Fill'
$split.Panel1.Controls.Add($chatPanel)

$chatLabel = New-Object System.Windows.Forms.Label
$chatLabel.Text = "چت"
$chatLabel.Dock = 'Top'
$chatLabel.Height = 22
$chatLabel.Font = New-Object System.Drawing.Font("Tahoma", 9, [System.Drawing.FontStyle]::Bold)
$chatPanel.Controls.Add($chatLabel)

$chatBox = New-Object System.Windows.Forms.RichTextBox
$chatBox.Dock = 'Fill'
$chatBox.ReadOnly = $true
$chatBox.Font = New-Object System.Drawing.Font("Tahoma", 11)
$chatBox.BackColor = [System.Drawing.Color]::FromArgb(250, 250, 250)
$chatBox.RightToLeft = [System.Windows.Forms.RightToLeft]::Yes
$chatPanel.Controls.Add($chatBox)

# -- steps panel (right) --
$stepsPanel = New-Object System.Windows.Forms.Panel
$stepsPanel.Dock = 'Fill'
$split.Panel2.Controls.Add($stepsPanel)

$stepsLabel = New-Object System.Windows.Forms.Label
$stepsLabel.Text = "مراحل کار"
$stepsLabel.Dock = 'Top'
$stepsLabel.Height = 22
$stepsLabel.Font = New-Object System.Drawing.Font("Tahoma", 9, [System.Drawing.FontStyle]::Bold)
$stepsPanel.Controls.Add($stepsLabel)

$stepsBox = New-Object System.Windows.Forms.RichTextBox
$stepsBox.Dock = 'Fill'
$stepsBox.ReadOnly = $true
$stepsBox.Font = New-Object System.Drawing.Font("Tahoma", 10)
$stepsBox.BackColor = [System.Drawing.Color]::FromArgb(245, 245, 255)
$stepsBox.RightToLeft = [System.Windows.Forms.RightToLeft]::Yes
$stepsPanel.Controls.Add($stepsBox)

# ---------- input area ----------
$inputPanel = New-Object System.Windows.Forms.Panel
$inputPanel.Dock = 'Bottom'
$inputPanel.Height = 80
$form.Controls.Add($inputPanel)

$inputBox = New-Object System.Windows.Forms.TextBox
$inputBox.Multiline = $true
$inputBox.Dock = 'Fill'
$inputBox.Font = New-Object System.Drawing.Font("Tahoma", 11)
$inputBox.RightToLeft = [System.Windows.Forms.RightToLeft]::Yes
$inputBox.ScrollBars = 'Vertical'
$inputPanel.Controls.Add($inputBox)

$btnSend = New-Object System.Windows.Forms.Button
$btnSend.Text = "ارسال"
$btnSend.Dock = 'Right'
$btnSend.Width = 80
$btnSend.Font = New-Object System.Drawing.Font("Tahoma", 10, [System.Drawing.FontStyle]::Bold)
$inputPanel.Controls.Add($btnSend)

$btnStop = New-Object System.Windows.Forms.Button
$btnStop.Text = "توقف"
$btnStop.Dock = 'Right'
$btnStop.Width = 70
$btnStop.Enabled = $false
$btnStop.BackColor = [System.Drawing.Color]::FromArgb(255, 200, 200)
$inputPanel.Controls.Add($btnStop)

# ---------- state ----------
$script:Cancelled = $false

# ---------- functions ----------
function Append-Chat {
    param([string]$Role, [string]$Text)
    $color = if ($Role -eq 'user') { [System.Drawing.Color]::DarkBlue } else { [System.Drawing.Color]::DarkGreen }
    $chatBox.SelectionStart = $chatBox.TextLength
    $chatBox.SelectionLength = 0
    $chatBox.SelectionColor = $color
    $chatBox.SelectionFont = New-Object System.Drawing.Font("Tahoma", 11, [System.Drawing.FontStyle]::Bold)
    $chatBox.AppendText("$Role`n")
    $chatBox.SelectionColor = [System.Drawing.Color]::Black
    $chatBox.SelectionFont = New-Object System.Drawing.Font("Tahoma", 11)
    $chatBox.AppendText("$Text`n`n")
    $chatBox.ScrollToCaret()
}

function Append-Step {
    param([string]$Text, [string]$Status)
    # Status: pending / running / done / error
    $color = switch ($Status) {
        'pending' { [System.Drawing.Color]::Gray }
        'running' { [System.Drawing.Color]::DarkOrange }
        'done'    { [System.Drawing.Color]::DarkGreen }
        'error'   { [System.Drawing.Color]::Red }
        default   { [System.Drawing.Color]::Black }
    }
    $prefix = switch ($Status) {
        'pending' { "[...] " }
        'running' { "[>>] " }
        'done'    { "[OK] " }
        'error'   { "[!!] " }
        default   { "     " }
    }
    $stepsBox.SelectionStart = $stepsBox.TextLength
    $stepsBox.SelectionLength = 0
    $stepsBox.SelectionColor = $color
    $stepsBox.SelectionFont = New-Object System.Drawing.Font("Tahoma", 10, [System.Drawing.FontStyle]::Bold)
    $stepsBox.AppendText("$prefix$Text`n")
    $stepsBox.ScrollToCaret()
}

function Clear-Steps {
    $stepsBox.Clear()
}

function Parse-Steps {
    param([string]$Text)
    $steps = @()
    $lines = $Text -split "`n"
    foreach ($line in $lines) {
        $line = $line.Trim()
        if (-not $line) { continue }
        # Match patterns: "1. text", "مرحله 1: text", "STEP 1: text", "- text"
        if ($line -match '^\d+[\.\)\:]\s*(.+)$') {
            $steps += $Matches[1].Trim()
        } elseif ($line -match '^[-*]\s+(.+)$') {
            $steps += $Matches[1].Trim()
        } elseif ($line -match '^(مرحله|گام|قدم|STEP|Step)\s*\d*[\.\:\)]?\s*(.+)$') {
            $steps += $Matches[2].Trim()
        }
    }
    if ($steps.Count -eq 0) {
        # If no numbered steps found, treat whole response as one step
        $steps += $Text.Trim()
    }
    return $steps
}

function Send-Chat {
    $msg = $inputBox.Text.Trim()
    if (-not $msg) { return }
    Append-Chat -Role "شما" -Text $msg
    $inputBox.Clear()
    $inputBox.Enabled = $false
    $btnSend.Enabled = $false
    $btnStop.Enabled = $true
    $script:Cancelled = $false
    $statusLabel.Text = "در حال تجزیه کار..."
    $statusLabel.ForeColor = [System.Drawing.Color]::DarkOrange
    $form.Cursor = [System.Windows.Forms.Cursors]::WaitCursor
    [System.Windows.Forms.Application]::DoEvents()

    Clear-Steps

    # Phase 1: Ask model to break task into steps
    $planPrompt = "کار زیر را به مراحل کوچک و قابل اجرا تقسیم کن. هر مرحله را در یک خط جداگانه با شماره بنویس (مثلاً 1. اولین مرحله). اگر کار ساده است، فقط یک مرحله بنویس.`n`nکار: $msg"
    $plan = Invoke-Model -Prompt $planPrompt -System "شما یک برنامه‌ریز هستید که کارهای پیچیده را به مراحل کوچک تقسیم می‌کند. فقط مراحل را بنویس، توضیح اضافی نده."

    if ($script:Cancelled) {
        Append-Chat -Role "مدل" -Text "[متوقف شد]"
        Reset-UI
        return
    }

    $steps = Parse-Steps -Text $plan
    Append-Chat -Role "مدل" -Text "برنامه: $plan"

    # Show steps as pending
    foreach ($s in $steps) { Append-Step -Text $s -Status 'pending' }

    # Phase 2: Execute each step
    $results = @()
    for ($i = 0; $i -lt $steps.Count; $i++) {
        if ($script:Cancelled) { break }

        $step = $steps[$i]
        $statusLabel.Text = "در حال اجرای مرحله $($i+1) از $($steps.Count)..."
        [System.Windows.Forms.Application]::DoEvents()

        # Re-render steps with current running highlighted
        # (append running marker)
        Append-Step -Text ">>> در حال اجرا: $step" -Status 'running'

        $execPrompt = "مرحله $($i+1) از $($steps.Count): $step`n`nکار اصلی: $msg`n`nنتایج مراحل قبلی:`n$($results -join "`n")`n`nاین مرحله را انجام بده و نتیجه را بنویس."
        $result = Invoke-Model -Prompt $execPrompt -System "شما یک دستیار فارسی هستید که هر مرحله را اجرا می‌کند. فقط نتیجه این مرحله را بنویس."

        if ($script:Cancelled) { break }

        $results += "مرحله $($i+1): $result"
        Append-Step -Text "انجام شد: $step" -Status 'done'
        Append-Chat -Role "مدل" -Text "مرحله $($i+1): $result"
        [System.Windows.Forms.Application]::DoEvents()
    }

    if ($script:Cancelled) {
        Append-Chat -Role "مدل" -Text "[متوقف شد توسط کاربر]"
        Append-Step -Text "متوقف شد" -Status 'error'
    } else {
        $statusLabel.Text = "انجام شد"
        $statusLabel.ForeColor = [System.Drawing.Color]::DarkGreen
    }

    Reset-UI
}

function Reset-UI {
    $inputBox.Enabled = $true
    $btnSend.Enabled = $true
    $btnStop.Enabled = $false
    $form.Cursor = [System.Windows.Forms.Cursors]::Default
    $inputBox.Focus()
    if ($statusLabel.Text -eq "در حال تجزیه کار..." -or $statusLabel.Text -like "در حال اجرای*") {
        $statusLabel.Text = "آماده"
        $statusLabel.ForeColor = [System.Drawing.Color]::DarkGreen
    }
}

# ---------- events ----------
$btnSend.Add_Click({ Send-Chat })
$inputBox.Add_KeyDown({
    param($s, $e)
    if ($e.KeyCode -eq 'Enter' -and -not $e.Shift) {
        $e.SuppressKeyPress = $true
        Send-Chat
    }
})

$btnStop.Add_Click({
    $script:Cancelled = $true
    $statusLabel.Text = "در حال توقف..."
    $statusLabel.ForeColor = [System.Drawing.Color]::Red
})

# ---------- startup ----------
Append-Chat -Role "مدل" -Text "سلام! من دستیار لوکال شما هستم. کارهای پیچیده را به مراحل کوچک تقسیم می‌کنم و هر مرحله را جداگانه نشان می‌دهم. برای توقف، دکمه «توقف» را بزنید."

# ---------- run ----------
[void]$form.ShowDialog()
