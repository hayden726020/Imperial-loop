param(
    [Parameter(Mandatory = $true)][string]$Junit,
    [Parameter(Mandatory = $true)][string]$Output
)

$ErrorActionPreference = "Stop"

$sensitivePatterns = @(
    @{ Name = "credential"; Pattern = "(?i)(bearer\s+\S+|token\s*[=:]\s*\S+|secret\s*[=:]\s*\S+|password\s*[=:]\s*\S+|api[_-]?key\s*[=:]\s*\S+|authorization\s*:)" },
    @{ Name = "path"; Pattern = "(?i)([a-z]:\\|/home/|/users/|/root/|file:///|\\\\[^\\]+\\[^\\]+)" },
    @{ Name = "environment"; Pattern = "(?i)(IMPERIAL_[A-Z0-9_]+\s*=)" }
)

function Get-SafeField {
    param([string]$Value, [int]$Limit = 160)
    if ([string]::IsNullOrWhiteSpace($Value)) { return "" }
    $collapsed = ($Value -replace "\s+", " ").Trim()
    foreach ($rule in $sensitivePatterns) {
        if ($collapsed -match $rule.Pattern) { return "<redacted:$($rule.Name)>" }
    }
    if ($collapsed.Length -gt $Limit) {
        return ($collapsed.Substring(0, $Limit) + "...<truncated>")
    }
    return $collapsed
}

function Get-SafeCaseName {
    param([string]$Classname, [string]$Name)
    $combined = "$Classname::$Name"
    if ($combined -match "^[A-Za-z0-9_.:\[\]\-]+$") { return $combined }
    return "<redacted:case-name>"
}

$lines = New-Object System.Collections.Generic.List[string]
$lines.Add("failure_summary_version=1")

if (-not (Test-Path -LiteralPath $Junit)) {
    $lines.Add("junit=missing")
    $lines.Add("total_cases=0")
    $lines.Add("total_failures=0")
    $lines.Add("total_errors=0")
    $lines.Add("summary=indeterminate_missing_report")
    $lines | Set-Content -LiteralPath $Output -Encoding utf8
    exit 0
}

try {
    [xml]$doc = Get-Content -LiteralPath $Junit -Raw
} catch {
    $lines.Add("junit=unparseable")
    $lines.Add("summary=summary_generation_failed")
    $lines | Set-Content -LiteralPath $Output -Encoding utf8
    exit 1
}

$cases = @($doc.testsuites.testsuite.testcase)
$failures = @($cases | Where-Object { $null -ne $_.failure })
$errors = @($cases | Where-Object { $null -ne $_.error })

$lines.Add("total_cases=$($cases.Count)")
$lines.Add("total_failures=$($failures.Count)")
$lines.Add("total_errors=$($errors.Count)")
$lines.Add("field_policy=case,kind,type,message-bounded; traceback/stdout/stderr/environment excluded")

foreach ($case in @($failures + $errors)) {
    if ($null -ne $case.failure) {
        $node = @($case.failure)[0]
        $kind = "failure"
    } else {
        $node = @($case.error)[0]
        $kind = "error"
    }
    $type = Get-SafeField ([string]$node.type) 120
    $message = Get-SafeField ([string]$node.message) 160
    $caseName = Get-SafeCaseName ([string]$case.classname) ([string]$case.name)
    $truncated = "false"
    if ($message -like "*<truncated>") { $truncated = "true" }
    $lines.Add("case=$caseName|kind=$kind|type=$type|message=$message|truncated=$truncated")
}

$lines | Set-Content -LiteralPath $Output -Encoding utf8
exit 0