"""Shows free space on every drive."""
import shutil, string, os
for d in string.ascii_uppercase:
    p = f"{d}:\\"
    if os.path.exists(p):
        u = shutil.disk_usage(p)
        print(f"{p}  {u.used/2**30:7.1f} GB used / {u.total/2**30:7.1f} GB  ({u.used/u.total:5.1%})")
