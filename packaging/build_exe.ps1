$ErrorActionPreference = "Stop"

python -m pip install -r requirements.txt
python -m PyInstaller packaging\can_vehicle_sim.spec --clean --noconfirm
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed with exit code $LASTEXITCODE"
}

Write-Host "Built EXE in dist\CANVehicleSim\CANVehicleSim.exe"
