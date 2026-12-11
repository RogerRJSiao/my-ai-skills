#!/usr/bin/env python3
"""跑 jobs/daily.json 裡的讀信工作。本身不會自動在每天 09:00 執行，
要排程需另外設定在 Windows 工作排程器（或 Claude 桌面版 scheduled tasks）。"""
import sys
from run_jobs import main

sys.exit(main(["jobs/daily.json"]))
