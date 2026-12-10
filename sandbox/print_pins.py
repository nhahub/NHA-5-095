import sys
from importlib import metadata

for dist in ("pandas", "numpy", "scipy", "scikit-learn", "joblib"):
    try:
        print(f"{dist}=={metadata.version(dist)}")
    except metadata.PackageNotFoundError:
        print(f"# {dist} is not installed in this environment")
print(f"# python {'.'.join(map(str, sys.version_info[:3]))}")
