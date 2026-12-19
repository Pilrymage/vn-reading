#requires -version 7
<#
.SYNOPSIS
  把本地 EPUB 送到 Kindle 的 KOReader 书库，一条命令完成传输 + 双端校验。

.DESCRIPTION
  为什么要这么绕（2026-12-14 实测，不是推测）：
  * 设备的 dropbear sshd 只带 shell：scp / sftp / rsync 三个二进制全部 MISSING，
    所以 scp、rsync、sftp 一律不可用；唯一可靠的传输是 ssh + cat 字节流。
  * /mnt/us 是 fuse.fsp（底层 vfat，iocharset=iso8859-1），中文文件名会被写成
    "????-??.epub"（实测 ls 出来是 0x3f），因此文件名必须 ASCII；中文书名写在
    EPUB 的 dc:title 里，书库列表显示的是它。

.EXAMPLE
  # 单本，分类自动从清单 / 文件路径推断
  .\tools\kindle-put.ps1 D:\github\vn-reading\out\Ever17-walkthrough.epub

.EXAMPLE
  # 指定分类，并顺手删掉设备上的旧版本（连同 KOReader 的 .sdr 与 cr3 缓存）
  .\tools\kindle-put.ps1 .\out\Ever17-walkthrough.epub -Category 剧情向-知名 -Remove "Ever 17-tree.epub"

.EXAMPLE
  # 只看要做什么，不写设备
  .\tools\kindle-put.ps1 .\out\*walkthrough.epub -DryRun
#>
param(
    [Parameter(Mandatory, Position = 0, ValueFromRemainingArguments)]
    [string[]]$Path,

    # 分类目录；留空则按清单 / 文件路径自动推断，推测不到就落 QiTa。
    [string]$Category,

    # 书库根目录
    [string]$Dest = '/mnt/us/documents/VisualNovel',

    # 推送成功后在书库里删掉这些文件名（含 KOReader 的 .sdr 与 cr3 缓存）
    [string[]]$Remove,

    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'

$CategoryDir = @{
    '剧情向-知名' = 'JuQingXiang-ZhiMing'
    '剧情向-小众' = 'JuQingXiang-XiaoZhong'
    '中二向-知名' = 'ZhongErXiang-ZhiMing'
    '中二向-小众' = 'ZhongErXiang-XiaoZhong'
    '泪向-知名'   = 'LeiXiang-ZhiMing'
    '泪向-小众'   = 'LeiXiang-XiaoZhong'
    '其他'        = 'QiTa'
    '经典'        = 'JingDian'
}

function Invoke-KindleSsh {
    param([string]$Command, [switch]$AllowFail)
    $out = ssh -o BatchMode=yes kindle $Command 2>&1
    if ($LASTEXITCODE -ne 0 -and -not $AllowFail) {
        throw "ssh 失败 (exit $LASTEXITCODE): $Command -- $($out -join ' | ')"
    }
    return $out
}

function Resolve-Category {
    param([string]$File)
    if ($Category) { return $Category }
    # 1) 文件路径里带 Calibre 分类目录名
    foreach ($cat in $CategoryDir.Keys) {
        if ($File -like "*\$cat\*") { return $cat }
    }
    # 2) 清单里按文件名反查
    $manifest = Join-Path $PSScriptRoot '..\data\kindle_manifest.json'
    if (Test-Path -LiteralPath $manifest) {
        $leaf = Split-Path $File -Leaf
        $hit = (Get-Content -LiteralPath $manifest -Raw -Encoding utf8 | ConvertFrom-Json) |
            Where-Object { $_.name -eq $leaf } | Select-Object -First 1
        if ($hit) { return $hit.category }
    }
    return '其他'
}

$plan = @()
foreach ($p in $Path) {
    $f = Get-Item -LiteralPath $p -ErrorAction Stop
    if ($f.PSIsContainer) { throw "$($f.FullName) 是目录；本工具只送单文件" }
    # vfat + iocharset=iso8859-1：非 ASCII 文件名会被写成 "????"
    if ($f.Name -match '[^\x00-\x7F]') {
        throw "文件名含非 ASCII 字符：$($f.Name)。设备会写成 ????，请先改 ASCII 名（中文书名放 dc:title）。"
    }
    $cat = Resolve-Category -File $f.FullName
    if (-not $CategoryDir.ContainsKey($cat)) {
        throw "未知分类 '$cat'。可选：$($CategoryDir.Keys -join ' / ')"
    }
    $plan += [pscustomobject]@{
        file   = $f
        cat    = $cat
        dir    = "$Dest/$($CategoryDir[$cat])"
        remote = "$Dest/$($CategoryDir[$cat])/$($f.Name)"
        sha    = (Get-FileHash -LiteralPath $f.FullName -Algorithm SHA256).Hash.ToLower()
        bytes  = $f.Length
    }
}

$dirs = $plan | ForEach-Object { $_.dir } | Sort-Object -Unique

if ($DryRun) {
    Write-Host "[dry] 将创建：$($dirs -join ', ')"
    $plan | Format-Table @{ n = '分类'; e = { $_.cat } },
        @{ n = 'MB'; e = { [math]::Round($_.bytes / 1MB, 2) } },
        @{ n = '远程路径'; e = { $_.remote } } -AutoSize |
        Out-String -Width 200 | Write-Host
    return
}

$mk = ($dirs | ForEach-Object { "mkdir -p '$_'" }) -join '; '
Invoke-KindleSsh -Command "$mk; echo dirs-ok" | Out-Null

$i = 0
$report = foreach ($item in $plan) {
    $i++
    $tag = "[{0}/{1}] {2}" -f $i, $plan.Count, $item.file.Name
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $ok = $false
    for ($try = 1; $try -le 2 -and -not $ok; $try++) {
        Get-Content -LiteralPath $item.file.FullName -AsByteStream -Raw |
            ssh -o BatchMode=yes kindle "cat > '$($item.remote)'"
        if ($LASTEXITCODE -ne 0) { Write-Warning "$tag 写入失败 (exit $LASTEXITCODE)"; continue }
        $chk = Invoke-KindleSsh -Command "sha256sum '$($item.remote)'; stat -c %s '$($item.remote)'"
        $rh = ($chk[0] -split '\s+')[0]
        $rb = [long]$chk[1]
        $ok = ($rh -eq $item.sha -and $rb -eq $item.bytes)
        if (-not $ok) { Write-Warning "$tag 校验不符（远端 $rh / $rb 字节）" }
    }
    $sw.Stop()
    $secs = [math]::Round($sw.Elapsed.TotalSeconds, 1)
    $mbps = if ($sw.Elapsed.TotalSeconds -gt 0) { [math]::Round(($item.bytes / 1MB) / $sw.Elapsed.TotalSeconds, 2) } else { 0 }
    $state = if ($ok) { 'ok' } else { 'FAIL' }
    Write-Host ("{0}  {1}  {2:N2} MB  {3}s  {4} MB/s  ->  {5}" -f $tag, $state, ($item.bytes / 1MB), $secs, $mbps, $item.remote)
    [pscustomobject]@{
        file = $item.file.Name; category = $item.cat; remote = $item.remote
        ok = $ok; bytes = $item.bytes; sha256 = $item.sha
    }
}

if ($Remove) {
    foreach ($r in $Remove) {
        $gone = Invoke-KindleSsh -AllowFail -Command "find '$Dest' -maxdepth 2 -name '$r' -print -exec rm -f {} \; ; true"
        $hits = @($gone | Where-Object { $_ -like "*$Dest*" })
        if ($hits.Count) { $hits | ForEach-Object { Write-Host "  删除 $_" } }
        else { Write-Host "  $r 不在书库中（跳过删除）" }
        Invoke-KindleSsh -AllowFail -Command "rm -f /mnt/us/koreader/cache/cr3cache/$r.*.cr3; true" | Out-Null
        Invoke-KindleSsh -AllowFail -Command "rm -rf '/mnt/us/koreader/docsettings$Dest/$r.sdr'; true" | Out-Null
        Write-Host "  已清理 $r 的 KOReader 缓存"
    }
}

Invoke-KindleSsh -AllowFail -Command "sync; echo synced" | Out-Null

$good = @($report | Where-Object { $_.ok }).Count
Write-Host ""
Write-Host ("送入 {0} 本，成功 {1} 本。KOReader -> 文件浏览器 -> documents/VisualNovel/<分类拼音>/" -f $report.Count, $good)
$fail = @($report | Where-Object { -not $_.ok })
if ($fail) {
    $fail | Format-Table -AutoSize | Out-String -Width 200 | Write-Host
    exit 1
}
