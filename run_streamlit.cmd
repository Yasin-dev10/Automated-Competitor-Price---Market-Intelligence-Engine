@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -m streamlit run "app\main.py" --server.address=127.0.0.1 --server.port=8501 --browser.gatherUsageStats=false --server.headless=true > "streamlit.out.log" 2> "streamlit.err.log"
