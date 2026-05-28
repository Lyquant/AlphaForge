# Deploy training worker to a remote GPU machine.
#
# Usage:
#   make deploy-worker WORKER_HOST=user@gpu-server.example.com
#   make deploy-worker WORKER_HOST=47.108.150.174 SERVER_URL=http://192.168.1.100:8200

WORKER_HOST ?=
SERVER_URL ?=

.PHONY: deploy-worker

deploy-worker:
ifndef WORKER_HOST
	@echo "Usage: make deploy-worker WORKER_HOST=user@gpu-server.example.com [SERVER_URL=http://...]"
	@exit 1
endif
	@echo "Deploying worker to $(WORKER_HOST)..."
	# Sync worker directory
	rsync -avz --exclude '__pycache__' --exclude '.env' \
		$(shell git rev-parse --show-toplevel)/worker/ \
		$(WORKER_HOST):~/AlphaForge/worker/
	@echo "Done. On the GPU machine, run:"
	@echo "  cd ~/AlphaForge/worker"
	@echo "  pip install -r requirements.txt"
	@echo "  SERVER_URL=$(SERVER_URL) PYTHONPATH=.. python worker.py"
