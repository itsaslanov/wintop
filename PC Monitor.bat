@echo off
where wt >nul 2>nul && (start "" wt -M --title "PC Monitor" python "C:\Users\itsas\Desktop\wintop\pc_monitor.py" & exit /b)
start "PC Monitor" python "C:\Users\itsas\Desktop\wintop\pc_monitor.py"