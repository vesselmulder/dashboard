param(
    [string]$Config = ".\config.json",
    [string]$Command = "run"
)

python -m src.relogbot --config $Config $Command

