@echo off
where wt >nul 2>nul && (start "" wt -M --title "PC Monitor" python "%~dp0pc_monitor.py" & exit /b)
python "%~dp0pc_monitor.py"
