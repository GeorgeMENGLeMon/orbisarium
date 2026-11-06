# Source this file from ~/.zshrc. It does not start anything until invoked.
orbi-proto() {
  local repo="${ORBISARIUM_REPO:-$HOME/Project/GetInformation/my-information-research-lab}"
  if [[ ! -f "$repo/scripts/preview_prototype.py" ]]; then
    print -u2 -- "Orbisarium checkout not found: $repo. Set ORBISARIUM_REPO to its location."
    return 1
  fi
  command python3 "$repo/scripts/preview_prototype.py" "$@"
}

# Real local reading and private research notes. No model or collection worker.
orbi-workpad() {
  local repo="${ORBISARIUM_REPO:-$HOME/Project/GetInformation/my-information-research-lab}"
  if [[ ! -f "$repo/scripts/local_workpad.py" ]]; then
    print -u2 -- "Orbisarium checkout not found: $repo. Set ORBISARIUM_REPO."
    return 1
  fi
  command "${ORBISARIUM_PYTHON:-python3}" "$repo/scripts/local_workpad.py" "$@"
}
