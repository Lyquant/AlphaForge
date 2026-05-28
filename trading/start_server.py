import sys
import os

# Add C:\AlphaForge to path so trading.* imports work
base = r"C:\AlphaForge"
sys.path.insert(0, base)
os.chdir(base)

# Redirect all output
sys.stdout = open(os.path.join(base, "trading", "start.log"), "w")
sys.stderr = sys.stdout

try:
    print("Python:", sys.version)
    print("CWD:", os.getcwd())
    print("Path:", sys.path[:3])

    print("Importing trading.server...")
    from trading.server import main
    print("Starting main()...")
    main()
except Exception as e:
    print(f"ERROR: {e}")
    import traceback
    traceback.print_exc()
