$ErrorActionPreference = "Stop"

Write-Host "`n========== GRAPHSHEET AI PRE-PUSH CHECK ==========" -ForegroundColor Cyan

# 1. Verify project root
if (-not (Test-Path ".git")) {
    throw "Git repository not found. Open the GraphSheet AI root folder."
}

# 2. Verify branch
$branch = git branch --show-current
if ($branch -ne "main") {
    throw "Expected main branch. Current branch: $branch"
}

# 3. Verify working tree and staged changes
Write-Host "`n[1/9] Git status"
git status --short

# 4. Verify node_modules cleanup
Write-Host "`n[2/9] Node modules"
Write-Host "Local backend/node_modules exists:"
Test-Path ".\backend\node_modules"

Write-Host "Tracked node_modules files:"
git ls-files | Select-String '(^|/)node_modules/'

# 5. Verify ignored files
Write-Host "`n[3/9] Ignore rules"
git check-ignore -v --no-index backend/node_modules/package.json

# 6. Verify staged changes
Write-Host "`n[4/9] Staged change summary"
git diff --cached --stat

# 7. Check potentially sensitive content in source dump
Write-Host "`n[5/9] Secret-pattern scan"
if (Test-Path ".\backend-api-source.txt") {
    $patterns = @(
        'AIza[0-9A-Za-z_-]{30,}',
        'gsk_[0-9A-Za-z]{20,}',
        'sk-[0-9A-Za-z_-]{20,}',
        'mongodb(\+srv)?://[^/\s:@]+:[^@\s]+@',
        'password\s*[:=]\s*["''][^"'']+["'']',
        'NEO4J_PASSWORD\s*[:=]\s*["''][^"'']+["'']'
    )

    $matches = Select-String -Path ".\backend-api-source.txt" -Pattern $patterns

    if ($matches) {
        $matches | ForEach-Object {
            Write-Host "Potential sensitive content at line $($_.LineNumber)" -ForegroundColor Red
        }
        throw "Review potential secrets before proceeding."
    }
    else {
        Write-Host "No matches for these patterns. This is not a complete secret audit." -ForegroundColor Green
    }
}
else {
    Write-Host "backend-api-source.txt not found."
}

# 8. Verify .env is not tracked
Write-Host "`n[6/9] Tracked environment files"
git ls-files | Select-String '(^|/)\.env($|\.)'

# 9. Verify remote
Write-Host "`n[7/9] Remote"
git remote -v

Write-Host "`n[8/9] Fetch GitHub changes"
git fetch origin

Write-Host "`nLocal and remote differences:"
git log --left-right --oneline origin/main...HEAD

Write-Host "`n[9/9] Final status"
git status

Write-Host "`n========== CHECK COMPLETE ==========" -ForegroundColor Green
Write-Host "No merge, commit, or push was performed." -ForegroundColor Yellow
