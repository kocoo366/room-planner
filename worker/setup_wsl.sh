#!/usr/bin/env bash
# One-shot setup of the furniture 3D worker in WSL2 Ubuntu 24.04 (home laptop, RTX 2060).
#   bash /mnt/c/dev/room-planner/worker/setup_wsl.sh
# Safe to re-run: finished steps are skipped. Log: ~/setup_wsl.log. Needs the sudo password once.
set -e
exec > >(tee -a ~/setup_wsl.log) 2>&1
WIN_REPO=${WIN_REPO:-/mnt/c/dev/room-planner}
cd ~
step () { echo; echo "=== $* ($(date +%T))"; }

step "1/7 GPU visible in WSL"
nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv || { echo "nvidia-smi failed: update the Windows NVIDIA driver"; exit 1; }

step "2/7 system packages"
sudo apt-get update -q
sudo apt-get install -y -q build-essential git python3-venv python3-dev ninja-build libgl1 libglib2.0-0 libegl1 wget

step "3/7 repo (Linux copy, faster than /mnt/c) + keys"
[ -d ~/room-planner ] || git clone -q https://github.com/kocoo366/room-planner.git ~/room-planner
git -C ~/room-planner pull -q
if [ ! -f ~/room-planner/worker/.env ]; then
  cp "$WIN_REPO/worker/.env" ~/room-planner/worker/.env && chmod 600 ~/room-planner/worker/.env
fi

step "4/7 python venv + torch (CUDA wheels)"
[ -d ~/rp-venv ] || python3 -m venv ~/rp-venv
source ~/rp-venv/bin/activate
pip install -q -U pip wheel setuptools
python -c "import torch" 2>/dev/null || pip install -q torch torchvision --index-url https://download.pytorch.org/whl/cu130
# einops/scipy: preinstalled on Colab, BiRefNet remote code needs einops (12/22)
pip install -q -r ~/room-planner/worker/requirements.txt huggingface_hub einops scipy
python -c "import torch; print('torch', torch.__version__, 'cuda', torch.version.cuda, 'gpu ok', torch.cuda.is_available())"
CUDA_MM=$(python -c "import torch; print(torch.version.cuda)")

step "5/7 CUDA toolkit $CUDA_MM (nvcc, must match torch)"
if ! command -v nvcc >/dev/null && [ ! -x /usr/local/cuda/bin/nvcc ]; then
  wget -q https://developer.download.nvidia.com/compute/cuda/repos/wsl-ubuntu/x86_64/cuda-keyring_1.1-1_all.deb
  sudo dpkg -i cuda-keyring_1.1-1_all.deb && rm cuda-keyring_1.1-1_all.deb
  sudo apt-get update -q
  sudo apt-get install -y -q cuda-toolkit-${CUDA_MM/./-}
fi
# WSL: libcuda.so lives in /usr/lib/wsl/lib (driver from Windows), not in the usual dirs -> -lcuda link
# fails (nvdiffrec, 12/22); the toolkit's stub is the fallback.
CUDA_ENV='export PATH=/usr/local/cuda/bin:$PATH CUDA_HOME=/usr/local/cuda LIBRARY_PATH=/usr/lib/wsl/lib:/usr/local/cuda/lib64/stubs:$LIBRARY_PATH'
eval "$CUDA_ENV"
grep -q 'LIBRARY_PATH=/usr/lib/wsl' ~/.bashrc || echo "$CUDA_ENV" >> ~/.bashrc
nvcc --version | tail -2

step "6/7 TRELLIS.2 + CUDA extensions (~30-60 min)"
ROOT=$HOME MAX_JOBS=4 bash ~/room-planner/worker/trellis_install.sh

step "7/7 Hugging Face login + model download (~16 GB)"
if [ ! -f ~/.cache/huggingface/token ]; then
  echo "Paste your HF read token (input hidden):"
  hf auth login
fi
cd ~/room-planner/worker
TRELLIS_DIR=~/TRELLIS.2 TRELLIS_MODEL_DIR=~/trellis2-4b python -c "from pipelines import trellis_setup; trellis_setup.download_model(None); print('model ready')"
echo; echo "DONE. Start the worker:  ~/rp-venv/bin/python ~/room-planner/worker/furniture_worker.py"
