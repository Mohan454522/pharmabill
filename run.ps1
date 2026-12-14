param(
    [Parameter(Position=0)]
    [ValidateSet("start", "stop", "restart", "status", "run", "open", "menu", "test", "migrate", "eval-ocr", "prefill", "learn", "help")]
    [string]$Command = "run",

    [string]$Folder = "tests/golden",
    [int]$Port = 8090,
    [switch]$Open
)

$ErrorActionPreference = "Stop"
$Python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    throw "Virtual environment not found at $Python. Create .venv first."
}

switch ($Command) {
    "start" {
        $ctlArgs = @("-m", "app.core.ctl", "start", "--port", "$Port")
        if ($Open) { $ctlArgs += "--open" }
        & $Python @ctlArgs
    }
    "stop" {
        & $Python -m app.core.ctl stop --port $Port
    }
    "restart" {
        & $Python -m app.core.ctl restart --port $Port
    }
    "status" {
        & $Python -m app.core.ctl status --port $Port
    }
    "open" {
        Start-Process "http://localhost:$Port"
    }
    "menu" {
        & (Join-Path $PSScriptRoot "Start-PharmaBill.bat")
    }
    "run" {
        & $Python -m uvicorn app.main:app --host 0.0.0.0 --port $Port
    }
    "migrate" {
        & $Python -m alembic upgrade head
    }
    "test" {
        & $Python -m pytest
    }
    "eval-ocr" {
        & $Python -m app.ocr.eval --folder $Folder
    }
    "prefill" {
        & $Python -m app.ocr.prefill --folder $(if ($Folder -eq "tests/golden") { "sample" } else { $Folder })
    }
    "learn" {
        & $Python -m app.ocr.learn --write-rules
    }
    "help" {
        & (Join-Path $PSScriptRoot "run.bat") help
    }
}
