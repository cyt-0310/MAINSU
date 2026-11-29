# 部署 MAINSU 到 Google Cloud Run（網頁與 API 同一個網址）
# 用法：在 MAINSU-main 資料夾執行
#   powershell -ExecutionPolicy Bypass -File .\deploy-cloudrun.ps1 -ProjectId 你的專案ID
# 再次部署（改了程式）用同一行即可；要換金鑰或寄信密碼時加上 -UpdateSecrets。
param(
    [Parameter(Mandatory = $true)][string]$ProjectId,
    [string]$Region = 'asia-east1',
    [string]$Service = 'mainsu',
    [switch]$UpdateSecrets
)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

function Invoke-Gcloud {
    & gcloud @args
    if ($LASTEXITCODE -ne 0) { throw "gcloud $($args[0]) $($args[1]) 失敗（代碼 $LASTEXITCODE）。" }
}

if (-not (Get-Command gcloud -ErrorAction SilentlyContinue)) {
    Write-Host '找不到 gcloud，正在安裝 Google Cloud CLI……'
    winget install -e --id Google.CloudSDK --accept-source-agreements --accept-package-agreements
    Write-Host '安裝完成。請關閉這個 PowerShell 視窗、開一個新的，再執行一次這個指令。'
    exit 0
}

if (-not (& gcloud auth list --filter=status:ACTIVE --format='value(account)')) {
    Write-Host '請在開啟的瀏覽器登入 Google 帳號……'
    Invoke-Gcloud auth login
}
Invoke-Gcloud config set project $ProjectId --quiet
# 安裝 PyTorch、Docling 與預先下載模型需要較久，放寬雲端打包時間。
Invoke-Gcloud config set builds/timeout 3600 --quiet

Write-Host '啟用 Cloud Run、Cloud Build、Artifact Registry、Secret Manager……'
Invoke-Gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com

$projectNumber = & gcloud projects describe $ProjectId --format='value(projectNumber)'
$runner = "$projectNumber-compute@developer.gserviceaccount.com"
# Source deploys build with the default compute account.
& gcloud projects add-iam-policy-binding $ProjectId --member="serviceAccount:$runner" --role='roles/run.builder' --condition=None --quiet *> $null

# Secrets: read from this computer's saved user settings (same as start-backend.ps1), otherwise ask.
$secrets = [ordered]@{
    'NEON_DATABASE_URL'    = @{ Secret = 'mainsu-neon-database-url'; Prompt = 'Neon PostgreSQL 連線字串' }
    'GEMINI_API_KEY'       = @{ Secret = 'mainsu-gemini-api-key'; Prompt = 'Gemini API 金鑰' }
    'MAINSU_SMTP_USER'     = @{ Secret = 'mainsu-smtp-user'; Prompt = '寄驗證碼用的 Gmail 地址' }
    'MAINSU_SMTP_PASSWORD' = @{ Secret = 'mainsu-smtp-password'; Prompt = 'Gmail 應用程式密碼（16 碼）' }
}
$bindings = @()
foreach ($name in $secrets.Keys) {
    $secret = $secrets[$name].Secret
    $exists = [bool](& gcloud secrets list --filter="name~/$secret`$" --format='value(name)')
    if (-not $exists -or $UpdateSecrets) {
        $value = [Environment]::GetEnvironmentVariable($name, 'Process')
        if (-not $value) { $value = [Environment]::GetEnvironmentVariable($name, 'User') }
        if (-not $value) {
            $secure = Read-Host $secrets[$name].Prompt -AsSecureString
            $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
            try { $value = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer).Trim() }
            finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer) }
            if (-not $value) { throw "$name 沒有輸入。" }
            # Keep it for start-backend.ps1 and later deploys on this computer.
            [Environment]::SetEnvironmentVariable($name, $value, 'User')
        }
        $file = [IO.Path]::GetTempFileName()
        try {
            [IO.File]::WriteAllText($file, $value.Trim())   # no trailing newline
            if ($exists) { Invoke-Gcloud secrets versions add $secret --data-file=$file --quiet }
            else { Invoke-Gcloud secrets create $secret --data-file=$file --replication-policy=automatic --quiet }
        } finally {
            Remove-Item $file -Force
        }
        Write-Host "已儲存密鑰 $secret"
    }
    & gcloud secrets add-iam-policy-binding $secret --member="serviceAccount:$runner" --role='roles/secretmanager.secretAccessor' --quiet *> $null
    $bindings += "$name=${secret}:latest"
}

Write-Host '上傳並在雲端打包（第一次約 20～40 分鐘）……'
# max-instances 1: interview locks and analysis progress live in the server's memory.
# no-cpu-throttling: portfolio analysis keeps running after the upload request has answered.
Invoke-Gcloud run deploy $Service --source . --region $Region --allow-unauthenticated `
    --memory 4Gi --cpu 2 --no-cpu-throttling --min-instances 0 --max-instances 1 `
    --timeout 900 --set-secrets ($bindings -join ',') --quiet

$url = & gcloud run services describe $Service --region $Region --format='value(status.url)'
Write-Host ''
Write-Host "完成！網址：$url"
Write-Host '第一次打開或閒置一段時間後，需要約 1～2 分鐘啟動。'
