$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path

if (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3.13 "$ScriptDir\tools\build_standalone.py" @args
} elseif (Get-Command python3.13 -ErrorAction SilentlyContinue) {
    & python3.13 "$ScriptDir\tools\build_standalone.py" @args
} else {
    throw "Python 3.13 is required. Install it, then run this script again."
}

exit $LASTEXITCODE
