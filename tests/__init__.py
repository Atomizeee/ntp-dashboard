import os

# The fake chronyc is run as a program. A copy that went through Windows or a zip file loses the
# executable bit, so restore it here rather than depend on how the files were copied.
_fake = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_chronyc")
try:
    os.chmod(_fake, os.stat(_fake).st_mode | 0o111)
except OSError:
    pass
