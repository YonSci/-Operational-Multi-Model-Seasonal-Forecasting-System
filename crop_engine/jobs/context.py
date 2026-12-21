"""The running job, for a job function that wants it (None outside a worker's child process)."""
from collections import namedtuple

JobContext = namedtuple("JobContext", "id kind attempt run_dir")
current = None
