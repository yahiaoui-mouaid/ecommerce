bind = "0.0.0.0:8000"
workers = 3
timeout = 30
# The port is not published; only Caddy on the Docker network can reach it.
forwarded_allow_ips = "*"
accesslog = "-"
# No client IP or user agent in access logs (data minimisation).
access_log_format = '%(t)s "%(r)s" %(s)s %(b)s %(L)ss'
