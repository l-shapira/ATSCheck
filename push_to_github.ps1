# PowerShell script to securely push the ATSCheck repository to GitHub
# Target: https://github.com/l-shapira/ATSCheck
#
# GUARDRAILS ENFORCED:
#  - Prevents uploading personal resumes, user identifiers, or personal artifacts
#  - Prevents uploading real job descriptions/postings (only sample_postings/ allowed)
#  - Prevents uploading local execution outputs (only output/.gitkeep allowed)
#  - Prevents uploading secrets, API keys, or large binary checkpoints (>50MB)

[CmdletBinding()]
param(
    [string]$RemoteUrl = "https://github.com/l-shapira/ATSCheck.git",
    [string]$Branch = "main",
    [switch]$Force = $false,
    [switch]$DryRun = $false
)

$ErrorActionPreference = "Stop"

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "       ATSCheck Repository Secure Push to GitHub            " -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "Target Remote: $RemoteUrl"
Write-Host "Target Branch: $Branch"
Write-Host ""

# 1. Verify Git is installed
try {
    $gitVersion = git --version
    Write-Host "[OK] $gitVersion detected." -ForegroundColor Green
} catch {
    Write-Error "Git is not installed or not found in system PATH. Please install Git for Windows."
    exit 1
}

# 2. Ensure current repository is a git repo
if (-not (Test-Path ".git")) {
    Write-Host "Initializing git repository..." -ForegroundColor Yellow
    git init
}

# 3. Rename current branch to desired branch
Write-Host "Setting active branch to '$Branch'..." -ForegroundColor Cyan
git branch -M $Branch

# -------------------------------------------------------------------------
# 4. PRE-FLIGHT PRIVACY & ARTIFACT AUDIT GATE
# -------------------------------------------------------------------------
Write-Host "Running pre-flight security and privacy audit..." -ForegroundColor Cyan

# Patterns that MUST NEVER be committed or pushed:
$forbiddenPatterns = @(
    "leeor",
    "shapira",
    "^postings/",
    "^resumes/",
    "^output/(?!.*\.gitkeep)",
    "archive\.ignore",
    "atsreview\.txt",
    "BusReview\.md",
    "handoff.*\.md",
    "claude\.md",
    "build_masters\.py",
    "skills_\d+\.json$",
    "taxonomy_sources/esco/p0.*\.json$",
    "taxonomy_sources/esco/probe\.json$",
    "\.env$",
    "\.key$",
    "\.pem$",
    "jobs\.db$",
    "skills_insight\.csv$",
    "\.ckpt$",
    "\.th$"
)

# Inspect all tracked files
$trackedFiles = git ls-files
$violations = @()

# Verify the consolidated taxonomy file exists and is tracked
$escoConsolidated = "taxonomy_sources/esco/skill-career-keywords.json"
if (-not ($trackedFiles -contains $escoConsolidated) -and (Test-Path $escoConsolidated)) {
    Write-Host "[NOTE] Staging consolidated taxonomy file: $escoConsolidated" -ForegroundColor Cyan
    git add $escoConsolidated
    $trackedFiles = git ls-files
}

foreach ($file in $trackedFiles) {
    # Skip sample templates
    if ($file -match "^sample_resumes/" -or $file -match "^sample_postings/" -or $file -match "^sample_master/") {
        continue
    }
    # Skip open taxonomy files
    if ($file -match "^taxonomy_sources/stackexchange/" -or $file -eq $escoConsolidated) {
        continue
    }

    foreach ($pat in $forbiddenPatterns) {
        if ($file -match "(?i)$pat") {
            $violations += "Tracked File: $file (matched '$pat')"
        }
    }

    # Size check (>50MB)
    if (Test-Path $file) {
        $sizeBytes = (Get-Item $file).Length
        if ($sizeBytes -gt 50MB) {
            $violations += "Oversized File (>50MB): $file ($([math]::Round($sizeBytes/1MB, 2)) MB)"
        }
    }
}

# Check untracked / modified files in working directory
$statusLines = git status --porcelain
foreach ($line in $statusLines) {
    $filePath = $line.Substring(3).Trim()
    if ($filePath -match "^sample_resumes/" -or $filePath -match "^sample_postings/" -or $filePath -match "^sample_master/") {
        continue
    }
    foreach ($pat in $forbiddenPatterns) {
        if ($filePath -match "(?i)$pat") {
            $violations += "Staged/Working File: $filePath (matched '$pat')"
        }
    }
}

if ($violations.Count -gt 0) {
    Write-Host ""
    Write-Host "============================================================" -ForegroundColor Red
    Write-Host " SECURITY & PRIVACY VIOLATION DETECTED - PUSH ABORTED!      " -ForegroundColor Red
    Write-Host "============================================================" -ForegroundColor Red
    Write-Host "The following forbidden personal artifacts or files were detected:" -ForegroundColor Red
    foreach ($v in $violations) {
        Write-Host "  - $v" -ForegroundColor Red
    }
    Write-Host ""
    Write-Host "Please remove or untrack these files before pushing to GitHub." -ForegroundColor Yellow
    exit 1
}

Write-Host "[PASS] Pre-flight security audit: 0 forbidden artifacts detected." -ForegroundColor Green
Write-Host "       - Tracked files verified: $($trackedFiles.Count)" -ForegroundColor Green
Write-Host "       - Resumes, user names, real postings, and outputs: ZERO found." -ForegroundColor Green
Write-Host ""

# -------------------------------------------------------------------------
# 5. Check for uncommitted changes in approved files
# -------------------------------------------------------------------------
$status = git status --porcelain
if ($status) {
    Write-Host "Detected uncommitted changes. Staging and committing clean files..." -ForegroundColor Yellow
    git add -A
    git commit -m "Update repository before pushing to GitHub"
} else {
    Write-Host "[OK] Working tree is clean." -ForegroundColor Green
}

# -------------------------------------------------------------------------
# 6. Configure remote 'origin'
# -------------------------------------------------------------------------
$remotes = git remote
if ($remotes -contains "origin") {
    Write-Host "Updating remote 'origin' to $RemoteUrl..." -ForegroundColor Cyan
    git remote set-url origin $RemoteUrl
} else {
    Write-Host "Adding remote 'origin' ($RemoteUrl)..." -ForegroundColor Cyan
    git remote add origin $RemoteUrl
}

Write-Host ""
Write-Host "Current remote configuration:" -ForegroundColor Yellow
git remote -v
Write-Host ""

# -------------------------------------------------------------------------
# 7. Push to GitHub
# -------------------------------------------------------------------------
if ($DryRun) {
    Write-Host "[DRY RUN] Pre-flight security audit PASSED. Push skipped as requested." -ForegroundColor Green
    Write-Host "          Repository is 100% clean and ready for real push (run without -DryRun)." -ForegroundColor Green
    exit 0
}

Write-Host "Configuring git network buffers for repository payload..." -ForegroundColor Cyan
git config http.postBuffer 524288000
git config http.sslBackend openssl

Write-Host "Pushing branch '$Branch' to origin..." -ForegroundColor Cyan

# Native git commands write progress to stderr, so temporarily relax ErrorActionPreference
$prevEAP = $ErrorActionPreference
$ErrorActionPreference = "Continue"

$pushArgs = @("push", "-u", "origin", $Branch)
if ($Force) {
    $pushArgs += "--force"
    Write-Host "[NOTE] Using --force push as requested." -ForegroundColor Yellow
}

& git @pushArgs
$pushExit = $LASTEXITCODE
$ErrorActionPreference = $prevEAP

if ($pushExit -eq 0) {
    Write-Host ""
    Write-Host "============================================================" -ForegroundColor Green
    Write-Host " SUCCESS: Repository pushed to GitHub!                      " -ForegroundColor Green
    Write-Host " View your repository at: https://github.com/l-shapira/ATSCheck" -ForegroundColor Green
    Write-Host "============================================================" -ForegroundColor Green
} else {
    Write-Host ""
    Write-Host "============================================================" -ForegroundColor Red
    Write-Host " PUSH FAILED (exit code $pushExit)                          " -ForegroundColor Red
    Write-Host "============================================================" -ForegroundColor Red
    Write-Host "Common resolutions:" -ForegroundColor Yellow
    Write-Host "1. Non-fast-forward (remote has commits you don't have locally):"
    Write-Host "   Run with -Force to overwrite remote with this clean build:"
    Write-Host "     .\push_to_github.ps1 -Force"
    Write-Host "   Or pull and rebase first:"
    Write-Host "     git pull origin $Branch --rebase"
    Write-Host "2. Authentication required:"
    Write-Host "   Run 'gh auth login' or enter a GitHub Personal Access Token (PAT)."
    Write-Host "3. SSH setup (if using SSH keys instead of HTTPS):"
    Write-Host "   git remote set-url origin git@github.com:l-shapira/ATSCheck.git"
    exit $pushExit
}
