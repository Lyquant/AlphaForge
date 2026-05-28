"""Remote deploy helper - extract tarball and restart trading server.

Deployed to C:/AlphaForge/scripts/deploy_remote.py
Called by scripts/deploy_trading.sh after tarball upload.
"""
import os
import sys
import tarfile
import shutil
import subprocess

BASE = r"C:\AlphaForge"
TARBALL = os.path.join(BASE, "af_trading_update.tar.gz")
TRADING_DIR = os.path.join(BASE, "trading")
BACKUP_DIR = os.path.join(BASE, "trading_backup")


def main():
    if not os.path.exists(TARBALL):
        print("ERROR: tarball not found")
        sys.exit(1)

    # 1. Backup current trading
    if os.path.exists(BACKUP_DIR):
        shutil.rmtree(BACKUP_DIR, ignore_errors=True)
    if os.path.exists(TRADING_DIR):
        os.rename(TRADING_DIR, BACKUP_DIR)
        print("BACKUP: trading -> trading_backup")

    # 2. Extract tarball (contains trading/ dir)
    with tarfile.open(TARBALL, "r:gz") as tf:
        tf.extractall(BASE)
    print("EXTRACT: OK")

    # 3. Verify critical files
    required = ["server.py", "push_server.py", "shared.py", "dual_engine.py", "config.py"]
    missing = [f for f in required if not os.path.exists(os.path.join(TRADING_DIR, f))]
    if missing:
        print(f"ERROR: Missing files: {missing}")
        # Rollback
        shutil.rmtree(TRADING_DIR, ignore_errors=True)
        os.rename(BACKUP_DIR, TRADING_DIR)
        print("ROLLBACK: restored backup")
        sys.exit(1)
    print("VERIFY: OK")

    # 4. Cleanup
    os.remove(TARBALL)
    if os.path.exists(BACKUP_DIR):
        shutil.rmtree(BACKUP_DIR, ignore_errors=True)
    print("CLEANUP: OK")

    # 5. Restart server
    py_exe = sys.executable
    env = {**os.environ, "PYTHONPATH": BASE}
    # Set trading API token from config if not in environment
    if not env.get("TRADING_API_TOKEN"):
        config_file = os.path.join(BASE, "trading", "config", "token.env")
        if os.path.exists(config_file):
            with open(config_file) as f:
                env["TRADING_API_TOKEN"] = f.read().strip()
    subprocess.Popen(
        [py_exe, "-u", "-m", "trading.server"],
        cwd=BASE,
        env=env,
        creationflags=subprocess.CREATE_NEW_CONSOLE,
    )
    print("DEPLOY_OK")


if __name__ == "__main__":
    main()
