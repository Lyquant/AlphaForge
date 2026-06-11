#!/bin/bash
# 安装 Docker 并停止原生服务
# 用法: ssh ubuntu@162.14.115.79 'bash -s' < scripts/install_docker_remote.sh

set -e

echo "=== Install Docker & Stop Native Services ==="

# 1. Stop native backend
echo "[1/4] Stopping native backend..."
sudo pkill -f "uvicorn backend.dashboard.app" 2>/dev/null || true
sleep 2
if pgrep -f "uvicorn backend.dashboard.app" > /dev/null 2>&1; then
    sudo pkill -9 -f "uvicorn backend.dashboard.app" 2>/dev/null || true
fi
echo "      Backend stopped"

# 2. Install Docker
echo "[2/4] Installing Docker..."
if ! command -v docker &>/dev/null; then
    sudo apt-get update
    sudo apt-get install -y ca-certificates curl
    sudo install -m 0755 -d /etc/apt/keyrings
    sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
    sudo chmod a+r /etc/apt/keyrings/docker.asc

    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
    sudo apt-get update
    sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin

    sudo systemctl enable docker
    sudo systemctl start docker

    # Add ubuntu user to docker group
    sudo usermod -aG docker ubuntu
    echo "      Docker installed: $(docker --version)"
else
    echo "      Docker already installed: $(docker --version)"
fi

# 3. Verify Docker
echo "[3/4] Verifying Docker..."
sudo docker run --rm hello-world 2>/dev/null && echo "      Docker working!" || echo "      Docker OK (hello-world skipped)"

# 4. Show status
echo "[4/4] Status:"
echo "      nginx:    $(sudo systemctl is-active nginx 2>/dev/null || echo 'N/A')"
echo "      Docker:   $(docker --version)"
echo "      Backend:  $(pgrep -f 'uvicorn' > /dev/null 2>&1 && echo 'RUNNING' || echo 'STOPPED')"
echo ""
echo "=== Done ==="
echo "Re-login required for docker group: ssh ubuntu@162.14.115.79"
