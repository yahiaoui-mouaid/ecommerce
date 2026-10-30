import os

# PaaS hosts (Render…) give the port in $PORT; on the VPS it stays 8000.
bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"
# 3 on the VPS; 2 fits the 512 MB of a free Render instance.
workers = int(os.environ.get("WEB_CONCURRENCY", "3"))
timeout = 30
# The port is only reachable through the proxy in front (Caddy, or the PaaS router).
forwarded_allow_ips = "*"
accesslog = "-"
# No client IP or user agent in access logs (data minimisation).
access_log_format = '%(t)s "%(r)s" %(s)s %(b)s %(L)ss'
