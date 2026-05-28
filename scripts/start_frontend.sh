#!/bin/bash
# AlphaForge Frontend (Vite dev server)
set -e
cd /home/ubuntu/AlphaForge/frontend/vue
exec nohup npm run dev >> /home/ubuntu/AlphaForge/frontend.log 2>&1
