<#
.SYNOPSIS
从模拟器 CSV 生成飞行评估报告，并在默认浏览器中打开。
.EXAMPLE
.\tools\Open-FlightBriefing.ps1
.EXAMPLE
.\tools\Open-FlightBriefing.ps1 -Scene SCN-001 -Csv "D:\Flights\run.csv" -Pilot "P01" -NoOpen
.PARAMETER OutputDir
输出目录。默认写到项目的 .pilot-assessment-local\briefings\场景\CSV文件名 目录。
#>
[CmdletBinding()]
param(
    [ValidateSet('SCN-001', 'SCN-002')]
    [string]$Scene,
    [string]$Csv,
    [string]$Pilot,
    [string]$OutputDir,
    [switch]$NoOpen
)

$ErrorActionPreference = 'Stop'
$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "找不到项目现有的 Python 环境：$python"
}

if (-not $Csv -or -not $Scene) {
    Add-Type -AssemblyName System.Windows.Forms
}
if (-not $Csv) {
    $picker = New-Object System.Windows.Forms.OpenFileDialog
    try {
        $picker.Title = '选择模拟器飞行日志'
        $picker.Filter = 'CSV 日志 (*.csv)|*.csv|所有文件 (*.*)|*.*'
        if ($picker.ShowDialog() -ne [Windows.Forms.DialogResult]::OK) { return }
        $Csv = $picker.FileName
    } finally {
        $picker.Dispose()
    }
}
if (-not (Test-Path -LiteralPath $Csv -PathType Leaf)) {
    throw "找不到 CSV 文件：$Csv"
}
$csvPath = (Get-Item -LiteralPath $Csv).FullName

if (-not $Scene) {
    $form = New-Object Windows.Forms.Form
    try {
        $form.Text = '选择训练场景'
        $form.AutoScaleMode = 'Dpi'
        $form.StartPosition = 'CenterScreen'
        $form.FormBorderStyle = 'FixedDialog'
        $form.MaximizeBox = $false
        $form.MinimizeBox = $false
        $form.ClientSize = New-Object Drawing.Size(400, 112)

        $choice = New-Object Windows.Forms.ComboBox
        $choice.DropDownStyle = 'DropDownList'
        $choice.SetBounds(16, 16, 368, 28)
        [void]$choice.Items.Add('SCN-001  直线加速、减速与定点停止')
        [void]$choice.Items.Add('SCN-002  悬停机动')

        $submit = New-Object Windows.Forms.Button
        $submit.Text = '生成报告'
        $submit.SetBounds(180, 64, 98, 32)
        $submit.DialogResult = 'OK'
        $submit.Enabled = $false
        $choice.add_SelectedIndexChanged({ $submit.Enabled = $choice.SelectedIndex -ge 0 })
        $cancel = New-Object Windows.Forms.Button
        $cancel.Text = '取消'
        $cancel.SetBounds(286, 64, 98, 32)
        $cancel.DialogResult = 'Cancel'
        $form.Controls.AddRange(@($choice, $submit, $cancel))
        $form.AcceptButton = $submit
        $form.CancelButton = $cancel
        if ($form.ShowDialog() -ne [Windows.Forms.DialogResult]::OK) { return }
        $Scene = @('SCN-001', 'SCN-002')[$choice.SelectedIndex]
    } finally {
        $form.Dispose()
    }
}
$Scene = $Scene.ToUpperInvariant()
if (!$OutputDir) {
    $briefings = Join-Path $projectRoot '.pilot-assessment-local\briefings'
    $OutputDir = Join-Path (Join-Path $briefings $Scene) ([IO.Path]::GetFileNameWithoutExtension($csvPath))
}
$dest = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDir)
$cliArgs = @('-X','utf8','-m','pilot_assessment.scene_assessment.briefing_cli',$csvPath,
             '--scene',$Scene,'--output-dir',$dest)
if ($Pilot) { $cliArgs += @('--pilot',$Pilot) }

& $python @cliArgs
if ($LASTEXITCODE -ne 0) {
    throw "评估程序退出，代码 $LASTEXITCODE。请查看上方错误信息。"
}
$reportPath = Join-Path $dest 'report.html'
if (-not (Test-Path -LiteralPath $reportPath -PathType Leaf)) {
    throw "未找到生成的报告：$reportPath"
}
Write-Output "报告：$reportPath"
if (-not $NoOpen) {
    Invoke-Item -LiteralPath $reportPath
}
