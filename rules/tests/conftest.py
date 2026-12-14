import os
import time

from hypothesis import HealthCheck, settings

os.environ["TZ"] = "Pacific/Auckland"
time.tzset()

settings.register_profile("ci", max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "ci"))
