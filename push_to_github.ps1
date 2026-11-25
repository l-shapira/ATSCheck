# PowerShell script to push the ATSCheck repository to GitHub
# Target: https://github.com/l-shapira/ATSCheck

[CmdletBinding()]
param(
    [string]$RemoteUrl = "https://github.com/l-shapira/ATSCheck.git",
    [string]$Branch = "main"
)

$ErrorActionPreference = "Stop"

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "       Pushing ATSCheck Repository to GitHub                " -ForegroundColor Cyan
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

# 3. Rename current branch to 'main'
Write-Host "Setting active branch to '$Branch'..." -ForegroundColor Cyan
git branch -M $Branch

# 4. Check for uncommitted changes
$status = git status --porcelain
if ($status) {
    Write-Host "Detected uncommitted changes. Staging and committing..." -ForegroundColor Yellow
    git add -A
    git commit -m "Update repository before pushing to GitHub"
} else {
    Write-Host "[OK] Working tree is clean." -ForegroundColor Green
}

# 5. Configure remote 'origin'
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

# 6. Push to GitHub
Write-Host "Pushing branch '$Branch' to origin..." -ForegroundColor Cyan
try {
    git push -u origin $Branch
    Write-Host ""
    Write-Host "============================================================" -ForegroundColor Green
    Write-Host " SUCCESS: Repository pushed to GitHub!                      " -ForegroundColor Green
    Write-Host " View your repository at: https://github.com/l-shapira/ATSCheck" -ForegroundColor Green
    Write-Host "============================================================" -ForegroundColor Green
} catch {
    Write-Host ""
    Write-Host "============================================================" -ForegroundColor Red
    Write-Host " PUSH FAILED: Authentication or Remote Setup Required       " -ForegroundColor Red
    Write-Host "============================================================" -ForegroundColor Red
    Write-Host "Common causes and solutions:" -ForegroundColor Yellow
    Write-Host "1. Authentication: If prompted for password, use a GitHub Personal Access Token (PAT) with 'repo' scope."
    Write-Host "   Create one at: https://github.com/settings/tokens"
    Write-Host "2. Repository does not exist yet: Create 'ATSCheck' under your GitHub account: https://github.com/new"
    Write-Host "3. GitHub CLI: Run 'gh auth login' to authenticate automatically."
    Write-Host "4. SSH alternative: git remote set-url origin git@github.com:l-shapira/ATSCheck.git"
    exit 1
}
