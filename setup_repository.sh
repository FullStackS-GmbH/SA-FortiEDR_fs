#!/usr/bin/env bash

echo Install dependencies
uv sync
source .venv/bin/activate

echo Setup precommit
pre-commit install
pre-commit install --hook-type commit-msg

echo "Creating the new Add-On!"
echo -n "Please enter the name of your input: "
read input
ADDON_NAME=$(git config --get remote.origin.url | xargs basename -s .git)
service=$(echo $ADDON_NAME | sed -E 's#.*-(.+)_fs#\1#')
uv run ucc-gen init --addon-name "$ADDON_NAME" --addon-display-name "FULLSTACKS Add-on for $service" --addon-input-name $input

mkdir .github
mv  workflows .github/
mv additional_packaging.py "$ADDON_NAME"/

mv static/* "$ADDON_NAME"/package/static

cp LICENSE "$ADDON_NAME"/package/LICENSES/LICENSE.txt

rm "$ADDON_NAME"/package/lib/*
touch "$ADDON_NAME"/package/lib/.gitkeep

sed -i "s/<SERVICE>/$service/g" SECURITY.md

rm $0
