# Copy to subwave_config.py and fill in. That file is gitignored.
#
# WARNING: 10 failed admin attempts locks your public IP out of Subwave admin
# for 15 minutes -- and the Pico shares that IP with your machine. Get these
# right before deploying. On a 401 the firmware latches and stops trying,
# which protects the budget but means skip stays dead until you fix this file
# and reboot.

ADMIN_USER = "admin"
ADMIN_PASS = "your-admin-password"
