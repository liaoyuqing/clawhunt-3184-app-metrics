metric=http_requests_total type=counter labels=method,route,status_class documented=yes
metric=http_request_duration_seconds type=histogram labels=method,route documented=yes
metric=http_requests_in_flight type=gauge labels=- documented=yes
metric=queue_backlog type=gauge labels=queue documented=yes
metric=queue_oldest_task_age_seconds type=gauge labels=queue documented=yes
metric=worker_jobs_total type=counter labels=queue,result documented=yes
metric=external_call_duration_seconds type=histogram labels=target documented=yes
documented_rows=7
declared_families=7
RESULT=PASS
EXIT=0
