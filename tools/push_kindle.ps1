# Push every 熟肉 EPUB that only needs human proofreading to the Kindle.
#
# Why not just copy the Calibre tree: the Kindle userstore is vfat mounted with
# iocharset=iso8859-1, so CJK file names degrade to "???" (verified by writing
# to /mnt/base-us directly). ASCII names are therefore mandatory; the Chinese
# title lives in each EPUB's dc:title, which is what the library displays.
#
# Transport: byte stream over ssh, because the device has no scp/sftp subsystem.
# Every file is verified with sha256 on the far side.
param(
    [string]$Manifest = "D:\github\vn-reading\data\kindle_manifest.json",
    [string]$Dest = "/mnt/us/documents/VisualNovel",
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'

# Category folder -> ASCII name (same pinyin convention the device already uses).
$CategoryDir = @{
    '剧情向-知名' = 'JuQingXiang-ZhiMing'
    '剧情向-小众' = 'JuQingXiang-XiaoZhong'
    '中二向-知名' = 'ZhongErXiang-ZhiMing'
    '中二向-小众' = 'ZhongErXiang-XiaoZhong'
    '泪向-知名'   = 'LeiXiang-ZhiMing'
    '泪向-小众'   = 'LeiXiang-XiaoZhong'
    '其他'       = 'QiTa'
    '经典'       = 'JingDian'
}

$books = Get-Content -LiteralPath $Manifest -Raw -Encoding utf8 | ConvertFrom-Json

# 1. Create the directory tree in one ssh round-trip.
$dirs = $books | ForEach-Object { "$Dest/$($CategoryDir[$_.category])" } | Sort-Object -Unique
$mk = ($dirs | ForEach-Object { "mkdir -p '$_'" }) -join '; '
if ($DryRun) {
    Write-Host "[dry] ssh kindle `"$mk`""
} else {
    ssh -o BatchMode=yes kindle "$mk; echo dirs-ok" | Out-Null
}

$report = @()
$i = 0
foreach ($b in $books) {
    $i++
    $sub = $CategoryDir[$b.category]
    $remote = "$Dest/$sub/$($b.name)"
    $tag = "[{0,2}/{1}] {2}" -f $i, $books.Count, $b.name
    if ($DryRun) {
        Write-Host "$tag -> $remote"
        continue
    }
    Get-Content -LiteralPath $b.path -AsByteStream -Raw |
        ssh -o BatchMode=yes kindle "cat > '$remote'"
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "$tag  写入失败 (exit $LASTEXITCODE)"
        $report += [pscustomobject]@{ row = $b.row; name = $b.name; ok = $false; note = 'write failed' }
        continue
    }
    $remoteHash = (ssh -o BatchMode=yes kindle "sha256sum '$remote'" 2>&1) -split '\s+' | Select-Object -First 1
    $ok = ($remoteHash -eq $b.sha256.ToLower())
    $state = if ($ok) { 'ok' } else { 'HASH MISMATCH' }
    Write-Host ("{0}  {1}  {2}" -f $tag, $state, $remote)
    $report += [pscustomobject]@{ row = $b.row; name = $b.name; category = $b.category; remote = $remote; ok = $ok; sha256 = $remoteHash }
}

if (-not $DryRun) {
    ssh -o BatchMode=yes kindle 'sync; echo synced' | Out-Null
    $bad = $report | Where-Object { -not $_.ok }
    $report | ConvertTo-Json -Depth 4 |
        Set-Content -LiteralPath 'D:\github\vn-reading\data\kindle_upload_report.json' -Encoding utf8
    Write-Host ""
    Write-Host ("已推送 {0} 本，失败 {1} 本" -f ($report.Count - $bad.Count), $bad.Count)
    if ($bad) { $bad | Format-Table -AutoSize | Out-String -Width 160 | Write-Host }
}
