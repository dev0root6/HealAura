"""Where the API is running, and the clock it should use. Import this first.

On Vercel the process may be frozen or stopped between requests and runs in UTC,
so the background loops are replaced by a schedule (routes/jobs.py), and "today"
is pinned to the students' timezone, as it is on a local machine.
"""

import os
import time

ON_VERCEL = bool(os.getenv("VERCEL"))

if ON_VERCEL:
    os.environ["TZ"] = os.getenv("REMINDER_TIMEZONE", "Asia/Kolkata")
    time.tzset()
