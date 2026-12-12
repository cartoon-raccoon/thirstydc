#!/bin/sh
# download OpenDC-STEAM workload and carbon traces into ../STEAM-Artifact.
set -e
cd "$(dirname "$0")/.."
curl -L -o STEAM-Artifact.zip "https://zenodo.org/records/19134788/files/STEAM-Artifact.zip?download=1"
unzip -o STEAM-Artifact.zip 'workload_traces/*' 'carbon_traces/*' -d ../STEAM-Artifact
rm STEAM-Artifact.zip
