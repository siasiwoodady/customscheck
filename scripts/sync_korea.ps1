# CustomsCheck 공식 DB 동기화 스크립트 (국내 IP / Windows PowerShell 5.1 전용)
# 식품안전나라 I2715 API로 PROHIBITED_PRODUCTS와 PROHIBITED_INGREDIENTS를 함께 갱신합니다.
# 주의: API 키는 절대 이 파일에 적지 말고 환경변수 $env:FOODSAFETY_API_KEY 로 전달하세요.
param(
  [switch]$DryRun,
  [switch]$PushToGitHub,
  [string]$Repo = "siasiwoodady/customscheck",
  [string]$Branch = "main"
)

$ErrorActionPreference = "Stop"

$apiKey = $env:FOODSAFETY_API_KEY
if ([string]::IsNullOrWhiteSpace($apiKey)) {
  throw "환경변수 FOODSAFETY_API_KEY 가 설정되지 않았습니다."
}
$apiKey = $apiKey.Trim()

$serviceId = if ([string]::IsNullOrWhiteSpace($env:FOODSAFETY_SERVICE_ID)) { "I2715" } else { $env:FOODSAFETY_SERVICE_ID.Trim() }
$root = if ([string]::IsNullOrWhiteSpace($env:CUSTOMSCHECK_ROOT)) { Split-Path -Parent $PSScriptRoot } else { $env:CUSTOMSCHECK_ROOT.Trim() }
$htmlPath = Join-Path $root "index.html"
$dbPath = Join-Path $root "db\mfds_products.json"
$overridesPath = Join-Path $root "db\manual_overrides.json"
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)

if (-not (Test-Path -LiteralPath $htmlPath)) {
  throw "index.html 파일을 찾을 수 없습니다: $htmlPath"
}

function Clean-Text([object]$Value) {
  if ($null -eq $Value) { return "" }
  $s = [string]$Value
  $s = $s.Normalize([System.Text.NormalizationForm]::FormKC)
  $s = $s -replace "[\u00A0\r\n\t]+", " "
  $s = $s -replace " {2,}", " "
  return $s.Trim()
}

function Clean-ProductName([string]$Raw) {
  $s = Clean-Text $Raw
  $s = $s -replace "\s*[\(\[]\s*[\)\]]\s*", " "
  $s = $s -replace " {2,}", " "
  return $s.Trim(" ,;/-".ToCharArray())
}

$genericIgnore = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)
@(
  "collagen","extract","powder","oil","root","seed","leaf","bark","herb","acid","salt","hcl",
  "water","sugar","vitamin","mineral","protein","amino","peptide","bovine","porcine","ovine",
  "animal","plant","fruit","berry","tea","coffee","honey","gum",
  "젤리","분말","추출물","콜라겐","단백질","비타민","소","돼지","우피","우골"
) | ForEach-Object { [void]$genericIgnore.Add($_) }

$qualifierKeywords = @("bovine","porcine","ovine","animal","cattle","pig","cow","우피","우골","소","돼지","유래","추출")
$noiseRegex = '^(불검출|미검출|해당없음|없음|기타|미확인|n/a|none|-)$'

function Split-TopLevelList([string]$RawList) {
  $parts = New-Object 'System.Collections.Generic.List[string]'
  $sb = New-Object System.Text.StringBuilder
  $depth = 0
  $n = $RawList.Length
  for ($i = 0; $i -lt $n; $i++) {
    $ch = $RawList[$i]
    if ($ch -eq '(' -or $ch -eq '[') {
      $depth++
      [void]$sb.Append($ch)
      continue
    }
    if ($ch -eq ')' -or $ch -eq ']') {
      if ($depth -gt 0) { $depth-- }
      [void]$sb.Append($ch)
      continue
    }
    if ($depth -eq 0 -and ($ch -eq ';' -or $ch -eq ',')) {
      # 숫자 사이의 쉼표(1,3-DMAA, 2,4-DNP 등)는 분리하지 않음
      $prevIsDigit = ($i -gt 0 -and [char]::IsDigit($RawList[$i - 1]))
      $nextIsDigit = (($i + 1) -lt $n -and [char]::IsDigit($RawList[$i + 1]))
      if ($ch -eq ',' -and $prevIsDigit -and $nextIsDigit) {
        [void]$sb.Append($ch)
        continue
      }
      $val = $sb.ToString().Trim()
      if ($val.Length -gt 0) { $parts.Add($val) }
      $sb.Clear() | Out-Null
      continue
    }
    [void]$sb.Append($ch)
  }
  $last = $sb.ToString().Trim()
  if ($last.Length -gt 0) { $parts.Add($last) }
  return $parts
}

function Extract-Ingredients([string]$RawList) {
  $out = New-Object 'System.Collections.Generic.List[string]'
  if ([string]::IsNullOrWhiteSpace($RawList)) { return $out }

  $parts = Split-TopLevelList $RawList
  foreach ($part in $parts) {
    $token = (Clean-Text $part).Trim(" ,;/-'".ToCharArray())
    if ([string]::IsNullOrWhiteSpace($token)) { continue }
    if ($token.Length -lt 2 -or $token.Length -gt 60) { continue }
    if ($token -match '^[\d\s\.\-\+/]+$') { continue }
    if ($token -match $noiseRegex) { continue }
    if ($token -match '(오염\s*가능성|가능성|우려|함유|검출\s*우려|기준\s*초과|미표시|알레르기)') { continue }

    $m = [regex]::Match($token, '^([^(]+?)\s*\(([^()]+)\)$')
    if ($m.Success) {
      $outer = (Clean-Text $m.Groups[1].Value).Trim(" ,;/-'".ToCharArray())
      $inner = (Clean-Text $m.Groups[2].Value).Trim(" ,;/-'".ToCharArray())
      $innerLower = $inner.ToLowerInvariant()
      $hasQualifier = $false
      foreach ($q in $qualifierKeywords) {
        if ($innerLower.Contains($q)) { $hasQualifier = $true; break }
      }
      if ($hasQualifier) {
        if (-not $genericIgnore.Contains($token)) {
          $out.Add($token)
        }
      } else {
        if ($outer.Length -ge 3 -and $outer.Length -le 60 -and $outer -notmatch '^[\d\s\.\-\+/]+$' -and $outer -notmatch $noiseRegex -and -not $genericIgnore.Contains($outer)) {
          $out.Add($outer)
        }
        # 괄호 안도 쉼표로 분리될 수 있으므로 재귀 처리
        foreach ($sub in (Split-TopLevelList $inner)) {
          $subClean = (Clean-Text $sub).Trim(" ,;/-'".ToCharArray())
          if ($subClean.Length -ge 3 -and $subClean.Length -le 60 -and $subClean -notmatch '^[\d\s\.\-\+/]+$' -and $subClean -notmatch $noiseRegex -and -not $genericIgnore.Contains($subClean)) {
            $out.Add($subClean)
          }
        }
      }
    } else {
      # 짝이 맞지 않는 괄호 조각은 제외
      $openCnt = ([regex]::Matches($token, '\(')).Count
      $closeCnt = ([regex]::Matches($token, '\)')).Count
      if ($openCnt -ne $closeCnt) { continue }
      if (-not $genericIgnore.Contains($token)) {
        $out.Add($token)
      }
    }
  }
  return $out
}

function Find-JsArraySpan([string]$Html, [string]$ConstName) {
  $declRegex = [regex]::new("const\s+$([regex]::Escape($ConstName))\s*=\s*\[")
  $m = $declRegex.Match($Html)
  if (-not $m.Success) { throw "HTML에서 const $ConstName 배열 선언을 찾지 못했습니다." }

  $startIdx = $m.Index
  $bodyStart = $m.Index + $m.Length
  $i = $bodyStart
  $n = $Html.Length
  $depth = 1

  while ($i -lt $n -and $depth -gt 0) {
    $ch = $Html[$i]
    if ($ch -eq '/' -and ($i + 1) -lt $n -and $Html[$i + 1] -eq '/') {
      $i += 2
      while ($i -lt $n -and $Html[$i] -ne "`n") { $i++ }
      continue
    }
    if ($ch -eq '/' -and ($i + 1) -lt $n -and $Html[$i + 1] -eq '*') {
      $i += 2
      while (($i + 1) -lt $n -and -not ($Html[$i] -eq '*' -and $Html[$i + 1] -eq '/')) { $i++ }
      $i += 2
      continue
    }
    if ($ch -eq '"' -or $ch -eq "'") {
      $quote = $ch
      $i++
      while ($i -lt $n) {
        if ($Html[$i] -eq '\' -and ($i + 1) -lt $n) { $i += 2; continue }
        if ($Html[$i] -eq $quote) { $i++; break }
        $i++
      }
      continue
    }
    if ($ch -eq '[') { $depth++ }
    elseif ($ch -eq ']') {
      $depth--
      if ($depth -eq 0) {
        $bodyEnd = $i
        $j = $i + 1
        while ($j -lt $n -and ($Html[$j] -eq ' ' -or $Html[$j] -eq "`t")) { $j++ }
        if ($j -lt $n -and $Html[$j] -eq ';') {
          return @{ Start = $startIdx; End = $j + 1; Body = $Html.Substring($bodyStart, $bodyEnd - $bodyStart) }
        }
        throw "const $ConstName 배열의 닫는 세미콜론(;)을 찾지 못했습니다."
      }
    }
    $i++
  }
  throw "const $ConstName 배열의 닫는 대괄호(])를 찾지 못했습니다."
}

function Extract-JsStringArray([string]$Html, [string]$ConstName) {
  $span = Find-JsArraySpan $Html $ConstName
  $body = $span.Body
  $strings = New-Object 'System.Collections.Generic.List[string]'
  $i = 0
  $n = $body.Length

  while ($i -lt $n) {
    $ch = $body[$i]
    if ($ch -eq '/' -and ($i + 1) -lt $n -and $body[$i + 1] -eq '/') {
      $i += 2
      while ($i -lt $n -and $body[$i] -ne "`n") { $i++ }
      continue
    }
    if ($ch -eq '/' -and ($i + 1) -lt $n -and $body[$i + 1] -eq '*') {
      $i += 2
      while (($i + 1) -lt $n -and -not ($body[$i] -eq '*' -and $body[$i + 1] -eq '/')) { $i++ }
      $i += 2
      continue
    }
    if ($ch -eq '"' -or $ch -eq "'") {
      $quote = $ch
      $i++
      $sb = New-Object System.Text.StringBuilder
      while ($i -lt $n) {
        $c = $body[$i]
        if ($c -eq '\' -and ($i + 1) -lt $n) {
          $nxt = $body[$i + 1]
          switch ($nxt) {
            'n' { [void]$sb.Append("`n") }
            'r' { [void]$sb.Append("`r") }
            't' { [void]$sb.Append("`t") }
            'u' {
              if (($i + 5) -lt $n) {
                $hex = $body.Substring($i + 2, 4)
                $code = 0
                if ([int]::TryParse($hex, [System.Globalization.NumberStyles]::HexNumber, $null, [ref]$code)) {
                  [void]$sb.Append([char]$code)
                  $i += 6
                  continue
                }
              }
              [void]$sb.Append($nxt)
            }
            default { [void]$sb.Append($nxt) }
          }
          $i += 2
          continue
        }
        if ($c -eq $quote) { $i++; break }
        [void]$sb.Append($c)
        $i++
      }
      $val = $sb.ToString().Trim()
      if ($val.Length -gt 0) { $strings.Add($val) }
      continue
    }
    $i++
  }
  return $strings
}

function Escape-JsString([string]$Value) {
  $sb = New-Object System.Text.StringBuilder
  [void]$sb.Append('"')
  foreach ($ch in $Value.ToCharArray()) {
    switch ([int]$ch) {
      0x22 { [void]$sb.Append('\"') }
      0x5C { [void]$sb.Append('\\') }
      0x08 { [void]$sb.Append('\b') }
      0x0C { [void]$sb.Append('\f') }
      0x0A { [void]$sb.Append('\n') }
      0x0D { [void]$sb.Append('\r') }
      0x09 { [void]$sb.Append('\t') }
      default {
        if ([int]$ch -lt 0x20) {
          [void]$sb.Append(('\u{0:x4}' -f [int]$ch))
        } else {
          [void]$sb.Append($ch)
        }
      }
    }
  }
  [void]$sb.Append('"')
  return $sb.ToString()
}

function Replace-JsStringArray([string]$Html, [string]$ConstName, [string[]]$Items, [int]$ItemsPerLine = 5) {
  if ($null -eq $Items -or $Items.Count -eq 0) {
    throw "안전장치 작동: $ConstName 교체 목록이 비어 있어 기존 HTML을 유지합니다."
  }
  $span = Find-JsArraySpan $Html $ConstName
  $sb = New-Object System.Text.StringBuilder
  [void]$sb.Append("const $ConstName = [`n")
  for ($idx = 0; $idx -lt $Items.Count; $idx += $ItemsPerLine) {
    $end = [Math]::Min($idx + $ItemsPerLine - 1, $Items.Count - 1)
    $chunk = @()
    for ($k = $idx; $k -le $end; $k++) {
      $chunk += (Escape-JsString $Items[$k])
    }
    $line = "      " + ($chunk -join ", ")
    if ($end -lt ($Items.Count - 1)) { $line += "," }
    [void]$sb.Append($line + "`n")
  }
  [void]$sb.Append("    ];")
  $updated = $Html.Substring(0, $span.Start) + $sb.ToString() + $Html.Substring($span.End)
  if ($updated.ToLowerInvariant().IndexOf("</html>") -lt 0) {
    throw "안전장치 작동: $ConstName 교체 후 </html> 태그가 손실되었습니다."
  }
  return $updated
}

function Merge-NameLists([string[]]$Existing, [string[]]$Added, [string[]]$AlwaysInclude, [string[]]$AlwaysExclude) {
  $includeSet = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)
  foreach ($x in $AlwaysInclude) { $c = Clean-Text $x; if ($c.Length -gt 0) { [void]$includeSet.Add($c) } }

  $excludeSet = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)
  foreach ($x in $AlwaysExclude) {
    $c = Clean-Text $x
    if ($c.Length -gt 0 -and -not $includeSet.Contains($c)) { [void]$excludeSet.Add($c) }
  }

  $map = New-Object 'System.Collections.Generic.Dictionary[string,string]' ([System.StringComparer]::OrdinalIgnoreCase)
  foreach ($list in @($Existing, $Added, $AlwaysInclude)) {
    foreach ($raw in $list) {
      $c = Clean-Text $raw
      if ($c.Length -lt 2) { continue }
      if ($excludeSet.Contains($c)) { continue }
      if (-not $map.ContainsKey($c)) { $map[$c] = $c }
    }
  }
  $arr = @($map.Values)
  [System.Array]::Sort($arr, [System.StringComparer]::OrdinalIgnoreCase)
  return $arr
}

# 1. Fetch all pages from FoodSafetyKorea I2715
$pageSize = 1000
$maxPages = 50
$encodedKey = [System.Uri]::EscapeDataString($apiKey)
$allRows = New-Object 'System.Collections.Generic.List[object]'
$totalCount = $null

Write-Host "식품안전나라 $serviceId 데이터 수집 시작..."
for ($page = 1; $page -le $maxPages; $page++) {
  $startIdx = ($page - 1) * $pageSize + 1
  $endIdx = $page * $pageSize
  $url = "https://openapi.foodsafetykorea.go.kr/api/$encodedKey/$serviceId/json/$startIdx/$endIdx"
  $resp = Invoke-RestMethod -Uri $url -TimeoutSec 45
  $section = $resp.$serviceId
  if ($null -eq $section) {
    $rootCode = if ($resp.RESULT) { $resp.RESULT.CODE } else { "UNKNOWN" }
    $rootMsg = if ($resp.RESULT) { $resp.RESULT.MSG } else { "응답 형식 오류" }
    throw "식품안전나라 API($serviceId) 오류 [$rootCode]: $rootMsg"
  }
  $code = [string]$section.RESULT.CODE
  if ($code -eq "INFO-200") { break }
  if ($code -and $code -ne "INFO-000") {
    throw "식품안전나라 API($serviceId) 오류 [$code]: $($section.RESULT.MSG)"
  }
  if ($null -ne $section.total_count -and ([string]$section.total_count) -match '^\d+$') {
    $totalCount = [int]$section.total_count
  }
  $rows = @($section.row)
  if ($rows.Count -eq 0) { break }
  foreach ($r in $rows) { $allRows.Add($r) }
  Write-Host ("  페이지 {0}: {1}~{2} 수신 ({3}건 / 누적 {4}건 / 전체 {5}건)" -f $page, $startIdx, $endIdx, $rows.Count, $allRows.Count, $totalCount)

  if ($null -ne $totalCount -and $allRows.Count -ge $totalCount) { break }
  if ($rows.Count -lt $pageSize) { break }
}

if ($allRows.Count -eq 0) {
  throw "식품안전나라 API($serviceId)에서 수신된 데이터가 없습니다."
}

# 2. Normalize records, products, ingredients
$records = New-Object 'System.Collections.Generic.List[hashtable]'
$prodSet = New-Object 'System.Collections.Generic.Dictionary[string,string]' ([System.StringComparer]::OrdinalIgnoreCase)
$ingSet = New-Object 'System.Collections.Generic.Dictionary[string,string]' ([System.StringComparer]::OrdinalIgnoreCase)

foreach ($row in $allRows) {
  $pName = Clean-ProductName ([string]$row.PRDT_NM)
  if ($pName.Length -lt 2) { continue }

  $ingRaw = Clean-Text $row.INGR_NM_LST
  $records.Add([ordered]@{
    productName         = $pName
    manufacturer        = Clean-Text $row.MUFC_NM
    country             = Clean-Text $row.MUFC_CNTRY_NM
    detectedIngredients = $ingRaw
    blockedAt           = Clean-Text $row.STT_YMD
    blockEndAt          = Clean-Text $row.END_YMD
    updatedAt           = Clean-Text $row.LAST_UPDT_DTM
  })

  if (-not $prodSet.ContainsKey($pName)) { $prodSet[$pName] = $pName }

  foreach ($ing in (Extract-Ingredients $ingRaw)) {
    if (-not $ingSet.ContainsKey($ing)) { $ingSet[$ing] = $ing }
  }
}

$productNames = @($prodSet.Values)
[System.Array]::Sort($productNames, [System.StringComparer]::OrdinalIgnoreCase)
$ingredientNames = @($ingSet.Values)
[System.Array]::Sort($ingredientNames, [System.StringComparer]::OrdinalIgnoreCase)

# 3. Load manual overrides
$prodInclude = @(); $prodExclude = @(); $ingInclude = @(); $ingExclude = @()
if (Test-Path -LiteralPath $overridesPath) {
  $ov = (Get-Content -LiteralPath $overridesPath -Raw -Encoding UTF8) | ConvertFrom-Json
  if ($ov.products) {
    if ($ov.products.alwaysInclude) { $prodInclude = @($ov.products.alwaysInclude) }
    if ($ov.products.alwaysExclude) { $prodExclude = @($ov.products.alwaysExclude) }
  }
  if ($ov.ingredients) {
    if ($ov.ingredients.alwaysInclude) { $ingInclude = @($ov.ingredients.alwaysInclude) }
    if ($ov.ingredients.alwaysExclude) { $ingExclude = @($ov.ingredients.alwaysExclude) }
  }
}

# 4. Read & merge with existing index.html
$html = [System.IO.File]::ReadAllText($htmlPath, $utf8NoBom)
$existingProducts = @(Extract-JsStringArray $html "PROHIBITED_PRODUCTS")
$existingIngredients = @(Extract-JsStringArray $html "PROHIBITED_INGREDIENTS")

$mergedProducts = Merge-NameLists $existingProducts $productNames $prodInclude $prodExclude
$mergedIngredients = Merge-NameLists $existingIngredients $ingredientNames $ingInclude $ingExclude

if ($prodExclude.Count -eq 0 -and $mergedProducts.Count -lt $existingProducts.Count) {
  throw "안전장치 작동: 병합된 제품 수가 기존보다 적습니다 ($($existingProducts.Count) -> $($mergedProducts.Count))."
}
if ($ingExclude.Count -eq 0 -and $mergedIngredients.Count -lt $existingIngredients.Count) {
  throw "안전장치 작동: 병합된 원료성분 수가 기존보다 적습니다 ($($existingIngredients.Count) -> $($mergedIngredients.Count))."
}

$existingIngSet = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)
foreach ($x in $existingIngredients) { [void]$existingIngSet.Add((Clean-Text $x)) }
$newIngredients = @($mergedIngredients | Where-Object { -not $existingIngSet.Contains($_) })

$existingProdSet = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)
foreach ($x in $existingProducts) { [void]$existingProdSet.Add((Clean-Text $x)) }
$newProducts = @($mergedProducts | Where-Object { -not $existingProdSet.Contains($_) })

Write-Host ""
Write-Host "=== 동기화 집계 ==="
Write-Host ("API 전체 행: {0}건 (total_count={1})" -f $records.Count, $totalCount)
Write-Host ("PROHIBITED_PRODUCTS: {0} -> {1}개 (+{2}개 신규)" -f $existingProducts.Count, $mergedProducts.Count, $newProducts.Count)
Write-Host ("PROHIBITED_INGREDIENTS: {0} -> {1}개 (+{2}개 신규)" -f $existingIngredients.Count, $mergedIngredients.Count, $newIngredients.Count)
Write-Host "신규 원료성분 샘플 (최대 30개):"
$newIngredients | Select-Object -First 30 | ForEach-Object { Write-Host "  - $_" }
Write-Host "신규 제품명 샘플 (최대 10개):"
$newProducts | Select-Object -First 10 | ForEach-Object { Write-Host "  - $_" }

if ($DryRun) {
  Write-Host "`n[DRY-RUN] 파일은 수정하지 않았습니다."
  exit 0
}

# 5. Write updated index.html and db/mfds_products.json
$nowUtc = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
$updatedHtml = Replace-JsStringArray $html "PROHIBITED_PRODUCTS" $mergedProducts 5
$updatedHtml = Replace-JsStringArray $updatedHtml "PROHIBITED_INGREDIENTS" $mergedIngredients 6

$metaRegex = [regex]::new('(?s)const\s+DB_SYNC_META\s*=\s*(\{.*?\});')
$metaMatch = $metaRegex.Match($updatedHtml)
if (-not $metaMatch.Success) {
  throw "HTML에서 DB_SYNC_META 객체를 찾지 못했습니다."
}
$metaObj = $metaMatch.Groups[1].Value | ConvertFrom-Json
$lawChecked = if ($null -ne $metaObj.lawCheckedAt) { $metaObj.lawCheckedAt } else { $null }
$lawChanged = if ($null -ne $metaObj.lawChanged) { [bool]$metaObj.lawChanged } else { $false }

$newMeta = [ordered]@{
  syncedAt             = $nowUtc
  ingredientsUpdatedAt = $nowUtc
  productsUpdatedAt    = $nowUtc
  lawCheckedAt         = $lawChecked
  lawChanged           = $lawChanged
}
$metaJson = ($newMeta | ConvertTo-Json -Depth 3) -replace "`r`n", "`n"
$metaLines = $metaJson -split "`n"
$metaIndented = (@($metaLines[0]) + ($metaLines[1..($metaLines.Count - 1)] | ForEach-Object { "    $_" })) -join "`n"
$updatedHtml = $updatedHtml.Substring(0, $metaMatch.Index) + "const DB_SYNC_META = $metaIndented;" + $updatedHtml.Substring($metaMatch.Index + $metaMatch.Length)

if ($updatedHtml.ToLowerInvariant().IndexOf("</html>") -lt 0) {
  throw "안전장치 작동: 최종 HTML에 </html> 태그가 없습니다."
}
[System.IO.File]::WriteAllText($htmlPath, $updatedHtml, $utf8NoBom)

$snapshot = [ordered]@{
  schemaVersion       = 2
  source              = "식품의약품안전처 해외직구 위해식품 차단정보 (식품안전나라 I2715)"
  sourceUrl           = "https://www.foodsafetykorea.go.kr/api/openApiInfo.do?menu_grp=MENU_GRP31&menu_no=661&show_cnt=10&start_idx=1&svc_no=I2715"
  serviceId           = $serviceId
  syncedAt            = $nowUtc
  totalCount          = $records.Count
  productNameCount    = $productNames.Count
  ingredientNameCount = $ingredientNames.Count
  productNames        = $productNames
  ingredientNames     = $ingredientNames
  records             = $records
}
$snapshotDir = Split-Path -Parent $dbPath
if (-not (Test-Path -LiteralPath $snapshotDir)) { New-Item -ItemType Directory -Path $snapshotDir -Force | Out-Null }
$snapshotJson = $snapshot | ConvertTo-Json -Depth 5 -Compress
[System.IO.File]::WriteAllText($dbPath, $snapshotJson + "`n", $utf8NoBom)

Write-Host "`n저장 완료: index.html 및 db/mfds_products.json (syncedAt=$nowUtc)"

# 6. Optional GitHub push via plugin gh.cmd
if ($PushToGitHub) {
  $gh = "C:\Users\김흥곤\.gemini\config\plugins\github\skills\github\scripts\gh.cmd"
  if (-not (Test-Path -LiteralPath $gh)) { throw "gh.cmd를 찾을 수 없습니다: $gh" }
  $tmpDir = Join-Path ([System.IO.Path]::GetTempPath()) ("cc_sync_" + [Guid]::NewGuid().ToString("N"))
  New-Item -ItemType Directory -Path $tmpDir | Out-Null
  try {
    $headSha = ((& $gh api "repos/$Repo/git/ref/heads/$Branch") | ConvertFrom-Json).object.sha
    $baseTreeSha = ((& $gh api "repos/$Repo/git/commits/$headSha") | ConvertFrom-Json).tree.sha
    $targets = @("index.html", "db/mfds_products.json", "scripts/sync_korea.ps1")
    $treeEntries = @()
    foreach ($rel in $targets) {
      $full = Join-Path $root ($rel.Replace("/", "\"))
      $b64 = [Convert]::ToBase64String([System.IO.File]::ReadAllBytes($full))
      $bf = Join-Path $tmpDir "blob.json"
      [System.IO.File]::WriteAllText($bf, (@{ content = $b64; encoding = "base64" } | ConvertTo-Json -Compress), $utf8NoBom)
      $sha = ((& $gh api -X POST "repos/$Repo/git/blobs" --input $bf) | ConvertFrom-Json).sha
      if ($LASTEXITCODE -ne 0) { throw "Blob 업로드 실패: $rel" }
      $treeEntries += @{ path = $rel; mode = "100644"; type = "blob"; sha = $sha }
    }
    $tf = Join-Path $tmpDir "tree.json"
    [System.IO.File]::WriteAllText($tf, (@{ base_tree = $baseTreeSha; tree = $treeEntries } | ConvertTo-Json -Depth 5 -Compress), $utf8NoBom)
    $newTreeSha = ((& $gh api -X POST "repos/$Repo/git/trees" --input $tf) | ConvertFrom-Json).sha
    $cf = Join-Path $tmpDir "commit.json"
    [System.IO.File]::WriteAllText($cf, (@{ message = "chore: 식품안전나라 I2715 공식 DB 동기화 (제품·위해성분 자동 반영)"; tree = $newTreeSha; parents = @($headSha) } | ConvertTo-Json -Compress), $utf8NoBom)
    $newCommit = (& $gh api -X POST "repos/$Repo/git/commits" --input $cf) | ConvertFrom-Json
    $rf = Join-Path $tmpDir "ref.json"
    [System.IO.File]::WriteAllText($rf, (@{ sha = $newCommit.sha } | ConvertTo-Json -Compress), $utf8NoBom)
    $null = & $gh api -X PATCH "repos/$Repo/git/refs/heads/$Branch" --input $rf
    if ($LASTEXITCODE -ne 0) { throw "브랜치 업데이트 실패" }
    Write-Host "GitHub 푸시 완료: $($newCommit.html_url)"
  } finally {
    if (Test-Path -LiteralPath $tmpDir) { Remove-Item -Recurse -Force $tmpDir }
  }
}
