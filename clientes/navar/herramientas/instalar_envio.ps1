# Instala el envio a la plataforma en la notebook de NAVAR: cada 4 horas desde las 08:45 corre enviar_plataforma.py, que manda
# lo que cambio en "NAVAR - Datos". Solo lee. Mientras la Mac tambien lo mande no pasa nada: lo repetido no cambia los numeros.
#
#   1. Instalar (desde C:\finauto). Muestra un codigo, que no es secreto: con ese codigo se habilita esta computadora en la plataforma.
#     powershell -ExecutionPolicy Bypass -File clientes\navar\herramientas\instalar_envio.ps1
#   2. Con la computadora habilitada, mandar por primera vez:
#     powershell -ExecutionPolicy Bypass -File clientes\navar\herramientas\instalar_envio.ps1 mandar
#   Quitar:
#     powershell -ExecutionPolicy Bypass -File clientes\navar\herramientas\instalar_envio.ps1 quitar

param([string]$accion = "instalar")

$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$nombre = "finauto NAVAR envio a la plataforma"

if ($accion -eq "quitar") {
    Unregister-ScheduledTask -TaskName $nombre -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Envio desinstalado"
    exit 0
}

$python = Join-Path $repo ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { Write-Host "No existe $python. Crear el entorno primero (ver instalar_notebook.md)."; exit 1 }
$script = Join-Path $repo "clientes\navar\herramientas\enviar_plataforma.py"

if ($accion -eq "mandar") { & $python $script; exit $LASTEXITCODE }

& $python $script --mirar
& $python $script --crear-llave
if ($LASTEXITCODE -ne 0) { Write-Host "No se instalo nada."; exit 1 }

$log = Join-Path $repo "clientes\navar\privado\envio.log"
$argumentos = '/d /c ""{0}" "{1}" >> "{2}" 2>&1"' -f $python, $script, $log
$accionTarea = New-ScheduledTaskAction -Execute "cmd.exe" -Argument $argumentos -WorkingDirectory $repo
$disparadores = @("08:45", "12:45", "16:45", "20:45" | ForEach-Object { New-ScheduledTaskTrigger -Daily -At $_ })
$opciones = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -MultipleInstances IgnoreNew
Unregister-ScheduledTask -TaskName $nombre -Confirm:$false -ErrorAction SilentlyContinue
Register-ScheduledTask -TaskName $nombre -Action $accionTarea -Trigger $disparadores -Settings $opciones -Description "finauto: manda a la plataforma lo nuevo de NAVAR - Datos" | Out-Null
Write-Host "Envio instalado: todos los dias a las 08:45, 12:45, 16:45 y 20:45. Log: clientes\navar\privado\envio.log"
