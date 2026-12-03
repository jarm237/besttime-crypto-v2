param(
    [string]$ManifestPath = (Join-Path $PSScriptRoot 'data-source-sample-verification-manifest-20261201.json')
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem
Add-Type -AssemblyName System.Net.Http

$runStartedUtc = [DateTime]::UtcNow
$tempRoot = Join-Path $env:TEMP ('besttime-source-verification-' + $runStartedUtc.ToString('yyyyMMddTHHmmssZ'))
New-Item -ItemType Directory -Path $tempRoot -Force | Out-Null

function Get-Sha256 {
    param([Parameter(Mandatory)][string]$Path)
    (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLowerInvariant()
}

function Get-HttpFile {
    param(
        [Parameter(Mandatory)][string]$Url,
        [Parameter(Mandatory)][string]$OutputPath
    )

    $handler = [System.Net.Http.HttpClientHandler]::new()
    $handler.AutomaticDecompression = [System.Net.DecompressionMethods]::None
    $client = [System.Net.Http.HttpClient]::new($handler)
    $client.DefaultRequestHeaders.UserAgent.ParseAdd('besttime-crypto-source-audit/1.0')
    $started = [DateTime]::UtcNow
    try {
        $response = $client.GetAsync($Url, [System.Net.Http.HttpCompletionOption]::ResponseHeadersRead).GetAwaiter().GetResult()
        $status = [int]$response.StatusCode
        if (-not $response.IsSuccessStatusCode) {
            throw "HTTP $status for $Url"
        }
        $input = $response.Content.ReadAsStreamAsync().GetAwaiter().GetResult()
        $output = [System.IO.File]::Create($OutputPath)
        try {
            $input.CopyTo($output)
        }
        finally {
            $output.Dispose()
            $input.Dispose()
        }

        $headers = [ordered]@{}
        foreach ($header in $response.Headers) {
            $headers[$header.Key] = [string]::Join(',', $header.Value)
        }
        foreach ($header in $response.Content.Headers) {
            $headers[$header.Key] = [string]::Join(',', $header.Value)
        }

        [pscustomobject]@{
            url = $Url
            retrieved_started_utc = $started.ToString('o')
            retrieved_completed_utc = [DateTime]::UtcNow.ToString('o')
            http_status = $status
            bytes = (Get-Item -LiteralPath $OutputPath).Length
            sha256 = Get-Sha256 -Path $OutputPath
            headers = [pscustomobject]$headers
        }
    }
    finally {
        $client.Dispose()
        $handler.Dispose()
    }
}

function Get-CurlFile {
    param(
        [Parameter(Mandatory)][string]$Url,
        [Parameter(Mandatory)][string]$OutputPath
    )

    $headersPath = $OutputPath + '.headers.txt'
    $started = [DateTime]::UtcNow
    $curlResult = & curl.exe -sS -L --max-time 60 -A 'besttime-crypto-source-audit/1.0' -D $headersPath -w '%{http_code}|%{size_download}' $Url -o $OutputPath
    if ($LASTEXITCODE -ne 0) {
        throw "curl exit $LASTEXITCODE for $Url"
    }
    $parts = ([string]$curlResult).Split('|')
    $status = [int]$parts[0]
    if ($status -lt 200 -or $status -ge 300) {
        throw "HTTP $status for $Url"
    }
    [pscustomobject]@{
        url = $Url
        retrieved_started_utc = $started.ToString('o')
        retrieved_completed_utc = [DateTime]::UtcNow.ToString('o')
        http_status = $status
        bytes = (Get-Item -LiteralPath $OutputPath).Length
        sha256 = Get-Sha256 -Path $OutputPath
        headers_raw = (Get-Content -Raw -LiteralPath $headersPath).Trim()
    }
}

function Get-ZipTextSummary {
    param(
        [Parameter(Mandatory)][string]$Path,
        [bool]$HasHeader = $true
    )

    $archive = [System.IO.Compression.ZipFile]::OpenRead($Path)
    try {
        $entry = @($archive.Entries | Where-Object { -not $_.FullName.EndsWith('/') })[0]
        $reader = [System.IO.StreamReader]::new($entry.Open())
        try {
            $firstLine = $reader.ReadLine()
            $header = if ($HasHeader) { $firstLine } else { $null }
            $firstData = if ($HasHeader) { $reader.ReadLine() } else { $firstLine }
            $lastData = $firstData
            $rowCount = if ($null -eq $firstData) { 0 } else { 1 }
            while (($line = $reader.ReadLine()) -ne $null) {
                $rowCount++
                $lastData = $line
            }
            [pscustomobject]@{
                member = $entry.FullName
                header = $header
                rows = $rowCount
                first_data = $firstData
                last_data = $lastData
            }
        }
        finally {
            $reader.Dispose()
        }
    }
    finally {
        $archive.Dispose()
    }
}

function Get-ChecksumVerifiedZip {
    param(
        [Parameter(Mandatory)][string]$Name,
        [Parameter(Mandatory)][string]$Url,
        [bool]$HasHeader = $true
    )

    $zipPath = Join-Path $tempRoot ($Name + '.zip')
    $checksumPath = Join-Path $tempRoot ($Name + '.zip.CHECKSUM')
    $download = Get-HttpFile -Url $Url -OutputPath $zipPath
    $checksumDownload = Get-HttpFile -Url ($Url + '.CHECKSUM') -OutputPath $checksumPath
    $publisherText = (Get-Content -Raw -LiteralPath $checksumPath).Trim()
    $publisherHash = ($publisherText -split '\s+')[0].ToLowerInvariant()
    $summary = Get-ZipTextSummary -Path $zipPath -HasHeader $HasHeader
    [pscustomobject]@{
        name = $Name
        download = $download
        checksum_download = $checksumDownload
        publisher_checksum_text = $publisherText
        publisher_hash = $publisherHash
        checksum_match = ($publisherHash -eq $download.sha256)
        content = $summary
    }
}

function Get-GzipTradeSummary {
    param([Parameter(Mandatory)][string]$Path)

    $file = [System.IO.File]::OpenRead($Path)
    $gzip = [System.IO.Compression.GZipStream]::new($file, [System.IO.Compression.CompressionMode]::Decompress)
    $reader = [System.IO.StreamReader]::new($gzip)
    try {
        $header = $reader.ReadLine()
        $first = $reader.ReadLine()
        $last = $first
        $rows = if ($null -eq $first) { 0 } else { 1 }
        $previousLocal = if ($null -eq $first) { 0L } else { [long](($first -split ',')[3]) }
        $nonMonotonic = 0
        while (($line = $reader.ReadLine()) -ne $null) {
            $rows++
            $local = [long](($line -split ',')[3])
            if ($local -lt $previousLocal) {
                $nonMonotonic++
            }
            $previousLocal = $local
            $last = $line
        }
        [pscustomobject]@{
            header = $header
            rows = $rows
            first_data = $first
            last_data = $last
            non_monotonic_local_timestamp_count = $nonMonotonic
            interpretation = 'Ordering sanity check only; not a completeness test.'
        }
    }
    finally {
        $reader.Dispose()
        $gzip.Dispose()
        $file.Dispose()
    }
}

function Get-JsonFile {
    param(
        [Parameter(Mandatory)][string]$Name,
        [Parameter(Mandatory)][string]$Url
    )
    $path = Join-Path $tempRoot ($Name + '.json')
    $download = Get-HttpFile -Url $Url -OutputPath $path
    [pscustomobject]@{
        download = $download
        data = (Get-Content -Raw -LiteralPath $path | ConvertFrom-Json)
    }
}

$spot = @(
    Get-ChecksumVerifiedZip -Name 'BTCUSDT-1d-2024-12' -Url 'https://data.binance.vision/data/spot/monthly/klines/BTCUSDT/1d/BTCUSDT-1d-2024-12.zip' -HasHeader $false
    Get-ChecksumVerifiedZip -Name 'BTCUSDT-1d-2025-01' -Url 'https://data.binance.vision/data/spot/monthly/klines/BTCUSDT/1d/BTCUSDT-1d-2025-01.zip' -HasHeader $false
)

$futures = @(
    Get-ChecksumVerifiedZip -Name 'BTCUSDT-fundingRate-2025-01' -Url 'https://data.binance.vision/data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-fundingRate-2025-01.zip'
    Get-ChecksumVerifiedZip -Name 'BTCUSDT-markPrice-1d-2025-01' -Url 'https://data.binance.vision/data/futures/um/monthly/markPriceKlines/BTCUSDT/1d/BTCUSDT-1d-2025-01.zip'
    Get-ChecksumVerifiedZip -Name 'BTCUSDT-indexPrice-1d-2025-01' -Url 'https://data.binance.vision/data/futures/um/monthly/indexPriceKlines/BTCUSDT/1d/BTCUSDT-1d-2025-01.zip'
    Get-ChecksumVerifiedZip -Name 'BTCUSD_250328-kline-1d-2025-01' -Url 'https://data.binance.vision/data/futures/cm/monthly/klines/BTCUSD_250328/1d/BTCUSD_250328-1d-2025-01.zip'
    Get-ChecksumVerifiedZip -Name 'BTCUSDT-metrics-2025-01-01' -Url 'https://data.binance.vision/data/futures/um/daily/metrics/BTCUSDT/BTCUSDT-metrics-2025-01-01.zip'
)

$metricsPath = Join-Path $tempRoot 'BTCUSDT-metrics-2025-01-01.zip'
$metricsArchive = [System.IO.Compression.ZipFile]::OpenRead($metricsPath)
try {
    $metricsEntry = @($metricsArchive.Entries)[0]
    $metricsReader = [System.IO.StreamReader]::new($metricsEntry.Open())
    try {
        $null = $metricsReader.ReadLine()
        $metricTimes = [System.Collections.Generic.List[datetime]]::new()
        $fileOrder = [System.Collections.Generic.List[string]]::new()
        while (($line = $metricsReader.ReadLine()) -ne $null) {
            $timeText = ($line -split ',')[0]
            $fileOrder.Add($timeText)
            $metricTimes.Add([datetime]::ParseExact($timeText, 'yyyy-MM-dd HH:mm:ss', [Globalization.CultureInfo]::InvariantCulture))
        }
    }
    finally {
        $metricsReader.Dispose()
    }
}
finally {
    $metricsArchive.Dispose()
}
$sortedMetricTimes = @($metricTimes | Sort-Object)
$uniqueMetricTimes = @($sortedMetricTimes | Select-Object -Unique)
$nonFiveMinuteGaps = 0
for ($i = 1; $i -lt $sortedMetricTimes.Count; $i++) {
    if (($sortedMetricTimes[$i] - $sortedMetricTimes[$i - 1]).TotalMinutes -ne 5) {
        $nonFiveMinuteGaps++
    }
}
$sortedText = @($fileOrder | Sort-Object)
$metricsInvariant = [pscustomobject]@{
    expected_5m_rows_for_utc_day = 288
    rows = $metricTimes.Count
    unique_timestamps = $uniqueMetricTimes.Count
    first_sorted = $sortedMetricTimes[0].ToString('o')
    last_sorted = $sortedMetricTimes[-1].ToString('o')
    non_5m_gap_count = $nonFiveMinuteGaps
    file_order_is_chronological = ([string]::Join('|', $fileOrder) -eq [string]::Join('|', $sortedText))
}

$tardisUrl = 'https://datasets.tardis.dev/v1/binance/trades/2019/12/01/BTCUSDT.csv.gz'
$tardisPath = Join-Path $tempRoot 'tardis-binance-trades-2019-12-01-BTCUSDT.csv.gz'
$tardisDownload = Get-HttpFile -Url $tardisUrl -OutputPath $tardisPath
$tardisSummary = Get-GzipTradeSummary -Path $tardisPath

$defiCoins = Get-JsonFile -Name 'defillama-stablecoins' -Url 'https://stablecoins.llama.fi/stablecoins?includePrices=true'
$defiChains = Get-JsonFile -Name 'defillama-stablecoinchains' -Url 'https://stablecoins.llama.fi/stablecoinchains'
$defiAll = Get-JsonFile -Name 'defillama-stablecoincharts-all' -Url 'https://stablecoins.llama.fi/stablecoincharts/all'
$defiTether = Get-JsonFile -Name 'defillama-stablecoin-1' -Url 'https://stablecoins.llama.fi/stablecoin/1'
$defiDates = @($defiAll.data | ForEach-Object { [DateTimeOffset]::FromUnixTimeSeconds([long]$_.date).UtcDateTime })
$defiNonDailyGaps = 0
for ($i = 1; $i -lt $defiDates.Count; $i++) {
    if (($defiDates[$i] - $defiDates[$i - 1]).TotalDays -ne 1) {
        $defiNonDailyGaps++
    }
}
$defiSummary = [pscustomobject]@{
    stablecoin_response_count = $defiCoins.data.peggedAssets.Count
    chain_response_count = $defiChains.data.Count
    global_chart_rows = $defiAll.data.Count
    global_chart_first_date = $defiDates[0].ToString('yyyy-MM-dd')
    global_chart_last_date = $defiDates[-1].ToString('yyyy-MM-dd')
    global_chart_non_daily_gap_count = $defiNonDailyGaps
    tether_ethereum_rows = $defiTether.data.chainBalances.Ethereum.tokens.Count
    interpretation = 'Response-shape and date-grid verification only; not underlying chain completeness.'
}

$coinMetricsSample = Get-JsonFile -Name 'coinmetrics-btc-sample' -Url 'https://community-api.coinmetrics.io/v4/timeseries/asset-metrics?assets=btc&metrics=AdrActCnt,TxCnt&frequency=1d&start_time=2015-01-01&end_time=2015-01-10&page_size=100'
$coinMetricsCatalog = Get-JsonFile -Name 'coinmetrics-btc-catalog' -Url 'https://community-api.coinmetrics.io/v4/catalog-all/assets?assets=btc'
$communityMetrics = @($coinMetricsCatalog.data.data[0].metrics | Where-Object {
    $_.metric -in @('AdrActCnt', 'TxCnt')
} | ForEach-Object {
    $metricName = $_.metric
    $_.frequencies | Where-Object { $_.frequency -eq '1d' } | ForEach-Object {
        [pscustomobject]@{
            metric = $metricName
            frequency = $_.frequency
            min_time = $_.min_time
            max_time = $_.max_time
            community = $_.community
        }
    }
})
$coinMetricsSummary = [pscustomobject]@{
    sample_rows = $coinMetricsSample.data.data.Count
    sample_first = $coinMetricsSample.data.data[0]
    sample_last = $coinMetricsSample.data.data[-1]
    btc_catalog_entry_count = $coinMetricsCatalog.data.data[0].metrics.Count
    selected_metric_entitlements = $communityMetrics
    interpretation = 'Catalog entry count is not a count of Community-entitled metrics.'
}

$alfredHistoricalUrl = 'https://alfred.stlouisfed.org/graph/alfredgraph.csv?id=GDP&cosd=2023-07-01&coed=2023-07-01&vintage_date=2023-10-26'
$alfredCurrentUrl = 'https://alfred.stlouisfed.org/graph/alfredgraph.csv?id=GDP&cosd=2023-07-01&coed=2023-07-01&vintage_date=2026-12-01'
$alfredHistoricalPath = Join-Path $tempRoot 'alfred-gdp-2023q3-vintage-20231026.csv'
$alfredCurrentPath = Join-Path $tempRoot 'alfred-gdp-2023q3-vintage-20261201.csv'
$alfredHistorical = Get-CurlFile -Url $alfredHistoricalUrl -OutputPath $alfredHistoricalPath
$alfredCurrent = Get-CurlFile -Url $alfredCurrentUrl -OutputPath $alfredCurrentPath
$alfredHistoricalCsv = Import-Csv -LiteralPath $alfredHistoricalPath
$alfredCurrentCsv = Import-Csv -LiteralPath $alfredCurrentPath
$alfredSummary = [pscustomobject]@{
    observation_date = $alfredHistoricalCsv[0].observation_date
    vintage_2023_10_26_value = $alfredHistoricalCsv[0].GDP_20231026
    vintage_2026_12_01_value = $alfredCurrentCsv[0].GDP_20261201
    interpretation = 'Revision evidence. Bias follows only for use cases requiring ex-ante information.'
}

$wikiSpecs = @(
    [pscustomobject]@{ name = 'bitcoin-user-2015'; url = 'https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia.org/all-access/user/Bitcoin/daily/2015070100/2015070300' }
    [pscustomobject]@{ name = 'bitcoin-user-2026'; url = 'https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia.org/all-access/user/Bitcoin/daily/2026110100/2026110300' }
    [pscustomobject]@{ name = 'bitcoin-automated-2026'; url = 'https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia.org/all-access/automated/Bitcoin/daily/2026110100/2026110300' }
    [pscustomobject]@{ name = 'bitcoin-cryptocurrency-redirect-user-2026'; url = 'https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia.org/all-access/user/Bitcoin_(cryptocurrency)/daily/2026110100/2026110300' }
    [pscustomobject]@{ name = 'bitcoin-cryptocurrency-redirect-resolution'; url = 'https://en.wikipedia.org/w/api.php?action=query&titles=Bitcoin%20(cryptocurrency)&redirects=1&format=json&formatversion=2' }
)
$wikiResults = foreach ($spec in $wikiSpecs) {
    $response = Get-JsonFile -Name ('wikimedia-' + $spec.name) -Url $spec.url
    $itemsProperty = $response.data.PSObject.Properties['items']
    [pscustomobject]@{
        name = $spec.name
        download = $response.download
        response_summary = if ($null -ne $itemsProperty) {
            [pscustomobject]@{ rows = $response.data.items.Count; items = $response.data.items }
        }
        else {
            $response.data
        }
    }
}

$cftcUrl = 'https://www.cftc.gov/files/dea/history/fut_fin_txt_2026.zip'
$cftcPath = Join-Path $tempRoot 'cftc-fut_fin_txt_2026.zip'
$cftcDownload = Get-HttpFile -Url $cftcUrl -OutputPath $cftcPath
$cftcOut = Join-Path $tempRoot 'cftc-2026'
[System.IO.Compression.ZipFile]::ExtractToDirectory($cftcPath, $cftcOut)
$cftcCsvPath = (Get-ChildItem -LiteralPath $cftcOut -File | Select-Object -First 1).FullName
$cftcRows = Import-Csv -LiteralPath $cftcCsvPath
$cftcDates = @($cftcRows.'Report_Date_as_YYYY-MM-DD' | Sort-Object -Unique)
$cftcBitcoin = @($cftcRows | Where-Object { $_.Market_and_Exchange_Names -match 'BITCOIN' })
$cftcByMarket = @($cftcBitcoin | Group-Object Market_and_Exchange_Names | ForEach-Object {
    $marketDates = @($_.Group.'Report_Date_as_YYYY-MM-DD' | Sort-Object -Unique)
    [pscustomobject]@{
        market = $_.Name
        rows = $_.Count
        distinct_report_dates = $marketDates.Count
        first_report_date = $marketDates[0]
        last_report_date = $marketDates[-1]
        report_types = @($_.Group.FutOnly_or_Combined | Sort-Object -Unique)
    }
})
$cftcSummary = [pscustomobject]@{
    report_family = 'Traders in Financial Futures - Futures Only'
    rows = $cftcRows.Count
    distinct_report_dates = $cftcDates.Count
    first_report_date = $cftcDates[0]
    last_report_date = $cftcDates[-1]
    bitcoin_related_rows = $cftcBitcoin.Count
    bitcoin_market_count = $cftcByMarket.Count
    bitcoin_by_market = $cftcByMarket
    verification_scope = 'FILE_DATE_RANGE_VERIFIED only; not market-universe completeness or release-time PIT.'
}

$manifest = [ordered]@{
    manifest_schema = 'besttime-crypto/source-sample-verification/v1'
    generated_utc = [DateTime]::UtcNow.ToString('o')
    run_started_utc = $runStartedUtc.ToString('o')
    host = [ordered]@{
        powershell = $PSVersionTable.PSVersion.ToString()
        os = [Environment]::OSVersion.VersionString
    }
    scope_note = 'One-off reproducibility audit. This is not a collector or production pipeline.'
    evidence_semantics = [ordered]@{
        execution = 'LOCAL_REPRODUCED_WITH_MANIFEST'
        independence = 'Not an independent third-party reproduction.'
        checksum = 'Integrity of the retrieved publisher object, not historical immutability or PIT.'
    }
    tests = [ordered]@{
        binance_spot = [ordered]@{
            evidence_vector = 'execution=LOCAL_REPRODUCED_WITH_MANIFEST | docs=VERIFIED | coverage=TWO_MONTH_SAMPLE | PIT=UNPROVEN | license=DOC_ONLY'
            documentation_urls = @(
                'https://github.com/binance/binance-public-data/',
                'https://github.com/binance/binance-public-data/blob/master/TERMS_AND_CONDITIONS.md'
            )
            files = $spot
        }
        binance_futures = [ordered]@{
            evidence_vector = 'execution=LOCAL_REPRODUCED_WITH_MANIFEST | docs=VERIFIED | coverage=FIVE_FILE_SAMPLE | PIT=UNPROVEN | license=DOC_ONLY'
            documentation_urls = @(
                'https://github.com/binance/binance-public-data/',
                'https://github.com/binance/binance-public-data/blob/master/TERMS_AND_CONDITIONS.md'
            )
            files = $futures
            metrics_5m_invariant = $metricsInvariant
        }
        tardis = [ordered]@{
            evidence_vector = 'execution=LOCAL_REPRODUCED_WITH_MANIFEST | docs=VERIFIED | coverage=ONE_DAY_SAMPLE | PIT=CAPTURE_TIME_ONLY | license=DOC_ONLY'
            documentation_urls = @(
                'https://docs.tardis.dev/downloadable-csv-files/overview',
                'https://docs.tardis.dev/historical-data-details/binance'
            )
            download = $tardisDownload
            content = $tardisSummary
        }
        defillama_stablecoins = [ordered]@{
            evidence_vector = 'execution=LOCAL_REPRODUCED_WITH_MANIFEST | docs=VERIFIED | coverage=RESPONSE_DATE_GRID_ONLY | PIT=UNPROVEN | license=UNREVIEWED'
            documentation_urls = @('https://api-docs.defillama.com/')
            downloads = @($defiCoins.download, $defiChains.download, $defiAll.download, $defiTether.download)
            summary = $defiSummary
        }
        coinmetrics_community = [ordered]@{
            evidence_vector = 'execution=LOCAL_REPRODUCED_WITH_MANIFEST | docs=VERIFIED | coverage=TWO_METRIC_SAMPLE | PIT=UNPROVEN | license=DOC_ONLY'
            documentation_urls = @(
                'https://docs.coinmetrics.io/getting-started',
                'https://docs.coinmetrics.io/network-data/network-data-overview/addresses'
            )
            downloads = @($coinMetricsSample.download, $coinMetricsCatalog.download)
            summary = $coinMetricsSummary
        }
        fred_alfred = [ordered]@{
            evidence_vector = 'execution=LOCAL_REPRODUCED_WITH_MANIFEST | docs=VERIFIED | coverage=ONE_OBSERVATION_TWO_VINTAGES | PIT=DATE_LEVEL | license=SERIES_SPECIFIC'
            documentation_urls = @(
                'https://fred.stlouisfed.org/docs/api/fred/realtime_period.html',
                'https://fred.stlouisfed.org/docs/api/api_key.html',
                'https://fred.stlouisfed.org/docs/api/terms_of_use.html'
            )
            downloads = @($alfredHistorical, $alfredCurrent)
            summary = $alfredSummary
        }
        wikimedia_pageviews = [ordered]@{
            evidence_vector = 'execution=LOCAL_REPRODUCED_WITH_MANIFEST | docs=VERIFIED | coverage=TWO_DATE_WINDOWS_ONE_TITLE | PIT=API_HISTORY_ONLY | license=DOC_ONLY'
            documentation_urls = @(
                'https://doc.wikimedia.org/generated-data-platform/aqs/analytics-api/concepts/page-views.html',
                'https://doc.wikimedia.org/generated-data-platform/aqs/analytics-api/documentation/getting-started.html'
            )
            requests = $wikiResults
            interpretation = 'user means user-classified traffic, not proven human or investor attention.'
        }
        cftc_tff = [ordered]@{
            evidence_vector = 'execution=LOCAL_REPRODUCED_WITH_MANIFEST | docs=VERIFIED | coverage=FILE_DATE_RANGE_VERIFIED | PIT=REPORT_DATE_ONLY | license=PUBLIC_SOURCE_DOC_ONLY'
            documentation_urls = @(
                'https://www.cftc.gov/MarketReports/CommitmentsofTraders/index.htm',
                'https://www.cftc.gov/MarketReports/CommitmentsofTraders/ReleaseSchedule/index.htm',
                'https://www.cftc.gov/PressRoom/PressReleases/9316-26'
            )
            download = $cftcDownload
            summary = $cftcSummary
        }
    }
}

$json = $manifest | ConvertTo-Json -Depth 30
[System.IO.File]::WriteAllText($ManifestPath, $json, [System.Text.UTF8Encoding]::new($false))

[pscustomobject]@{
    manifest_path = (Resolve-Path -LiteralPath $ManifestPath).Path
    manifest_sha256 = Get-Sha256 -Path $ManifestPath
    temp_evidence_path = $tempRoot
    tests = $manifest.tests.Count
    generated_utc = $manifest.generated_utc
}
