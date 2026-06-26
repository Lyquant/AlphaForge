#!/bin/bash
# Wrapper to start research loop with proper conda environment
source /opt/miniconda3/etc/profile.d/conda.sh
conda activate af-backend
cd /Users/lx/dev/AlphaForge
exec python scripts/research_loop.py 2>&1
