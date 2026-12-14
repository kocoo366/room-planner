#!/usr/bin/env bash
# Build TRELLIS.2 CUDA extensions on Colab (~30 min). Copied from T02 spike cell 2.
# Normally skipped: trellis_setup.restore_or_build() restores them from the Drive cache.
set -e
cd /content
START=$(date +%s)
[ -d TRELLIS.2 ] || git clone -q -b main --recursive https://github.com/microsoft/TRELLIS.2.git
# use Colab's preinstalled torch (must match nvcc major version for extension builds)
python -c "import torch; print('torch', torch.__version__, 'built with CUDA', torch.version.cuda)"
[ -d room-planner ] || git clone -q https://github.com/kocoo366/room-planner.git
git -C room-planner pull -q
pip install -q imageio imageio-ffmpeg tqdm easydict opencv-python-headless ninja trimesh "transformers>=4.56" kornia timm zstandard
pip install -q git+https://github.com/EasternJournalist/utils3d.git@9a4eb15e4021b67b12c460c7057d642626897ec8
export TORCH_CUDA_ARCH_LIST="7.5"
mkdir -p /tmp/extensions
# build <name> <dir>: skip if already built this session; full log to /content/build_<name>.log
build () {
  if [ -f /tmp/extensions/$1.done ]; then echo "[build] $1 already built, skip"; return; fi
  echo "[build] $1"; T0=$(date +%s)
  if pip install -v "$2" --no-build-isolation > /content/build_$1.log 2>&1; then
    touch /tmp/extensions/$1.done; echo "[build] $1 done in $(( $(date +%s) - T0 ))s"
  else
    echo "[build] $1 FAILED — error lines:"; grep -nE "error|Error" /content/build_$1.log | grep -v "Werror\|error_" | head -25
    echo "--- last 15 lines:"; tail -15 /content/build_$1.log; exit 1
  fi
}
# torch >= 2.10 headers need C++20; these repos hard-code -std=c++17
cxx20 () { sed -i 's/c++17/c++20/g' "$1/setup.py"; }
[ -d /tmp/extensions/nvdiffrast ] || git clone -q -b v0.4.0 https://github.com/NVlabs/nvdiffrast.git /tmp/extensions/nvdiffrast
build nvdiffrast /tmp/extensions/nvdiffrast
[ -d /tmp/extensions/nvdiffrec ] || git clone -q -b renderutils https://github.com/JeffreyXiang/nvdiffrec.git /tmp/extensions/nvdiffrec
build nvdiffrec /tmp/extensions/nvdiffrec
[ -d /tmp/extensions/CuMesh ] || git -c advice.detachedHead=false clone -q --recursive https://github.com/JeffreyXiang/CuMesh.git /tmp/extensions/CuMesh
cxx20 /tmp/extensions/CuMesh
build CuMesh /tmp/extensions/CuMesh
[ -d /tmp/extensions/FlexGEMM ] || git -c advice.detachedHead=false clone -q --recursive https://github.com/JeffreyXiang/FlexGEMM.git /tmp/extensions/FlexGEMM
cxx20 /tmp/extensions/FlexGEMM
build FlexGEMM /tmp/extensions/FlexGEMM
[ -d /tmp/extensions/o-voxel ] || cp -r TRELLIS.2/o-voxel /tmp/extensions/o-voxel
cxx20 /tmp/extensions/o-voxel
build o-voxel /tmp/extensions/o-voxel
echo "INSTALL_SECONDS=$(( $(date +%s) - START ))" | tee /content/install_time.txt
python -c "import torch, nvdiffrast, cumesh, flex_gemm, o_voxel; print('imports OK, cuda', torch.cuda.is_available())"