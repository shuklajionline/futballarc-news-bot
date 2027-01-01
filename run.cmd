@echo off
rem Runs one cycle of the news bot. Used by the Windows scheduled task.
cd /d "%~dp0"
python bot.py run >> logs\task.log 2>&1
